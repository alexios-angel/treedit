"""A kind that a tree-sitter grammar reads: say the grammar, and which of its nodes are parts."""

import bisect
import importlib
import re
import warnings
from collections.abc import Collection, Iterator, Mapping
from functools import cache, cached_property
from typing import ClassVar

from tree_sitter import Language, Node, Parser

from treedit.extras import Missing
from treedit.kind import Kind
from treedit.picture import Picture
from treedit.text import Edges, Edit, Part, Problem

ONE_WORD = re.compile(r"[\w.$#@:/+*-]{1,80}")
HEAD = re.compile(r"/\*+!?|<!--|//+!?|--|#+|;+|%+")
TAIL = re.compile(r"\*+/|-->")


@cache
def parser_for(grammar: str) -> Parser:
    """Return the parser for "module" or "module:function"; each is made once."""
    module, _, function = grammar.partition(":")
    pointer: object = getattr(importlib.import_module(module), function or "language")()
    with warnings.catch_warnings():  # an older grammar hands over a number, and is told off for it
        warnings.simplefilter("ignore", DeprecationWarning)
        return Parser(Language(pointer))


def bare_comment(text: str, start: int, end: int) -> Edges:
    """Return where the words of a comment are, without the marks around them."""
    head = HEAD.match(text, start, end)
    if head is None:
        return start, end
    tail = TAIL.search(text, head.end(), end) if head[0][:2] in ("/*", "<!") else None
    return head.end(), tail.start() if tail else end


class TreeKind(Kind):
    """A kind whose text a tree-sitter grammar reads."""

    grammar: ClassVar[str]  # the module of the grammar: "tree_sitter_go", or "module:function"
    extra: ClassVar[str] = ""  # the extra of treedit that brings the grammar
    nodes: ClassVar[Mapping[str, str]] = {}  # which nodes are parts, and what to call them
    around: ClassVar[tuple[str, ...]] = ()  # nodes that go with the one part in them: `export`
    strings: ClassVar[tuple[str, ...]] = ()  # the nodes that are strings
    comments: ClassVar[tuple[str, ...]] = ()  # ... and comments
    rest: ClassVar[str] = "code"

    @classmethod
    def ready(cls) -> None:
        """Raise `Missing` when the grammar is not installed."""
        try:
            parser_for(cls.grammar)
        except ModuleNotFoundError:
            raise Missing(f"reading {cls.name}", cls.extra) from None

    # ---- the tree ----
    @cached_property
    def raw(self) -> bytes:
        """The text as tree-sitter counts it: in bytes."""
        return self.text.encode("utf-8", "surrogatepass")

    @cached_property
    def root(self) -> Node:
        """The top of the syntax tree."""
        self.ready()
        return parser_for(self.grammar).parse(self.raw).root_node

    @cached_property
    def _byte_starts(self) -> list[int]:
        return [0, *(found.end() for found in re.finditer(b"\n", self.raw))]

    def at(self, byte: int) -> int:
        """Return the place in the text of a place in the bytes."""
        if len(self.raw) == len(self.text):
            return byte
        row = bisect.bisect_right(self._byte_starts, byte) - 1
        before = self.raw[self._byte_starts[row] : byte]
        return self.lines.starts[row] + len(before.decode("utf-8", "ignore"))

    def edges(self, node: Node) -> Edges:
        """Return where a node starts and ends in the text."""
        return self.at(node.start_byte), self.at(node.end_byte)

    def source(self, node: Node) -> str:
        """Return the text of a node."""
        return self.raw[node.start_byte : node.end_byte].decode("utf-8", "surrogatepass")

    def walk(self, node: Node | None = None) -> Iterator[Node]:
        """Give a node and all under it in the order they are written."""
        waiting = [node or self.root]
        while waiting:
            one = waiting.pop()
            yield one
            waiting.extend(reversed(one.children))

    # ---- parts ----
    def parts(self) -> Iterator[Part]:
        """Give a part for each node that `part_of` says is one."""
        waiting: list[tuple[Node, tuple[str, ...]]] = [(self.root, ())]
        while waiting:
            node, path = waiting.pop()
            if part := self.part_of(node, path):
                yield part
                path = part.path
            waiting.extend((child, path) for child in reversed(node.named_children))

    def part_of(self, node: Node, path: tuple[str, ...]) -> Part | None:
        """Return the part that a node is, or None. `path` are the names of what it is in.

        Override this when the table `nodes` cannot say it.
        """
        what, name = self.nodes.get(node.type), self.name_of(node)
        if not what or not name:
            return None
        start, end = self.edges(self.whole(node))
        value, inside = node.child_by_field_name("value"), self.block(node)
        if value and not inside:
            held = self.edges(value)
            if self.lines.leads(held[0]) and held[0] > self.lines.end(start):
                return Part((*path, name), what, start, end, inside=held)
            return Part((*path, name), what, start, end, held, None, self.short(value))
        return Part((*path, name), what, start, end, inside=inside)

    def name_of(self, node: Node) -> str:
        """Return the name of a node: its field `name`, `key` or `type`; "" when it has none."""
        for field in ("name", "key", "type"):
            if found := node.child_by_field_name(field):
                return self.source(found).strip("\"'")
        return ""

    def short(self, node: Node) -> str:
        """Return the text of a node as one short line, for the outline."""
        return " ".join(self.source(node).split())[:60]

    def whole(self, node: Node) -> Node:
        """Return a node with what goes with it, when it is the only one of its kind in there."""
        while (above := node.parent) and above.type in self.around:
            if sum(child.type == node.type for child in above.named_children) != 1:
                break
            node = above
        return node

    def block(self, node: Node) -> Edges | None:
        """Return where the contents of a node are: its body, or what is in its last brackets."""
        body = node.child_by_field_name("body")
        while body is None and node.named_children:
            node = node.named_children[-1]
            if self.source(node)[:1] == "{" and self.source(node)[-1:] == "}":
                body = node
        if body is None:
            return None
        start, end = self.edges(body)
        bracketed = self.text[start : start + 1] + self.text[end - 1 : end] == "{}"
        return (start + 1, end - 1) if bracketed else (start, end)

    # ---- words and errors ----
    def words(self) -> Iterator[Part]:
        """Give the strings and comments."""
        for node in self.walk():
            if what := self.word_of(node):
                start, end = self.edges(node)
                yield Part((), what, start, end, inside=self.bare(what, start, end))

    def word_of(self, node: Node) -> str:
        """Return what a node of words is: "string" or "comment"; "" for any other node."""
        if node.type in self.strings:
            return "string"
        return "comment" if node.type in self.comments else ""

    def bare(self, what: str, start: int, end: int) -> Edges:
        """Return where the words of a string or comment are, without quotes or comment marks."""
        if what == "comment":
            return bare_comment(self.text, start, end)
        said = self.text[start:end]
        quote = re.match(r"\w*(\"\"\"|'''|[\"'`])", said)
        if not quote or not said.endswith(quote[1]) or len(said) < quote.end() + len(quote[1]):
            return start, end
        return start + quote.end(), end - len(quote[1])

    def errors(self) -> Iterator[Problem]:
        """Give each place that the grammar cannot read."""
        for node in self.walk() if self.root.has_error else ():
            if node.type == "ERROR" or node.is_missing:
                words = f"{node.type} is missing" if node.is_missing else self.source(node)[:40]
                yield Problem(node.start_point[0] + 1, f"cannot be read: {words.strip()}")

    def fixed(self, new: str) -> Collection[int]:
        """Return the lines that start inside a string, where indentation is part of the string."""
        if "\n" not in new or not self.strings:
            return ()
        read, held = type(self)(new, self.path), set[int]()
        for word in read.words():
            if word.what == "string":
                first, last = read.lines.number(word.start), read.lines.number(word.end)
                held.update(range(first, last))
        return held

    # ---- for XPath ----
    @cached_property
    def picture(self) -> Picture:
        """The syntax tree as XML: an element for each named node.

        A child of one word is also an attribute, called what it is to the node: for the call
        `print(x)` that is `//call[@function='print']`.
        """
        made = Picture(self.root.type, len(self.text))
        waiting = [(child, made.root) for child in reversed(self.root.named_children)]
        while waiting:
            node, parent = waiting.pop()
            said = self._said(node)
            text = "" if node.named_child_count else self.source(node)
            element = made.add(parent, node.type, *self.edges(node), said, text)
            waiting.extend((child, element) for child in reversed(node.named_children))
        return made

    def _said(self, node: Node) -> dict[str, str]:
        said = {"line": str(node.start_point[0] + 1)}
        for index, child in enumerate(node.children):
            field = node.field_name_for_child(index)
            if field and field not in said and ONE_WORD.fullmatch(word := self.source(child)):
                said[field] = word
        return said


class ImportLines(TreeKind):
    """A tree-sitter kind whose files can import: say which nodes are imports."""

    imports: ClassVar[tuple[str, ...]]

    def added_import(self, statement: str) -> list[Edit]:
        """Add a line after the last import at the top level, or at the top of the file."""
        statement = statement.strip()
        found = [node for node in self.root.named_children if node.type in self.imports]
        if any(" ".join(self.source(one).split()) == " ".join(statement.split()) for one in found):
            return []
        if found:
            at = self.lines.end(self.at(found[-1].end_byte - self.source(found[-1]).endswith("\n")))
            return [Edit(at, at, "\n" + statement)]
        at = self.top()
        return [Edit(at, at, statement + "\n" * (2 if self.text[at:].strip() else 1))]

    def top(self) -> int:
        """Return where the first line can go: after `#!` and the like."""
        return min(self.lines.end(0) + 1, len(self.text)) if self.text.startswith("#!") else 0


class DocAbove(Kind):
    """A kind whose parts are described by the comment above them."""

    doc_marks: ClassVar[tuple[str, str, str]] = ("/** ", " * ", " */")  # first, each line, last

    def with_doc(self, part: Part, words: str) -> list[Edit]:
        """Put a comment above a part, or reword the one there."""
        pad = self.lines.indent(part.start) if part.path else ""
        written = self._doc(words, pad)
        if part.path:
            old = self.comment_above(part.start)
            start = self.lead(part) if not self.doc_marks[2] else old.start if old else part.start
            if old and self.source_is_doc(old):
                end = max(old.start + len(self.text[old.start : old.end].rstrip()), start)
                return [Edit(start, end, written)]
            return [Edit(part.start, part.start, f"{written}\n{pad}")]
        first = next(iter(self._comments.values()), None)
        if first and not self.text[: first.start].strip():
            return [Edit(first.start, first.end, written)]
        return [Edit(0, 0, written + "\n")]

    def source_is_doc(self, comment: Part) -> bool:
        """Say whether a comment is written with the marks of a description."""
        return self.text.startswith(self.doc_marks[0].rstrip()[:2], comment.start)

    def _doc(self, words: str, pad: str) -> str:
        first, each, last = self.doc_marks
        lines = words.strip().split("\n")
        if not last:
            return f"\n{pad}".join((each + line).rstrip() for line in lines)
        if len(lines) == 1:
            return first + lines[0] + last
        body = [pad + (each + line).rstrip() for line in lines]
        return "\n".join([first.rstrip(), *body, pad + " " * each.startswith(" ") + last.strip()])
