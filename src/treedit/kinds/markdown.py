"""Markdown: every section is a part, called by the headings above it and its own."""

import re
from collections.abc import Iterator

from tree_sitter import Node

from treedit.text import Edges, Edit, Part, Problem
from treedit.tree import TreeKind

LEVEL = re.compile(r"(?:atx|setext)_h(\d)")
NOT_IN = ("block_quote", "list")  # a heading in these starts no section


class Markdown(TreeKind):
    """A Markdown file: CommonMark, with tables and front matter."""

    name = "markdown"
    endings = (".md", ".markdown")
    joint = " / "
    grammar = "tree_sitter_markdown"
    rest = "text"

    def parts(self) -> Iterator[Part]:
        """Give each section: its heading, and all up to the next one that is not deeper."""
        yield from self._front_matter()
        heads = list(self._headings())
        above: list[tuple[int, str]] = []
        for number, (level, title, start, under) in enumerate(heads):
            later = (at for depth, _, at, _ in heads[number + 1 :] if depth <= level)
            end = next(later, len(self.text))
            above = [*(one for one in above if one[0] < level), (level, title)]
            path = tuple(name for _, name in above)
            yield Part(path, f"h{level}", start, end, inside=(under, end))

    def _front_matter(self) -> Iterator[Part]:
        for node in self.root.named_children[:1]:
            if node.type in ("minus_metadata", "plus_metadata"):
                start, end = self.edges(node)
                end = start + len(self.text[start:end].rstrip("\n"))
                first, last = self.lines.end(start), self.lines.start(end) - 1
                inside = (first, max(first, last))
                yield Part(("front matter",), "front matter", start, end, inside=inside)

    def _headings(self) -> Iterator[tuple[int, str, int, int]]:
        """Give the level and title of each heading, and where it starts and ends."""
        waiting = [self.root]
        while waiting:
            node = waiting.pop()
            waiting += [
                child for child in reversed(node.named_children) if child.type not in NOT_IN
            ]
            if node.type not in ("atx_heading", "setext_heading"):
                continue
            level = next(int(m[1]) for c in node.children if (m := LEVEL.match(c.type)))
            start, end = self.edges(node)
            words = node.child_by_field_name("heading_content")
            title = " ".join(self.source(words).split()) if words else ""
            stop = self.lines.end(start + len(self.text[start:end].rstrip("\n")))
            if title:
                yield level, title, self.lines.start(start), stop

    # ---- edits ----
    def gap(self, above: str, below: str, pad: str) -> int:
        """Return one blank line: Markdown has it between blocks."""
        del above, below, pad
        return 1

    def inner(self, part: Part, start: int) -> str:
        """Return nothing: what is under a heading is not indented."""
        del part, start
        return ""

    def fill(self, part: Part, place: Edges, new: str) -> list[Edit]:
        """Put text under a heading, with a blank line between them."""
        start, end = place
        if part.path and part.what != "front matter" and start == end and new.strip():
            return [Edit(start, end, "\n\n" + self.shaped(new, ""))]
        return super().fill(part, place, new)

    # ---- words and errors ----
    def word_of(self, node: Node) -> str:
        """Return "code" for a block of code, and "comment" for a block that is one."""
        if node.type in ("fenced_code_block", "indented_code_block"):
            return "code"
        comment = node.type == "html_block" and self.source(node).lstrip().startswith("<!--")
        return "comment" if comment else ""

    def errors(self) -> Iterator[Problem]:
        """Give each block of code that is never closed: it swallows the rest of the file."""
        for node in self.walk():
            if node.type == "fenced_code_block":
                marks = [c for c in node.children if c.type == "fenced_code_block_delimiter"]
                if len(marks) < 2:
                    yield Problem(node.start_point[0] + 1, "a block of code is never closed")
