"""Where new text goes: in the place of a part, inside it, beside it.

`Kind` inherits these, so every kind can make the edits below from its parts alone. A kind whose
format needs more, such as the commas of JSON, overrides the one method that is different.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Collection
from typing import ClassVar

from treedit.text import Edges, Edit, Lines, Part, Refused, shaped

CLOSERS = ("}", "]", ")", "</")
PAIRS = ("{}", "[]", "()", "><")
LINES = "lines"  # what a part is called that is only some lines: new text goes there as typed
SEPARATOR = re.compile(r"[ \t]*[,;][ \t]*")


class Blocks(ABC):
    """The edits of one part. Each gives a list of `Edit` and changes nothing itself."""

    text: str
    lines: Lines
    blank_lines: ClassVar[int] = 1  # between two neighbours, when one of them has several lines

    @property
    @abstractmethod
    def outline(self) -> tuple[Part, ...]:
        """The parts in the order they are written."""

    @abstractmethod
    def lead(self, part: Part) -> int:
        """Return where a part starts with the comment right above it, which goes where it goes."""

    @abstractmethod
    def tail(self, at: int) -> int | None:
        """Return the end of the line when only a separator or a comment is left on it, or None."""

    # ---- what a kind may want to say differently ----
    def gap(self, above: str, below: str, pad: str) -> int:
        """Return how many blank lines go between two neighbours at the depth `pad`."""
        del pad
        return self.blank_lines if "\n" in above or "\n" in below else 0

    def fixed(self, new: str) -> Collection[int]:
        """Return the lines of new text, counted from 0, that keep the indentation they have."""
        del new
        return ()

    def shaped(self, new: str, pad: str) -> str:
        """Return new text as it stands at `pad`, its first line bare and no blank lines around."""
        new = new.strip("\n").rstrip()
        return shaped(new, pad, self.fixed(new))

    # ---- the edits ----
    def replace(self, part: Part, new: str) -> list[Edit]:
        """Put new text in the place of a whole part."""
        if not new.strip():
            raise Refused("there is no new text; delete takes a part out")
        if part.what == LINES:
            return [Edit(part.start, part.end, new.removesuffix("\n"))]
        fresh = self.shaped(new, self.lines.indent(part.start) if part.path else "")
        after = self.text[part.end : part.end + 1]
        if after in (",", ";"):
            fresh = fresh.removesuffix(after)
        elif not part.path and (self.text.endswith("\n") or not self.text):
            fresh += "\n"
        return [Edit(part.start, part.end, fresh)]

    def body(self, part: Part, new: str) -> list[Edit]:
        """Give a part a new value, or new contents. What is around them stays."""
        pad = self.lines.indent(part.start)
        if part.value:
            if not new.strip():
                raise Refused("there is no new value")
            return [Edit(*part.value, self.shaped(new, pad))]
        return self.fill(part, self.contents(part), new)

    def fill(self, part: Part, place: Edges, new: str) -> list[Edit]:
        """Put new contents at a place inside a part."""
        start, end = place
        pad = self.lines.indent(part.start)
        old, fresh = self.text[start:end], new.strip()
        if not self._in_brackets(start, end):  # the lines under a heading
            inner = self.inner(part, start)
            at_start = self.lines.start(start) == start
            begin = inner if at_start else "" if self.lines.leads(start) else "\n" + inner
            last = "\n" if old.endswith("\n") or not self.text else ""
            return [Edit(start, end, begin + self.shaped(new, inner) + last)]
        tags = self.text[end] == "<"
        if fresh and not ("\n" not in old + fresh and (tags or old.strip())):
            inner = pad + self.step()
            fresh = f"\n{inner}{self.shaped(new, inner)}\n{pad}"
        elif fresh and old.strip():  # one line stays one line, with the spaces it had
            fresh = old.replace(old.strip(), fresh, 1)
        return [Edit(start, end, fresh)]

    def append(self, part: Part, new: str) -> list[Edit]:
        """Add new text at the end of what a part holds."""
        if not new.strip():
            raise Refused("there is no new text to append")
        start, end = self.contents(part)
        old = self.text[start:end].rstrip()
        brackets = self._in_brackets(start, end)
        if not old or (brackets and "\n" not in old):
            return self.fill(part, (start, end), f"{old.strip()}\n{new}" if old else new)
        at = start + len(old)
        pad = self.lines.indent(part.start)
        inner = pad + self.step() if brackets else self.inner(part, start)
        last = next((p for p in self.outline if p.end == at != part.end), None)
        above = self.text[last.start if last else self.lines.start(at) : at]
        return [self._under(at, above, inner + self.shaped(new, inner), inner)]

    def insert(self, part: Part, new: str, *, after: bool) -> list[Edit]:
        """Put new text beside a part, on lines of its own when the part has its lines to itself."""
        if not new.strip():
            raise Refused("there is no new text to insert")
        if not part.path:
            raise Refused("name the part to insert beside; append adds to the end of the file")
        if part.what == LINES:
            typed, at = new.removesuffix("\n"), part.end if after else part.start
            return [Edit(at, at, "\n" + typed if after else typed + "\n")]
        pad, old = self.lines.indent(part.start), self.text[part.start : part.end]
        below = self.tail(part.end)
        if not self.lines.leads(part.start) or below is None:
            at = part.end if after else part.start
            return [Edit(at, at, new.strip())]
        fresh = pad + self.shaped(new, pad)
        if after:
            return [self._under(below, old, fresh, pad)]
        at = self.lines.start(self.lead(part))
        blank, above = self._above(at)
        more = 0 if self._edge(above, pad) else max(0, self.gap(above, fresh, pad) - blank)
        return [Edit(at, at, "\n" * more + fresh + "\n" * (1 + self.gap(fresh, old, pad)))]

    def delete(self, part: Part) -> list[Edit]:
        """Take a part out, with its comment, and the blank lines that only it needed."""
        if not part.path:
            raise Refused("that would delete the whole file; name a part")
        if part.what == LINES:
            return [Edit(part.start, min(part.end + 1, len(self.text)), "")]
        start, end, pad = part.start, part.end, self.lines.indent(part.start)
        below_line = self.tail(end)
        if not self.lines.leads(start) or below_line is None:
            if comma := SEPARATOR.match(self.text, end):
                before = self.text[:start].rstrip()
                if comma[0].strip() == "," or not before.endswith(","):
                    return [Edit(start, comma.end(), "")]
                start = len(before) - 1  # the last one of a list: the comma before it goes
            return [Edit(start, end, "")]
        start, end = self.lines.start(self.lead(part)), below_line + 1
        above, below = self._above(start), self._below(end - 1)
        if self._edge(below[1], pad):  # the last one in its holder: the blank lines above go too
            start -= above[0]
        else:  # its neighbours stay as far apart as the nearer of the two was
            end += below[0] if self._edge(above[1], pad) else min(above[0], below[0])
        return [Edit(start, min(end, len(self.text)), "")]

    # ---- what is around a place ----
    def step(self) -> str:
        """Return one level of indentation as this text writes it."""
        runs = re.findall(r"^([ \t]+)[^\s*]", self.text, re.MULTILINE)
        return "\t" if any(run[0] == "\t" for run in runs) else min(runs, key=len, default="    ")

    def contents(self, part: Part) -> Edges:
        """Return where the contents of a part are, without blank lines at their start."""
        if part.inside is None:
            raise Refused(f"the {part.what} {part.name!r} holds nothing of its own; use replace")
        start, end = part.inside
        if not self._in_brackets(start, end):
            start += len(self.text[start:end]) - len(self.text[start:end].lstrip("\n"))
        return start, end

    def inner(self, part: Part, start: int) -> str:
        """Return the indentation of contents that start at a place and are not in brackets."""
        if not part.path:
            return ""
        first = self.text[start:].partition("\n")[0]
        if first.strip() and self.lines.leads(start):
            return self.lines.indent(start)
        return self.lines.indent(part.start) + self.under_heading()

    def under_heading(self) -> str:
        """Return how much deeper than its heading the first line under it stands."""
        return ""

    def _in_brackets(self, start: int, end: int) -> bool:
        return self.text[start - 1 : start] + self.text[end : end + 1] in PAIRS

    def _under(self, at: int, above: str, new: str, pad: str) -> Edit:
        blank, below = self._below(at)
        more = 0 if self._edge(below, pad) else max(0, self.gap(new, below, pad) - blank)
        return Edit(at, at, "\n" * (1 + self.gap(above, new, pad)) + new + "\n" * more)

    def _above(self, at: int) -> tuple[int, str]:
        """Return how many blank lines are above a line, and the line above those."""
        rest = self.text[:at].rstrip("\n")
        return max(0, at - len(rest) - 1), rest.rpartition("\n")[2]

    def _below(self, at: int) -> tuple[int, str]:
        """Return how many blank lines are below a line's end, and the line below those."""
        rest = self.text[at:].lstrip("\n")
        return max(0, len(self.text) - at - len(rest) - 1), rest.partition("\n")[0]

    @staticmethod
    def _edge(line: str, pad: str) -> bool:
        """Say whether a line is no neighbour: nothing, or the first or last line of the holder."""
        shallow = not line.startswith(pad)
        return shallow or not line.strip() or line.strip().startswith(CLOSERS) or line.endswith("{")
