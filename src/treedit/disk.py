"""Files on disk: finding them, and reading one so that it can be written back."""

import glob
import itertools
import os
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path

from treedit.text import Refused

LEFT_OUT = {"__pycache__", "node_modules", "venv", "site-packages"}
BOMS = {b"\xef\xbb\xbf": "utf-8-sig", b"\xff\xfe": "utf-16", b"\xfe\xff": "utf-16"}


@dataclass(frozen=True)
class Source:
    """A file as it was read. Its text has plain line feeds; the rest is how the file wrote it."""

    text: str
    encoding: str = "utf-8"
    ends: tuple[str, ...] = ()  # the end of each line, when they are not all line feeds
    stamp: tuple[int, int] | None = None  # when it was changed last and its size; None: not there

    @classmethod
    def read(cls, path: Path, encoding: Callable[[bytes], str]) -> "Source":
        """Read a file. `encoding` says which one the file itself declares."""
        raw, found = path.read_bytes(), path.stat()
        name = next((name for mark, name in BOMS.items() if raw.startswith(mark)), encoding(raw))
        try:
            text = raw.decode(name)
        except (UnicodeDecodeError, LookupError) as error:
            raise Refused(f"{path.name} is not {name} text ({error})") from None
        ends = tuple(re.findall("\r?\n", text)) if "\r\n" in text else ()
        source = cls(text.replace("\r\n", "\n"), name, ends, (found.st_mtime_ns, found.st_size))
        if source.encoded(source.text) != raw:
            raise Refused(f"{path.name} cannot be written back byte for byte as {name}")
        return source

    def rewritten(self, text: str, encoding: Callable[[bytes], str]) -> bytes:
        """Return a text as this file writes it, or in the encoding that it now declares."""
        name = self.encoding
        if name not in BOMS.values():
            name = encoding(text.encode(errors="replace"))
        try:
            return replace(self, encoding=name).encoded(text)
        except (UnicodeEncodeError, LookupError) as error:
            raise Refused(f"the new text cannot be written as {name} ({error})") from None

    def encoded(self, text: str) -> bytes:
        """Return a text as this file writes it. A line that was there keeps the end it had."""
        if self.ends:
            text = "".join(
                line + end for line, end in zip(text.split("\n"), self._ends(text), strict=True)
            )
        return text.encode(self.encoding)

    def _ends(self, text: str) -> Iterator[str]:
        usual = Counter(self.ends).most_common(1)[0][0]
        old, new = self.text.split("\n"), text.split("\n")
        ends = [usual] * len(new)
        if len(set(self.ends)) > 1:
            for a, b, size in SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks():
                ends[b : b + size] = [*self.ends, usual][a : a + size]
        yield from ends[: len(new) - 1]
        yield ""


# ---- finding files ----
def real(path: str | Path) -> Path:
    """Return the path behind all links. `Path.resolve` raises for a circle before Python 3.13."""
    return Path(os.path.realpath(path))


def shown(path: Path) -> str:
    """Return a path as a user would write it from here."""
    try:
        return Path(os.path.relpath(path)).as_posix()
    except ValueError:  # another drive of Windows
        return path.as_posix()


def matching(pattern: str) -> list[Path]:
    """Return the files that fit a pattern, without links that lead out of where it starts."""
    fixed = itertools.takewhile(lambda part: not glob.has_magic(part), Path(pattern).parts)
    top = real(Path(*fixed))
    names = glob.glob(pattern, recursive=True)  # noqa: PTH207 -- Path.glob refuses absolute ones
    paths = sorted({real(name) for name in names})
    return [path for path in paths if path.is_file() and top in path.parents]


def walk(folder: Path) -> Iterator[Path]:
    """Give the files of a folder, without what is hidden, installed, or outside behind a link."""
    top = real(folder)
    for at, folders, names in os.walk(top):
        folders[:] = sorted(
            name
            for name in folders
            if name not in LEFT_OUT
            and not name.startswith(".")
            and not Path(at, name, "pyvenv.cfg").exists()
        )
        for name in sorted(names):
            path = real(Path(at, name))
            if not name.startswith(".") and (path == top or top in path.parents) and path.is_file():
                yield path
