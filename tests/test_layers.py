"""A module imports only from the layers below its own, as docs/architecture.md says."""

import ast
import re
from graphlib import TopologicalSorter

from conftest import DOCS

SOURCE = DOCS.parent / "src" / "treedit"


def layers():
    """Read the table of the layers: the number of each module or folder."""
    table = (
        (DOCS / "architecture.md").read_text("utf-8").split("## The layers")[1].split("\n## ")[0]
    )
    found = {}
    for number, names in re.findall(r"^\| (\d+) \| ([^|]*) \|", table, re.M):
        found |= {name.strip("/"): int(number) for name in re.findall(r"`([^`]+)`", names)}
    return found


def layer(module, known):
    """Return the layer of a module such as python/commands/relocate."""
    while module not in known and "/" in module:
        module = module.rpartition("/")[0]
    return known[module]


def imports():
    """Give each module of treedit with one that it imports."""
    for path in SOURCE.rglob("*.py"):
        name = path.relative_to(SOURCE).with_suffix("").as_posix()
        if name.startswith("__") or path.name == "__init__.py":
            continue
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("treedit"):
                inner = (node.module or "").removeprefix("treedit").strip(".").replace(".", "/")
                folder = (SOURCE / inner).is_dir()  # `from treedit.python import names`
                for target in [f"{inner}/{a.name}".strip("/") for a in node.names]:
                    yield name, target if folder else inner


def test_imports_go_down():
    known, wrong = layers(), []
    for name, target in imports():
        ours, theirs = layer(name, known), layer(target, known)
        same = name.rpartition("/")[0] == target.rpartition("/")[0]
        if theirs > ours or (theirs == ours and not same):
            wrong.append(f"{name} ({ours}) imports {target} ({theirs})")
    assert not wrong


def test_no_module_is_too_long():
    long = {
        p.name: n
        for p in SOURCE.rglob("*.py")
        if (n := len(p.read_text("utf-8").splitlines())) > 400
    }
    assert not long


def test_nothing_imports_in_a_circle():
    needs = {}
    for name, target in imports():
        needs.setdefault(name, set()).add(target)
    assert len(needs) > 40
    TopologicalSorter(needs).prepare()  # raises for a circle
