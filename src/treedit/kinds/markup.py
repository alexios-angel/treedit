"""HTML and XML: elements by their id, or by the tags they are in."""

import html
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from functools import cached_property
from typing import ClassVar

from lxml import etree
from tree_sitter import Node

from treedit.kind import Kind
from treedit.kinds import marks
from treedit.names import Place
from treedit.picture import NOT_XML, Picture
from treedit.text import Edges, Edit, Part, Problem
from treedit.tree import DocAbove, TreeKind

Spaces = dict[str, str]  # the prefixes, and the name lxml knows each one by


class Markup(TreeKind, DocAbove):
    """A file of elements. A subclass says what its grammar calls the tags."""

    extra = "web"
    joint = " / "
    blank_lines = 0
    doc_marks = ("<!-- ", "  ", " -->")
    opening: ClassVar[tuple[str, ...]]  # the nodes of a start tag, and of one that closes itself
    closing: ClassVar[str]
    tag: ClassVar[str]  # ... of the name in it
    attribute: ClassVar[str]
    quoted: ClassVar[str]  # ... of a value in quotes
    bare_value: ClassVar[str] = ""  # ... and of one without
    texts: ClassVar[tuple[str, ...]]

    # ---- the nodes ----
    def _opened(self, node: Node) -> Node | None:
        """Return the start tag of an element; None for any other node."""
        return next((c for c in node.named_children if c.type in self.opening), None)

    def _tag(self, opened: Node) -> str:
        return self.source(next(c for c in opened.named_children if c.type == self.tag))

    @cached_property
    def _attributes(self) -> dict[int, dict[str, Edges]]:
        """Where the value of each attribute is, by the id of the start tag it is in."""
        found: dict[int, dict[str, Edges]] = {}
        for node in self.walk():
            if node.type != self.attribute or node.parent is None:
                continue
            start, end = self.edges(node)
            for value in node.named_children[1:]:
                start, end = self.edges(value)
                if value.type == self.quoted:
                    start, end = start + 1, end - 1
            held = found.setdefault(node.parent.id, {})
            if node.named_child_count > 1:
                held[self.source(node.named_children[0])] = (start, end)
        return found

    def _attribute(self, opened: Node) -> dict[str, str]:
        places = self._attributes.get(opened.id, {})
        return {name: self.text[start:end] for name, (start, end) in places.items()}

    def _children(self, node: Node) -> Iterator[Node]:
        for child in node.named_children:
            if child.type == "content":
                yield from child.named_children
            elif child.type not in (*self.opening, self.closing):
                yield child

    # ---- parts ----
    def parts(self) -> Iterator[Part]:
        """Give every element: `#top` when it has an id, else `body / p[2]`."""
        waiting: list[tuple[Node, tuple[str, ...]]] = [(self.root, ())]
        while waiting:
            node, path = waiting.pop()
            inner = [(child, self._opened(child)) for child in self._children(node)]
            count = Counter(self._tag(opened) for _, opened in inner if opened)
            seen: Counter[str] = Counter()
            for child, opened in inner:
                if opened is None:
                    waiting.append((child, path))
                    continue
                tag = self._tag(opened)
                seen[tag] += 1
                name = f"{tag}[{seen[tag]}]" if count[tag] > 1 else tag
                part = self._element(child, opened, path, name)
                yield part
                waiting.append((child, part.path))

    def _element(self, node: Node, opened: Node, path: tuple[str, ...], name: str) -> Part:
        said = self._attribute(opened)
        path = (f"#{said['id']}",) if said.get("id") else (*path, name)
        closed = next((c for c in node.named_children if c.type == self.closing), None)
        inside = (self.at(opened.end_byte), self.at(closed.start_byte)) if closed else None
        return Part(path, "element", *self.edges(node), inside=inside, about=self.short(opened))

    def append(self, part: Part, new: str) -> list[Edit]:
        """Add new text at the end of an element; one line stays one line."""
        start, end = self.contents(part)
        old = self.text[start:end]
        if part.path and old.strip() and "\n" not in old + new.strip():
            return [Edit(end, end, new.strip())]
        return super().append(part, new)

    def word_of(self, node: Node) -> str:
        """Tell the text and the values of attributes from the comments."""
        if node.type in self.texts:
            return "text"
        value = node.type in (self.quoted, self.bare_value)
        if value and node.parent and node.parent.type == self.attribute:
            return "attribute"
        return super().word_of(node)

    # ---- the document itself, for XPath ----
    @cached_property
    def picture(self) -> Picture:
        """The elements, attributes, texts and comments that the file has, in one `document`."""
        names = re.findall(r"[<\s]/?([A-Za-z_][\w.-]*):[A-Za-z_]", self.text)
        spaces = {name: f"urn:prefix:{name}" for name in names if name not in ("xml", "xmlns")}
        made = Picture("document", len(self.text), spaces)
        waiting = [(self.root, made.root, 0, len(self.text))]
        while waiting:
            node, element, at, end = waiting.pop()
            for child in self._children(node):
                start, stop = self.edges(child)
                _add_text(element, self.text[at:start])  # the blanks between two nodes
                at = stop
                if opened := self._opened(child):
                    inner = self._drawn(made, element, child, opened, spaces)
                    waiting.append((child, inner, self.at(opened.end_byte), self._end(child, stop)))
                elif child.type in self.comments:
                    said = " ".join(self.text[start:stop][4:-3].replace("--", "- -").split())
                    element.append(comment := etree.Comment(NOT_XML.sub("\ufffd", said)))
                    made.spans[comment] = (start, stop)
                elif node is not self.root:  # what is beside the outermost element is no text
                    _add_text(element, _meant(self.text[start:stop]))
            _add_text(element, self.text[at:end] if node is not self.root else "")
        return made

    def _end(self, node: Node, end: int) -> int:
        """Return where the contents of an element end."""
        closed = node.named_children[-1]
        return self.at(closed.start_byte) if closed.type == self.closing else end

    def _drawn(
        self, made: Picture, parent: etree._Element, node: Node, opened: Node, spaces: Spaces
    ) -> etree._Element:
        """Add an element with its attributes, and note where their values are."""
        element = made.add(parent, _named(self._tag(opened), spaces), *self.edges(node), {})
        for name, (start, end) in self._attributes.get(opened.id, {}).items():
            if name == "xmlns" or name.startswith("xmlns:"):
                continue
            key = _named(name, spaces)
            element.set(key, _meant(self.text[start:end]))
            made.values[element, key] = (start, end)
        return element

    # ---- names ----
    def places(self, name: str, others: Sequence[Kind]) -> Iterable[Place]:
        """Give the places of `.class` or `#id` in the elements, and in style sheets."""
        return marks.places(self, name, others)

    def written(self, mark: str, name: str) -> Iterator[Place]:
        """Give each element that has a class or an id, by the place of the name."""
        key = {".": "class", "#": "id"}.get(mark)
        for held in self._attributes.values() if key else ():
            start, end = held.get(key or "", (0, 0))
            for found in re.finditer(rf"(?<!\S){re.escape(name)}(?!\S)", self.text[start:end]):
                yield Place(self, start + found.start(), start + found.end())


def _named(name: str, spaces: Spaces) -> str:
    """Return a name as lxml takes it: `w:p` with the prefix as a namespace."""
    prefix, _, local = name.rpartition(":")
    local = re.sub(r"^(?=[^A-Za-z_])", "_", re.sub(r"[^\w.-]", "_", local))
    if prefix == "xml":
        return "{http://www.w3.org/XML/1998/namespace}" + local
    return f"{{{spaces[prefix]}}}{local}" if prefix in spaces else local


def _meant(words: str) -> str:
    """Return the characters that a text stands for: `&` for `&amp;`."""
    if words.startswith("<![CDATA["):
        return NOT_XML.sub("\ufffd", words[9:-3])
    return NOT_XML.sub("\ufffd", html.unescape(words))


def _add_text(parent: etree._Element, words: str) -> None:
    if not words:
        return
    if len(parent):
        parent[-1].tail = (parent[-1].tail or "") + words
    else:
        parent.text = (parent.text or "") + words


HTML_CHARSET = re.compile(rb"<meta[^>]*charset=[\"']?([\w-]+)", re.I)
XML_ENCODING = re.compile(rb"<\?xml[^>]*encoding=[\"']([\w.-]+)")


class Html(Markup):
    """An HTML file. What is inside `<script>` and `<style>` is one text here."""

    name = "html"
    endings = (".html", ".htm", ".xhtml")
    unique = ("element",)  # only one that has an id can have the path of another
    grammar = "tree_sitter_html"
    comments = ("comment",)
    opening = ("start_tag", "self_closing_tag")
    closing = "end_tag"
    tag = "tag_name"
    attribute = "attribute"
    quoted = "quoted_attribute_value"
    bare_value = "attribute_value"
    texts = ("text", "raw_text")

    @classmethod
    def encoding(cls, raw: bytes) -> str:
        """Return what `<meta charset>` says near the start."""
        found = HTML_CHARSET.search(raw[:1024])
        return found[1].decode() if found else "utf-8"

    def errors(self) -> Iterator[Problem]:
        """Give what cannot be read, and each end tag that closes nothing."""
        yield from super().errors()
        for node in self.walk():
            if node.type == "erroneous_end_tag":
                yield Problem(node.start_point[0] + 1, f"{self.source(node)} closes nothing")


class Xml(Markup):
    """An XML file, which has to stay well-formed."""

    name = "xml"
    endings = (".xml", ".svg", ".xsd", ".xsl", ".xslt", ".rss", ".atom", ".plist")
    grammar = "tree_sitter_xml:language_xml"
    comments = ("Comment",)
    opening = ("STag", "EmptyElemTag")
    closing = "ETag"
    tag = "Name"
    attribute = "Attribute"
    quoted = "AttValue"
    texts = ("CharData", "CData")

    @classmethod
    def encoding(cls, raw: bytes) -> str:
        """Return what the `<?xml ?>` line says."""
        found = XML_ENCODING.match(raw)
        return found[1].decode() if found else "utf-8"

    def errors(self) -> Iterator[Problem]:
        """Give what lxml finds not well-formed. It reads nothing but this text."""
        if not self.text.strip():
            return
        parser = etree.XMLParser(encoding="utf-8", resolve_entities=False, no_network=True)
        try:
            etree.fromstring(self.raw, parser)
        except etree.XMLSyntaxError:
            for error in list(parser.error_log)[:1]:
                yield Problem(error.line, error.message.strip())
