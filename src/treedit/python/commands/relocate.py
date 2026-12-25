"""Another path for a Python module or package, with every import of it."""

import ast
import re
from argparse import ArgumentParser, Namespace
from collections.abc import Iterable, Iterator
from pathlib import Path

from treedit.command import Change
from treedit.commands.others import across, searched, still_written
from treedit.disk import real, shown
from treedit.kind import Kind
from treedit.project import File, Files, Project
from treedit.python.kind import Python
from treedit.python.module import Module, meaning_it, module_name, new_packages, together
from treedit.python.modules import followed
from treedit.python.safety import (
    known_by_one_name,
    library,
    not_hidden,
    not_in_package,
    of_the_file,
)
from treedit.text import Refused


class Relocate(Change):
    """Rename or move a Python file, or a folder of them, and mend what imports it.

    The files move on disk. FILES is the file or folder, --across names the files that import it.
    """

    name = "relocate"
    needs = Python
    example = "treedit relocate src/app/core.py src/app/engine.py --across src tests"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the new path and the other files."""
        parser.add_argument("dest", metavar="DEST", type=Path, help="the new path, or a folder")
        across(parser)

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Mend the imports, and move when the project is saved."""
        del text
        project, source = files.project, real(options.files)
        if Path(options.files).is_symlink():
            raise Refused(f"{options.files} is a link; name what it leads to: {shown(source)}")
        dest = _destination(project, source, options.dest)
        inner = list(files)
        if not inner:
            raise Refused(f"{options.files} has no Python file in it; use mv")
        project.settled(*inner)
        beside = list(project.files(*options.across, needs=Python))
        docs = [file.now for file in dict.fromkeys((*inner, *beside))]
        made, count = new_packages(dest), 0
        with together(docs):
            old, new = _names(source, dest)
            for file in inner:
                known_by_one_name(Module(file.now))
            not_in_package(docs, dest)
            meant = meaning_it(docs, old, source)
            _not_hidden(meant, old, new)
            for file in dict.fromkeys((*inner, *beside)):
                if file.now not in meant:
                    continue
                own = module_name(file.path)
                becomes = new + own[len(old) :] if old and file in inner else own
                changed = followed(file.now, old, new, becomes) if old else file.now
                if changed is not file.now:
                    file.become(changed)
                    count += file not in inner
        project.relocate(source, dest)
        for folder in made:
            project.keep(project.open(folder / "__init__.py"))
            yield f"{shown(folder)} is new in a package, so it gets an __init__.py"
        yield f"{old or shown(source)} is now {new or shown(dest)}; {count} other files changed"
        if old != new:
            yield from still_written(project, inner[0], options, _still(old))
        yield from _of_the_files(inner)
        yield from library(new) if old != new else ()
        yield from searched(shown(source), options)


def _destination(project: Project, source: Path, dest: Path) -> Path:
    there = real(dest / source.name if dest.is_dir() else dest)
    if project.exists(there):
        raise Refused(f"{shown(there)} is there already")
    if source in there.parents:
        raise Refused(f"{shown(source)} cannot go into itself")
    if source.is_file() and there.suffix != source.suffix:
        raise Refused(f"{shown(there)} has to end in {source.suffix}")
    return there


def _names(source: Path, dest: Path) -> tuple[str, str]:
    """Return the import name before and after; nothing for a folder that nobody imports from."""
    if source.is_file():
        return module_name(source), module_name(dest)
    if (source / "__init__.py").is_file():
        old = module_name(source / "__init__.py")
    else:
        old = module_name(source / "any.py").rpartition(".")[0]
    return old, module_name(dest / "__init__.py") if old else ""


def _not_hidden(docs: list[Kind], old: str, new: str) -> None:
    """Refuse a new last word that an `import *` of a file with `from package import old` hides."""
    package, _, word = old.rpartition(".")
    for module in map(Module, docs) if package else ():
        nodes = [node for node in module.imports() if isinstance(node, ast.ImportFrom)]
        found = [(node, alias) for node in nodes for alias in node.names if not alias.asname]
        if any(module.meaning(node, alias) == old for node, alias in found):
            not_hidden(docs, module, new.rpartition(".")[2], word)


def _still(old: str) -> str:
    """Return a pattern for the name of a module in any text, or its path.

    A name without a dot can be any word, so there it counts only before a dot or a colon, or
    alone in quotes.
    """
    word, path = re.escape(old), re.escape(old.replace(".", "/"))
    if "." in old:
        return rf"(?<!\w){word}(?!\w)|(?<!\w){path}(?=\.py\b)"
    return rf"(?<![\w.]){word}(?=[.:]\w)|(?<=[\"']){word}(?=[\"'])"


def _of_the_files(files: Iterable[File]) -> Iterator[str]:
    """Say which files use what is another thing in their new place, such as `__file__`."""
    found = {file.name: of_the_file(Module(file.now)) for file in files}
    using = [name for name, names in found.items() if names]
    if using:
        names = " and ".join(sorted({one for names in found.values() for one in names}))
        use = "use" if len(using) > 1 else "uses"
        yield f"{', '.join(using)} {use} {names}, which mean another file now"
