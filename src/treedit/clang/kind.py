"""C and C++ files, read by libclang: a name is followed by what it means to the compiler."""

import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from functools import cached_property
from pathlib import Path
from typing import ClassVar

from treedit.clang.library import library
from treedit.clang.reader import CONTAINERS, HOLDERS, STRING, Node, Unit, read
from treedit.kind import Kind
from treedit.names import Place
from treedit.picture import Picture
from treedit.text import Edges, Edit, Part, Problem, Refused
from treedit.tree import DocAbove, bare_comment

FUNCTIONS = {
    "function_decl": "function",
    "function_template": "function",
    "cxx_method": "method",
    "constructor": "method",
    "destructor": "method",
    "conversion_function": "method",
}
VALUES = {
    "var_decl": "variable",
    "field_decl": "field",
    "type_alias_decl": "type",
    "enum_constant_decl": "constant",
}
PARTS = {
    **FUNCTIONS,
    **HOLDERS,
    **VALUES,
    "typedef_decl": "type",
    "type_alias_template_decl": "type",
    "concept_decl": "concept",
    "macro_definition": "macro",
}
CPLUSPLUS = re.compile(
    r"^\s*(?:class|namespace|template|using)\b|\b(?:public|private|protected)\s*:|\bstd::"
    r"|\bconstexpr\b",
    re.M,
)


class Cpp(DocAbove):
    """A C++ file. A name that a declaration and a definition share means the definition."""

    name = "c++"
    endings = (
        ".cpp",
        ".cc",
        ".cxx",
        ".hpp",
        ".hh",
        ".hxx",
        ".ipp",
        ".tpp",
        ".inl",
        ".cppm",
        ".ixx",
    )
    family = "c"
    joint = "::"
    rest = "code"
    language: ClassVar[str] = "c++"

    @classmethod
    def ready(cls) -> None:
        """Raise `Missing` when libclang is not installed."""
        library()

    # ---- reading ----
    def _language(self) -> str:
        return self.language

    def unit(self, beside: Mapping[Path, str]) -> Unit:
        """Read the text; `beside` are texts that count in the place of what is on disk."""
        return read(self.text, self.path, self._language(), beside)

    @cached_property
    def _alone(self) -> Unit:
        return self.unit({})

    def errors(self) -> Iterable[Problem]:
        """Give what the compiler cannot read."""
        return self._alone.errors

    # ---- parts ----
    @cached_property
    def _nodes(self) -> dict[Part, Node]:
        """The parts, and what the compiler says of each."""
        found: dict[Part, Node] = {}
        waiting: list[tuple[Node, tuple[str, ...]]] = [(self._alone.root, ())]
        while waiting:
            node, path = waiting.pop()
            above = node.above
            if above and node.kind in PARTS and node.name and above.kind in CONTAINERS:
                path = (*(path if node.scope is None else node.scope), node.name)
                found[self._part(node, path)] = node
            if node.kind in CONTAINERS:
                waiting.extend((child, path) for child in reversed(node.inside))
        return found

    def parts(self) -> Iterable[Part]:
        """Give functions, types and what they hold, variables and macros; not what is local."""
        return self._nodes

    def _part(self, node: Node, path: tuple[str, ...]) -> Part:
        value = inside = None
        named = max(node.named_at, node.start)
        end = node.end - self.text.endswith(";", node.start, node.end)
        about = " ".join(node.type.split())[:60]
        if node.kind in FUNCTIONS:
            block = next((c for c in reversed(node.inside) if c.kind == "compound_stmt"), None)
            inside = (block.start + 1, block.end - 1) if block else None
        elif node.kind in HOLDERS:
            about = ""
            if (at := self._own(node, "{", named)) >= 0:
                inside = at + 1, self.text.rfind("}", at, end)
        elif node.kind == "macro_definition":
            value = self._macro(named + len(node.name), end)
        elif node.kind in VALUES and (at := self._own(node, "=", named)) >= 0:
            value = self._bare(at + 1, end)
        return Part(path, PARTS[node.kind], node.start, node.end, value, inside, about)

    def _bare(self, start: int, end: int) -> Edges:
        said = self.text[start:end]
        return start + len(said) - len(said.lstrip()), end

    def _macro(self, at: int, end: int) -> Edges | None:
        if self.text.startswith("(", at):
            at = self.text.find(")", at, end) + 1
        start, end = self._bare(at, end)
        return (start, end) if start < end else None

    def _own(self, node: Node, mark: str, after: int) -> int:
        """Return where a mark of a node itself is, and not one of its base or its default."""
        while (after := self.text.find(mark, after, node.end)) >= 0:
            held = next((c for c in node.inside if c.start <= after < c.end), None)
            if held is None:
                return after
            after = held.end
        return -1

    def all(self, target: str) -> list[Part]:
        """Return the parts a target means: the definition of a thing, and a class before `C::C`."""
        found = super().all(target)
        nodes = [self._nodes.get(part) for part in found]
        keys = {node.key for node in nodes if node}
        found = [
            p for p, node in zip(found, nodes, strict=True) if not node or node.owner not in keys
        ]
        if len(found) > 1 and len({self._nodes[p].key for p in found if p in self._nodes}) == 1:
            return [p for p in found if self._nodes[p].defines] or found
        return found

    # ---- words ----
    def words(self) -> Iterator[Part]:
        """Give the strings and the comments."""
        for start, end in self._alone.comments:
            yield Part((), "comment", start, end, inside=bare_comment(self.text, start, end))
        for node in self._alone.root.walk():
            if node.kind != "string_literal":
                continue
            head = STRING.match(self.text, node.start, node.end)
            if head:  # a string that a macro wrote is not in this file
                tail = 1 if head[1] is None else len(head[1]) + 2
                inside = head.end(), max(head.end(), node.end - tail)
                yield Part((), "string", node.start, node.end, inside=inside)

    def fixed(self, new: str) -> Collection[int]:
        """Return the lines that start inside a raw string."""
        held = set[int]()
        for found in re.finditer(r'R"([^(\s]*)\(.*?\)\1"', new, re.S):
            first = new.count("\n", 0, found.start())
            held.update(range(first + 1, first + 1 + found[0].count("\n")))
        return held

    @cached_property
    def picture(self) -> Picture:
        """The compiler's tree: an element for each node, with its name and its type."""
        root = self._alone.root
        made = Picture(root.kind, len(self.text))
        waiting = [(child, made.root) for child in reversed(root.inside)]
        while waiting:
            node, above = waiting.pop()
            said = {
                "name": node.name,
                "type": node.type,
                "line": str(self.lines.number(node.start)),
            }
            said = {key: value for key, value in said.items() if value}
            element = made.add(above, node.kind, node.start, node.end, said)
            waiting.extend((child, element) for child in reversed(node.inside))
        return made

    # ---- includes ----
    def added_import(self, statement: str) -> list[Edit]:
        """Add an `#include` below the last one, or at the top."""
        line = " ".join(statement.split())
        if not line.startswith("#"):
            raise Refused('write the whole line: #include <vector> or #include "util.h"')
        found = [n for n in self._alone.root.inside if n.kind == "inclusion_directive"]
        if any(" ".join(self.text[n.start : n.end].split()) == line for n in found):
            return []
        if found:
            at = self.lines.end(found[-1].start)
            return [Edit(at, at, "\n" + line)]
        guard = re.match(
            r"(?:\s*//[^\n]*\n|\s*/\*.*?\*/\s*\n)*\s*#pragma once[^\n]*\n", self.text, re.S
        )
        at = guard.end() if guard else 0
        return [Edit(at, at, line + "\n" * (2 if self.text[at:].strip() else 1))]

    # ---- names ----
    def places(self, name: str, others: Sequence[Kind]) -> Iterator[Place]:
        """Give each place the compiler ties to a declaration, here and in the other files."""
        others = [doc for doc in others if isinstance(doc, Cpp)]
        docs: list[Cpp] = [self, *others]
        beside = {doc.path.resolve(): doc.text for doc in docs if doc.path}
        keys, word = self._meant(name)
        for doc in [one for one in docs if one is self or word in one.text]:
            for node in doc.unit(beside).root.walk():
                at = node.named_at
                if keys.isdisjoint((node.key, node.owner, *node.means)):
                    continue
                if re.compile(rf"{re.escape(word)}(?![\w$])").match(doc.text, max(at, 0)):
                    yield Place(doc, at, at + len(word))

    def _meant(self, name: str) -> tuple[set[str], str]:
        """Return the compiler's names for what is meant, and how it is spelled.

        Functions that share a name are one name to whoever calls them, and stay together.
        """
        owner, _, word = name.rpartition(self.joint)
        found = Kind.all(self, name)
        nodes = [self._nodes[part] for part in found if part in self._nodes]
        same = {part.path for part in found}
        if nodes and len(same) == 1 and all(node.kind in FUNCTIONS for node in nodes):
            return {node.key for node in nodes}, word.lstrip("~")
        if nodes:
            return {self._nodes[self.find(name)].key}, word
        if not owner:
            raise Refused(f"there is no {name!r} here{self._near(name)}")
        inside = self._nodes[self.find(owner)]
        keys = {n.key for n in inside.walk() if n is not inside and n.key and n.name == word}
        if len(keys) != 1:
            raise Refused(f"{owner} declares {len(keys)} things called {word}")
        return keys, word


class C(Cpp):
    """A C file."""

    name = "c"
    endings = (".c",)
    language = "c"


class Header(Cpp):
    """A `.h` file: C or C++, by the words that are written in it."""

    name = "header"
    endings = (".h",)

    def _language(self) -> str:
        return "c++" if CPLUSPLUS.search(self.text) else "c"
