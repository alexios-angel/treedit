"""The modules of a project: what changes when one gets another name, and imports in a circle."""

import ast
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from treedit.kind import Kind
from treedit.python.module import FUNCTIONS, Module, module_name, relative
from treedit.text import Edit, Refused

# Calls whose first text is the name of a module.
BY_TEXT = ("import_module", "__import__", "find_spec", "importorskip", "patch", "resolve_name")


def followed(doc: Kind, old: str, new: str, own: str) -> Kind:
    """Return a text that imports the module `old` by its new name.

    `own` is the name this file itself will have, which is another one when it moves along.
    """
    here = Module(doc)
    edits = [*_from(here, old, new, own), *_plain(here, old, new), *_named(here, old, new)]
    edits += [*_by_text(here, old, new)]
    return doc.edited(edits) if edits else doc


def _to(name: str, old: str, new: str) -> str:
    """Return a dotted name with the old module at its start replaced; others stay."""
    return new + name[len(old) :] if name == old or name.startswith(old + ".") else name


def _package(here: Module, own: str) -> str:
    init = here.doc.path is not None and here.doc.path.stem == "__init__"
    return own if init else own.rpartition(".")[0]


def _from(here: Module, old: str, new: str, own: str) -> Iterator[Edit]:
    """Mend `from old import x`, and dots that would mean another place."""
    for node in here.imports():
        if not isinstance(node, ast.ImportFrom):
            continue
        source = here.source_of(node)
        said = relative(_to(source, old, new), _package(here, own), node.level)
        written = "." * node.level + (node.module or "")
        if said != written:
            start = here.doc.text.index("from", here.place(node)[0]) + 4
            start += len(here.doc.text[start:]) - len(here.doc.text[start:].lstrip(" \t"))
            yield Edit(start, start + len(written), said)


def _plain(here: Module, old: str, new: str) -> Iterator[Edit]:
    """Mend `import old`, and `old.helper()` in the code below it."""
    first = new.partition(".")[0]
    taken = first != old.partition(".")[0] and not _only_imported(here, first)
    keep = taken and "." not in old  # `import new as old` leaves the code as it is
    for node in here.imports():
        for alias in node.names if isinstance(node, ast.Import) else ():
            if (name := _to(alias.name, old, new)) != alias.name:
                if taken and not alias.asname and not (keep and alias.name == old):
                    raise Refused(f"{first} is something else in {here.called}; rename that first")
                start = here.place(alias)[0]
                as_before = f" as {old}" if keep and not alias.asname else ""
                yield Edit(start, start + len(alias.name), name + as_before)
    for node, said, alias in here.dotted() if not keep else ():
        if said == old and isinstance(here.statement_of(alias), ast.Import) and not alias.asname:
            yield Edit(*here.place(node), new)


def _named(here: Module, old: str, new: str) -> Iterator[Edit]:
    """Mend `from package import old_module`, and the uses of that name."""
    above, _, last = old.rpartition(".")
    new_above, _, new_last = new.rpartition(".")
    for node in here.imports():
        if not isinstance(node, ast.ImportFrom) or not above or here.source_of(node) != above:
            continue
        for alias in node.names:
            if alias.name != last:
                continue
            taken = new_last != last and _written(here, new_last)
            local = alias.asname or (last if taken else new_last)
            said = new_last + (f" as {local}" if local != new_last else "")
            if new_above == above:
                yield Edit(*here.place(alias), said)
            else:
                yield here.without(alias)
                start = here.doc.lines.start(here.place(node)[0])
                pad = here.doc.lines.indent(start)
                line = f"from {new_above} import {said}" if new_above else f"import {said}"
                yield Edit(start, start, f"{pad}{line}\n")
            if local != (alias.asname or last):
                for use in here.uses_of(alias):
                    if isinstance(use, ast.Name):
                        yield Edit(*here.place(use), local)
                yield from (Edit(*place, local) for place in here.exported(last))


def _written(here: Module, name: str) -> bool:
    """Say whether a file has a name anywhere, so that an import of it could take its place."""
    made = {one for _, one in here.names.made_by.values()}
    return name in made or any(use.name == name for use in here.names.uses)


def _only_imported(here: Module, name: str) -> bool:
    """Say whether a name is nowhere in a file, or is always the module of that name."""
    made = [node for node, (_, one) in here.names.made_by.items() if one == name]
    plain = all(
        isinstance(node, ast.alias)
        and isinstance(statement := here.statement_of(node), ast.Import)
        and here.meaning(statement, node) == name
        for node in made
    )
    return plain and (bool(made) or not _written(here, name))


def _by_text(here: Module, old: str, new: str) -> Iterator[Edit]:
    """Mend `import_module("old")` and other calls that take a module by its name."""
    for node in ast.walk(here.tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        said = node.args[0]
        name = said.value if isinstance(said, ast.Constant) else None
        called = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if called not in BY_TEXT or not isinstance(name, str) or _to(name, old, new) == name:
            continue
        start = here.doc.text.find(old, *here.place(said))
        if start >= 0:
            yield Edit(start, start + len(old), new)


# ---- circles ----
def no_circle(
    before: Sequence[Kind], after: Mapping[Kind, Kind], helpers: Sequence[str] = ()
) -> None:
    """Refuse a change after which files import each other in a circle that was not there.

    Files that were not given are read from the disk, where the names of modules lead to them.
    """
    files = Modules([after.get(doc, doc) for doc in before])
    for doc in before:
        if after.get(doc, doc) is doc:
            continue
        module = Module(after[doc])
        for name in sorted(files.imported(module) - files.imported(Module(doc))):
            if way := files.way(name, module.name):
                hint = f". Move {', '.join(helpers)} first" if helpers else ""
                raise Refused(
                    f"files would import each other in a circle ({' -> '.join([module.name, *way])}"
                    f"), which cannot be loaded{hint}"
                )


class Modules:
    """The modules of a project by name: the texts that are given, and the rest from the disk."""

    def __init__(self, docs: Sequence[Kind]) -> None:
        self.kind = type(docs[0])
        self.known: dict[str, Module | None] = {Module(doc).name: Module(doc) for doc in docs}
        paths = [doc.path for doc in docs if doc.path]
        self.roots = dict.fromkeys(_root(path) for path in paths)

    def get(self, name: str) -> Module | None:
        """Return a module of the project; None for one that is installed or cannot be read."""
        if name not in self.known:
            self.known[name] = self._read(name)
        return self.known[name]

    def has(self, module: Module, name: str, seen: tuple[str, ...] = ()) -> bool:
        """Say whether a module makes a name that is not one of its own modules."""
        own = f"{module.name}.{name}"
        for one in module.names.module.made.get(name, []):
            if not isinstance(one, ast.alias):
                return True
            if module.meaning(module.statement_of(one), one) != own:
                return True
        sources = [module.source_of(node) for node in module.stars()]
        found = (self.get(one) for one in sources if one not in seen and not name.startswith("_"))
        return any(one and self.has(one, name, (*seen, module.name)) for one in found)

    def _read(self, name: str) -> Module | None:
        for root in self.roots:
            base = root.joinpath(*name.split("."))
            for path in (base / "__init__.py", base.with_name(f"{base.name}.py")):
                if path.is_file():
                    try:
                        text = path.read_bytes().decode(self.kind.encoding(path.read_bytes()))
                        return Module(self.kind(text.replace("\r\n", "\n"), path))
                    except (Refused, OSError, UnicodeDecodeError):
                        return None
        return None

    def imported(self, module: Module) -> set[str]:
        """Return the modules of the project that have to run before this one has."""
        found: set[str] = set()
        for node in _when_loaded(module.tree.body):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found |= self._with_above(module, alias.name)
                continue
            source = module.source_of(node)
            found |= self._with_above(module, source)
            inner = [f"{source}.{alias.name}" for alias in node.names]
            found |= {name for name in inner if self.get(name)}
            if not all(map(self.get, inner)):
                found.add(source)  # also a package it is in: that is not complete yet
        return {name for name in found if self.get(name)}

    @staticmethod
    def _with_above(module: Module, name: str) -> set[str]:
        parts = name.split(".")
        every = {".".join(parts[: n + 1]) for n in range(len(parts))}
        return {one for one in every if not f"{module.name}.".startswith(f"{one}.")}

    def way(self, start: str, end: str) -> list[str]:
        """Return the modules from one to another along the imports; none when there is no way."""
        came: dict[str, str] = {start: ""}
        for name in (waiting := [start]):  # it grows while it is walked
            if name == end:
                way = [name]
                while came[way[0]]:
                    way.insert(0, came[way[0]])
                return way
            module = self.get(name)
            for one in sorted(self.imported(module)) if module else ():
                if one not in came:
                    came[one] = name
                    waiting.append(one)
        return []


def _root(path: Path) -> Path:
    """Return the folder that the name of a file starts from."""
    name = module_name(path)
    depth = name.count(".") + (path.stem == "__init__")
    return path.resolve().parents[depth]


def _when_loaded(body: Iterable[ast.AST]) -> Iterator[ast.Import | ast.ImportFrom]:
    """Give the imports that run when a file is loaded: not those in functions or for types only."""
    for node in body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node
        elif isinstance(node, ast.If) and "TYPE_CHECKING" in ast.dump(node.test):
            yield from _when_loaded(node.orelse)
        elif not isinstance(node, FUNCTIONS):
            yield from _when_loaded(ast.iter_child_nodes(node))
