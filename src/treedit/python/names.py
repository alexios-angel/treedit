"""Where a Python name is used, by rope: through imports, objects, `self` and keyword arguments."""

import ast
import io
import keyword
import os
import re
import tempfile
import tokenize
import warnings
from collections.abc import Collection, Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from treedit.kind import Kind
from treedit.names import Place
from treedit.python import safety
from treedit.python.classes import Member, by_super, renamed
from treedit.python.module import Module
from treedit.text import Edges, Refused, broken

PRINTED = re.compile(r"\{[^{}]*?(?<![=!<>])=\s*(?:![rsa])?(?::[^{}]*)?\}")  # {name=} and {name=:3}
BY_NAME = ("getattr", "hasattr", "setattr", "delattr", "attrgetter", "methodcaller")


def places(home: Kind, name: str, others: Sequence[Kind]) -> Iterator[Place]:
    """Give each place where a name of a file is made or used, and its entry in `__all__`."""
    module = Module(home)
    for doc in others:
        Module(doc)  # rope passes over what it cannot read and says nothing
    made = module.names.module.made.get(name, [])
    if any(isinstance(one, ast.alias) for one in made):
        yield from _imported(module, name)
        yield from _passed_on(module, name, [Module(doc) for doc in others])
        return
    if "." not in name and (star := module.by_star(name)) and not made:
        raise Refused(f"{star}; start from the file that makes it")
    word, top, modules = name.rpartition(".")[2], "." not in name, [Module(doc) for doc in others]
    stars = dict(_by_star(module, name, others)) if top else {}
    found = [one for one in _placed(module, name, others) if stars.get(one, True)]
    found += [one for one, ours in stars.items() if ours]
    yield from found
    if not top:  # rope passes over `super().name`
        for one, node in by_super([module, *modules], name.rpartition(".")[0], word):
            end = one.place(node)[1]
            yield Place(one.doc, end - len(word), end)
    for doc in {place.doc for place in found}:
        yield from _setters(Module(doc), word, {p.start for p in found if p.doc is doc})
    for one in _handing_on(module, name, others) if top else ():
        for start, end in one.exported(word):
            yield Place(one.doc, start, end)


def _placed(home: Module, name: str, others: Sequence[Kind]) -> Iterator[Place]:
    """Give the places that rope finds, without those of another thing that has the name.

    A file that has the name from elsewhere too keeps it: there only the import changes.
    """
    word, top = name.rpartition(".")[2], "." not in name
    found = _by_rope(home.doc, name, tuple(others))
    both = safety.mixed(home, name, others) if top else {}
    kept = {one.doc for one, able in both.items() if able}
    theirs = {f"{one.name}.{name}" for one in both if one.doc in kept}
    brought = list(safety.importing(home, name, others)) if top else []
    whole = [home] if top else []  # rope misses the last word of `x = x` in a class
    for one, alias in brought:
        start, _ = one.place(alias)
        keeps = one.doc in kept and not alias.asname
        yield Place(one.doc, start, start + len(word), after=f" as {word}" if keeps else "")
        whole += [one] if not alias.asname and not keeps else []
    for one in whole:
        nodes = [node for node in one.names.of(name) if isinstance(node, ast.Name)]
        yield from (Place(one.doc, *one.place(node)) for node in nodes)
        yield from _made(one, name)  # or in `class size`, when that has a `size` too
    for doc in {doc for doc, *_ in found}:
        module = Module(doc)
        hidden = _of_lambdas(module, word)
        hidden += [module.place(node) for node, said, _ in module.dotted() if said in theirs]
        if top:  # for rope, two imports `as x` are both the first one
            hidden += _of_others(module, word, [alias for one, alias in brought if one.doc is doc])
        for start, end in [(start, end) for there, start, end in found if there is doc]:
            other = doc in kept and doc.text[start - 1] != "."
            if not other and not any(at <= start < to for at, to in hidden):
                yield Place(doc, start, end)


def _of_others(module: Module, word: str, ours: Collection[ast.alias]) -> Iterator[Edges]:
    """Give the places where another thing of the same name is imported."""
    for node in module.imports():
        for alias in node.names if isinstance(node, ast.ImportFrom) else ():
            if alias.name == word and all(alias is not one for one in ours):
                yield module.place(alias)


def _of_lambdas(module: Module, word: str) -> list[Edges]:
    """Return where a word is an argument of a `lambda`; rope takes it for the name outside."""
    found = []
    for use in module.names.uses:
        scope = use.scope.holder(word) if use.name == word else None
        made = module.parents.get(scope.made[word][0]) if scope else None
        if made and isinstance(module.parents.get(made), ast.Lambda):
            found.append(module.place(cast("ast.Name | ast.arg", use.node)))
    return found


def _by_star(home: Module, name: str, others: Sequence[Kind]) -> Iterator[tuple[Place, bool]]:
    """Give the bare uses of a name in files that can have it by `import *` alone.

    With each goes whether it is that of the file. Rope takes no note of `__all__`.
    """
    modules = {module.name: module for module in (home, *map(Module, others))}
    for module in modules.values():
        if name in module.names.module.made or not module.stars():
            continue
        ours = f"{home.name}.{name}" in safety.origins(module, name, modules, home)
        for node, said, scope in module.names.uses:
            if said == name and isinstance(node, ast.Name) and not scope.holder(name):
                yield Place(module.doc, *module.place(node)), ours


def _handing_on(home: Module, name: str, others: Sequence[Kind]) -> list[Module]:
    """Return the modules where a name at the top is the one of a file, so also in `__all__`."""
    found, modules = [home], [Module(doc) for doc in others]
    for source in found:  # it grows when a file passes the name on
        for module in modules:
            made = module.names.module.made.get(name, [])
            full = f"{source.name}.{name}"
            here = any(isinstance(one, ast.alias) and not one.asname for one in made) and all(
                isinstance(one, ast.alias) and module.meaning(module.statement_of(one), one) == full
                for one in made
            )
            star = not made and any(module.source_of(n) == source.name for n in module.stars())
            if (here or star) and all(module.doc is not one.doc for one in found):
                found.append(module)
    return found


@lru_cache(maxsize=1)  # a rename asks for the same places more than once
def _by_rope(home: Kind, name: str, others: tuple[Kind, ...]) -> set[tuple[Kind, int, int]]:
    """Return where rope finds a name: the files, and the places in them."""
    from rope.contrib.findit import find_occurrences  # it takes a quarter of a second to load

    found = set[tuple[Kind, int, int]]()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # rope tells itself off
        with _mirror([home, *others]) as (project, there):
            word = name.rpartition(".")[2]
            wide = [home, *(doc for doc in others if word in doc.text)]
            wide = [home] if _in_function(home, name) else wide
            doc = home
            try:
                at = _made_at(project.get_pymodule(there[home]), home, name)
                for doc in wide:  # one at a time, so that the one it fails in can be named
                    only = [there[doc]]
                    same = find_occurrences(
                        project, there[home], at, resources=only, in_hierarchy=True
                    )
                    found |= {(doc, *one.region) for one in same}
            except Refused:
                raise
            except Exception as error:  # rope has errors of its own, and bugs
                raise _lost(name, doc, error) from error
    return found


def _lost(name: str, doc: Kind, error: Exception) -> Refused:
    where = doc.path.name if doc.path else "the text"
    return Refused(f"rope cannot follow {name} in {where}: {broken(error)}")


def _setters(module: Module, word: str, found: Collection[int]) -> Iterator[Place]:
    """Give the name in `@size.setter` above each part of a property whose `def` was found."""
    for node in ast.walk(module.tree):
        if not isinstance(node, ast.FunctionDef) or node.name != word:
            continue
        start, end = module.place(node)
        for one in node.decorator_list if any(start <= at < end for at in found) else ():
            above = one.value if isinstance(one, ast.Attribute) else None
            if isinstance(above, ast.Name) and above.id == word:
                yield Place(module.doc, *module.place(above))


def _imported(module: Module, name: str) -> Iterator[Place]:
    """Give the places of a name that an import brings. Where it comes from it stays the same."""
    doc = module.doc
    for one in module.names.module.made[name]:
        if isinstance(one, ast.alias):
            start, end = module.place(one)
            if one.asname:
                yield Place(doc, end - len(name), end)
            else:
                yield Place(doc, start, start + len(name), f"{name} as ")
    yield from _made(module, name)  # `def` in an `except ImportError:`
    yield from _used(module, name, module.names.of(name))


def _made(module: Module, name: str) -> Iterator[Place]:
    """Give the places of a name in each `def` or `class` at the top that makes it."""
    word = re.compile(rf"(?:async\s+def|def|class)\s+({name})\b")
    for one in module.names.module.made.get(name, []):
        is_def = isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        if is_def and (found := word.match(module.doc.text, module.place(one)[0])):
            yield Place(module.doc, *found.span(1))


def _used(module: Module, name: str, nodes: Iterable[ast.AST]) -> Iterator[Place]:
    """Give the places of some nodes that use a name, and its entries in `__all__`."""
    doc = module.doc
    for node in nodes:
        if isinstance(node, ast.Name):
            yield Place(doc, *module.place(node))
        elif isinstance(node, ast.Constant):  # an annotation in quotes
            start, end = module.place(node)
            for word in re.finditer(rf"\b{name}\b", doc.text[start:end]):
                yield Place(doc, start + word.start(), start + word.end())
    for place in module.exported(name):
        yield Place(doc, *place)


def _passed_on(home: Module, name: str, others: Sequence[Module]) -> Iterator[Place]:
    """Give the places in files that import a name from a file which only imported it itself."""
    sources = [home]
    for source in sources:  # it grows when a file passes the name on once more
        full = f"{source.name}.{name}"
        for module in others:
            for node, said, _ in module.dotted():
                if said == full and isinstance(node, ast.Attribute):
                    end = module.place(node)[1]
                    yield Place(module.doc, end - len(name), end)
            for statement in module.imports():
                for alias in statement.names if isinstance(statement, ast.ImportFrom) else ():
                    if module.meaning(statement, alias) != full:
                        continue
                    start = module.place(alias)[0]
                    yield Place(module.doc, start, start + len(name))
                    if not alias.asname:
                        yield from _used(module, name, module.uses_of(alias))
                        if module not in sources:
                            sources.append(module)


# ---- what a rename cannot see ----
def doubts(home: Kind, name: str, new: str, others: Sequence[Kind]) -> Iterator[str]:
    """Give what a person should look at after a rename; refused when a class has the new name."""
    path, _, old = name.rpartition(".")
    if not new.isidentifier() or keyword.iskeyword(new):
        raise Refused(f"{new!r} is not a name that Python can have")
    docs = (home, *others)
    found = {(place.doc, place.start) for place in places(home, name, others)}
    if path:
        same, notes = renamed([Module(doc) for doc in docs], path, old, new)
        for member in same:
            if not _reached(member, found):
                raise Refused(
                    f"{old} is also set in the class {member.owner} ({member.place}), and a "
                    "rename cannot follow both"
                )
        yield from notes
        safety.not_mixed(Module(home), path.partition(".")[0], others, word=old)
    else:
        home_module = Module(home)
        safety.not_mixed(home_module, old, others, able=True)
        safety.not_hidden(others, home_module, new, old)
        for module in _handing_on(home_module, old, others):
            safety.not_a_module(docs, module, new)
    for doc in docs:
        yield from _asked(Module(doc), new)
        yield from _printed(Module(doc), old, {at for there, at in found if there is doc})
        if path and old.startswith("__") and not old.endswith("__"):
            for match in re.finditer(rf"\b_\w+?{old}\b", doc.text):
                yield f"{match[0]} is still written at {_at(doc, match.start())}"


def _reached(member: Member, found: Collection[tuple[Kind, int]]) -> bool:
    start, end = member.module.place(member.node)
    return any(doc is member.module.doc and start <= at < end for doc, at in found)


def _asked(module: Module, new: str) -> Iterator[str]:
    """Say where a new name is asked for in quotes already, as `getattr(a, "size", 0)` does."""
    for node in ast.walk(module.tree) if new in module.doc.text else ():
        if isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            words = [one.value for one in node.args if isinstance(one, ast.Constant)]
            if called in BY_NAME and new in words:
                at = _at(module.doc, module.place(node)[0])
                yield f"{at} asks for {new!r} with {called}; look whether it finds this one now"


def _printed(module: Module, name: str, found: Collection[int]) -> Iterator[str]:
    """Say where an f-string has `{name=}` around one of the places."""
    for node in ast.walk(module.tree) if found else ():
        if isinstance(node, ast.JoinedStr):
            first, last = module.place(node)
            for match in PRINTED.finditer(module.doc.text, first, last):
                start, end = match.span()
                if re.search(rf"\b{name}\b", match[0]) and any(start <= at < end for at in found):
                    yield f"{_at(module.doc, start)} prints the name itself, as {match[0]}"


def _at(doc: Kind, place: int) -> str:
    return f"{doc.path.name if doc.path else 'the text'}:{doc.lines.number(place)}"


@contextmanager
def _mirror(docs: Sequence[Kind]) -> Generator[tuple[Any, Mapping[Kind, Any]]]:
    """Write the texts as they are now to a folder of their own, and open it with rope.

    So edits that are not saved count, no settings of rope in the project are run, and nothing is
    written beside the files.
    """
    from rope.base import libutils
    from rope.base.project import Project

    paths = {doc: doc.path.resolve() for doc in docs if doc.path}
    root = Path(os.path.commonpath([path.parent for path in paths.values()])) if paths else None
    while root and (root / "__init__.py").is_file():  # a package is imported from above it
        root = root.parent
    with tempfile.TemporaryDirectory() as folder:
        there = {}
        for doc in docs:
            inner = paths[doc].relative_to(root) if root and doc in paths else Path("module.py")
            there[doc] = Path(folder, inner)
            there[doc].parent.mkdir(parents=True, exist_ok=True)
            raw = doc.text.encode("utf-8", "replace")
            there[doc].write_bytes(doc.text.encode(doc.encoding(raw), "replace"))
            for above in inner.parents:  # a folder is a package there when it is one here
                mark = Path(folder, above, "__init__.py")
                if root and (root / above / "__init__.py").is_file() and not mark.exists():
                    mark.touch()
        project = Project(folder, ropefolder=None, ignore_syntax_errors=True)
        try:
            yield (
                project,
                {doc: libutils.path_to_resource(project, str(path)) for doc, path in there.items()},
            )
        finally:
            project.close()


def _made_at(module: Any, home: Kind, name: str) -> int:
    """Return a place where the name itself is written."""
    from rope.base import evaluate
    from rope.refactor.occurrences import same_pyname

    *path, word = name.split(".")
    scope = module.get_scope()
    for part in path:
        inner = (one for one in scope.get_scopes() if one.pyobject.get_name() == part)
        scope = next(inner, None)
        if scope is None:
            raise Refused(f"no function or class is called {'.'.join(path)}")
    is_class = scope.get_kind() == "Class"
    known = scope.pyobject.get_attributes() if is_class else scope.get_names()
    if word not in known:
        where = f"in {'.'.join(path)}" if path else "at the top of the file"
        raise Refused(f"{word!r} is not a name {where}")

    for token in tokenize.generate_tokens(io.StringIO(home.text).readline):
        line, column = token.start
        if token.string != word or not scope.get_start() <= line <= scope.get_end():
            continue
        at = home.lines.starts[line - 1] + column
        if same_pyname(known[word], evaluate.eval_location(module, at)):
            return at
    raise Refused(f"rope does not find where {name} is written")


def _in_function(home: Kind, name: str) -> bool:
    """Say whether a name is a local of a function or method, which no other file can use."""
    part = next((p for p in home.outline if home.called(p) == name.rpartition(".")[0]), None)
    if part is None or part.what != "function":
        return False
    return not _is_parameter(home, part.path, name.rpartition(".")[2])


def _is_parameter(home: Kind, path: tuple[str, ...], word: str) -> bool:
    for node in ast.walk(Module(home).tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == path[-1]:
            a = node.args
            if any(arg.arg == word for arg in (*a.posonlyargs, *a.args, *a.kwonlyargs)):
                return True
    return False
