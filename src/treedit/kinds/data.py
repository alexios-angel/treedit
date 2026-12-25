"""JSON and TOML: every key and every item of a list is a part, called by its path."""

import json
import re
import tomllib
from collections import Counter
from collections.abc import Iterator
from functools import cached_property

from tree_sitter import Node

from treedit.text import Edges, Edit, Part, Problem
from treedit.tree import TreeKind

HOLDERS = ("object", "array", "inline_table")
WITH_COMMENTS = re.compile(r".*\.jsonc|[tj]sconfig.*\.json", re.IGNORECASE)
NO_NUMBER = re.compile(r'"(?:\\.|[^"\\])*"|(-?Infinity|NaN)')  # Python reads these, JSON has none
NOT_JSON = re.compile("NaN|Infinity")
AT_LINE = re.compile(r"(.*) \(at (?:line (\d+), column \d+|end of document)\)", re.DOTALL)


class Listed(TreeKind):
    """A kind whose parts can stand in lists with commas between them."""

    comments = ("comment",)
    strings = ("string", "string_content")

    def word_of(self, node: Node) -> str:
        """Return "string" for the outermost node of one."""
        inner = node.parent is not None and node.parent.type in self.strings
        return "" if inner else super().word_of(node)

    def entry(self, path: tuple[str, ...], what: str, whole: Node, value: Node) -> Part:
        """Return the part for a key or an item with its value."""
        start, end = self.edges(value)
        holds = value.type in HOLDERS
        inside = (start + 1, end - 1) if holds else None
        about = "" if holds else self.short(value)
        return Part((*path, what), "", *self.edges(whole), (start, end), inside, about)

    def items(self, value: Node, path: tuple[str, ...]) -> Iterator[Part]:
        """Give the items of a list, with what is in them; an item is called by its number."""
        items = [child for child in value.named_children if child.type != "comment"]
        for number, item in enumerate(items):
            yield self.keyed(self.entry(path, str(number), item, item), "item")
            yield from self.held(item, (*path, str(number)))

    def held(self, value: Node, path: tuple[str, ...]) -> Iterator[Part]:
        """Give what is in a value."""
        raise NotImplementedError

    @staticmethod
    def keyed(part: Part, what: str) -> Part:
        """Return a part that is called `what`."""
        return Part(part.path, what, part.start, part.end, part.value, part.inside, part.about)

    # ---- commas ----
    def list_of(self, part: Part) -> Edges | None:
        """Return the inside of the list that a part is written in, or None."""
        above = (p for p in self.outline if p.path == part.path[:-1] and p is not part)
        for holder in above:
            held = holder.inside
            if held and self._in_brackets(*held) and held[0] <= part.start < held[1]:
                return held
        return None

    def comma_after(self, at: int) -> int | None:
        """Return where the comma after a place is, when it is the next thing there."""
        found = re.compile(r"\s*,").match(self.text, at)
        return found.end() - 1 if found else None

    def insert(self, part: Part, new: str, *, after: bool) -> list[Edit]:
        """Put new text beside a part; in a list with a comma where one is needed."""
        if not self.list_of(part) or not new.strip():
            return super().insert(part, new, after=after)
        new = new.strip().removesuffix(",")
        if not self.lines.leads(part.start) or self.tail(part.end) is None:
            at = part.end if after else part.start
            return [Edit(at, at, f", {new}" if after else f"{new}, ")]
        if not after:
            return super().insert(part, new + ",", after=False)
        if self.comma_after(part.end) is not None:
            return super().insert(part, new + ",", after=True)
        return [Edit(part.end, part.end, ","), *super().insert(part, new, after=True)]

    def append(self, part: Part, new: str) -> list[Edit]:
        """Add new text at the end of a part; in a list with a comma before it."""
        inside = self.contents(part)
        last = [p for p in self.outline if p.path[:-1] == part.path and p.path]
        if not self._in_brackets(*inside) or not last or not new.strip():
            return super().append(part, new)
        one_line = "\n" not in self.text[slice(*inside)]
        if one_line and "\n" not in new.strip():
            comma = self.comma_after(last[-1].end)
            at = last[-1].end if comma is None else comma + 1
            return [Edit(at, at, (" " if comma else ", ") + new.strip().removesuffix(","))]
        if one_line:
            whole = self.text[slice(*inside)].strip().removesuffix(",")
            return self.fill(part, inside, f"{whole},\n{new.strip().removesuffix(',')}")
        return self.insert(last[-1], new, after=True)

    def delete(self, part: Part) -> list[Edit]:
        """Take a part out; the last one of a list goes with the comma before it."""
        edits = super().delete(part)
        held = self.list_of(part)
        if not held or self.comma_after(part.end) is not None:
            return edits
        before = self.text[held[0] : part.start].rstrip()
        if not before.endswith(","):
            return edits
        comma = held[0] + len(before) - 1
        if comma < edits[0].start:
            alone = self.lines.leads(part.start)
            return [Edit(comma, comma + 1, ""), *edits] if alone else [Edit(comma, part.end, "")]
        return edits


class Json(Listed):
    """A JSON file. Comments are for `.jsonc` and `tsconfig.json`."""

    name = "json"
    endings = (".json", ".jsonc")
    grammar = "tree_sitter_json"
    unique = ("key",)

    @cached_property
    def root(self) -> Node:
        """The top of the tree. The grammar reads digits where Python wrote NaN or Infinity."""
        read = NO_NUMBER.sub(self._digits, self.text) if NOT_JSON.search(self.text) else self.text
        return type(self)(read, self.path).root if read != self.text else super().root

    @staticmethod
    def _digits(found: re.Match[str]) -> str:
        return re.sub(r"\w", "1", found[0]) if found[1] else found[0]

    def parts(self) -> Iterator[Part]:
        """Give every key and every item."""
        for value in self.root.named_children:
            yield from self.held(value, ())

    def held(self, value: Node, path: tuple[str, ...]) -> Iterator[Part]:
        """Give the keys of an object, or the items of an array."""
        if value.type == "array":
            yield from self.items(value, path)
        for pair in value.named_children if value.type == "object" else ():
            key, inner = pair.child_by_field_name("key"), pair.child_by_field_name("value")
            if pair.type == "pair" and key and inner:
                name = self._key(self.source(key))
                yield self.keyed(self.entry(path, name, pair, inner), "key")
                yield from self.held(inner, (*path, name))

    @staticmethod
    def _key(written: str) -> str:
        try:
            return str(json.loads(written))
        except ValueError:  # a key that is half written
            return written.strip('"')

    def find(self, target: str) -> Part:
        """Return the part of a target; the whole file holds what its one value holds."""
        part = super().find(target)
        values = [child for child in self.root.named_children if child.type in HOLDERS]
        if target or not values:
            return part
        start, end = self.edges(values[0])
        return Part((), "file", 0, len(self.text), None, (start + 1, end - 1))

    def list_of(self, part: Part) -> Edges | None:
        """Return the inside of the object or array that a part is in."""
        return self.find("").inside if len(part.path) == 1 else super().list_of(part)

    def body(self, part: Part, new: str) -> list[Edit]:
        """Give a key a new value, or the whole file a new text."""
        return super().body(part, new) if part.path else self.replace(part, new)

    def errors(self) -> Iterator[Problem]:
        """Give what JSON does not allow; Python's own reader is the judge, except of comments."""
        if self.path and WITH_COMMENTS.fullmatch(self.path.name):
            yield from super().errors()
            return
        found: list[str] = []
        try:
            json.loads(self.text, parse_constant=found.append)
        except json.JSONDecodeError as error:
            yield Problem(error.lineno, error.msg)
        except RecursionError:
            yield Problem(1, "nested too deeply")
        for word in NO_NUMBER.finditer(self.text) if found else ():
            if word[1]:
                yield Problem(self.lines.number(word.start()), f"{word[1]} is not JSON")


class Toml(Listed):
    """A TOML file."""

    name = "toml"
    endings = (".toml",)
    grammar = "tree_sitter_toml"

    def parts(self) -> Iterator[Part]:
        """Give every table, key and item. The second [[job]] is called job.1."""
        count: Counter[tuple[str, ...]] = Counter()
        for node in self.root.named_children:
            if node.type == "pair":
                yield from self._pair(node, ())
            elif node.type in ("table", "table_array_element"):
                keys = [child for child in node.named_children if child.type != "comment"]
                path = self._key(keys[0]) if keys else ()
                if node.type == "table_array_element":
                    count[path] += 1
                    path = (*path, str(count[path] - 1))
                if path:
                    yield self._table(node, keys, path)
                for pair in keys[1:]:
                    yield from self._pair(pair, path)

    def _table(self, node: Node, keys: list[Node], path: tuple[str, ...]) -> Part:
        start, end = self.at(node.start_byte), self.at(keys[-1].end_byte)
        under = self.lines.end(start)
        return Part(path, "table", start, max(end, under), inside=(under, max(end, under)))

    def _pair(self, pair: Node, path: tuple[str, ...]) -> Iterator[Part]:
        halves = [child for child in pair.named_children if child.type != "comment"]
        if pair.type == "pair" and len(halves) == 2 and (names := self._key(halves[0])):
            here = (*path, *names)
            yield self.keyed(self.entry(here[:-1], here[-1], pair, halves[1]), "key")
            yield from self.held(halves[1], here)

    def held(self, value: Node, path: tuple[str, ...]) -> Iterator[Part]:
        """Give the keys of an inline table, or the items of an array."""
        if value.type == "array":
            yield from self.items(value, path)
        for pair in value.named_children if value.type == "inline_table" else ():
            yield from self._pair(pair, path)

    def _key(self, node: Node) -> tuple[str, ...]:
        """Return a key, bare, quoted or dotted, as its names; tomllib knows how to read it."""
        try:
            held: object = tomllib.loads(self.source(node) + " = 0")
        except tomllib.TOMLDecodeError:
            return ()
        names = []
        while isinstance(held, dict):
            name, held = next(iter(held.items()))
            names.append(name)
        return tuple(names)

    def append(self, part: Part, new: str) -> list[Edit]:
        """Add new text; keys for the whole file go above its first table, where they count."""
        first = next((p for p in self.outline if p.what == "table"), None)
        if part.path or not first or new.lstrip().startswith("["):
            return super().append(part, new)
        above = [p for p in self.outline if p.end <= first.start and len(p.path) == 1]
        return self.insert(above[-1], new, after=True) if above else self._above_all(first, new)

    def _above_all(self, first: Part, new: str) -> list[Edit]:
        at = self.lines.start(self.lead(first))
        return [Edit(at, at, self.shaped(new, "") + "\n\n")]

    def errors(self) -> Iterator[Problem]:
        """Give what TOML does not allow; tomllib is the judge, and stops at the first."""
        try:
            tomllib.loads(self.text)
        except tomllib.TOMLDecodeError as error:
            found = AT_LINE.fullmatch(str(error))
            last = len(self.lines.starts)
            yield Problem(int(found[2] or last), found[1]) if found else Problem(1, str(error))
