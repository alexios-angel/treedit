"""A part that goes to another text of the same kind."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol, runtime_checkable

from treedit.kind import Imports, Kind
from treedit.text import Edit, Part, Refused

YOURS = "what imports or exports it is yours to mend"


class Moved(NamedTuple):
    """What a move makes of the texts."""

    texts: Mapping[Kind, Kind]  # what each text becomes; one that stays as it is can be left out
    notes: Sequence[str] = ()  # what a user should look at
    old_names: Sequence[str] = ()  # full names it had, to look for in texts of every kind
    beside: Sequence[Path] = ()  # empty files that have to be there too, such as __init__.py


@runtime_checkable
class Moves(Protocol):
    """A kind that mends what uses a part when the part goes to another file: for `move`."""

    def moved(self, part: Part, there: Kind, into: Part, others: Sequence[Kind]) -> Moved:
        """Move a part to the end of `into` in the text `there`, and mend the imports everywhere.

        `there` may be this same text. `others` are the texts that may use the part.
        """
        ...


def move(home: Kind, part: Part, there: Kind, into: Part, others: Sequence[Kind] = ()) -> Moved:
    """Move a part; a kind that keeps `Moves` is asked, for any other only the text goes."""
    if not part.path:
        raise Refused("name the part to move")
    if (home.family or home.name) != (there.family or there.name):
        raise Refused(f"a part of a {home.name} file cannot go to a {there.name} file")
    if isinstance(home, Moves):
        return home.moved(part, there, into, others)
    return Moved(plainly(home, part, there, into), (YOURS,) if isinstance(home, Imports) else ())


def plainly(home: Kind, part: Part, there: Kind, into: Part) -> dict[Kind, Kind]:
    """Take a part out of one text with the comment above it, and add it at the end of a part."""
    if home is there and part.start <= into.start and into.end <= part.end:
        raise Refused(f"{home.called(part)} cannot go into itself")
    alone = home.lines.leads(part.start)
    start = home.lines.start(home.lead(part)) if alone else part.start
    text = home.text[start : part.end]
    gone, added = home.delete(part), there.append(into, text)
    if home is there:
        return {home: home.edited(_apart(gone, added))}
    return {home: home.edited(gone), there: there.edited(added)}


def _apart(gone: list[Edit], added: list[Edit]) -> list[Edit]:
    """Return both edits; what is added right at the edge of what goes stays outside it."""
    cut = gone[0]
    kept = [
        edit._replace(start=cut.start, end=cut.start) if cut.start <= edit.start < cut.end else edit
        for edit in added
    ]
    return [*kept, *gone]
