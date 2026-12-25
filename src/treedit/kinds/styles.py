"""CSS and SCSS: rules by their selectors, declarations by their property, and at-rules."""

import re
from collections.abc import Iterable, Iterator, Sequence
from functools import cached_property

from tree_sitter import Node

from treedit.kind import Kind
from treedit.kinds import marks
from treedit.names import Place
from treedit.text import Edit, Part, Problem
from treedit.tree import DocAbove, ImportLines, parser_for

CHARSET = re.compile(rb'@charset "([\w-]+)";')
AFTER_MARK = {  # the nodes that hold a name, by the mark it is typed with
    ".": ("class_name",),
    "#": ("id_name",),
    "%": ("placeholder",),
    "@": ("mixin_statement", "include_statement", "function_statement", "call_expression"),
}
FRAMES = "keyframes_name"


class Css(ImportLines, DocAbove):
    """A CSS file. A path has ` / ` between its names, because a selector has dots and spaces."""

    name = "css"
    endings = (".css",)
    grammar = "tree_sitter_css"
    extra = "web"
    joint = " / "
    strings = ("string_value",)
    comments = ("comment", "js_comment")
    imports = ("import_statement", "use_statement", "forward_statement")
    doc_marks = ("/* ", " * ", " */")

    @classmethod
    def encoding(cls, raw: bytes) -> str:
        """Return what `@charset` says."""
        found = CHARSET.match(raw)
        return found[1].decode() if found else "utf-8"

    # ---- parts ----
    def part_of(self, node: Node, path: tuple[str, ...]) -> Part | None:
        """Return a declaration, or anything that holds a block."""
        start, end = self.edges(node)
        if node.type == "declaration":
            prop, *values = node.named_children
            said = self.source(prop)
            if not values:
                return None
            value = self.at(values[0].start_byte), self.at(values[-1].end_byte)
            what = "variable" if said.startswith(("$", "--")) else "declaration"
            about = " ".join(self.text[slice(*value)].split())[:60]
            return Part((*path, said), what, start, end, value, None, about)
        blocks = [c for c in node.named_children if c.type in ("block", "keyframe_block_list")]
        if not blocks:
            return None
        first, last = self.edges(blocks[-1])
        head = " ".join(self.text[start:first].split())
        if name := node.child_by_field_name("name"):
            head = f"{head.split()[0]} {self.source(name)}"
        rule = node.type in ("rule_set", "keyframe_block")
        what = "rule" if rule else node.type.removesuffix("_statement").replace("_", "-")
        return Part((*path, head), what, start, end, inside=(first + 1, last - 1))

    # ---- edits: a declaration needs a semicolon before the next one ----
    def append(self, part: Part, new: str) -> list[Edit]:
        """Add new text at the end of a rule."""
        start, end = self.contents(part)
        old = self.text[start:end].rstrip()
        edits = super().append(part, new)
        if not old or not self._open(start + len(old)):
            return edits
        first = edits[0]
        if first.start == start:  # the whole contents are written anew
            return [first._replace(new=first.new.replace(old.strip(), old.strip() + ";", 1))]
        return [Edit(start + len(old), start + len(old), ";"), *edits]

    def insert(self, part: Part, new: str, *, after: bool) -> list[Edit]:
        """Put new text beside a rule or a declaration."""
        edits = super().insert(part, new, after=after)
        if after and part.path and self._open(part.end):
            return [Edit(part.end, part.end, ";"), *edits]
        return edits

    def _open(self, at: int) -> bool:
        """Say whether a declaration without its semicolon ends at a place."""
        ends = (part.end for part in self.outline if part.what in ("declaration", "variable"))
        return at in ends and self.text[at - 1] != ";"

    # ---- names ----
    def places(self, name: str, others: Sequence[Kind]) -> Iterable[Place]:
        """Give the places of a marked name: `.card`, `#top`, `--gap`, `$gap`, `%box`, `@mixin`."""
        return marks.places(self, name, others)

    def written(self, mark: str, name: str) -> Iterator[Place]:
        """Give each place of a name after a mark."""
        if mark in ("$", "--"):
            yield from self._variables(mark, name)
            return
        frames = mark == "@" and any(
            node.type == FRAMES and self.source(node) == name for node in self.walk()
        )
        for node in self.walk():
            if node.type in AFTER_MARK[mark]:
                yield from self._named(node, mark, name)
            elif frames and self.source(node) == name and self._plays(node):
                yield Place(self, *self.edges(node))

    def _named(self, node: Node, mark: str, name: str) -> Iterator[Place]:
        start, end = self.edges(node)
        if mark == "@":
            child = node.named_children[0] if node.named_children else node
            start, end = self.edges(child)
        elif mark == "%":
            start += self.text[start] == "%"
        elif self.text[start - 1 : start] != mark:  # the `hover` of `a:hover` is no class
            return
        if self.text[start:end] == name:
            yield Place(self, start, end)

    def _plays(self, node: Node) -> bool:
        """Say whether a word is the name of an animation where it is made, or where it is used."""
        if node.type == FRAMES:
            return True
        line = node.parent
        return bool(
            line
            and line.type == "declaration"
            and node.type == "plain_value"
            and self.source(line.named_children[0]) in ("animation", "animation-name")
        )

    def _variables(self, mark: str, name: str) -> Iterator[Place]:
        apart = [(word.start, word.end) for word in self.words()]
        for found in re.finditer(rf"(?<![\w$-]){re.escape(mark + name)}(?![\w-])", self.text):
            at = found.start() + len(mark)
            if not any(start <= at < end for start, end in apart):
                yield Place(self, at, found.end())


# What the grammar stumbles over, and the character that stands there while it reads.
BEYOND = re.compile(rb"!(?:default|global)\b|@extend\b[^;{}]*;?|(#\{[^{}]*\})")
TOKEN = re.compile(  # a comment, a string, a url( ) without quotes, or one character
    r"/\*.*?\*/|/\*|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|url\([^)\n]*\)|.",
    re.S,
)
PAIRS = {"}": "{", ")": "(", "]": "["}


class Scss(Css):
    """An SCSS file: CSS with nesting, variables, mixins and functions."""

    name = "scss"
    endings = (".scss",)
    grammar = "tree_sitter_scss"

    @cached_property
    def root(self) -> Node:
        """The tree of the text, with stand-ins for what the grammar does not know."""
        self.ready()

        def stand_in(found: re.Match[bytes]) -> bytes:
            return re.sub(rb"[^\n]", b"_" if found[1] else b" ", found[0])

        return parser_for(self.grammar).parse(BEYOND.sub(stand_in, self.raw)).root_node

    def errors(self) -> Iterator[Problem]:
        """Give brackets and quotes without a partner.

        The grammar does not know all of SCSS, so its own errors would stop good edits.
        """
        held: list[tuple[str, int]] = []
        for found in TOKEN.finditer(self.text):
            word, line = found[0], self.lines.number(found.start())
            if word in ("{", "(", "["):
                held.append((word, line))
            elif word in PAIRS:
                if not held or held.pop()[0] != PAIRS[word]:
                    yield Problem(line, f"a {word} that closes nothing")
                    return
            elif word in ("'", '"', "/*"):
                yield Problem(line, f"a {word} that is not closed")
        for word, line in held:
            yield Problem(line, f"a {word} that is not closed")

    def written(self, mark: str, name: str) -> Iterator[Place]:
        """Give each place of a name, also those in `@extend .card;`."""
        yield from super().written(mark, name)
        for line in re.finditer(r"@extend\b[^;{}]*", self.text):
            word = rf"{re.escape(mark)}({re.escape(name)})(?![\w-])"
            for found in re.finditer(word, line[0]) if mark in ".%" else ():
                yield Place(self, line.start() + found.start(1), line.start() + found.end(1))
