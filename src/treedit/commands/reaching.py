"""The commands that reach many places: sub, refs, rename, move."""

import re
from argparse import ArgumentParser, Namespace
from collections.abc import Iterable, Iterator
from pathlib import Path

from treedit.command import Change, Look, Row
from treedit.commands.look import TARGET
from treedit.commands.matching import matches, where
from treedit.commands.others import across, others, searched, still_written
from treedit.names import Names, uses
from treedit.project import Files
from treedit.text import Edit, Refused


class Sub(Change):
    """Replace what a regular expression finds; `search` with the same words shows it first."""

    name = "sub"
    example = "treedit sub src colour color --in comment"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the pattern, the new text and where to look."""
        parser.add_argument("pattern", metavar="PATTERN", help="a regular expression")
        parser.add_argument("repl", metavar="REPL", help=r"the new text; \1 is the first group")
        where(parser)

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Replace every match."""
        del text
        count = 0
        for file in files:
            try:
                found = [
                    Edit(match.start(), match.end(), match.expand(options.repl))
                    for match, _ in matches(file.now, options)
                ]
            except (re.error, IndexError) as error:
                raise Refused(f"{options.repl!r} cannot be the new text: {error}") from None
            count += len(found)
            if found:
                file.edit(found)
        yield f"{count} places changed"


class Refs(Look):
    """List every place where a name is made or used, by the rules of the language."""

    name = "refs"
    needs = Names
    example = "treedit refs src/build.py Build.run --across src tests"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the name and the other files."""
        parser.add_argument("target", metavar="NAME", help="a name that the file defines")
        across(parser)

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give each place."""
        home = files.one()
        beside = others(home, options)
        names = {id(file.now): file.name for file in (home, *beside)}
        for place in uses(home.now, options.target, [file.now for file in beside]):
            line = place.doc.lines.number(place.start)
            text = place.doc.lines.words(line).strip()
            yield {"file": names[id(place.doc)], "line": line, "text": text}


class Rename(Change):
    """Give a name another one, with everything that uses it."""

    name = "rename"
    needs = Names
    example = "treedit rename src/build.py Build.run start --across src tests"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the old name, the new name and the other files."""
        parser.add_argument("target", metavar="NAME", help="a name that the file defines")
        parser.add_argument("new_name", metavar="NEW", help="the new name")
        across(parser)

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Rename, and say where the old word still stands."""
        del text
        home = files.one()
        project = home.project
        beside = others(home, options)
        notes = project.rename(home, options.target, options.new_name, beside)
        word = re.findall(r"[\w$-]+", options.target)[-1]
        left = still_written(project, home, options, rf"(?<![\w$-]){re.escape(word)}(?![\w$-])")
        return [*notes, *left, *searched(home.name, options)]


class Move(Change):
    """Move a part to another file, which is made when it is not there.

    In Python the imports follow: what the part needs, and what others import.
    """

    name = "move"
    example = "treedit move src/build.py helper src/tools.py --across src"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target, where it goes, and the other files."""
        parser.add_argument("target", metavar="TARGET", help=TARGET)
        parser.add_argument("dest", metavar="DEST", type=Path, help="the file it goes to")
        parser.add_argument(
            "--into", default="", metavar="PART", help="a part of DEST to put it in"
        )
        across(parser)

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Move it, and tell what to look at."""
        del text
        home = files.having(options.target)
        project = home.project
        there = project.open(options.dest)
        beside = [file for file in others(home, options) if file is not there]
        moved = project.move(home, options.target, there, options.into, beside)
        notes = list(moved.notes)
        if moved.old_names:
            either = "|".join(map(re.escape, moved.old_names))
            notes += still_written(project, home, options, rf"(?<!\w)(?:{either})(?!\w)")
        if isinstance(there.now, Names) and there is not home:
            notes += searched(home.name, options)
        return notes
