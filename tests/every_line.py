"""Stop treedit at each line of the code that saves, and look at the files; run by test_undo.py.

A command runs up to the moment before it saves. From there each try is a process of its own, so
that hundreds of them take seconds.
"""

import io
import json
import os
import signal
import sys
from pathlib import Path
from types import FrameType
from unittest import mock

from treedit import cli, project, runner, saving

WATCHED = {module.__file__ for module in (cli, project, runner, saving)}
FOLDER, TOLD = Path("box").resolve(), Path("told").resolve()


def fill(made: dict[str, str]) -> None:
    """Make the files, and nothing else."""
    for path in sorted(FOLDER.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    for name, text in made.items():
        (FOLDER / name).parent.mkdir(parents=True, exist_ok=True)
        (FOLDER / name).write_text(text)


def files() -> dict[str, str]:
    """Return what is in the folder: each file with its text and mode, and each folder."""
    return {
        str(path.relative_to(FOLDER)): f"{path.stat().st_mode:o} {path.read_text()}"
        if path.is_file()
        else "folder"
        for path in sorted(FOLDER.rglob("*"))
    }


class Tries:
    """Stands in for the function that saves, and calls it in one process after the other."""

    def __init__(self, made: dict[str, str], step: int, *, fails: bool) -> None:
        self.made, self.fails, self.save = made, fails, saving.save
        self.step = step  # 1 for every line
        self.count = self.at = self.lines = 0

    def __call__(self, *given) -> None:
        counts, old, new = {"old": 0, "new": 0}, files(), {}
        while self.at <= self.lines:
            fill(self.made)
            child = os.fork()
            if not child:
                self.watch()
                return self.save(*given)  # and on to the end of the program
            code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            said, _, lines = TOLD.read_text().rpartition("\n")
            now = files()
            if not self.at:  # the first one is not stopped
                self.lines, new = int(lines), now
                assert (code, new == old) == ((1, True) if self.fails else (0, False)), said
            kept = now == old
            right = code == 1 and ("saved" in said or "is as it was" in said) if kept else not code
            if now not in (old, new) or not right or "Traceback" in said:
                print("wrong", self.at, code, said, set(now.items()) ^ set(old.items()))
            counts["old" if kept else "new"] += 1
            self.at += 1 if self.at < 9 else self.step  # before the signals are held: each
        print(json.dumps(counts))
        sys.stdout.flush()
        os._exit(0)

    def watch(self) -> None:
        """Begin to count lines, also in the functions that run already."""
        sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
        frame = sys._getframe()
        while frame := frame.f_back:
            frame.f_trace = self.trace(frame, "call", None)
        sys.settrace(self.trace)

    def trace(self, frame: FrameType, event: str, _: object):
        """Count the lines, and send a signal at the one that was asked for, and soon another."""
        if frame.f_code.co_filename not in WATCHED:
            return None
        if event == "line":
            self.count += 1
            if self.at and self.count in (self.at, self.at + self.at % 3):
                os.kill(os.getpid(), signal.SIGTERM if self.at % 2 else signal.SIGHUP)
        return self.trace


def main() -> None:
    """Read what to do from standard input; print each try that went wrong, and how many went."""
    made, words, fails, step = json.load(sys.stdin)
    FOLDER.mkdir()
    fill(made)
    os.chdir(FOLDER)
    tries = Tries(made, step, fails=fails)
    with mock.patch.object(project, "save", tries), mock.patch.object(sys, "argv", ["", *words]):
        code = cli.main()
    sys.settrace(None)
    assert isinstance(sys.stderr, io.StringIO)
    TOLD.write_text(f"{sys.stderr.getvalue()}\n{tries.count}")
    os._exit(code)


main()
