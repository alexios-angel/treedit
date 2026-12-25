"""Refuse an edit that a kind itself finds wrong: what it cannot read, and what is there twice."""

from collections.abc import Iterator, Mapping
from pathlib import Path

from treedit.check import Check, Located
from treedit.kind import Kind
from treedit.text import Problem


class Syntax(Check):
    """What the kind of a file cannot read. Asked at every edit, so the edit can be named."""

    name = "syntax"
    each_edit = True

    def problems(self, files: Mapping[Path, Kind]) -> Iterator[Located]:
        """Give the errors that each file itself tells."""
        for path, doc in files.items():
            for problem in doc.errors():
                yield path, problem


class Duplicates(Check):
    """A key, a declaration or an id that is written twice where only one can count."""

    name = "duplicates"

    def problems(self, files: Mapping[Path, Kind]) -> Iterator[Located]:
        """Give each part with a name that an earlier part of its `unique` kind has."""
        for path, doc in files.items():
            seen = set()
            for part in doc.outline:
                if part.what in doc.unique:
                    if part.path in seen:
                        line = doc.lines.number(part.start)
                        yield path, Problem(line, f"{doc.called(part)} is written twice")
                    seen.add(part.path)
