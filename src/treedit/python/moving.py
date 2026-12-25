"""Moving a function, a class, a variable or a method, with the imports that have to follow."""

import ast
from collections.abc import Mapping, Sequence

from treedit.kind import Kind
from treedit.moving import Moved, plainly
from treedit.python import safety
from treedit.python.imports import dropped, nearest, needed, unused, with_imports
from treedit.python.module import Module, new_packages
from treedit.python.modules import no_circle
from treedit.python.repointing import repointed, starred
from treedit.text import Edges, Part, Refused


def moved(home: Kind, part: Part, there: Kind, into: Part, others: Sequence[Kind]) -> Moved:
    """Move a part to the end of a file or of a class.

    The other file gets the imports the code needs. When a name of the top level stays one, this
    file imports it back where it still uses it, and the others import it from its new place.
    """
    _may_move(home, part, there, into)
    old, new = Module(home), Module(there)
    node = old.statement_at(part.start)
    _keeps_private(home, part, into, node)
    if home is there:
        texts = plainly(home, part, there, into)
        return Moved(texts, _of_a_method(part, there, into, texts, (home, *others)))
    if not old.name or not new.name or old.name == new.name:
        raise Refused("both files need a path with another module name")
    safety.known_by_one_name(old)
    docs = [home, there, *others]
    if fresh := there.path is not None and not there.path.exists() and not there.text:
        safety.not_in_package(docs, there.path)
    done = _between(home, part, there, into, others)
    notes = [*done.notes]
    if len(part.path) == 1:
        now = [done.texts.get(doc, doc) for doc in docs if doc is not there]
        notes += safety.may_not_run(node, part.name, new, now)
    if fresh and there.path:
        notes += safety.library(new.name)
        beside = [folder / "__init__.py" for folder in new_packages(there.path)]
        done = done._replace(beside=beside)
    return done._replace(notes=notes)


def _may_move(home: Kind, part: Part, there: Kind, into: Part) -> None:
    if part.what not in ("function", "class", "variable"):
        raise Refused("only a function, a class or a variable can move")
    if len(part.path) > 1 and home is not there and not into.path:
        raise Refused(f"{home.called(part)} is in a class; say the class it goes to with --into")
    taken = [p for p in there.outline if p.path == (*into.path, part.name) and p is not part]
    if taken:
        raise Refused(f"{there.called(taken[0])} is there already")


def _between(home: Kind, part: Part, there: Kind, into: Part, others: Sequence[Kind]) -> Moved:
    """Move a part to another file, with what it needs."""
    old, new = Module(home), Module(there)
    place, top = (home.lead(part), part.end), len(part.path) == 1
    if top:
        safety.the_imports(old, part.name, old.names.module.made[part.name])
    safety.not_itself(old, place, new)
    imports, helpers = needed(old, place, {part.name}, new)
    used = [*helpers, *_bound(imports)]
    safety.one_origin(old, used, (there, *others))
    strings = {f"{old.name}.{name}": name for name in used}
    imports += safety.annotations(old, new, place)
    full = [f"{old.name}.{name}" for name in (*helpers, *([part.name] if top else []))]
    safety.not_set_elsewhere(full, (home, *others))
    if top and not into.path:
        done = _of_the_top(home, part, there, others, imports, helpers)
    else:
        ready = _ready(old, there, imports, helpers)
        texts = plainly(home, part, ready, ready.find(there.called(into)))
        done = Moved({home: texts[home], there: texts[ready]})
    no_circle([home, there, *others], done.texts, helpers)
    docs = (home, there, *others)
    notes = [*done.notes, *_of_a_method(part, there, into, done.texts, docs)]
    if left := sorted(unused(done.texts[home]) - unused(home)):
        notes.append(f"{old.called} no longer uses its import of {', '.join(left)}; take it out")
    if names := safety.of_the_file(old, place):
        notes.append(f"what moved uses {' and '.join(names)}, which mean another file now")
    now = [done.texts.get(doc, doc) for doc in (home, *others)]
    return done._replace(notes=[*notes, *safety.in_strings(now, strings)])


def _keeps_private(home: Kind, part: Part, into: Part, node: ast.stmt) -> None:
    """Refuse when the code has a name like `__v` and goes to another class."""
    names = safety.private(node)
    if names and part.path[:-1] != into.path:
        owner = f"the class {part.path[-2]}" if len(part.path) > 1 else "the class around them"
        raise Refused(f"{home.called(part)} uses {', '.join(names)}, that Python ties to {owner}")


def _bound(statements: Sequence[str]) -> list[str]:
    """Return the names that some `from` imports make."""
    nodes = (ast.parse(said).body[0] for said in statements)
    found = (one.names[0] for one in nodes if isinstance(one, ast.Import | ast.ImportFrom))
    return [one.asname or one.name for one in found if "." not in one.name]


def _of_the_top(
    home: Kind,
    part: Part,
    there: Kind,
    others: Sequence[Kind],
    imports: list[str],
    helpers: list[str],
) -> Moved:
    old, new, name = Module(home), Module(there), part.name
    before = f"{old.name}.{name}"
    safety.free(new, name, {before})
    safety.not_before(new, name)
    safety.not_mixed(old, name, [doc for doc in others if doc is not there])
    safety.not_hidden([doc for doc in (home, *others) if doc is not there], new, name)
    ready = _ready(old, there, imports, helpers, before)
    after = plainly(home, part, ready, ready.find(""))
    texts = {home: after[home], there: after[ready]}
    if _used_outside(old, part, name):
        back = [f"from {new.name} import {name}"]
        texts[home] = with_imports(texts[home], nearest(texts[home], back))
    for doc in others:
        changed = repointed(doc, before, new.name, (name,))
        if starred(changed, before) and not name.startswith("_"):
            changed = with_imports(changed, nearest(doc, [f"from {new.name} import {name}"]))
        if changed is not doc:
            texts[doc] = changed
    from_here = f"{new.name} now imports {', '.join(helpers)} from {old.name}"
    return Moved(texts, [from_here] if helpers else [], (before, f"{old.name}:{name}"))


def _ready(
    old: Module, there: Kind, imports: list[str], helpers: list[str], gone: str = ""
) -> Kind:
    """Return the other text with the imports that the code needs there."""
    name = Module(there).name
    if gone:
        _no_other_name(Module(there), gone)
        there = dropped(there, gone)  # it imported what it now holds
    wanted = [one for one in imports if not one.startswith(f"from {name} import ")]
    if helpers:
        wanted.append(f"from {old.name} import {', '.join(helpers)}")
    safety.arriving(Module(there), wanted)
    return with_imports(there, nearest(there, wanted))


def _no_other_name(module: Module, full: str) -> None:
    """Refuse when a file uses what will be its own as `module.name`, or by an `as` name."""
    for node, said, _ in module.dotted():
        other = module.source(node)
        if said == full and other != full.rpartition(".")[2]:
            raise Refused(f"{module.called} calls it {other}; import it there by its name first")


def _used_outside(module: Module, part: Part, name: str) -> bool:
    place: Edges = part.start, part.end
    nodes = [n for n in module.names.of(name) if isinstance(n, ast.expr | ast.arg)]
    uses = [module.place(node) for node in nodes]
    return any(not place[0] <= start < place[1] for start, _ in [*uses, *module.exported(name)])


def _of_a_method(
    part: Part,
    there: Kind,
    into: Part,
    texts: Mapping[Kind, Kind],
    docs: Sequence[Kind],
) -> list[str]:
    """Say where the name of a method is used on objects, which can be those of its old class."""
    if len(part.path) == 1:
        return []
    found = []
    for doc in dict.fromkeys(docs):
        module = Module(texts.get(doc, doc))
        own = (*into.path, part.name) if doc is there else ()
        itself = next(((p.start, p.end) for p in module.doc.outline if p.path == own), (0, 0))
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Attribute) and node.attr == part.name:
                end = module.place(node)[1]
                if not itself[0] <= end <= itself[1]:
                    found.append((module.called, module.doc.lines.number(end)))
    places = ", ".join(f"{name}:{line}" for name, line in dict.fromkeys(found))
    old = ".".join(part.path[:-1])
    return [f"look: .{part.name} is used at {places}; {old} has it no more"] if found else []
