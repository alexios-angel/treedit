"""Where a regular expression is found: one answer for `search` and for `sub`."""

import re
from argparse import ArgumentParser, Namespace
from collections.abc import Iterator

from treedit.kind import Kind, Words
from treedit.text import Part, Refused


def where(parser: ArgumentParser) -> None:
    """Add the options that say where to look."""
    parser.add_argument(
        "--in",
        dest="where",
        metavar="KIND",
        help="only in this kind of text: code, string, comment, docstring (Python), text (markup)",
    )
    parser.add_argument("--at", metavar="XPATH", help="only inside what this XPath selects")
    parser.add_argument("-i", "--ignore-case", action="store_true", help="a and A are the same")


def matches(doc: Kind, options: Namespace) -> Iterator[tuple[re.Match[str], str]]:
    """Give each match, and the kind of text it is in: "code", "comment", "string", and so on.

    A text without a match is not parsed at all.
    """
    flags = re.MULTILINE | (re.IGNORECASE if options.ignore_case else 0)
    try:
        found = list(re.finditer(options.pattern, doc.text, flags))
    except re.error as error:
        raise Refused(f"{options.pattern!r} is not a regular expression: {error}") from None
    if not found:
        return
    inside = doc.picture.places(options.at) if options.at is not None else None
    words = sorted(doc.words(), key=lambda word: word.start) if isinstance(doc, Words) else []

    for match in found:
        what = _what(match, words, doc.rest)
        within = inside is None or any(
            p.start <= match.start() <= match.end() <= p.end for p in inside
        )
        if within and options.where in (None, what):
            yield match, what


def _what(match: re.Match[str], words: list[Part], rest: str) -> str:
    """Return the innermost kind of words that a match starts in."""
    held = [word for word in words if word.start <= match.start() < word.end]
    return held[-1].what if held else rest
