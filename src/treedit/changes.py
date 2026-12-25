"""What changed between two texts, said by their parts."""

from collections import Counter
from collections.abc import Iterator
from typing import NamedTuple

from treedit.kind import Kind


class Changed(NamedTuple):
    """One part that is not what it was."""

    name: str
    kind: str
    how: str  # "added", "removed" or "changed"


def changes(before: Kind, after: Kind) -> list[Changed]:
    """Return the parts whose own text differs; a part is not listed for what is in its parts."""
    old, new = dict(_owned(before)), dict(_owned(after))
    found = [Changed(*key[:2], "removed") for key in old if key not in new]
    for key, text in new.items():
        if key not in old:
            found.append(Changed(*key[:2], "added"))
        elif old[key] != text:
            found.append(Changed(*key[:2], "changed"))
    return found


def _owned(doc: Kind) -> Iterator[tuple[tuple[str, str, int], str]]:
    """Give each part with the text that is in no part of it, without its indentation."""
    seen: Counter[tuple[str, str]] = Counter()
    for index, part in enumerate(doc.outline):
        own, at = [], part.start
        for number in range(index + 1, len(doc.outline)):  # a slice would copy the rest each time
            inner = doc.outline[number]
            if inner.start >= part.end:
                break
            if inner.start >= at:
                own.append(doc.text[at : inner.start])
                at = inner.end
        own.append(doc.text[at : part.end])
        key = (doc.called(part), part.what)
        seen[key] += 1
        yield (*key, seen[key]), " ".join("".join(own).split())
