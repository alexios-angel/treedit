"""The contract of a command: one that looks gives rows, one that changes edits files in memory."""

from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace
from collections.abc import Iterable, Iterator, Mapping
from typing import ClassVar

from treedit.kind import Kind
from treedit.project import Files
from treedit.registry import Table

Row = Mapping[str, object]


class Command(ABC):
    """What `Look` and `Change` share. The first line of the docstring is what `--help` says."""

    name: ClassVar[str]  # what is typed: "insert-after"
    needs: ClassVar[type] = Kind  # the contract a file's kind has to keep for this command
    example: ClassVar[str] = ""  # a line that shows its use, for `--help`

    def arguments(self, parser: ArgumentParser) -> None:
        """Add what the command takes after FILES."""
        del parser  # a command that takes only FILES has nothing to add


class Look(Command):
    """A command that shows something. It never changes a file."""

    @abstractmethod
    def rows(self, files: Files, options: Namespace) -> Iterable[Row]:
        """Give what was found, one dictionary for each thing. `--json` prints them as they are.

        "file" and "line" say where a thing is, "text" what is there.
        """

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give the same rows as lines for people to read."""
        for row in rows:
            yield f"{row['file']}:{row['line']}  {row['text']}"


class Change(Command):
    """A command that edits files. Checking, showing the difference and saving are done for it."""

    takes_text: ClassVar[bool] = False  # True: it gets new text (--new, --with, standard input)

    @abstractmethod
    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Edit the files in memory, and give what a user should be told beside the difference.

        Raise `Refused` when it cannot be done; then nothing is saved.
        """


COMMANDS = Table("treedit.commands", Command)
