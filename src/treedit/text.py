"""The words everything else is written in: a text, its lines, its parts, and edits to it."""

import bisect
import re
import traceback
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

Edges = tuple[int, int]  # where something starts and ends in a text


class Refused(Exception):
    """An edit or a question that cannot be answered as asked. The message is for the user."""


def broken(error: Exception) -> str:
    """Say in one line what went wrong in a program, and where: for a plug-in that fails."""
    said = " ".join(str(error).split())
    steps = traceback.extract_tb(error.__traceback__)[1:]  # the first is the place that asked
    steps = [step for step in steps if "importlib" not in step.filename]  # every import ends there
    where = f" ({Path(steps[-1].filename).name}, line {steps[-1].lineno})" if steps else ""
    return f"{type(error).__name__}{': ' * bool(said)}{said}{where}"


class Edit(NamedTuple):
    """Put `new` in the place of the characters from `start` up to `end`."""

    start: int
    end: int
    new: str


@dataclass(frozen=True, slots=True)
class Part:
    """One part of a text that has a name: a function, a section, a key, an element."""

    path: tuple[str, ...]  # the names of the parts it is in, then its own: ("Build", "run")
    what: str  # what a person would call it: "function", "section", "key"
    start: int  # where it starts and ends in the text; blank lines at its end do not count
    end: int
    value: Edges | None = None  # where its value is, for a part that is a name and a value
    inside: Edges | None = None  # or what it holds: between brackets, or under a heading
    about: str = ""  # a few words for the outline: a signature, a short value

    @property
    def name(self) -> str:
        """Its own name, without the names of what it is in."""
        return self.path[-1] if self.path else ""


class Problem(NamedTuple):
    """Something wrong in a text: the number of the line, and what a user is told."""

    line: int
    words: str


def plain(text: str) -> str:
    """Return a text with the line ends that treedit works with; a file gets its own back."""
    return text.replace("\r\n", "\n")


def splice(text: str, edits: Iterable[Edit]) -> str:
    """Return the text with every edit made. All positions are places in the text as it was."""
    out, at = [], 0
    for start, end, new in sorted(edits, key=lambda edit: edit[:2]):  # two at one place keep order
        if start < at:
            raise Refused("two of the edits are about the same words; make them one after another")
        out += [text[at:start], new]
        at = end
    return "".join([*out, text[at:]])


class Lines:
    """Where the lines of a text are."""

    def __init__(self, text: str) -> None:
        """Find where each line starts. Only a line feed ends a line here."""
        self.text = text
        self.starts = [0, *(found.end() for found in re.finditer("\n", text))]

    def number(self, at: int) -> int:
        """Return the number of the line a place is on, counted from 1."""
        return bisect.bisect_right(self.starts, at)

    def span(self, number: int) -> Edges:
        """Return where a line starts and ends, without its line feed."""
        start = self.starts[number - 1]
        end = self.starts[number] - 1 if number < len(self.starts) else len(self.text)
        return start, end

    def words(self, number: int) -> str:
        """Return the text of a line."""
        return self.text[slice(*self.span(number))]

    def start(self, at: int) -> int:
        """Return where the line of a place starts."""
        return self.span(self.number(at))[0]

    def end(self, at: int) -> int:
        """Return where the line of a place ends, before its line feed."""
        return self.span(self.number(at))[1]

    def indent(self, at: int) -> str:
        """Return the spaces and tabs that the line of a place starts with."""
        return indent_of(self.text[self.start(at) : self.end(at)])

    def leads(self, at: int) -> bool:
        """Say whether only spaces and tabs are before a place on its line."""
        return not self.text[self.start(at) : at].strip(" \t")


def indent_of(line: str) -> str:
    """Return the spaces and tabs that a line starts with."""
    return line[: len(line) - len(line.lstrip(" \t"))]


def shaped(new: str, pad: str, fixed: Collection[int] = ()) -> str:
    """Return new text, typed at any depth, as it stands at `pad`; its first line is left bare.

    `fixed` are the lines, counted from 0, that must stay as typed: those inside a long string.
    """
    lines = new.split("\n")
    free = [line for n, line in enumerate(lines) if line.strip() and n not in fixed]
    pads = [indent_of(line) for line in free]
    margin = next(
        (n for n, both in enumerate(zip(*pads, strict=False)) if len(set(both)) > 1), None
    )
    margin = min(map(len, pads), default=0) if margin is None else margin
    out = [lines[0].lstrip(" \t")]
    for number, line in enumerate(lines[1:], 1):
        moved = pad + line[margin:] if line.strip() else ""
        out.append(line if number in fixed else moved)
    return "\n".join(out)
