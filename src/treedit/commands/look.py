"""The commands that show: outline, show, search, tree, xpath."""

from argparse import ArgumentParser, Namespace
from collections.abc import Iterable, Iterator

from treedit.command import Look, Row
from treedit.commands.matching import matches, where
from treedit.picture import Found
from treedit.project import Files

TARGET = "a name, a line, some lines (10-20), or an XPath"


class Outline(Look):
    """List the parts of a file: what a target can name."""

    name = "outline"
    example = "treedit outline src"

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give every part."""
        del options
        for file in files:
            doc = file.now
            for part in doc.outline:
                yield {
                    "file": file.name,
                    "name": doc.called(part),
                    "kind": part.what,
                    "first": doc.lines.number(part.start),
                    "last": doc.lines.number(part.end),
                    "about": part.about,
                }

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give one line for each part, under the name of its file."""
        file = None
        for row in rows:
            if row["file"] != file:
                file = row["file"]
                yield str(file)
            at = f"{row['first']:5}-{row['last']:<5}"
            yield f"{at} {row['kind']:10} {row['name']}  {row['about']}".rstrip()


class Show(Look):
    """Print one part with its line numbers."""

    name = "show"
    example = "treedit show src/build.py Build.run"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target."""
        parser.add_argument("target", metavar="TARGET", nargs="?", default="", help=TARGET)

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give the one part."""
        file = files.having(options.target)
        doc = file.now
        part = doc.find(options.target)
        start = doc.lines.start(part.start) if doc.lines.leads(part.start) else part.start
        yield {
            "file": file.name,
            "name": doc.called(part),
            "first": doc.lines.number(part.start),
            "last": doc.lines.number(part.end),
            "source": file.text[start : part.end],
        }

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give the lines of the part with their numbers."""
        for row in rows:
            source = str(row["source"]).removesuffix("\n").split("\n")
            for number, line in enumerate(source, int(str(row["first"]))):
                yield f"{number:5}  {line}".rstrip()


class Search(Look):
    """List the lines that a regular expression is found in, and the part each is in."""

    name = "search"
    example = "treedit search src 'TODO|FIXME' --in comment"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the pattern and where to look."""
        parser.add_argument("pattern", metavar="PATTERN", help="a regular expression")
        where(parser)

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give each line once for each kind of text it is found in."""
        for file in files:
            doc, seen = file.now, set()
            for match, what in matches(doc, options):
                line, part = doc.lines.number(match.start()), doc.inside(match.start())
                if (line, what) not in seen:
                    seen.add((line, what))
                    yield {
                        "file": file.name,
                        "line": line,
                        "kind": what,
                        "in": doc.called(part) if part else "",
                        "text": doc.lines.words(line).strip(),
                    }

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give the place, what kind of text it is, the part and the line."""
        for row in rows:
            at = f"{row['file']}:{row['line']}"
            yield f"{at}  {row['kind']:9} {row['in'] or '(top)':20} {row['text']}"


class Tree(Look):
    """Print a file, or one part of it, as the elements and attributes an XPath can use."""

    name = "tree"
    example = "treedit tree src/build.py Build.run --depth 3"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target and the depth."""
        parser.add_argument("target", metavar="TARGET", nargs="?", default="", help=TARGET)
        parser.add_argument("--depth", type=int, help="how many levels to print; without it, all")

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give the elements as one text."""
        file = files.having(options.target)
        part = file.now.find(options.target)
        drawn = file.now.picture.drawn(part.start, part.end, options.depth)
        yield {"file": file.name, "tree": drawn}

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give the text."""
        return (str(row["tree"]) for row in rows)


class XPath(Look):
    """List everything an XPath selects, with its line; or the value it gives."""

    name = "xpath"
    example = "treedit xpath src \"//call[@function='print']\""

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the path."""
        parser.add_argument("path", metavar="PATH", help="an XPath; `treedit tree` shows the names")

    def rows(self, files: Files, options: Namespace) -> Iterator[Row]:
        """Give each place, or each value such as a count or an attribute."""
        for file in files:
            for found in file.now.picture.select(options.path):
                row: dict[str, object] = {"file": file.name}
                if isinstance(found, Found):
                    line = file.now.lines.number(found.start)
                    source = file.text[found.start : found.end]
                    yield row | {"line": line, "kind": found.what, "source": source}
                else:
                    yield row | {"value": found}

    def lines(self, rows: Iterable[Row]) -> Iterator[str]:
        """Give the place, the element and the first line of its text."""
        for row in rows:
            if "value" in row:
                yield f"{row['file']}: {row['value']}"
            else:
                first = str(row["source"]).strip().partition("\n")[0]
                yield f"{row['file']}:{row['line']}  {row['kind']:16} {first}".rstrip()
