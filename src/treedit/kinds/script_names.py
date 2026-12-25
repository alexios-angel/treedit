"""Which name is which in JavaScript and TypeScript, by the scope rules, and across files."""

import re
from collections.abc import Iterator, Sequence
from functools import cached_property
from pathlib import Path

from tree_sitter import Node

from treedit.names import Place
from treedit.text import Refused
from treedit.tree import TreeKind

ENDINGS = (".ts", ".tsx", ".mts", ".cts", ".d.ts", ".js", ".jsx", ".mjs", ".cjs")
FUNCTIONS = {
    "function_declaration",
    "generator_function_declaration",
    "function_signature",
    "function_expression",
    "generator_function",
    "arrow_function",
    "method_definition",
    "program",  # a `var` outside of every function lands here
}
BLOCKS = {
    *FUNCTIONS,
    "statement_block",
    "for_statement",
    "for_in_statement",
    "class_body",
    "switch_body",
    "internal_module",
}
DECLARED = {  # their name belongs to what is around them
    "function_declaration",
    "generator_function_declaration",
    "function_signature",
    "class_declaration",
    "abstract_class_declaration",
    "interface_declaration",
    "enum_declaration",
    "type_alias_declaration",
    "internal_module",
}
PATTERNS = {
    "object_pattern": "",
    "array_pattern": "",
    "rest_pattern": "",
    "assignment_pattern": "left",
    "object_assignment_pattern": "left",
    "pair_pattern": "value",
    "required_parameter": "pattern",
    "optional_parameter": "pattern",
}
SHORT = ("shorthand_property_identifier", "shorthand_property_identifier_pattern")
WRITTEN = ("identifier", "type_identifier", *SHORT)


class Scopes:
    """The names that one file makes, and the scope of each."""

    def __init__(self, doc: TreeKind) -> None:
        """Walk the tree once."""
        self.doc = doc
        self.made: dict[int, dict[str, list[Node]]] = {}  # by the id of the node that is the scope
        self.scope_of: dict[int, int] = {}  # which scope a name that is being made belongs to
        for node in doc.walk():
            self._declared(node)
            self._bound_inside(node)

    def _add(self, scope: Node, names: Iterator[Node]) -> None:
        for name in names:
            self.made.setdefault(scope.id, {}).setdefault(self.doc.source(name), []).append(name)
            self.scope_of[name.id] = scope.id

    def _around(self, node: Node, kinds: set[str]) -> Node:
        while (above := node.parent) and above.type not in kinds:
            node = above
        return above or self.doc.root

    def _declared(self, node: Node) -> None:
        """Note what a declaration or an import makes in a scope around it."""
        kind, name = node.type, node.child_by_field_name("name")
        if kind == "variable_declarator":
            var = node.parent is not None and node.parent.type == "variable_declaration"
            self._add(self._around(node, FUNCTIONS if var else BLOCKS), _bound(name))
        elif kind in DECLARED:
            self._add(self._around(node, BLOCKS), _bound(name))
        elif kind == "import_specifier":
            self._add(self.doc.root, _bound(node.child_by_field_name("alias") or name))
        elif kind in ("import_clause", "namespace_import", "import_require_clause"):
            self._add(self.doc.root, iter(c for c in node.children if c.type == "identifier"))

    def _bound_inside(self, node: Node) -> None:
        """Note what a function, a type or a loop makes for its own inside."""
        kind, name = node.type, node.child_by_field_name("name")
        if kind in ("function_expression", "generator_function", "class", "infer_type"):
            self._add(node, _bound(name))  # its name counts only inside it
        elif kind == "formal_parameters" and node.parent:
            self._add(node.parent, _bound(node))
        elif kind in ("arrow_function", "catch_clause"):
            self._add(node, _bound(node.child_by_field_name("parameter")))
        elif kind == "type_parameter" and node.parent and node.parent.parent:
            self._add(node.parent.parent, _bound(name))
        elif kind == "mapped_type_clause" and node.parent:
            self._add(node.parent, _bound(name))
        elif kind == "for_in_statement" and (how := node.child_by_field_name("kind")):
            var = self.doc.source(how) == "var"
            scope = self._around(node, FUNCTIONS) if var else node
            self._add(scope, _bound(node.child_by_field_name("left")))

    def uses(self, name: str, scope: int) -> Iterator[Place]:
        """Give each place of a name that belongs to one scope."""
        for node in self._written.get(name, ()):
            if self._belongs(node, name) == scope and (before := self._before(node)) is not None:
                yield Place(self.doc, *self.doc.edges(node), before)

    @cached_property
    def _written(self) -> dict[str, list[Node]]:
        found: dict[str, list[Node]] = {}
        for node in self.doc.walk():
            if node.type in WRITTEN:
                found.setdefault(self.doc.source(node), []).append(node)
        return found

    def _belongs(self, node: Node, name: str) -> int | None:
        if node.id in self.scope_of:
            return self.scope_of[node.id]
        at = node.parent
        while at:
            if name in self.made.get(at.id, {}):
                return at.id
            at = at.parent
        return None

    def _before(self, node: Node) -> str | None:
        """Return what has to go before a new name, or None when this is a name of another file."""
        name, above = self.doc.source(node), node.parent
        if node.type in SHORT:
            return f"{name}: "
        if above is None or above.type == "namespace_export":
            return None
        if above.type == "import_specifier" and not above.child_by_field_name("alias"):
            return f"{name} as "
        if above.type in ("import_specifier", "export_specifier"):
            first = above.child_by_field_name("name") == node
            statement = above.parent.parent if above.parent else None
            if statement and statement.type == "export_statement" and _source(statement):
                return None
            return "" if first == (above.type == "export_specifier") else None
        return ""


def _bound(node: Node | None) -> Iterator[Node]:
    """Give the names that a pattern makes: `x`, `{a, b: c, ...rest}`, `[d, e = 1]`."""
    if node is None:
        return
    if node.type in WRITTEN:
        yield node
    elif field := PATTERNS.get(node.type):
        yield from _bound(node.child_by_field_name(field))
    elif node.type in PATTERNS or node.type == "formal_parameters":
        for child in node.named_children:
            yield from _bound(child)


def _source(statement: Node) -> Node | None:
    return statement.child_by_field_name("source")


def places(home: TreeKind, name: str, others: Sequence[TreeKind]) -> Iterator[Place]:
    """Give the places of a name: at the top of the file, `main.count` in it, or a class member."""
    scopes, (*owner, word) = Scopes(home), name.split(".")
    if not owner:
        if word not in scopes.made.get(home.root.id, {}):
            raise Refused(f"{word!r} is not a name at the top of the file")
        yield from scopes.uses(word, home.root.id)
        yield from _elsewhere(home, word, others)
        return
    start, end = _span(home, ".".join(owner))
    holders = [
        (scope, names[word])
        for scope, names in scopes.made.items()
        if word in names and all(start <= home.at(n.start_byte) < end for n in names[word])
    ]
    if len(holders) == 1:
        yield from scopes.uses(word, holders[0][0])
    elif holders:
        lines = ", ".join(str(nodes[0].start_point[0] + 1) for _, nodes in holders)
        raise Refused(f"{name} is made more than once, on lines {lines}")
    else:
        yield from _member(home, name, word, start, end)


def _span(home: TreeKind, name: str) -> tuple[int, int]:
    part = home.find(name)
    return part.start, part.end


def _member(home: TreeKind, name: str, word: str, start: int, end: int) -> Iterator[Place]:
    """Give the places of a member of a class: its own name, and `this.name` in the class."""
    members = [part for part in home.all(name) if home.called(part) == name]
    if not members:
        raise Refused(f"there is no {name!r} here")
    for node in home.walk():
        at = home.edges(node)
        if not (start <= at[0] and at[1] <= end) or home.source(node) != word:
            continue
        above, field = node.parent, "name"
        if above and above.type == "member_expression":
            thing = above.child_by_field_name("object")
            if thing and thing.type == "this" and above.child_by_field_name("property") == node:
                yield Place(home, *at)
        elif above and node.type in ("property_identifier", "private_property_identifier"):
            named = above.child_by_field_name(field) or above.child_by_field_name("property")
            if named == node and any(home.at(above.end_byte) == p.end for p in members):
                yield Place(home, *at)


def _elsewhere(home: TreeKind, name: str, others: Sequence[TreeKind]) -> Iterator[Place]:
    """Follow a name through the files that import it, and through those that pass it on."""
    waiting, seen = [home] if _exports(home, name) else [], {home}
    while waiting:
        origin = waiting.pop()
        for doc in others:
            passed_on = False
            for statement in doc.root.named_children:
                said = _source(statement)
                if said is None or not _means(doc, doc.source(said)[1:-1], origin):
                    continue
                found, on = _in_statement(doc, statement, name)
                yield from found
                passed_on |= on
            if passed_on and doc not in seen:
                seen.add(doc)
                waiting.append(doc)


def _exports(doc: TreeKind, name: str) -> bool:
    """Say whether a file hands a name of its own to others under that name."""
    for statement in doc.root.named_children:
        if statement.type != "export_statement" or _source(statement):
            continue
        if made := statement.child_by_field_name("declaration"):
            if any(child.type == "default" for child in statement.children):
                continue
            names = [made, *made.named_children]
            if any(name in map(doc.source, _bound(n.child_by_field_name("name"))) for n in names):
                return True
        for one in _specifiers(statement):
            if _text(doc, one, "name") == name and not one.child_by_field_name("alias"):
                return True
    return False


def _in_statement(doc: TreeKind, statement: Node, name: str) -> tuple[list[Place], bool]:
    """Return the places of a name that one import brings, and whether this file passes it on."""
    found: list[Place] = []
    passed_on = statement.type == "export_statement" and any(
        child.type == "*" for child in statement.children
    )
    for one in _specifiers(statement):
        named = one.child_by_field_name("name")
        if named is None or doc.source(named) != name:
            continue
        alias = one.child_by_field_name("alias")
        if alias or one.type == "export_specifier":
            found.append(Place(doc, *doc.edges(named)))
            passed_on |= not alias
        else:
            uses = Scopes(doc).uses(name, doc.root.id)
            found += [place._replace(before=_only_short(place)) for place in uses]
            passed_on |= _exports(doc, name)
    for one in doc.walk(statement):
        if one.type == "namespace_import":
            found += _through(doc, doc.source(one.named_children[0]), name)
    return found, passed_on


def _only_short(place: Place) -> str:
    """Drop `name as `: the import itself changes too when the other file's name does."""
    return place.before if place.before.endswith(": ") else ""


def _through(doc: TreeKind, space: str, name: str) -> Iterator[Place]:
    """Give each `space.name` after `import * as space`."""
    for place in Scopes(doc).uses(space, doc.root.id):
        found = re.compile(rf"\s*\??\.\s*({re.escape(name)})(?![\w$])").match(doc.text, place.end)
        if found:
            yield Place(doc, *found.span(1))


def _specifiers(statement: Node) -> Iterator[Node]:
    waiting = [statement]
    while waiting:
        for child in waiting.pop().named_children:
            if child.type in ("import_specifier", "export_specifier"):
                yield child
            elif child.type in ("import_clause", "named_imports", "export_clause"):
                waiting.append(child)


def _text(doc: TreeKind, node: Node, field: str) -> str:
    found = node.child_by_field_name(field)
    return doc.source(found) if found else ""


def _means(doc: TreeKind, source: str, home: TreeKind) -> bool:
    """Say whether `./core` or `../lib/core.js` in one file is another file."""
    if doc.path is None or home.path is None or not source.startswith("."):
        return False
    aim, there = (doc.path.parent / source).resolve(), home.path.resolve()
    return aim in {there, _stem(there)} or _stem(aim) == _stem(there) or aim == _folder(there)


def _stem(path: Path) -> Path:
    for ending in sorted(ENDINGS, key=len, reverse=True):
        if path.name.endswith(ending):
            return path.with_name(path.name.removesuffix(ending))
    return path


def _folder(path: Path) -> Path | None:
    return path.parent if _stem(path).name == "index" else None
