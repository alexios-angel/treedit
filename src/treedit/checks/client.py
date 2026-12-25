"""A language server: the program an editor asks about code, asked here for the errors in a text."""

import contextlib
import json
import queue
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any, Self

from treedit.text import Problem, Refused

QUIET = 0.4  # a server that has sent nothing for so many seconds has sent all it finds
IDS = {"c++": "cpp", "header": "cpp", "tsx": "typescriptreact"}  # where its name is not ours


class Server:
    """One language server, for a `with` block. It is told texts, and no file is written."""

    def __init__(self, command: Sequence[str], root: Path, seconds: float, memory: int) -> None:
        """Say how to start it, how long to wait for an answer, and how many MB it may take."""
        self.command, self.root, self.seconds, self.memory = command, root, seconds, memory
        self.name = Path(command[0]).stem
        self._came: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._sent: dict[str, tuple[int | None, list[dict[str, Any]]]] = {}  # by the uri of a file
        self._versions: dict[str, int] = {}
        self._number = 0
        self._asks_back = False  # whether it answers a request for errors, or sends them itself

    def __enter__(self) -> Self:
        """Start it and say hello."""
        pipe = subprocess.PIPE
        try:
            self._process = subprocess.Popen(
                self.command, cwd=self.root, stdin=pipe, stdout=pipe, stderr=subprocess.DEVNULL
            )
        except OSError as error:
            raise Refused(f"the language server {self.name} cannot be started: {error}") from None
        assert self._process.stdout
        read = threading.Thread(target=_read, args=(self._process.stdout, self._came), daemon=True)
        read.start()
        try:
            self._hello()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        """Stop it. It holds nothing that has to be saved, so it is not asked to."""
        self._process.kill()
        self._process.wait()
        for pipe in (self._process.stdin, self._process.stdout):
            with contextlib.suppress(OSError):
                pipe.close() if pipe else None

    def _hello(self) -> None:
        uri = self.root.as_uri()
        document = {"publishDiagnostics": {"versionSupport": True}, "diagnostic": {}}
        answer = self._ask(
            "initialize",
            {
                "processId": None,
                "rootUri": uri,
                "workspaceFolders": [{"uri": uri, "name": self.root.name}],
                "initializationOptions": {"diagnosticMode": "openFilesOnly"},  # for ty: less memory
                "capabilities": {"textDocument": document},
            },
        )
        self._asks_back = "diagnosticProvider" in (answer or {}).get("capabilities", {})
        self._tell("initialized", {})

    # ---- texts and errors ----
    def told(self, path: Path, kind: str, text: str) -> None:
        """Tell it what a file holds now."""
        uri = path.as_uri()
        version = self._versions[uri] = self._versions.get(uri, 0) + 1
        document: dict[str, object] = {"uri": uri, "version": version}
        if version > 1:
            change = {"textDocument": document, "contentChanges": [{"text": text}]}
            self._tell("textDocument/didChange", change)
        else:
            document |= {"languageId": IDS.get(kind, kind), "text": text}
            self._tell("textDocument/didOpen", {"textDocument": document})

    def errors(self, path: Path) -> list[tuple[str, Problem]]:
        """Return its errors in a file that it was told of: the code of each, and what it says."""
        uri = path.as_uri()
        if self._asks_back:
            said = self._ask("textDocument/diagnostic", {"textDocument": {"uri": uri}})
            items = (said or {}).get("items", [])
        else:
            items = self._sent_for(uri)
        return [
            (
                str(item.get("code", "")),
                Problem(item["range"]["start"]["line"] + 1, item["message"]),
            )
            for item in items
            if item.get("severity", 1) == 1
        ]

    def _sent_for(self, uri: str) -> list[dict[str, Any]]:
        """Wait for the errors in the newest text, and until no more come."""
        until = time.monotonic() + self.seconds
        while self._sent.get(uri, (0, []))[0] not in (None, self._versions[uri]):
            self._take(until)
        with contextlib.suppress(TimeoutError):
            while True:
                self._take(time.monotonic() + QUIET, silent=True)
        return self._sent[uri][1]

    # ---- messages ----
    def _ask(self, method: str, params: Mapping[str, object]) -> Any:
        self._number += 1
        number, until = self._number, time.monotonic() + self.seconds
        self._write({"id": number, "method": method, "params": params})
        while True:
            message = self._take(until)
            if message.get("id") == number and "method" not in message:
                if error := message.get("error"):
                    raise Refused(f"the language server {self.name} says: {error.get('message')}")
                return message.get("result")

    def _tell(self, method: str, params: Mapping[str, object]) -> None:
        self._write({"method": method, "params": params})

    def _write(self, message: Mapping[str, object]) -> None:
        raw = json.dumps({"jsonrpc": "2.0", **message}).encode()
        assert self._process.stdin
        try:
            self._process.stdin.write(b"Content-Length: %d\r\n\r\n%s" % (len(raw), raw))
            self._process.stdin.flush()
        except OSError:
            raise Refused(f"the language server {self.name} stopped") from None

    def _take(self, until: float, *, silent: bool = False) -> dict[str, Any]:
        """Return the next message, and deal with what the server wants of an editor."""
        while True:
            self._within_memory()
            left = until - time.monotonic()
            if left <= 0:
                if silent:
                    raise TimeoutError
                raise Refused(f"the language server {self.name} did not answer in time")
            try:
                message = self._came.get(timeout=min(left, 0.25))
            except queue.Empty:
                continue
            if message is None:
                raise Refused(f"the language server {self.name} stopped")
            self._dealt_with(message)
            return message

    def _dealt_with(self, message: Mapping[str, Any]) -> None:
        params = message.get("params") or {}
        if message.get("method") == "textDocument/publishDiagnostics":
            self._sent[params["uri"]] = params.get("version"), params["diagnostics"]
        elif "id" in message and "method" in message:  # it asks for a setting, or to show something
            many = message["method"] == "workspace/configuration"
            self._write(
                {"id": message["id"], "result": [None] * len(params["items"]) if many else None}
            )

    def _within_memory(self) -> None:
        held = _memory(self._process.pid)
        if held > self.memory:
            raise Refused(
                f"the language server {self.name} took {held} MB and was stopped; the limit is "
                f"{self.memory} (memory in [tool.treedit.checks.servers])"
            )


def _read(pipe: IO[bytes], came: "queue.Queue[dict[str, Any] | None]") -> None:
    """Put each message of a server in a queue, and None when there are no more."""
    try:
        while line := pipe.readline():
            length = 0
            while line.strip():
                name, _, value = line.partition(b":")
                length = int(value) if name.lower() == b"content-length" else length
                line = pipe.readline()
            came.put(json.loads(pipe.read(length)))
    except (OSError, ValueError):
        pass
    came.put(None)


def _memory(process: int) -> int:
    """Return how many MB a process and what it started hold; 0 where that cannot be read."""
    total, waiting = 0, [process]
    while waiting:
        folder = Path("/proc", str(waiting.pop()))
        try:
            status = (folder / "status").read_text("utf-8")
            waiting += map(int, (folder / f"task/{folder.name}/children").read_text().split())
        except OSError:
            continue
        lines = (line.split() for line in status.splitlines() if line.startswith("VmRSS:"))
        total += next((int(words[1]) for words in lines), 0)
    return total // 1024
