"""The imports of a Python file: adding one, dropping one, and what some code needs."""

import ast
import re
from collections.abc import Iterable, Sequence

from treedit.kind import Kind
from treedit.python.module import ImportNode, Module, relative
from treedit.python.safety import the_imports
from treedit.text import Edges, Edit, Refused


def add_import(doc: Kind, statement: str) -> list[Edit]:
    """Return the edits that add an import; none when the file has it.

    A name goes into a `from` import of the same module that is there; else a line is added after
    the last import at the top, or below the docstring.
    """
    module, wanted = Module(doc), _read(statement)
    missing = [alias for alias in wanted.names if not _there(module, wanted, alias)]
    if not missing:
        return []
    said = ", ".join(_written(alias) for alias in missing)
    top = [node for node in module.tree.body if isinstance(node, ast.Import | ast.ImportFrom)]
    if isinstance(wanted, ast.ImportFrom):
        alike = (n for n in top if isinstance(n, ast.ImportFrom) and _same_module(n, wanted))
        for node in alike:
            if "*" not in (node.names[-1].name, wanted.names[0].name):
                at = module.place(node.names[-1])[1]
                return [Edit(at, at, f", {said}")]
        line = f"from {'.' * wanted.level}{wanted.module or ''} import {said}"
    else:
        line = f"import {said}"
    return [_new_line(module, top, line)]


def with_imports(doc: Kind, statements: Iterable[str]) -> Kind:
    """Return a text that has all of some imports."""
    for statement in statements:
        doc = doc.edited(add_import(doc, statement))
    return doc


def _read(statement: str) -> ImportNode:
    try:
        body = ast.parse(statement.strip()).body
    except SyntaxError:
        body = []
    if len(body) != 1 or not isinstance(body[0], ast.Import | ast.ImportFrom):
        raise Refused(f"{statement!r} is not one Python import")
    return body[0]


def _written(alias: ast.alias) -> str:
    return alias.name + (f" as {alias.asname}" if alias.asname else "")


def _same_module(one: ast.ImportFrom, other: ast.ImportFrom) -> bool:
    return (one.module, one.level) == (other.module, other.level)


def _there(module: Module, wanted: ImportNode, alias: ast.alias) -> bool:
    for node in module.tree.body:
        if type(node) is not type(wanted) or not isinstance(node, ast.Import | ast.ImportFrom):
            continue
        same = isinstance(wanted, ast.Import) or (
            isinstance(node, ast.ImportFrom) and _same_module(node, wanted)
        )
        if same and any(_written(one) == _written(alias) for one in node.names):
            return True
    return False


def _new_line(module: Module, top: Sequence[ImportNode], line: str) -> Edit:
    doc = module.doc
    future = [one for one in top if isinstance(one, ast.ImportFrom) and one.module == "__future__"]
    if line.startswith("from __future__ "):
        top = future
    if top:
        at = doc.lines.end(module.place(top[-1])[1])
        return Edit(at, at, "\n" + line)
    first = module.tree.body[0] if module.tree.body else None
    if first and ast.get_docstring(module.tree) is not None:
        at = doc.lines.end(module.place(first)[1])
        more = "\n" if doc.text[at:].strip() and not doc.text[at:].startswith("\n\n") else ""
        return Edit(at, at, f"\n\n{line}{more}")
    at = 0
    for start, words in doc.rows():  # below `#!`, the encoding and a licence
        if not words.startswith("#"):
            break
        at = min(start + len(words) + 1, len(doc.text))
    before = "\n" if at and not doc.text[:at].endswith("\n") else ""
    after = "\n" * (2 if doc.text[at:].strip() else 1)
    return Edit(at, at, before + line + (after if not doc.text[at:].startswith("\n") else "\n"))


def needed(
    module: Module, place: Edges, own: Iterable[str], there: Module
) -> tuple[list[str], list[str]]:
    """Return what the code at a place uses from the rest of its file.

    First the imports it needs, as statements with full module names, then the other names of the
    file's top level, without `own`, which go along with it. What the file `there` imports by the
    same name from the same module already is not needed.
    """
    start, end = place
    top, imports, helpers = module.names.module, set(), set()
    for use in module.names.uses:
        at = module.place(use.node)[0] if isinstance(use.node, ast.expr | ast.arg) else -1
        if not start <= at < end:
            continue
        if not use.scope.holder(use.name) and (star := module.by_star(use.name)):
            raise Refused(f"{star}; import it there by its name first")
        if use.scope.holder(use.name) is not top:
            continue
        if use.name in own or _by_hand(module, there, use.name):
            continue
        if found := the_imports(module, use.name, top.made[use.name]):
            for alias in _meant(module, use.node, found):
                imports.add(statement(module, module.statement_of(alias), alias))
        else:
            helpers.add(use.name)
    plain_first = sorted(imports, key=lambda said: (not said.startswith("import "), said))
    return plain_first, sorted(helpers)


def _by_hand(module: Module, there: Module, name: str) -> bool:
    """Say whether another file has an import that this file has only in a block, or with a value.

    Somebody put it there, because it cannot be copied.
    """
    here, other = (one.names.module.made.get(name, []) for one in (module, there))
    found = [one for one in here if isinstance(one, ast.alias)]
    in_block = any(module.statement_of(one) not in module.tree.body for one in found)
    full = {module.meaning(module.statement_of(one), one) for one in found}
    return in_block and bool(other) and there.takes(name, full)


def _meant(module: Module, node: ast.AST, found: list[ast.alias]) -> list[ast.alias]:
    """Return which imports of one package, such as `os` and `os.path`, a use of its name needs."""
    said = getattr(node, "id", "")
    while said and isinstance(node := module.parents[node], ast.Attribute):
        said += f".{node.attr}"
    fits = [one for one in found if f"{said}.".startswith(f"{one.name}.")]
    return [max(fits, key=lambda one: len(one.name))] if fits and "." in said else found


def statement(module: Module, node: ImportNode, alias: ast.alias) -> str:
    """Return the import of one name as a statement with the full name of the module."""
    if isinstance(node, ast.Import):
        return f"import {_written(alias)}"
    return f"from {module.source_of(node) or '.'} import {_written(alias)}"


def nearest(doc: Kind, statements: Iterable[str]) -> list[str]:
    """Write imports the way a file does: with dots when it uses dots for its own package."""
    module = Module(doc)
    dots = any(isinstance(node, ast.ImportFrom) and node.level for node in module.imports())
    out = []
    for said in statements:
        found = re.fullmatch(r"from (\S+) import (.*)", said)
        if found and dots:
            said = f"from {relative(found[1], module.package, 1)} import {found[2]}"
        out.append(said)
    return out


def dropped(doc: Kind, meaning: str, *, unused: bool = False) -> Kind:
    """Return a text without the imports of a full name such as `pkg.mod.helper`.

    With `unused` only those go that nothing in the text uses.
    """
    while True:
        module = Module(doc)
        for node in module.imports():
            for alias in node.names:
                full = alias.name if isinstance(node, ast.Import) else module.meaning(node, alias)
                if full != meaning or (unused and _in_use(module, alias)):
                    continue
                doc = doc.edited([module.without(alias)])
                break
            else:
                continue
            break
        else:
            return doc


def unused(doc: Kind) -> set[str]:
    """Return the names that imports at the top of a file bring and nothing in it uses."""
    module, found = Module(doc), set[str]()
    for node in module.tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            if isinstance(node, ast.ImportFrom) and (
                node.module == "__future__" or node.names[0].name == "*"
            ):
                continue
            free = [one for one in node.names if not _in_use(module, one)]
            found |= {one.asname or one.name.partition(".")[0] for one in free}
    return found


def _in_use(module: Module, alias: ast.alias) -> bool:
    bound = alias.asname or alias.name.partition(".")[0]
    return bool(module.uses_of(alias) or module.exported(bound))
