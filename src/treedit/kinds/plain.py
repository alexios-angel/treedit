"""Plain text: what every file is that no other kind is for."""

from collections.abc import Iterable
from functools import cached_property

from treedit.kind import Kind
from treedit.picture import Picture
from treedit.text import Part


class Text(Kind):
    """A text without named parts. A target is a line, some lines, or nothing for all of it."""

    name = "text"
    endings = (".txt",)
    blank_lines = 0

    def parts(self) -> Iterable[Part]:
        """Give nothing: no part of a plain text has a name."""
        return ()

    @cached_property
    def picture(self) -> Picture:
        """The lines as XML: `//line[contains(., 'TODO')]`."""
        made = Picture("file", len(self.text))
        for number, (at, line) in enumerate(self.rows(), 1):
            made.add(made.root, "line", at, at + len(line), {"line": str(number)}, line)
        return made
