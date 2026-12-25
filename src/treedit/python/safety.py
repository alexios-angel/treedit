"""What has to be true before a Python part moves, so that it means the same in its new place."""

import ast
import builtins
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from treedit.kind import Kind
from treedit.python.module import FUNCTIONS, IMPORTED, Module, module_name
from treedit.python.modules import Modules
from treedit.python.scopes import Binding
from treedit.text import Edges, Refused

OF_THE_FILE = ("__file__", "__name__", "__package__", "__path__", "__spec__")


def _line(node: ast.AST) -> int:
    return getattr(node, "lineno", 1)


def the_imports(module: Module, name: str, made: Sequence[Binding]) -> list[ast.alias]:
    """Return the imports that a name of the top level comes from; none when it is made here.

    That is more than one for `import os` with `import os.path`. Refused when it depends on what
    happens when the file runs: another file would not see it.
    """
    one = made[0]
    lines = ", ".join(str(_line(each)) for each in made)
    found = [each for each in made if isinstance(each, ast.alias)]
    plain = [n for n in found if isinstance(module.statement_of(n), ast.Import) and not n.asname]
    if len(made) > 1 and len(plain) < len(made):
        raise Refused(
            f"{name} is given a value more than once in {module.called} (lines {lines}); after "
            "the move the two files would not see the same one"
            + ("; import it there by hand first" if found else "")
        )
    if found:
        if any(module.statement_of(each) not in module.tree.body for each in found):
            raise Refused(
                f"{name} is imported inside a block (line {lines}), such as `if TYPE_CHECKING:` "
                "or `try:`; import it there by hand first"
            )
        return found
    above: ast.AST | None = one
    while above := module.parents.get(above):
        if isinstance(above, FUNCTIONS):
            raise Refused(f"{name} is given a value inside a function (line {lines}), by `global`")
    return []


def not_set_elsewhere(full: Iterable[str], docs: Iterable[Kind]) -> None:
    """Refuse when a file sets a name of another one, as `app.size = 5` does."""
    wanted = set(full)
    for doc in docs:
        module = Module(doc)
        for node, said, _ in module.dotted():
            if said in wanted and isinstance(getattr(node, "ctx", None), ast.Store | ast.Del):
                raise Refused(
                    f"{module.called} gives {said} another value (line {_line(node)}); "
                    "after the move not every file would see it"
                )


def known_by_one_name(module: Module) -> None:
    """Refuse when files import this one by two names: for Python these are two modules."""
    imported, path = IMPORTED.get(), module.doc.path
    names = sorted(imported.names.get(path.resolve(), ())) if imported and path else []
    if len(names) > 1:
        raise Refused(f"{module.called} is imported by two names: {' and '.join(names)}")


def arriving(there: Module, statements: Iterable[str]) -> None:
    """Refuse imports whose names are something else in the file they would go to."""
    for said in statements:
        node = ast.parse(said).body[0]
        assert isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names:
            bound = alias.asname or alias.name.partition(".")[0]
            full = alias.name if alias.asname else bound
            if isinstance(node, ast.ImportFrom):
                full = f"{node.module}.{alias.name}"
            free(there, bound, {full})


def free(there: Module, name: str, same: set[str]) -> None:
    """Refuse a name for the top level of a file where it is something else."""
    if not there.takes(name, same):
        if star := there.by_star(name):
            raise Refused(f"{star}; import it there by its name first")
        raise Refused(f"{name} is something else in {there.called}; rename that first")


def annotations(old: Module, there: Module, place: Edges) -> list[str]:
    """Return the `from __future__` import that keeps the annotations of a moved part unread."""
    said = "from __future__ import annotations"
    lazy, too = (
        any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in one.tree.body)
        for one in (old, there)
    )
    notes = (
        note
        for node in ast.walk(old.tree)
        for note in (getattr(node, "annotation", None), getattr(node, "returns", None))
        if isinstance(note, ast.expr)
    )
    if not lazy or too or not any(place[0] <= old.place(note)[0] < place[1] for note in notes):
        return []
    if there.tree.body:
        raise Refused(
            f"{old.called} starts with `{said}` and {there.called} does not, so the annotations "
            "of this part would be read there; add that import first"
        )
    return [said]


def not_itself(old: Module, place: Edges, there: Module) -> None:
    """Refuse code that needs its new file by its full name while that file is still loading."""
    for node, said, _ in old.dotted():
        here = place[0] <= old.place(node)[0] < place[1]
        if said == there.name and here and not _when_called(old, node):
            raise Refused(
                f"line {_line(node)} of {old.called} uses {said} by its full name, and in "
                f"{there.called} that is not ready when it runs; import what it needs by name first"
            )


def not_before(there: Module, name: str) -> None:
    """Refuse a new place at the end of a file that needs the name earlier, while it loads.

    pyflakes tells this too, but not when the file has an `import *`.
    """
    for node in there.names.of(name) if there.stars() else ():
        if not _when_called(there, node):
            raise Refused(
                f"{there.called} needs {name} on line {_line(node)} already, and the part would go "
                "to its end"
            )


def _when_called(module: Module, node: ast.AST) -> bool:
    """Say whether code is in the body of a function, which runs later than the file."""
    while above := module.parents.get(node):
        body = getattr(above, "body", ()) if isinstance(above, FUNCTIONS) else ()
        if node is body or (isinstance(body, list) and node in body):
            return True
        node = above
    return False


def of_the_file(module: Module, place: Edges | None = None) -> list[str]:
    """Return the names in use that say which file this is, such as `__file__`."""
    found = set()
    for use in module.names.uses:
        if use.name in OF_THE_FILE and isinstance(use.node, ast.Name):
            above = module.parents.get(use.node)
            if isinstance(above, ast.Compare) and "__main__" in ast.dump(above):
                continue  # `if __name__ == "__main__":` works in any file
            at = module.place(use.node)[0]
            if place is None or place[0] <= at < place[1]:
                found.add(use.name)
    return sorted(found)


def private(node: ast.AST) -> list[str]:
    """Return the names in some code, such as `__v`, that Python ties to the class around it."""
    found, waiting = set[str](), [node]
    while waiting:
        one = waiting.pop()
        name = getattr(one, "attr", getattr(one, "id", getattr(one, "name", "")))
        if isinstance(name, str) and name.startswith("__") and not name.endswith("__"):
            found.add(name)
        waiting += [n for n in ast.iter_child_nodes(one) if not isinstance(n, ast.ClassDef)]
    return sorted(found)


# ---- names that hide each other ----
def starring(modules: Sequence[Module], source: str) -> Iterator[tuple[Module, ast.ImportFrom]]:
    """Give each file that has everything of a module by `import *`, also through another file."""
    sources = [source]
    for one in sources:  # it grows when a file passes the names on
        for module in modules:
            for node in module.stars():
                if module.source_of(node) == one:
                    yield module, node
                    if module.name not in sources:
                        sources.append(module.name)


def not_hidden(docs: Sequence[Kind], source: Module, name: str, old: str = "") -> None:
    """Refuse a new name in a module when a file that has `import *` from it has another such name.

    `old` is the name that it had until now.
    """
    if name.startswith("_") or (source.everything and not source.exported(old or name)):
        return
    same = {f"{source.name}.{name}"}
    modules = [Module(doc) for doc in docs]
    for module, node in starring(modules, source.name):
        said = f"`{module.source(node)}`"
        if not module.takes(name, same):
            raise Refused(f"{name} is something else in {module.called}, which has {said}")
        sources = {module.source_of(other) for other in module.stars() if other is not node}
        for there in modules:
            if there.name in sources - {source.name} and name in there.names.module.made:
                raise Refused(f"{module.called} has {name} from {there.called} by `import *`")


def origins(module: Module, name: str, docs: Mapping[str, Module], *seen: Module) -> set[str]:
    """Return the full names of all that a name at the top of a file can come from.

    `docs` are the files by name. The files in `seen` are not looked into: they make the name.
    """
    found = set[str]()

    def at(source: str, word: str) -> set[str]:
        there = docs.get(source)
        if there is None or there in seen:
            return {f"{source}.{word}"} if there and word in there.names.module.made else set()
        return origins(there, word, docs, *seen, module)

    for one in module.names.module.made.get(name, []):
        if not isinstance(one, ast.alias):
            found.add(f"{module.name}.{name}")
            continue
        node = module.statement_of(one)
        real = at(module.source_of(node), one.name) if isinstance(node, ast.ImportFrom) else set()
        found |= real or {module.meaning(node, one)}
    for node in module.stars():
        source = docs.get(module.source_of(node))
        if source and (source.exported(name) or not (source.everything or name.startswith("_"))):
            found |= at(source.name, name)
    return found


def mixed(home: Module, name: str, docs: Sequence[Kind]) -> dict[Module, bool]:
    """Return the files where a name is that of a file and something else too.

    With each goes whether an import brings it by its name, so that `as` can keep it there.
    """
    modules = {module.name: module for module in (home, *map(Module, docs))}
    full, found = f"{home.name}.{name}", dict[Module, bool]()
    able = {one.doc for one, alias in importing(home, name, docs) if not alias.asname}
    for module in modules.values():
        every = origins(module, name, modules, home)
        if module is not home and full in every and every != {full}:
            found[module] = module.doc in able
    return found


def importing(home: Module, name: str, docs: Iterable[Kind]) -> Iterator[tuple[Module, ast.alias]]:
    """Give each `from ... import` of a name of a file, also through another file."""
    full = f"{home.name}.{name}"
    modules = {module.name: module for module in (home, *map(Module, docs))}
    for module in modules.values():
        for node in [one for one in module.imports() if isinstance(one, ast.ImportFrom)]:
            source = modules.get(module.source_of(node))
            found = [one for one in node.names if one.name == name] if source else []
            if source and found and origins(source, name, modules, home) == {full}:
                yield from ((module, one) for one in found)


def not_mixed(
    home: Module, name: str, docs: Sequence[Kind], *, able: bool = False, word: str = ""
) -> None:
    """Refuse when a file can have a name from this one and from elsewhere.

    `able` says that an import which brings it by its name is no trouble. With `word` only the files
    count that have this word.
    """
    for module, by_name in mixed(home, name, docs).items():
        if word in module.doc.text and not (able and by_name):
            raise _unsure(name, module)


def one_origin(module: Module, names: Iterable[str], docs: Iterable[Kind]) -> None:
    """Refuse names of a file that an `import *` in it can hide."""
    modules = {one.name: one for one in (module, *map(Module, docs))}
    for name in names if module.stars() else ():
        if len(origins(module, name, modules)) > 1:
            raise _unsure(name, module)


def _unsure(name: str, module: Module) -> Refused:
    return Refused(
        f"{name} can come from more than one place in {module.called}; import it there by its "
        "name, once"
    )


def not_in_package(docs: Sequence[Kind], path: Path | None) -> None:
    """Refuse a new module whose name its package uses for something else."""
    name = module_name(path)
    package, _, word = name.rpartition(".")
    modules = Modules(docs)
    if package and (init := modules.get(package)) and modules.has(init, word):
        raise Refused(f"the package {package} has a {word} already, in {init.called}")


def not_a_module(docs: Sequence[Kind], module: Module, name: str) -> None:
    """Refuse a new name at the top of a package that one of its modules has."""
    path = module.doc.path
    if path and path.stem == "__init__" and Modules(docs).get(f"{module.name}.{name}"):
        raise Refused(f"{name} is also a module of the package {module.name}")


def library(name: str) -> list[str]:
    """Return a note when a new module has the name of one that Python brings."""
    if name not in sys.stdlib_module_names:
        return []
    return [f"{name} is also a module of Python itself, and {name}.py can hide it"]


def in_strings(docs: Iterable[Kind], names: Mapping[str, str]) -> Iterator[str]:
    """Say where a text names something that the code which moved now has from its new file."""
    for doc in docs:
        module = Module(doc)
        for node in ast.walk(module.tree):
            said = node.value if isinstance(node, ast.Constant) else None
            if isinstance(said, str) and said in names:
                yield (
                    f"{module.called}:{_line(node)} says {said!r}, and what moved has its own "
                    f"{names[said]} now"
                )


def may_not_run(node: ast.AST, name: str, there: Module, docs: Iterable[Kind]) -> list[str]:
    """Return a note for code that does something when it is loaded, in a file nobody loads."""
    bases = [one for one in getattr(node, "bases", ()) if ast.unparse(one) not in vars(builtins)]
    what = f"the decorator of {name} may never run" if getattr(node, "decorator_list", ()) else ""
    if not what and (bases or getattr(node, "keywords", ())):
        what = f"the base class of {name} may never know of it"
    if not what or any(_imports(Module(doc), there.name) for doc in docs):
        return []
    return [f"nothing imports {there.called}, so {what}"]


def _imports(module: Module, name: str) -> bool:
    for node in module.imports():
        if isinstance(node, ast.Import):
            found = {alias.name for alias in node.names}
        else:
            found = {module.source_of(node), *(module.meaning(node, one) for one in node.names)}
        if any(f"{one}.".startswith(f"{name}.") for one in found):
            return True
    return False
