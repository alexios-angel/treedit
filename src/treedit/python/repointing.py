"""Making every use of one full name a use of another, however a file imports it."""

import ast
from collections.abc import Iterator

from treedit.kind import Kind
from treedit.python.imports import dropped, nearest, with_imports
from treedit.python.module import ImportNode, Module
from treedit.text import Edit, Refused


def repointed(doc: Kind, old: str, module: str, names: tuple[str, ...]) -> Kind:
    """Return a text that uses `module` and the `names` in it where it used the full name `old`.

    `from old_module import name` keeps that form and its `as`; `old_module.name` becomes the new
    module's full name with an `import` of it. An old import that nothing uses any more goes.
    """
    here = Module(doc)
    edits: list[Edit] = []
    wanted: list[tuple[ImportNode, str]] = []  # an import to add, and the one it stands in for
    stale: set[str] = set()
    same = {old, f"{module}.{names[0]}"}  # what may have the new name in the file already
    for node, alias in _uses(here, old):
        statement = here.statement_of(alias)
        full = here.meaning(statement, alias)
        stale.add(alias.name if isinstance(statement, ast.Import) else full)
        local = alias.asname if alias.asname and full == old else names[0]
        by_name = isinstance(statement, ast.ImportFrom) and (
            full == old or here.takes_at(node, local, same)
        )
        if by_name:
            said = names[0] + (f" as {local}" if local != names[0] else "")
            wanted.append((statement, f"from {module} import {said}"))
        else:
            local = module.partition(".")[0]
            wanted.append((statement, f"import {module}"))
        if not here.takes_at(node, local, same if by_name else {local}):
            raise Refused(f"{local} is something else in {_name(here)}; rename that first")
        new = [local, *names[1:]] if by_name else [module, *names]
        edits.append(Edit(*here.place(node), ".".join(new)))
    for statement, alias in _bare(here, old):  # imported and maybe not used, as in __init__.py
        if not here.uses_of(alias):
            said = names[0] + (f" as {alias.asname}" if alias.asname else "")
            wanted.append((statement, f"from {module} import {said}"))
            stale.add(old)
    if not wanted:
        return doc
    edits += [Edit(*place, names[0]) for place in _exports(here, old)]
    top = [said for statement, said in wanted if statement in here.tree.body]
    inner = dict.fromkeys(one for one in wanted if one[0] not in here.tree.body)
    edits += [_beside(here, statement, *nearest(doc, [said])) for statement, said in inner]
    new = doc.edited(edits)
    for meaning in sorted(stale):
        new = dropped(new, meaning, unused=meaning != old)
    return with_imports(new, nearest(doc, dict.fromkeys(top)))


def _beside(here: Module, statement: ImportNode, said: str) -> Edit:
    """Return the edit that adds an import after one inside a function, where it has to stay."""
    start, end = here.place(statement)
    lines = here.doc.lines
    return Edit(end, end, f"\n{lines.indent(start)}{said}" if lines.leads(start) else f"; {said}")


def lengthened(doc: Kind, old: str, more: str) -> Kind:
    """Return a text with something added to each use of a full name: `.Sub` for mod.Class.Sub."""
    here = Module(doc)
    places = [here.place(node)[1] for node, _ in _uses(here, old)]
    return doc.edited([Edit(at, at, more) for at in places]) if places else doc


def starred(doc: Kind, old: str) -> bool:
    """Say whether a text uses a name that it can only have from `from module import *`."""
    here = Module(doc)
    module, _, name = old.rpartition(".")
    stars = [
        here.source_of(node)
        for node in here.imports()
        if isinstance(node, ast.ImportFrom) and node.names[0].name == "*"
    ]
    if module not in stars:
        return False
    return any(use.name == name and not use.scope.holder(name) for use in here.names.uses)


def _uses(here: Module, old: str) -> Iterator[tuple[ast.expr, ast.alias]]:
    return ((node, alias) for node, said, alias in here.dotted() if said == old)


def _bare(here: Module, old: str) -> Iterator[tuple[ast.ImportFrom, ast.alias]]:
    for node in here.imports():
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if here.meaning(node, alias) == old:
                    yield node, alias


def _exports(here: Module, old: str) -> list[tuple[int, int]]:
    """Return the entries of `__all__` for a name that is imported without `as`."""
    if not any(alias.asname is None for _, alias in _bare(here, old)):
        return []
    return here.exported(old.rpartition(".")[2])


def _name(here: Module) -> str:
    return here.doc.path.name if here.doc.path else "the text"
