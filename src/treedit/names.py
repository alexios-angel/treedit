"""Names: where one is used, and giving it another. All of it follows from one method of a kind."""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import NamedTuple, Protocol, runtime_checkable

from treedit.kind import Kind, Words
from treedit.text import Edit, Refused


class Place(NamedTuple):
    """One place where a name is written, without a mark such as the dot of `.card`."""

    doc: Kind
    start: int
    end: int
    before: str = ""  # goes before a new name here: "x: " for the {x} that has to become {x: new}
    after: str = ""  # goes after it: " as x" for an import that keeps the name it had here


@runtime_checkable
class Names(Protocol):
    """A kind that can tell where a name is used: for `refs`, `rename` and a careful `delete`."""

    def places(self, name: str, others: Sequence[Kind]) -> Iterable[Place]:
        """Give every place where a name of this text is made or used, here and in `others`.

        Raise `Refused` when this text has no such name.
        """
        ...


@runtime_checkable
class Doubts(Protocol):
    """A kind that knows what its `places` can miss: for what `rename` tells besides."""

    def doubts(self, name: str, new: str, others: Sequence[Kind]) -> Iterable[str]:
        """Give what a person should look at when `name` becomes `new`, one line for each thing.

        `new` is the last word alone. Raise `Refused` when the rename cannot be right.
        """
        ...


def uses(home: Kind, name: str, others: Sequence[Kind] = ()) -> list[Place]:
    """Return each place of a name once, file by file, in the order they are written."""
    if not isinstance(home, Names):
        raise Refused(f"treedit cannot follow names in {home.name} files")
    order = {doc: number for number, doc in enumerate((home, *others))}
    return sorted(set(home.places(name, others)), key=lambda place: (order[place.doc], place.start))


def rename(home: Kind, old: str, new: str, others: Sequence[Kind] = ()) -> Mapping[Kind, Kind]:
    """Return what each text becomes; refused when a name would then mean something else.

    A new name may be typed with or without what stands before the old one: `Build.start` or `start`
    for `Build.run`.
    """
    places = uses(home, old, others)
    if not places:
        raise Refused(f"{old!r} is used nowhere")
    first = places[0]
    head = old.removesuffix(first.doc.text[first.start : first.end])
    new = new.removeprefix(head)
    after = {doc: doc for doc in (home, *others)}
    for doc in after:
        edits = [Edit(p.start, p.end, p.before + new + p.after) for p in places if p.doc is doc]
        after[doc] = doc.edited(edits) if edits else doc
    back = {new_doc: doc for doc, new_doc in after.items()}
    try:
        now = uses(after[home], head + new, [after[doc] for doc in others])
    except Refused:
        now = []
    if [(back[place.doc], place.start) for place in now] != _shifted(places, len(new)):
        why = _taken(new, {place.doc for place in places}, (home, *others))
        raise Refused(f"{old} cannot become {head + new}: {why}")
    return after


def _shifted(places: Sequence[Place], length: int) -> list[tuple[Kind, int]]:
    """Return where each place is after a rename to a name of some length."""
    found, by = [], dict[Kind, int]()
    for place in places:
        at = place.start + by.get(place.doc, 0) + len(place.before)
        found.append((place.doc, at))
        by[place.doc] = at + length + len(place.after) - place.end
    return found


def doubts(home: Kind, old: str, new: str, others: Sequence[Kind] = ()) -> list[str]:
    """Return what a kind says of a rename that its places cannot show."""
    if not isinstance(home, Doubts):
        return []
    head = re.sub(r"[\w$-]+$", "", old)
    return list(home.doubts(old, new.removeprefix(head), others))


def _taken(new: str, where: Collection[Kind], docs: Sequence[Kind]) -> str:
    """Say where a new name is already, among the files where it would go."""
    word = re.compile(rf"(?<![\w$-]){re.escape(new)}(?![\w$-])")
    for doc in docs:
        words = doc.words() if isinstance(doc, Words) else ()
        apart = [(one.start, one.end) for one in words]
        for found in word.finditer(doc.text) if doc in where else ():
            if not any(start <= found.start() < end for start, end in apart):
                name = doc.path.name if doc.path else "the text"
                return f"{new} is taken ({name}:{doc.lines.number(found.start())})"
    return f"{new} cannot be written there"
