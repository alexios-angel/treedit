"""The contract of a kind of file: what a kind says about a text, and what follows from it."""

import difflib
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import replace
from functools import cached_property
from pathlib import Path
from typing import ClassVar, Protocol, Self, runtime_checkable

from treedit.blocks import LINES, Blocks
from treedit.picture import Picture
from treedit.registry import Table
from treedit.text import Edit, Lines, Part, Problem, Refused, broken, plain, splice

NO_COMMENT = re.compile(r"#!|.*coding[:=]")  # the first lines of a script belong to the file


class Kind(Blocks, ABC):
    """One text, read as one kind of file. A new kind is a subclass that says its `parts`.

    An object never changes: an edit makes a new text, and the new text gets a new object. Lines
    end with a line feed here, whatever the file has; treedit puts the file's own ends back.
    """

    name: ClassVar[str]  # what the kind is called: "python"
    endings: ClassVar[tuple[str, ...]] = ()  # the file endings it is for: (".py", ".pyi")
    family: ClassVar[str] = ""  # kinds of one family can take each other's parts: "c" for .c and .h
    joint: ClassVar[str] = "."  # what is typed between the names of a path: Build.run
    unique: ClassVar[tuple[str, ...]] = ()  # what may be there once under one name: ("key",)
    rest: ClassVar[str] = "text"  # what `search` calls the text that is not in `words`

    def __init_subclass__(cls) -> None:
        """Refuse the slip `endings = (".ini")`, which would be one ending for each letter."""
        super().__init_subclass__()
        if isinstance(cls.endings, str):
            raise TypeError(f'endings of {cls.__name__} has to be a tuple: ("{cls.endings}",)')

    def __init__(self, text: str, path: Path | None = None) -> None:
        """Take a text, and the file it is from when it is from one. Reading it can wait."""
        self.text = text
        self.path = path
        self.lines = Lines(text)

    @abstractmethod
    def parts(self) -> Iterable[Part]:
        """Give every part that has a name, in any order.

        Two parts are apart, or one is wholly inside the other. A text that is half broken gives
        the parts that can still be told; `errors` says what is wrong with it.
        """

    def errors(self) -> Iterable[Problem]:
        """Give what cannot be read in the text. An edit that adds to it is refused."""
        return ()

    @classmethod
    def encoding(cls, raw: bytes) -> str:
        """Return the encoding that a file itself declares; without one it is UTF-8."""
        del raw
        return "utf-8"

    @classmethod
    def ready(cls) -> None:
        """Raise `Refused` when something this kind needs is not installed."""

    # ---- what follows from the parts ----
    def edited(self, edits: Iterable[Edit]) -> Self:
        """Return the text with some edits made, as a new object of the same kind."""
        clean = [edit._replace(new=plain(edit.new)) for edit in edits]
        return type(self)(splice(self.text, clean), self.path)

    @cached_property
    def outline(self) -> tuple[Part, ...]:
        """The parts in the order they are written, an outer one before what is inside it."""
        try:
            parts = [self._trimmed(part) for part in self.parts()]
        except Refused:
            raise
        except Exception as error:  # a plug-in can fail in any way
            raise Refused(f"the kind {self.name} failed: {broken(error)}") from error
        return tuple(sorted(parts, key=lambda part: (part.start, -part.end)))

    @cached_property
    def picture(self) -> Picture:
        """The text as XML: an element for each part, called what the part is."""
        return Picture.of(self.outline, len(self.text))

    def _trimmed(self, part: Part) -> Part:
        end = part.start + len(self.text[part.start : part.end].rstrip("\n"))
        if end == part.end:
            return part
        inside = part.inside and (min(part.inside[0], end), min(part.inside[1], end))
        return replace(part, end=end, inside=inside)

    def called(self, part: Part) -> str:
        """Return the name of a part as it is typed: Build.run, or tool."a.b" when it has a dot."""
        return self.joint.join(f'"{name}"' if self.joint in name else name for name in part.path)

    def rows(self, start: int = 0, end: int | None = None) -> Iterator[tuple[int, str]]:
        """Give each line between two places: where it starts, and its words."""
        end = len(self.text) if end is None else end
        while start < end:
            stop = self.text.find("\n", start, end)
            stop = end if stop < 0 else stop
            yield start, self.text[start:stop]
            start = stop + 1

    def inside(self, at: int) -> Part | None:
        """Return the innermost part that a place is in, or None."""
        return next((part for part in reversed(self.outline) if part.start <= at < part.end), None)

    # ---- targets ----
    def find(self, target: str) -> Part:
        """Return the one part a target means.

        A target is a name, or the end of one when only one part ends so; the number of a line,
        for the innermost part there; `10-20` for these lines; an XPath that selects one thing; or
        nothing, for the whole text.
        """
        found = self.all(target)
        if len(found) == 1:
            return found[0]
        if not found:
            raise Refused(f"there is no {target!r} here{self._near(target)}")
        if target.startswith(("/", "(")):
            raise Refused(f"{target} selects {len(found)} things here, and has to select one")
        said = [f"{self.called(p)} (line {self.lines.number(p.start)})" for p in found[:9]]
        raise Refused(
            f"{target!r} could be: {'; '.join(said)}. Say which by a longer name or by its line"
        )

    def all(self, target: str) -> list[Part]:
        """Return every part a target can mean; none when there is none."""
        if not target:
            return [Part((), "file", 0, len(self.text), inside=(0, len(self.text)))]
        if target.startswith(("/", "(")):
            return [self._selected(*found) for found in self.picture.places(target)]
        named = [(self.called(part), part) for part in self.outline]
        found = [part for name, part in named if name == target]
        if found:
            return found
        if lines := re.fullmatch(r"(\d+)(?:-(\d+))?", target):
            return [self._at_lines(int(lines[1]), int(lines[2]) if lines[2] else None)]
        return [part for name, part in named if name.endswith(self.joint + target)]

    def _near(self, target: str) -> str:
        names = [self.called(part) for part in self.outline]
        near = difflib.get_close_matches(target, names, n=3)
        return f"; did you mean {', '.join(near)}?" if near else ""

    def _selected(self, what: str, start: int, end: int) -> Part:
        same = (part for part in self.outline if (part.start, part.end) == (start, end))
        return next(same, Part((what,), what, start, end))

    def _at_lines(self, first: int, last: int | None) -> Part:
        count = len(self.lines.starts)
        if not 1 <= first <= (last or first) <= count:
            raise Refused(f"there are no such lines; the last one is {count}")
        start, end = self.lines.span(first)
        inner = [part for part in self.outline if part.start <= end and start <= part.end]
        if inner and last is None:
            return inner[-1]
        return Part((f"{first}-{last or first}",), LINES, start, self.lines.span(last or first)[1])

    # ---- comments, for the kinds that have words ----
    @cached_property
    def _comments(self) -> Mapping[int, Part]:
        """The comments, by where they start."""
        words = self.words() if isinstance(self, Words) else ()
        return {word.start: word for word in words if word.what == "comment"}

    @cached_property
    def _whole_line_comments(self) -> Mapping[int, Part]:
        """The comments that have their lines to themselves, by the number of their last line."""
        found = {}
        for word in self._comments.values():
            end = word.start + len(self.text[word.start : word.end].rstrip())
            alone = self.lines.leads(word.start) and self.lines.end(end) == end
            first = self.lines.number(word.start) <= 2 and NO_COMMENT.match(self.text, word.start)
            if alone and not first:
                found[self.lines.number(end)] = word
        return found

    def comment_above(self, at: int) -> Part | None:
        """Return the comment that ends on the line above a place and has its lines to itself."""
        above = self.lines.number(at) - 1
        return self._whole_line_comments.get(above) if self.lines.leads(at) else None

    def lead(self, part: Part) -> int:
        """Return where a part starts with the comment right above it, which goes where it goes."""
        start = part.start
        while word := self.comment_above(start):
            start = word.start
        return start

    def tail(self, at: int) -> int | None:
        """Return the end of the line when only a separator or a comment is left on it, or None."""
        end = self.lines.end(at)
        rest = self.text[at:end].lstrip(" \t,;")
        comment = self._comments.get(end - len(rest))
        return end if not rest or (comment and comment.end <= end) else None


# ---- the small contracts a kind may keep besides ----
@runtime_checkable
class Words(Protocol):
    """A kind that can tell words from code: for `search --in` and `sub --in`."""

    def words(self) -> Iterable[Part]:
        """Give every string and comment: `what` says which, `inside` is without quotes or marks."""
        ...


@runtime_checkable
class Imports(Protocol):
    """A kind whose files can name other files or modules they need: for `import`."""

    def added_import(self, statement: str) -> list[Edit]:
        """Return the edits that add an import; none when the text has it already."""
        ...


@runtime_checkable
class Docs(Protocol):
    """A kind whose parts can carry a description: for `doc`."""

    def with_doc(self, part: Part, words: str) -> list[Edit]:
        """Return the edits that describe a part so, in the place of what describes it now."""
        ...


KINDS = Table("treedit.kinds", Kind)


def kind_for(path: Path, endings: Mapping[str, str] | None = None) -> type[Kind]:
    """Return the kind a file is read as: the one with the longest ending that fits its name.

    `endings` are what the settings add: an ending, and the name of a kind.
    """
    name = path.name.lower()
    known = {ending: kind.name for kind in KINDS.values() for ending in kind.endings}
    known |= endings or {}
    fitting = [ending for ending in known if name.endswith(ending)]
    return KINDS[known[max(fitting, key=len)]] if fitting else KINDS["text"]
