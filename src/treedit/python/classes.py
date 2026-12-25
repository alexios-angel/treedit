"""The classes a class comes from and those that come from it: what a rename in one can meet."""

import ast
import builtins
from collections.abc import Iterator, Mapping, Sequence
from functools import cached_property
from typing import NamedTuple

from treedit.python.module import FUNCTIONS, Module
from treedit.python.safety import not_mixed, origins
from treedit.text import Refused

EMPTY = ("object", "abc.ABC", "typing.Generic", "typing.Protocol")  # they bring no names


class Member(NamedTuple):
    """A name that a class has: the class, and where the name is written."""

    owner: str
    module: Module
    node: ast.expr | ast.stmt

    @property
    def place(self) -> str:
        """The file and the line."""
        return f"{self.module.called}:{getattr(self.node, 'lineno', 1)}"


class Classes:
    """The classes of some modules, by their full names."""

    def __init__(self, modules: Sequence[Module]) -> None:
        """Take the modules."""
        self.modules = {module.name: module for module in modules}
        self.found: dict[str, tuple[Module, ast.ClassDef]] = {}
        for module in modules:
            self._add(module, module.name, module.tree)

    def _add(self, module: Module, path: str, node: ast.AST) -> None:
        for one in ast.iter_child_nodes(node):
            name = path
            if isinstance(one, ast.ClassDef):
                name = f"{path}.{one.name}"
                self.found[name] = module, one
            elif isinstance(one, FUNCTIONS):
                name = f"{path}.{getattr(one, 'name', '')}"
            self._add(module, name, one)

    @cached_property
    def bases(self) -> Mapping[str, list[str]]:
        """The full names of what each class comes from, as far as they can be told."""
        said = {node: name for m in self.modules.values() for node, name, _ in m.dotted()}
        out: dict[str, list[str]] = {}
        for name, (module, node) in self.found.items():
            out[name] = []
            for base in node.bases:
                while isinstance(base, ast.Subscript):  # Generic[T]
                    base = base.value
                full = said.get(base) or module.source(base)
                name_of = base.id if isinstance(base, ast.Name) else ""
                made = module.names.module.made.get(name_of, [])
                here = made and all(isinstance(one, ast.ClassDef) for one in made)
                found = origins(module, name_of, self.modules) if name_of and not here else set()
                if len(found) > 1:  # it can be any of them
                    out[name] += sorted(found)
                    continue
                if found and not made:  # by `import *`
                    full = found.pop()
                own = f"{module.name}.{full}"
                out[name].append(own if own in self.found else self._real(full))
        return out

    def _real(self, full: str) -> str:
        """Follow a name through the files that import it only to pass it on."""
        for _ in range(9):
            source, _, name = full.rpartition(".")
            module = self.modules.get(source)
            made = module.names.module.made.get(name, []) if module else []
            if full in self.found or not module or not made or not isinstance(made[0], ast.alias):
                break
            full = module.meaning(module.statement_of(made[0]), made[0])
        return full

    def family(self, name: str, word: str) -> tuple[set[str], set[str]]:
        """Return the classes whose `word` is one with that of a class, and all they meet in."""
        one, met = {name}, set()
        while True:
            below = {c for c in self.found if one & self.above(c)} | one
            met = set().union(*(self.above(c) for c in below))
            more = {c for c in met if c in self.found and self.member(c, word)} | {name}
            if more <= one:
                return one, met
            one |= more

    def above(self, name: str) -> set[str]:
        """Return a class with everything it comes from."""
        seen, waiting = set(), [name]
        while waiting:
            if (one := waiting.pop()) not in seen:
                seen.add(one)
                waiting += self.bases.get(one, [])
        return seen

    def member(self, name: str, word: str) -> Member | None:
        """Return where a class of these files makes a name; None when it does not."""
        module, node = self.found[name]
        found = (one for made, one in _made(node) if made == word)
        one = next(found, None)
        return Member(node.name, module, one) if one else None


def _made(node: ast.ClassDef) -> Iterator[tuple[str, ast.expr | ast.stmt]]:
    """Give the names that a class body makes, and those its methods set on `self`."""
    waiting: list[ast.AST] = list(node.body)
    while waiting:
        one = waiting.pop(0)
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield one.name, one
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            arguments = [*one.args.posonlyargs, *one.args.args]
            own = arguments[0].arg if arguments else ""
            stored = (n for n in ast.walk(one) if isinstance(n, ast.Attribute))
            for inner in stored:
                target = inner.value if isinstance(inner.ctx, ast.Store) else None
                if isinstance(target, ast.Name) and target.id == own:
                    yield inner.attr, inner
        elif isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store):
            yield one.id, one
        elif not isinstance(one, ast.ClassDef | ast.Lambda):
            waiting += ast.iter_child_nodes(one)


def by_super(
    modules: Sequence[Module], owner: str, word: str
) -> Iterator[tuple[Module, ast.Attribute]]:
    """Give each `super().word` that means a member of a class, or of one of its family."""
    classes = Classes(modules)
    full = f"{modules[0].name}.{owner}"
    one = classes.family(full, word)[0] if full in classes.found else set()
    for name, (module, node) in classes.found.items():
        if one.isdisjoint(classes.above(name)):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Attribute) and inner.attr == word:
                call = inner.value.func if isinstance(inner.value, ast.Call) else None
                if isinstance(call, ast.Name) and call.id == "super":
                    yield module, inner


def renamed(
    modules: Sequence[Module], owner: str, old: str, new: str
) -> tuple[list[Member], list[str]]:
    """Return what a rename in a class meets: the same member of other classes, and notes.

    Refused when a class of the family has the new name.
    """
    classes = Classes(modules)
    full = f"{modules[0].name}.{owner}"
    if full not in classes.found:
        return [], []
    one, met = classes.family(full, old)
    notes: list[str] = []
    for name in sorted(met):
        if name in classes.found:
            if there := classes.member(name, new):
                raise Refused(f"{new} is taken by the class {there.owner} ({there.place})")
        elif name in EMPTY:
            continue
        elif isinstance(known := getattr(builtins, name, None), type):
            for word in (old, new):
                if hasattr(known, word):
                    raise Refused(f"{word} is a name of the built-in class {name}")
        else:
            below = sorted(c for c in classes.found if name in classes.bases[c])
            owners = ", ".join(classes.found[c][1].name for c in below)
            notes.append(
                f"{owners} comes from {name}, which is not in the files given; look whether that "
                f"has {old} or {new}"
            )
    for name in sorted(c for c in classes.found if one & classes.above(c)):
        module, _ = classes.found[name]
        top = name.removeprefix(f"{module.name}.").partition(".")[0]
        docs = [there.doc for there in classes.modules.values() if there is not module]
        not_mixed(module, top, docs, word=old)
    same = [classes.member(name, old) for name in sorted(one - {full})]
    return [member for member in same if member], notes
