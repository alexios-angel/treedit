"""The other files that a name can reach: `--across`."""

import re
from argparse import ArgumentParser, Namespace

from treedit.kind import Kind
from treedit.names import Names, uses
from treedit.project import File, Project
from treedit.text import Refused


def across(parser: ArgumentParser) -> None:
    """Add the option that names the other files."""
    parser.add_argument(
        "--across",
        nargs="+",
        default=[],
        metavar="PATH",
        help="other files and folders where it can be used",
    )


def others(home: File, options: Namespace) -> list[File]:
    """Return the files of `--across`."""
    return [file for file in home.project.files(*options.across) if file is not home]


def searched(home: str, options: Namespace) -> list[str]:
    """Say that only one file was looked at when no others were given."""
    return [] if options.across else [f"only {home} was searched; give the others with --across"]


def still_written(project: Project, home: File, options: Namespace, pattern: str) -> list[str]:
    """Return where a pattern still stands in the files that were given, of any kind, as a note."""
    texts = {home.name: home.text} | dict(sorted(project.texts(*options.across)))
    found = [
        (match[0], f"{name}:{text.count(chr(10), 0, match.start()) + 1}")
        for name, text in texts.items()
        for match in re.finditer(pattern, text)
    ]
    if not found:
        return []
    word, places = found[0][0], list(dict.fromkeys(place for _, place in found))
    return [f"{word} is still written at {', '.join(places)}; look whether it is meant"]


def still_used(file: File, options: Namespace) -> list[str]:
    """Return the places outside a part where its name is used."""
    doc: Kind = file.now
    part = doc.find(options.target)
    if not isinstance(doc, Names) or not part.path or part.what == "lines":
        return []
    beside = others(file, options)
    names = {id(one.now): one.name for one in (file, *beside)}
    try:
        places = uses(doc, doc.called(part), [one.now for one in beside])
    except Refused:  # a part whose name cannot be followed
        return []
    outside = [p for p in places if p.doc is not doc or not part.start <= p.start < part.end]
    found = [f"{names[id(p.doc)]}:{p.doc.lines.number(p.start)}" for p in outside]
    return list(dict.fromkeys(found))
