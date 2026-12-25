"""The test that holds a kind of file to its contract; treedit's own kinds go through it too."""

from collections import Counter

from treedit.kind import Kind, Words
from treedit.names import Names, uses
from treedit.text import Part, Refused


def hold(kind: type[Kind], sample: str) -> None:
    """Raise AssertionError with what is wrong when a kind breaks its contract on a sample.

    Take a sample without mistakes that has at least two parts, one of them with a name of its own.
    """
    doc = kind(sample)
    assert not list(doc.errors()), "the sample has a mistake in it"
    assert doc.outline, "the sample has no parts"
    _places(doc)
    names = [doc.called(part) for part in doc.outline]
    for part in doc.outline:
        if names.count(doc.called(part)) == 1:
            assert doc.find(doc.called(part)) == part, f"{doc.called(part)} is not found by name"
            _put_back(doc, part)
            _taken_out(doc, part)
    if isinstance(doc, Words):
        _words(doc)
    if isinstance(doc, Names):
        assert all(place.start < place.end for part in doc.outline for place in _uses(doc, part))


def _places(doc: Kind) -> None:
    held: list[Part] = []
    for part in doc.outline:
        said = f"{part.what} {doc.called(part)}"
        assert 0 <= part.start < part.end <= len(doc.text), f"{said} is not in the text"
        held = [other for other in held if other.end > part.start]
        nested = all(other.start <= part.start and part.end <= other.end for other in held)
        assert nested, f"{said} is partly inside another part"
        held.append(part)
        for edges in filter(None, (part.value, part.inside)):
            assert part.start <= edges[0] <= edges[1] <= part.end, f"{said}: value or inside is off"


def _put_back(doc: Kind, part: Part) -> None:
    own = doc.text[doc.lines.start(part.start) : part.end]
    if doc.lines.leads(part.start):
        same = doc.edited(doc.replace(part, own)).text == doc.text
        assert same, f"{doc.called(part)} put in its own place changes the text"


def _taken_out(doc: Kind, part: Part) -> None:
    less = doc.edited(doc.delete(part))
    assert not list(less.errors()), f"without {doc.called(part)} the text has a mistake"
    left = Counter(less.text[other.start : other.end] for other in less.outline)
    apart = [p for p in doc.outline if p.end <= part.start or part.end <= p.start]
    kept = Counter(doc.text[other.start : other.end] for other in apart)
    assert kept <= left, f"deleting {doc.called(part)} changed another part"
    inside = sum(part.start <= p.start and p.end <= part.end for p in doc.outline)
    gone = len(doc.outline) - left.total()
    assert gone == inside, f"deleting {doc.called(part)} took out {gone} parts and not {inside}"


def _words(doc: Kind) -> None:
    assert isinstance(doc, Words)
    for word in doc.words():
        start, end = word.inside or (word.start, word.end)
        assert word.start <= start <= end <= word.end, f"the {word.what} at {word.start} is off"


def _uses(doc: Kind, part: Part) -> list[Part]:
    try:
        return [Part((), "use", p.start, p.end) for p in uses(doc, doc.called(part))]
    except Refused:  # not every part has a name that can be followed
        return []
