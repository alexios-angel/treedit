"""What libclang says of one file, as plain objects that keep nothing of libclang."""

import bisect
import ctypes
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from treedit.clang.library import flags_for, index, library
from treedit.text import Edges, Problem, Refused

HOLDERS = {
    "struct_decl": "struct",
    "class_decl": "class",
    "union_decl": "union",
    "class_template": "class",
    "class_template_partial_specialization": "class",
    "enum_decl": "enum",
    "namespace": "namespace",
}
CONTAINERS = ("translation_unit", "linkage_spec", *HOLDERS)
IDENTIFIER = re.compile(rb"[A-Za-z_$][\w$]*")
SEMICOLON = re.compile(rb"\s*;")
STRING = re.compile(r'(?:u8|[uUL])?(?:R"([^(\s]*)\(|")')  # how one opens; a raw one has a word
BRACKETS = re.compile(  # the errors that do not depend on a header
    r"expected '?[)}\]]|unterminated|extraneous closing brace|to match this"
)
KEEP_GOING = 0x200  # a header that is not found does not hide the errors after it


@dataclass(eq=False, slots=True)
class Node:
    """One cursor: what it is, where, what it is called, and what it means."""

    kind: str
    start: int
    end: int
    above: "Node | None" = None
    name: str = ""
    named_at: int = -1  # where the name is written
    type: str = ""
    key: str = ""  # the compiler's name for what it declares, the same in every file
    means: tuple[str, ...] = ()  # the keys of what it refers to
    owner: str = ""  # of a constructor or destructor: the key of its class
    scope: tuple[str, ...] | None = None  # of a definition outside its class: the names it is in
    defines: bool = False
    inside: "list[Node]" = field(default_factory=list)

    def walk(self) -> Iterator["Node"]:
        """Give this node and all in it, in the order they are written."""
        waiting: list[Node] = [self]
        while waiting:
            node = waiting.pop()
            yield node
            waiting.extend(reversed(node.inside))


@dataclass
class Unit:
    """One file as the compiler reads it."""

    root: Node
    comments: list[Edges]
    errors: list[Problem]


def read(text: str, path: Path | None, language: str, beside: Mapping[Path, str]) -> Unit:
    """Read a text. `beside` are texts that count in the place of what is on disk."""
    cindex = library()[0]
    name = str(path.resolve()) if path else f"text{'.c' if language == 'c' else '.cpp'}"
    unsaved = [(name, text), *((str(p), said) for p, said in beside.items() if str(p) != name)]
    how = cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD | KEEP_GOING
    flags = flags_for(path.resolve() if path else None, language)
    try:
        unit = index().parse(name, args=flags, unsaved_files=unsaved, options=how)
    except cindex.TranslationUnitLoadError:
        raise Refused(f"libclang could not read {name}") from None
    return _Reader(cindex, unit, text, name).read()


class _Reader:
    """Turns the cursors of one file into nodes."""

    def __init__(self, cindex: Any, unit: Any, text: str, name: str) -> None:
        self.cindex, self.lib, self.unit = cindex, cindex.conf.lib, unit
        self.raw, self.name = text.encode("utf-8", "surrogatepass"), name
        self.plain = len(self.raw) == len(text)
        starts = [0, *(found.end() for found in re.finditer(b"\n", self.raw))]
        self.starts, self.lines = starts, [0, *(found.end() for found in re.finditer("\n", text))]

    def at(self, byte: int) -> int:
        """Return the place in the text of a place in the bytes."""
        if self.plain:
            return byte
        row = bisect.bisect_right(self.starts, byte) - 1
        before = self.raw[self.starts[row] : byte]
        return self.lines[row] + len(before.decode("utf-8", "ignore"))

    def read(self) -> Unit:
        """Read all of the file, and nothing of what it includes."""
        root = Node("translation_unit", 0, self.at(len(self.raw)))
        early = []  # what the preprocessor sees comes first, wherever it is
        waiting = [(cursor, root) for cursor in self.unit.cursor.get_children()]
        while waiting:
            cursor, above = waiting.pop()
            file = cursor.location.file
            if above is root and (file is None or file.name != self.name):
                continue
            node = self._node(cursor, above)
            (early if cursor.kind.is_preprocessing() else above.inside).append(node)
            waiting.extend((child, node) for child in cursor.get_children())
        for node in root.walk():
            node.inside.sort(key=lambda child: (child.start, -child.end))
        for node in sorted(early, key=lambda node: (node.start, -node.end)):
            _adopt(root, node)
        return Unit(root, [*self._comments()], [*self._errors()])

    def _node(self, cursor: Any, above: Node) -> Node:
        try:
            kind = cursor.kind.name.lower()
        except ValueError:  # a kind that is newer than the bindings
            kind = "unexposed"
        start, end = (
            cursor.extent.start.offset,
            max(cursor.extent.start.offset, cursor.extent.end.offset),
        )
        declares = cursor.kind.is_declaration() or kind == "macro_definition"
        if declares and above.kind in CONTAINERS and (found := SEMICOLON.match(self.raw, end)):
            end = found.end()
        if kind == "macro_definition":  # the compiler starts it at its name
            before = self.raw[:start].rpartition(b"\n")[2]
            start -= len(before) - len(before[: before.find(b"#")]) if b"#" in before else 0
        node = Node(kind, self.at(start), self.at(end), above, cursor.spelling or "")
        node.type = "" if cursor.kind.is_preprocessing() else cursor.type.spelling
        at = self._written_at(cursor.location)
        if written := IDENTIFIER.match(self.raw, at + (self.raw[at : at + 1] == b"~")):
            node.named_at = self.at(written.start())
            if kind in ("constructor", "destructor"):  # the compiler calls it Box<T>
                node.name = "~" * (kind == "destructor") + written[0].decode()
        if declares and kind in HOLDERS and cursor.is_anonymous():
            node.name = ""  # the compiler makes one up
        elif declares:
            self._declared(cursor, node, above)
        else:
            node.means = tuple(self._key(found) for found in self._referred(cursor))
        return node

    def _declared(self, cursor: Any, node: Node, above: Node) -> None:
        node.key, node.defines = self._key(cursor), cursor.is_definition()
        around = cursor.semantic_parent
        if node.kind in ("constructor", "destructor"):
            node.owner = self._key(around)
        if above.kind in CONTAINERS and around is not None and around != cursor.lexical_parent:
            names: list[str] = []
            while around is not None and around.kind != self.cindex.CursorKind.TRANSLATION_UNIT:
                names[:0] = [around.spelling] if around.spelling else []
                around = around.semantic_parent
            node.scope = tuple(names)

    def _referred(self, cursor: Any) -> Iterator[Any]:
        """Give what a use may mean: more than one when a template leaves it open."""
        if cursor.kind != self.cindex.CursorKind.OVERLOADED_DECL_REF:
            if cursor.referenced is not None:
                yield cursor.referenced
            return
        for number in range(self.lib.clang_getNumOverloadedDecls(cursor)):
            found = self.lib.clang_getOverloadedDecl(cursor, number)
            found._tu = cursor._tu
            yield found

    def _written_at(self, location: Any) -> int:
        """Return where a location is in the file; of a macro's argument, where that is written."""
        out = ctypes.c_uint()
        self.lib.clang_getFileLocation(location, None, None, None, ctypes.byref(out))
        return out.value

    def _key(self, cursor: Any) -> str:
        """Return one name for a declaration, the same in every file that sees it.

        An instance of a template means the template, and an override what it overrides.
        """
        general = self.lib.clang_getSpecializedCursorTemplate(cursor)
        while general is not None and general != cursor:
            cursor, general = general, self.lib.clang_getSpecializedCursorTemplate(general)
        if cursor.kind == self.cindex.CursorKind.CXX_METHOD:
            found, count = ctypes.POINTER(self.cindex.Cursor)(), ctypes.c_uint()
            self.lib.clang_getOverriddenCursors(cursor, ctypes.byref(found), ctypes.byref(count))
            if count.value:  # with two bases that both declare it, the first one names it
                above = found[0]
                above._tu = cursor._tu
                try:
                    return self._key(above)
                finally:
                    self.lib.clang_disposeOverriddenCursors(found)
        place = cursor.location
        return cursor.get_usr() or (f"{place.file}@{place.offset}" if place.file else "")

    def _comments(self) -> Iterator[Edges]:
        for token in self.unit.get_tokens(extent=self.unit.cursor.extent):
            if token.kind.name == "COMMENT":
                yield self.at(token.extent.start.offset), self.at(token.extent.end.offset)

    def _errors(self) -> Iterator[Problem]:
        """Give what cannot be read. A name that does not exist can be read, and is no error here.

        When a header is missing, its names look like wrong syntax; then only brackets count.
        """
        found = [one for one in self.unit.diagnostics if one.severity >= 3]
        missing = any("file not found" in one.spelling for one in found)
        for one in found:
            if one.location.file is None or one.location.file.name != self.name:
                continue
            syntax = one.category_name in ("Parse Issue", "Lexical or Preprocessor Issue")
            if BRACKETS.search(one.spelling) if missing else syntax:
                yield Problem(one.location.line, one.spelling)


def _adopt(root: Node, node: Node) -> None:
    """Put a line of the preprocessor under the innermost node it is written in."""
    at = root
    while True:
        around = (c for c in at.inside if c.start <= node.start and node.end <= c.end)
        inner = next((c for c in around if (c.start, c.end) != (node.start, node.end)), None)
        if inner is None:
            break
        at = inner
    bisect.insort(at.inside, node, key=lambda child: (child.start, -child.end))
    node.above = at
