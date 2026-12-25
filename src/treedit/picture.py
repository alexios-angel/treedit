"""A text as XML, so that an XPath can select in it."""

import re
from collections.abc import Iterable, Mapping
from typing import NamedTuple

from lxml import etree

from treedit.text import Edges, Part, Refused

REGEX = "http://exslt.org/regular-expressions"
NOT_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
SHOWN = 50  # how many characters of a value `tree` prints


class Found(NamedTuple):
    """One thing an XPath selected in a text."""

    what: str
    start: int
    end: int


class Picture:
    """Elements, and where each of them is in the text."""

    def __init__(self, what: str, size: int, namespaces: Mapping[str, str] | None = None) -> None:
        """Start with the element for the whole text."""
        self.namespaces = {**(namespaces or {}), "re": REGEX}
        self.root = etree.Element(what, nsmap=dict(namespaces or {}))
        self.spans = {self.root: (0, size)}
        self.values: dict[tuple[etree._Element, str], Edges] = {}  # of attributes, by their names

    @classmethod
    def of(cls, parts: Iterable[Part], size: int) -> "Picture":
        """Draw parts that are in the order they are written, an outer one before an inner one."""
        made = cls("file", size)
        held = [made.root]
        for part in parts:
            while made.spans[held[-1]][1] < part.end or made.spans[held[-1]][1] <= part.start:
                held.pop()
            name = {"name": part.name}
            held.append(made.add(held[-1], part.what, part.start, part.end, name))
        return made

    def add(
        self,
        parent: etree._Element,
        what: str,
        start: int,
        end: int,
        attributes: Mapping[str, str],
        text: str = "",
    ) -> etree._Element:
        """Add an element under another, and return it."""
        element = etree.SubElement(parent, re.sub(r"[^\w.{}:/#~-]", "-", what))
        for key, value in attributes.items():
            element.set(key, NOT_XML.sub("\ufffd", value))
        if text:
            element.text = NOT_XML.sub("\ufffd", text)
        self.spans[element] = (start, end)
        return element

    def select(self, path: str) -> list[Found | str]:
        """Return what an XPath selects: places, or values such as a count or an attribute."""
        try:
            found = self.root.getroottree().xpath(path, namespaces=self.namespaces)
        except etree.XPathError as error:
            raise Refused(f"{path!r} is not an XPath: {error}") from None
        if isinstance(found, float) and found.is_integer():
            found = int(found)
        many = found if isinstance(found, list) else [found]
        return [self._found(one) if etree.iselement(one) else self._value(one) for one in many]

    def places(self, path: str) -> list[Found]:
        """Return the places an XPath selects; refused when it gives a value and not a place."""
        found = self.select(path)
        places = [one for one in found if isinstance(one, Found)]
        if len(places) != len(found):
            raise Refused(f"{path} gives a value and not a place in the text")
        return places

    def _found(self, element: etree._Element) -> Found:
        return Found(self._tag(element), *self.spans[element])

    def _value(self, value: object) -> Found | str:
        """Return the place of an attribute that is written in the text; any other value as text."""
        name = getattr(value, "attrname", None)
        place = self.values.get((value.getparent(), name)) if name else None  # ty: ignore[missing-attribute] -- lxml gives texts that know their element
        return Found("attribute", *place) if place else str(value)

    @staticmethod
    def _typed(key: str, element: etree._Element) -> str:
        """Return the name of an attribute as an XPath has it: w:id."""
        name = etree.QName(key)
        prefix = next((p for p, uri in element.nsmap.items() if uri == name.namespace), None)
        return f"{prefix}:{name.localname}" if name.namespace and prefix else name.localname

    def _tag(self, element: etree._Element) -> str:
        if element.tag is etree.Comment:
            return "comment"
        name = etree.QName(element)
        return f"{element.prefix}:{name.localname}" if element.prefix else name.localname

    def drawn(self, start: int, end: int, depth: int | None = None) -> str:
        """Return the elements of a stretch of the text as indented lines."""
        held = [(s, -e, el) for el, (s, e) in self.spans.items() if start <= s and e <= end]
        inside = [el for *_, el in sorted(held, key=lambda one: one[:2])]
        top = next(iter(inside), self.root)
        wanted = set(inside)
        tops = [el for el in inside if el.getparent() is None or el.getparent() not in wanted]
        out: list[str] = []
        waiting = [(el, 0) for el in reversed(tops or [top])]
        while waiting:
            element, level = waiting.pop()
            said = [
                f"{self._typed(key, element)}={value[:SHOWN]!r}"
                for key, value in element.attrib.items()
            ]
            said += [repr(element.text[:SHOWN])] if element.text and element.text.strip() else []
            out.append("  " * level + " ".join([self._tag(element), *map(str, said)]))
            if depth is None or level < depth:
                waiting += [(child, level + 1) for child in reversed(element)]
        return "\n".join(out)
