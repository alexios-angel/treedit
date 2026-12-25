"""One Python file, read by Python itself: its statements, its names, and where they are."""

import ast
import builtins
import re
import sys
import warnings
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cached_property
from pathlib import Path
from typing import Generic, TypeVar, cast
from weakref import WeakKeyDictionary

from treedit.kind import Kind
from treedit.python.scopes import Binding, Names
from treedit.text import Edges, Edit, Refused

ImportNode = ast.Import | ast.ImportFrom
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class Imported:
    """How some files import each other, which tells the names of files in plain folders.

    A folder with an `__init__.py` is a package. For any other folder it depends on where Python
    starts to look: `lib/a.py` is `lib.a` for one program and `a` for another.
    """

    def __init__(self, docs: Iterable[Kind]) -> None:
        """Read the imports of all files, and find the files among them that they mean."""
        modules = {doc.path.resolve(): Module(doc) for doc in docs if doc.path}
        self.names: dict[Path, set[str]] = {}  # the names a file is imported by
        self.roots: set[Path] = set()  # the folders where these names start
        self._files: dict[str, list[tuple[Path, list[str]]]] = {}  # by the last word of the path
        for path in modules:
            whole = path.parent if path.stem == "__init__" else path.with_suffix("")
            parts = list(whole.parts)
            self._files.setdefault(parts[-1], []).append((path, parts))
        inside = set[Path]()
        for path, module in modules.items():
            for node in module.imports():
                if isinstance(node, ast.Import):
                    said = [alias.name for alias in node.names]
                elif node.level:  # `from .b import x`: at least this folder is a package
                    inside.add(path.parents[node.level])
                    continue
                else:
                    said = [node.module or "", *(f"{node.module}.{one.name}" for one in node.names)]
                for name in said:
                    self._add(name, path)
        known = self.roots
        known |= {one for one in inside if known.isdisjoint((one, *one.parents))}

    def _add(self, name: str, by: Path) -> None:
        words, found = name.split("."), {}
        for path, parts in self._files.get(words[-1], ()):
            if parts[-len(words) :] == words and len(words) > _packages(path)[1].count("."):
                found[Path(*parts[: -len(words)])] = path
        near = [root for root in found if root in by.parents]  # where the program itself is
        if words[0] in sys.stdlib_module_names and by.parent not in found:
            return
        root = max(near or found, key=lambda one: len(one.parts), default=None)
        if root and (near or len(found) == 1):
            self.roots.add(root)
            self.names.setdefault(found[root], set()).add(name)


IMPORTED: ContextVar[Imported | None] = ContextVar("imported", default=None)


@contextmanager
def together(docs: Iterable[Kind]) -> Generator[Imported]:
    """Let files have the names by which these files import each other, as long as this lasts."""
    token = IMPORTED.set(None)
    try:
        found = Imported(docs)
        IMPORTED.set(found)
        yield found
    finally:
        IMPORTED.reset(token)


def new_packages(path: Path) -> list[Path]:
    """Return the folders that have to be made for a file inside a package: packages as well."""
    missing = [folder for folder in path.parents if not folder.exists()]
    above = path.parents[len(missing)]
    return missing if (above / "__init__.py").is_file() else []


def _packages(path: Path) -> tuple[Path, str]:
    """Return the first folder above a file that is no package, and the name below that."""
    names = [] if path.stem == "__init__" else [path.stem]
    folder, new = path.parent, new_packages(path)
    if path.stem == "__init__":  # its folder is a package, even one that has to be made
        names, folder = [folder.name], folder.parent
    while folder in new or (folder / "__init__.py").is_file():
        names.insert(0, folder.name)
        folder = folder.parent
    return folder, ".".join(names)


def module_name(path: Path | None) -> str:
    """Return the name a file is imported by: the packages it is in, and its own name."""
    if path is None:
        return ""
    path = path.resolve()
    folder, name = _packages(path)
    imported = IMPORTED.get()
    if imported is None:
        return name
    if len(known := imported.names.get(path, ())) == 1:
        return next(iter(known))
    root = next((one for one in (folder, *folder.parents) if one in imported.roots), folder)
    return ".".join([*folder.relative_to(root).parts, name])


def meaning_it(docs: Iterable[Kind], name: str, home: Path | None) -> list[Kind]:
    """Return the files for which a module name means one file or folder, and no other of the name.

    Two programs side by side can each have a `tools.py`. Python takes the one nearest to the file
    that runs.
    """
    if home is None or not name:
        return list(docs)
    home = home.resolve()
    home = home.parent if home.stem == "__init__" else home
    found = []
    for doc in docs:
        above = doc.path.resolve().parents if doc.path else ()
        bases = (folder.joinpath(*name.split(".")) for folder in above)
        there = (one for base in bases for one in (base, base.with_name(f"{base.name}.py")))
        known = (one for one in there if one == home or _is_module(one, home.is_dir()))
        if next(known, home) == home:
            found.append(doc)
    return found


def _is_module(path: Path, plain: bool) -> bool:
    """Say whether an import finds something at a path; `plain` folders come after all else."""
    if path.is_dir():
        return plain or (path / "__init__.py").is_file()
    return path.suffix == ".py" and path.is_file()


Value = TypeVar("Value")
READ: WeakKeyDictionary[Kind, dict[object, object]] = WeakKeyDictionary()  # what is known of a text


class once(Generic[Value]):
    """A property of a module that is worked out once for its text, which never changes."""

    def __init__(self, make: Callable[["Module"], Value]) -> None:
        """Take the method that works it out."""
        self.make, self.__doc__ = make, make.__doc__

    def __get__(self, module: "Module", owner: type | None = None) -> Value:
        """Return what is known, also when another `Module` of the same text asked for it."""
        known = READ.setdefault(module.doc, {})
        if self not in known:
            known[self] = self.make(module)
        return cast("Value", known[self])


class Module:
    """A Python text with what the scope rules say about it."""

    def __init__(self, doc: Kind) -> None:
        """Read the text; refused when the Python that runs treedit cannot."""
        self.doc = doc
        self.tree  # noqa: B018 -- a text that cannot be read is refused at once

    @once
    def tree(self) -> ast.Module:
        """The text as Python reads it."""
        if "\r" in self.doc.text:
            why = "has a carriage return inside a line; treedit cannot place names"
            raise Refused(f"{self.called} {why}")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return ast.parse(self.doc.text)
        except (SyntaxError, ValueError) as error:
            line = getattr(error, "lineno", None) or 1
            said = getattr(error, "msg", str(error))
            raise Refused(f"this Python cannot read {self.called} (line {line}: {said})") from None

    @once
    def names(self) -> Names:
        """Which name is which."""
        return Names(self.tree)

    @cached_property
    def name(self) -> str:
        """The name this file is imported by."""
        return module_name(self.doc.path)

    @property
    def package(self) -> str:
        """The package that dots in this file's imports start from."""
        own = self.doc.path is not None and self.doc.path.stem == "__init__"
        return self.name if own else self.name.rpartition(".")[0]

    @once
    def parents(self) -> dict[ast.AST, ast.AST]:
        """What each node is in."""
        return {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}

    @once
    def _plain(self) -> bool:
        return self.doc.text.isascii()

    def at(self, line: int, column: int) -> int:
        """Return the place of a line and a column; Python counts columns in bytes."""
        start, end = self.doc.lines.span(line)
        if self._plain:
            return start + column
        return start + len(self.doc.text[start:end].encode()[:column].decode("utf-8", "ignore"))

    def statement_at(self, at: int) -> ast.stmt:
        """Return the outermost statement that starts at a place, or with a decorator there."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.stmt):
                first = min([node, *getattr(node, "decorator_list", ())], key=lambda n: n.lineno)
                start = self.place(first)[0]
                if start == at or (first is not node and self.doc.lines.start(start) <= at < start):
                    return node
        raise Refused(f"no statement starts on line {self.doc.lines.number(at)} of {self.called}")

    def place(self, node: ast.expr | ast.stmt | ast.alias | ast.arg) -> Edges:
        """Return where a node is in the text."""
        assert node.end_lineno is not None
        assert node.end_col_offset is not None
        start = self.at(node.lineno, node.col_offset)
        return start, self.at(node.end_lineno, node.end_col_offset)

    def source(self, node: ast.expr | ast.stmt | ast.alias) -> str:
        """Return the text of a node."""
        return self.doc.text[slice(*self.place(node))]

    # ---- imports ----
    @once
    def _imports(self) -> list[ImportNode]:
        found = (n for n in ast.walk(self.tree) if isinstance(n, ast.Import | ast.ImportFrom))
        return sorted(found, key=lambda node: (node.lineno, node.col_offset))

    def imports(self) -> Iterator[ImportNode]:
        """Give every import statement, at any depth, in the order they are written."""
        return iter(self._imports)

    def source_of(self, node: ast.ImportFrom) -> str:
        """Return the module a `from ... import` names, with its dots worked out."""
        if not node.level:
            return node.module or ""
        parts = self.package.split(".") if self.package else []
        parts = parts[: len(parts) - node.level + 1]
        return ".".join([*parts, *([node.module] if node.module else [])])

    def meaning(self, node: ImportNode, alias: ast.alias) -> str:
        """Return the full dotted name that an import binds."""
        if isinstance(node, ast.ImportFrom):
            return f"{self.source_of(node)}.{alias.name}"
        return alias.name if alias.asname else alias.name.partition(".")[0]

    def statement_of(self, alias: ast.AST) -> ImportNode:
        """Return the import statement an alias is in."""
        node = self.parents[alias]
        assert isinstance(node, ast.Import | ast.ImportFrom)
        return node

    def dotted(self) -> Iterator[tuple[ast.expr, str, ast.alias]]:
        """Give each use of something imported: the expression, its full name, and the import.

        `m.a.b` after `import m` is given as m, m.a and m.a.b.
        """
        for use in self.names.uses:
            if not isinstance(use.node, ast.Name) or not isinstance(use.node.ctx, ast.Load):
                continue
            for made in self.names.bindings(use):
                if isinstance(made, ast.alias) and made.name != "*":
                    node: ast.expr = use.node
                    said = self.meaning(self.statement_of(made), made)
                    yield node, said, made
                    while isinstance(above := self.parents.get(node), ast.Attribute):
                        node, said = above, f"{said}.{above.attr}"
                        yield node, said, made
                    break

    def uses_of(self, binding: Binding) -> list[ast.AST]:
        """Return the places that use the name which a node binds, without that node."""
        scope, name = self.names.made_by[binding]
        return self.names.of(name, scope)

    def takes(self, name: str, same: set[str]) -> bool:
        """Say whether the top level can have an import of this name, without a new meaning.

        It can when nothing here has the name, or only imports of what `same` says.
        """
        return self._only(self.names.module.made.get(name, []), same) and not self._bare(name)

    def takes_at(self, node: ast.expr, name: str, same: set[str]) -> bool:
        """Say the same of the place where an expression is."""
        while isinstance(node, ast.Attribute):
            node = node.value
        scope = next(use.scope for use in self.names.uses if use.node is node).holder(name)
        return self._only(scope.made[name] if scope else [], same) and not self._bare(name)

    def _only(self, made: Sequence[Binding], same: set[str]) -> bool:
        return all(
            isinstance(one, ast.alias) and self.meaning(self.statement_of(one), one) in same
            for one in made
        )

    def _bare(self, name: str) -> bool:
        """Say whether a name is used that nothing here makes, such as the built-in `open`."""
        return any(use.name == name and not use.scope.holder(name) for use in self.names.uses)

    def stars(self) -> list[ast.ImportFrom]:
        """Return each `from ... import *`."""
        found = (node for node in self.imports() if isinstance(node, ast.ImportFrom))
        return [node for node in found if node.names[0].name == "*"]

    def by_star(self, name: str) -> str:
        """Say which `import *` a name can come from that nothing here makes; "" when none."""
        if not self.stars() or hasattr(builtins, name) or not self._bare(name):
            return ""
        node = self.stars()[-1]
        return f"{name} can come from `{self.source(node)}` ({self.called}:{node.lineno})"

    @property
    def called(self) -> str:
        """What a message calls this file."""
        return self.doc.path.name if self.doc.path else "the text"

    # ---- edits of an import ----
    def without(self, alias: ast.alias) -> Edit:
        """Return the edit that takes one name out of its import, or the whole statement."""
        node = self.statement_of(alias)
        if len(node.names) == 1:
            return self.gone(node)
        at = node.names.index(alias)
        start, end = self.place(alias)
        if at + 1 < len(node.names):
            return Edit(start, self.place(node.names[at + 1])[0], "")
        return Edit(self.place(node.names[at - 1])[1], end, "")

    def gone(self, node: ast.stmt) -> Edit:
        """Return the edit that takes a statement out; `pass` stays when a block held only it."""
        start, end = self.place(node)
        above = self.parents[node]
        blocks = [getattr(above, field, None) for field in ("body", "orelse", "finalbody")]
        if [node] in blocks and not isinstance(above, ast.Module):
            return Edit(start, end, "pass")
        lines, text = self.doc.lines, self.doc.text
        if lines.leads(start) and not text[end : lines.end(end)].strip():
            return Edit(lines.start(start), min(lines.end(end) + 1, len(text)), "")
        after = re.compile(r"[ \t]*;[ \t]*").match(text, end)
        return Edit(start, after.end() if after else end, "")

    @once
    def everything(self) -> list[ast.stmt]:
        """The statements that give `__all__` a value."""
        found = []
        for node in self.tree.body:
            more = [getattr(node, "target", None)]
            targets = node.targets if isinstance(node, ast.Assign) else more
            if any(isinstance(one, ast.Name) and one.id == "__all__" for one in targets):
                found.append(node)
        return found

    def exported(self, name: str) -> list[Edges]:
        """Return where a name is written in `__all__`, without its quotes."""
        found = []
        for node in self.everything:
            for one in ast.walk(node):
                if isinstance(one, ast.Constant) and one.value == name:
                    start, end = self.place(one)
                    inner = self.doc.text.find(name, start, end)
                    if inner >= 0:
                        found.append((inner, inner + len(name)))
        return found


def relative(module: str, package: str, level: int) -> str:
    """Return a module as it stands after `from` in a package: with dots when `level` has some."""
    if not level or not package:
        return module
    here, there = package.split("."), module.split(".")
    if here[0] != there[0]:
        return module
    same = next((n for n, (a, b) in enumerate(zip(here, there, strict=False)) if a != b), None)
    same = min(len(here), len(there)) if same is None else same
    return "." * (len(here) - same + 1) + ".".join(there[same:])
