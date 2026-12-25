"""Names that style sheets and pages share: `.class` and `#id`."""

import re
from collections.abc import Iterable, Sequence
from typing import Protocol, runtime_checkable

from treedit.kind import Kind
from treedit.names import Place
from treedit.text import Refused

PLAIN = re.compile(r"-{0,2}[^\W\d][\w-]*")


@runtime_checkable
class Marked(Protocol):
    """A kind that finds a name by how it is written, with the mark that says what it names."""

    def written(self, mark: str, name: str) -> Iterable[Place]:
        """Give each place of a name after a mark; the place is the name without the mark."""
        ...


def places(home: Kind, name: str, others: Sequence[Kind]) -> Iterable[Place]:
    """Give the places of a marked name in a text and in the others that know such names."""
    mark = "--" if name.startswith("--") else name[:1]
    word = name.removeprefix(mark)
    if mark not in (".", "#", "$", "%", "@", "--"):
        raise Refused(
            f"say what {name!r} names: .class, #id, --property, or in SCSS $variable, "
            "%placeholder, @mixin or @function"
        )
    if not PLAIN.fullmatch(word):
        raise Refused(f"{word!r} cannot be a name here")
    found = [*home.written(mark, word)] if isinstance(home, Marked) else []
    if not found:
        raise Refused(f"there is no {name} here")
    for doc in others:
        if isinstance(doc, Marked):
            found += doc.written(mark, word)
    return found
