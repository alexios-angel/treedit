"""Change code and documents by structure: name a part, and not the number of a line."""

from typing import TypeVar

from treedit.check import CHECKS, Check
from treedit.command import COMMANDS, Change, Command, Look
from treedit.kind import KINDS, Docs, Imports, Kind, Words
from treedit.moving import Moved, Moves
from treedit.names import Doubts, Names, Place
from treedit.project import File, Files, Project
from treedit.text import Edit, Part, Problem, Refused
from treedit.tree import DocAbove, ImportLines, TreeKind

__all__ = [
    "Change",
    "Check",
    "Command",
    "DocAbove",
    "Docs",
    "Doubts",
    "Edit",
    "File",
    "Files",
    "ImportLines",
    "Imports",
    "Kind",
    "Look",
    "Moved",
    "Moves",
    "Names",
    "Part",
    "Place",
    "Problem",
    "Project",
    "Refused",
    "TreeKind",
    "Words",
    "register",
]

Thing = TypeVar("Thing", type[Kind], type[Command], type[Check])


def register(thing: Thing) -> Thing:
    """Add a kind, a command or a check, and return it so that this can be a decorator."""
    if issubclass(thing, Kind):
        KINDS.register(thing)
    elif issubclass(thing, Command):
        COMMANDS.register(thing)
    elif issubclass(thing, Check):
        CHECKS.register(thing)
    else:
        raise TypeError(f"{thing.__name__} is not a subclass of Kind, Look, Change or Check")
    return thing
