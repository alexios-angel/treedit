"""Saving many files as one: all of them, or every one is as it was.

Before the first change there is a copy of everything that will change or move, in a folder of its
own. Going back means to make each path what its copy says, wherever the new files are by then. Then
each path is compared with its copy, and only that comparison decides what is said. What
somebody else wrote to one of these files meanwhile is kept beside the copies.
"""

import contextlib
import os
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from treedit.disk import shown
from treedit.text import Refused

# What asks a program to end; Windows has no SIGHUP, which is sent when a terminal is closed.
STOPPING = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]
BINARY = getattr(os, "O_BINARY", 0)  # Windows would write other line endings
TAIL = 15  # how many lines of a failed check are shown
MOST = 100_000  # how many bytes at the end of its output are read for them
BACK = "every file that treedit changed is as it was"
GRACE = 2.0  # how many seconds a check that is asked to end may take


def save(
    moves: Sequence[tuple[Path, Path]],
    writes: Mapping[Path, bytes],
    check: str | None,
    done: Callable[[], object],
) -> None:
    """Move files and folders, write files, and run a shell command on the result.

    `done` is called when all went well; when it fails, that is a failure like any other. A signal
    is kept waiting until everything is saved or put back; only while the check runs does it count.
    """
    signals = _Signals()
    copies: Copies | None = None
    try:
        signals.hold()
        copies = Copies(moves, writes)
        for old, new in moves:
            _move(old, new)
        for path, data in writes.items():
            _replace(path, data)
        if check:
            _passed(check, signals)
            _all_there([*(new for _, new in moves), *writes], writes)
        done()
    except BaseException as error:
        signals.hold()
        signals.heed = False  # what is raised here says already that nothing was saved
        left, met = copies.put_back() if copies else ([], [])
        if left or met:
            why = error.short if isinstance(error, CheckFailed) else str(error) or "it was stopped"
            now = "\n  ".join(["not everything could be put back:", *left]) if left else BACK
            raise Refused("\n".join([why, now, *met])) from error
        raise
    finally:
        if copies:
            copies.clear()
        signals.let_go()


class CheckFailed(Refused):
    """The check said no, and all was put back."""

    def __init__(self, code: int, check: str, said: str) -> None:
        """Take the exit code, the command, and what it printed."""
        tail = "\n".join(said.strip().splitlines()[-TAIL:])
        failed = f"the check failed (exit code {code})"
        self.short = f"{failed}: {check}\n{tail}".strip()
        super().__init__(f"{failed}, and {BACK}: {check}\n{tail}")


# ---- what was there ----
@dataclass(frozen=True)
class Was:
    """What a path was before the first change."""

    path: Path
    stat: os.stat_result | None  # None: there was nothing
    folder: bool  # it was a folder, or treedit makes one there
    copy: Path | None = None  # the bytes of a file
    link: str = ""  # where a link leads

    def same(self) -> bool:
        """Say whether the path is again what it was: there or not, its mode, and its bytes."""
        try:
            now = self.path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return self.stat is None
        try:
            if self.stat is None:  # a check may have put files of its own in a new folder
                return self.folder and stat.S_ISDIR(now.st_mode) and any(self.path.iterdir())
            if now.st_mode != self.stat.st_mode:
                return False
            if self.link:
                return os.readlink(self.path) == self.link  # noqa: PTH115 -- a Path tidies the text
            return not self.copy or self.path.read_bytes() == self.copy.read_bytes()
        except OSError:
            return False

    def put_back(self) -> None:
        """Make the path what it was. A folder gets its mode later, when its files are in it."""
        if self.stat is None:
            if self.folder or self._folder_there():
                self.path.rmdir()  # which leaves one that is not empty
            else:
                self.path.unlink()
        elif self.folder:
            self.path.mkdir(parents=True, exist_ok=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _beside(self.path) as new:
                if self.copy:
                    shutil.copy2(self.copy, new)
                else:
                    new.symlink_to(self.link)
                _owned(new, self.stat)
                if self._folder_there():
                    self.path.rmdir()
                new.replace(self.path)

    def _folder_there(self) -> bool:
        return self.path.is_dir() and not self.path.is_symlink()

    def finish(self) -> None:
        """Give a folder its mode and its time back."""
        if self.stat:
            _owned(self.path, self.stat)
            self.path.chmod(stat.S_IMODE(self.stat.st_mode))
            os.utime(self.path, ns=(self.stat.st_atime_ns, self.stat.st_mtime_ns))

    def told(self) -> str:
        """Say what is wrong with the path, and where its copy is."""
        if self.stat is None:
            return f"{shown(self.path)} was not there before"
        where = f": its copy is {self.copy}" if self.copy else ""
        return f"{shown(self.path)} is not as it was{where}"


class Copies:
    """A copy of every path that some moves and writes will touch."""

    def __init__(self, moves: Sequence[tuple[Path, Path]], writes: Mapping[Path, bytes]) -> None:
        """Make the copies. Nothing is changed when one of them cannot be made."""
        self.was: dict[Path, Was] = {}
        self.writes = writes
        self.came: dict[Path, Path] = {}  # where what is at a new path was before
        self.met: list[str] = []  # what somebody else changed
        self.folder = Path(tempfile.mkdtemp(prefix="treedit-"))
        try:
            for old, new in moves:
                self._above(new)
                every = [*_under(old), *(p for p in self.was if p == old or old in p.parents)]
                for path in dict.fromkeys(every):
                    self._keep(path)
                    there = new / path.relative_to(old)
                    self._keep(there, folder=self.was[path].folder)
                    self.came[there] = self.came.get(path, path)
            for path in writes:
                self._above(path)
                self._keep(path)
        except BaseException:
            self.clear()
            raise

    def _above(self, path: Path) -> None:
        """Remember the folders that have to be made for a path."""
        for folder in reversed(path.parents):
            if not os.path.lexists(folder):
                self._keep(folder, folder=True)

    def _keep(self, path: Path, *, folder: bool = False) -> None:
        if path in self.was:
            return
        if not os.path.lexists(path):
            self.was[path] = Was(path, None, folder)
            return
        now = path.lstat()
        if stat.S_ISLNK(now.st_mode):
            link = os.readlink(path)  # noqa: PTH115 -- a Path tidies the text
            self.was[path] = Was(path, now, folder=False, link=link)
        elif stat.S_ISDIR(now.st_mode):
            self.was[path] = Was(path, now, folder=True)
        elif stat.S_ISREG(now.st_mode):
            copy = self.folder / f"{len(self.was)}-{path.name}"[:200]
            shutil.copy2(path, copy)
            self.was[path] = Was(path, now, folder=False, copy=copy)
        else:
            raise Refused(f"{shown(path)} is no file or folder, so it cannot be moved")

    def put_back(self) -> tuple[list[str], list[str]]:
        """Make every path what it was.

        Return a line for each that is not, and one for each file that somebody else changed.
        """
        every = sorted(self.was.values(), key=lambda was: len(was.path.parts))
        folders = [was for was in every if was.folder]
        for was in folders:  # first, because a file behind a link can look like the old one
            self._try(was)
        changed = [was for was in every if not was.same()]
        steps = [was for was in changed if not was.stat and not was.folder]
        steps += [was for was in reversed(folders) if not was.stat]
        steps += [was for was in changed if was.stat and was.folder]
        steps += [was for was in changed if was.stat and not was.folder]
        for was in steps:
            self._try(was, was.put_back)
        for was in reversed(folders):
            self._try(was, was.finish)
        left = [was for was in every if not was.same()]
        if self.met or any(was.copy for was in left):
            self.folder = Path()  # the copies are needed
        return [was.told() for was in left], self.met

    def _try(self, was: Was, step: Callable[[], None] = lambda: None) -> None:
        """Take a step for a path, so that nothing of others goes by it or is reached."""
        with contextlib.suppress(OSError):  # the comparison tells it
            for folder in [*reversed(was.path.parents), *([was.path] if was.folder else [])]:
                if folder.is_symlink():  # it was none, so what is behind it is not ours
                    self._aside(folder)
                    folder.unlink()
            if not was.folder and self._strange(was):
                self._aside(was.path)
            step()

    def _strange(self, was: Was) -> bool:
        """Say whether a path holds what neither was there nor came from treedit."""
        ours = [was, self.was.get(self.came.get(was.path, was.path), was)]
        if was.path.is_symlink():
            return os.readlink(was.path) not in [one.link for one in ours]  # noqa: PTH115 -- as it is
        if not was.path.is_file():
            return False
        if not os.access(was.path, os.R_OK):
            was.path.chmod(0o600)  # it is replaced next, and has to be read before that
        now = was.path.read_bytes()
        texts = (one.copy.read_bytes() for one in ours if one.copy)
        return now != self.writes.get(was.path) and all(now != text for text in texts)

    def _aside(self, path: Path) -> None:
        """Keep what somebody else made of a path."""
        kept = Path(tempfile.mkdtemp(prefix="changed-", dir=self.folder), path.name)
        shutil.copy2(path, kept, follow_symlinks=False)
        self.met.append(f"{shown(path)} was changed while the check ran; that version is in {kept}")

    def clear(self) -> None:
        """Take the copies away, unless they are needed."""
        if self.folder != Path():
            shutil.rmtree(self.folder, ignore_errors=True)


def _all_there(paths: Sequence[Path], files: Collection[Path]) -> None:
    """Refuse to go on when a check that went well took away what was to be saved."""
    for path in paths:
        if not (path.is_file() if path in files else os.path.lexists(path)):
            raise Refused(
                f"the check went well, but {shown(path)} is gone after it or is no file any more; "
                "nothing was saved"
            )


def _under(path: Path) -> Iterator[Path]:
    """Give a path, and all that is in it when it is a folder."""
    if os.path.lexists(path):
        yield path
        if path.is_dir() and not path.is_symlink():
            for one in sorted(path.iterdir()):
                yield from _under(one)


# ---- changing ----
def _move(old: Path, new: Path) -> None:
    new.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(new):
        raise Refused(f"{shown(new)} is there already")
    old.rename(new)


def _replace(path: Path, data: bytes) -> None:
    """Give a file new contents: written beside it, then moved over it in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    there = path.stat() if path.exists() else None
    with _beside(path) as new:
        try:
            _write(new, data, 0o600 if there else 0o666)
        except OSError as error:
            why = error.strerror
            raise Refused(f"{shown(path.parent)} cannot be written to: {why}") from None
        if there:
            _owned(new, there)
            new.chmod(stat.S_IMODE(there.st_mode))
        new.replace(path)


@contextlib.contextmanager
def _beside(path: Path) -> Generator[Path]:
    """Give a free name in the folder of a file; nothing is left there afterwards."""
    new = path.with_name(f".{secrets.token_hex(8)}.new")
    try:
        yield new
    finally:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)


def _write(path: Path, data: bytes, mode: int) -> None:
    """Write a new file that from its first moment nobody may read who should not."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | BINARY, mode), "wb") as out:
        out.write(data)


def _owned(path: Path, like: os.stat_result) -> None:
    if hasattr(os, "chown"):  # not on Windows
        with contextlib.suppress(OSError):  # only the owner or root may; then it stays ours
            os.chown(path, like.st_uid, like.st_gid, follow_symlinks=False)


# ---- the check ----
def _passed(check: str, signals: "_Signals") -> None:
    """Run a shell command and wait for the shell; what it left running is ended after that."""
    with tempfile.TemporaryFile() as out:  # a pipe would stay open as long as a program has it
        program = subprocess.Popen(
            check,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # so that all it starts can be ended with it
        )
        try:
            signals.let_go()
            program.wait()
        finally:
            signals.hold()
            _end(program)
        if program.returncode:
            out.seek(max(0, out.seek(0, os.SEEK_END) - MOST))
            raise CheckFailed(program.returncode, check, out.read().decode("utf-8", "replace"))


def _end(program: "subprocess.Popen[bytes]") -> None:
    """End a program with all that it started, and wait until they have ended."""
    if os.name == "nt":
        words = ["taskkill", "/F", "/T", "/PID", str(program.pid)]
        subprocess.run(words, capture_output=True, check=False)
    else:
        for number in (signal.SIGTERM, signal.SIGKILL):
            until = time.monotonic() + GRACE
            with contextlib.suppress(ProcessLookupError, PermissionError):  # all have ended
                os.killpg(program.pid, number)
                while time.monotonic() < until:
                    program.poll()  # else the shell itself would stay in the list
                    os.killpg(program.pid, 0)
                    time.sleep(0.01)
                continue
            break
    program.wait()


class _Signals:
    """Keeps the signals that ask to stop waiting while files are half changed."""

    def __init__(self) -> None:
        self.came: int | None = None
        self.heed = True  # False: one that comes while files are held says nothing new
        self._before: dict[int, Callable[[int, FrameType | None], object] | int] = {}

    def _note(self, number: int, frame: FrameType | None) -> None:
        del frame
        self.came = number

    def hold(self) -> None:
        """From now on only remember a signal."""
        if threading.current_thread() is not threading.main_thread():
            return  # Python gives signals to the main thread only
        for number in STOPPING:
            handler = signal.getsignal(number)
            if handler not in (signal.SIG_IGN, None, self._note):  # `nohup` ignores one
                self._before[number] = handler
                signal.signal(number, self._note)

    def let_go(self) -> None:
        """Let signals count again; one that came meanwhile counts now."""
        for number, before in self._before.items():
            if signal.getsignal(number) == self._note:
                signal.signal(number, before)
        number, self.came = self.came, None
        if number and self.heed:
            signal.raise_signal(number)
