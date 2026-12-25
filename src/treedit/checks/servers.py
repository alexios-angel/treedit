"""Ask language servers whether an edit brings in an error, such as a wrong type."""

import os
import re
import shlex
from collections.abc import Iterator, Mapping
from pathlib import Path

from treedit.check import Check, Located, Texts, difference, more_than_nothing
from treedit.checks.client import Server
from treedit.extras import program
from treedit.kind import Kind
from treedit.text import Refused

BUILT_IN = {"python": ("ty", "server"), "c": ("clangd",)}  # by the family of a kind
# A module that this same change adds is not on disk yet, and the server looks there.
PASSED_OVER = ("unresolved-import", "import-not-found", "missing-module-member", "2307")


class Servers(Check):
    """The errors of a language server: ty for Python, clangd for C and C++, or one you name.

    Another one is named in the environment, as TREEDIT_SERVER_JAVASCRIPT="some-server --stdio".
    A settings file cannot do that: it may come with a stranger's project, and would run a program.
    """

    name = "servers"
    on = False

    def __init__(
        self,
        folder: Path = Path(),
        kinds: list[str] | None = None,
        seconds: int = 60,
        memory: int = 3000,
    ) -> None:
        """Take which kinds have to be asked; without them, those whose server is installed."""
        more_than_nothing("servers", seconds=seconds, memory=memory)
        self.folder, self.seconds, self.memory = folder.resolve(), seconds, memory
        self.kinds = kinds
        for kind in kinds or ():
            if not _command(kind):
                raise Refused(f"there is no language server for {kind}; {_how(kind)}")

    def problems(self, files: Texts) -> Iterator[Located]:
        """Give the errors in some files."""
        yield from self.gained({}, files)

    def gained(self, before: Texts, after: Texts) -> list[Located]:
        """Return the new errors. One server at a time reads both the old and the new texts."""
        found: list[Located] = []
        for family in dict.fromkeys(doc.family or doc.name for doc in after.values()):
            if command := self._wanted(family):
                with Server(command, self.folder, self.seconds, self.memory) as server:
                    old = _errors(server, _of(before, family))
                    found += difference(old, _errors(server, _of(after, family)))
        return found

    def _wanted(self, family: str) -> list[str] | None:
        if self.kinds is not None and family not in self.kinds:
            return None
        command = _command(family)
        where = program(command[0]) if command else None
        if command and where:
            return [where, *command[1:]]
        if self.kinds is not None:
            where = "not on PATH, or only in this project"
            raise Refused(f"the language server for {family} is {where}; {_how(family)}")
        return None


def _command(family: str) -> list[str]:
    return shlex.split(os.environ.get(_variable(family), "")) or [*BUILT_IN.get(family, ())]


def _variable(family: str) -> str:
    return "TREEDIT_SERVER_" + re.sub(r"\W", "_", family).upper()


def _how(family: str) -> str:
    return f"{_variable(family)} in the environment can name one"


def _of(files: Texts, family: str) -> Mapping[Path, Kind]:
    return {path: doc for path, doc in files.items() if family == (doc.family or doc.name)}


def _errors(server: Server, files: Mapping[Path, Kind]) -> list[Located]:
    for path, doc in files.items():
        server.told(path, doc.name, doc.text)
    return [
        (path, problem)
        for path in files
        for code, problem in server.errors(path)
        if code not in PASSED_OVER
    ]
