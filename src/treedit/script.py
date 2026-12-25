"""Scripts for `apply`: many commands, each a line and the new text under it."""

import shlex
from collections.abc import Iterator

from treedit.text import Refused


def steps(script: str, mark: str = "===") -> Iterator[tuple[list[str], str]]:
    """Give the words of each command line, and the text under it.

    A command line starts with the mark and a space. A backslash means itself there, because it is
    part of paths on Windows; use quotes around words with spaces.
    """
    if not mark.strip():
        raise Refused("the mark of a script cannot be empty")
    found: list[tuple[str, list[str]]] = []
    for line in script.splitlines(keepends=True):
        if line.startswith(mark + " "):
            found.append((line[len(mark) :].strip(), []))
        elif found:
            found[-1][1].append(line)
        elif line.strip():
            raise Refused(f"a script starts with a line such as: {mark} replace FILE TARGET")
    if not found:
        raise Refused(f"the script is empty; a line such as {mark} replace FILE TARGET starts it")
    for line, text in found:
        yield _words(line), "".join(text)


def _words(line: str) -> list[str]:
    reader = shlex.shlex(line, posix=True, punctuation_chars="")
    reader.escape, reader.commenters, reader.whitespace_split = "", "", True
    try:
        return list(reader)
    except ValueError as error:
        raise Refused(f"the line cannot be read ({error}): {line}") from None
