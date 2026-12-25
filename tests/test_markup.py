"""HTML and XML."""

import pytest

from treedit import Refused
from treedit.kinds.markup import Html, Xml
from treedit.testing import hold

PAGE = """<!DOCTYPE html>
<html>
<head><title>Shop &amp; more</title></head>
<body>
  <!-- the menu -->
  <ul id="menu" class="wide">
    <li><a href="/">Home</a></li>
    <li><a href="/new" title="">New</a></li>
  </ul>
  <p>One <b>two</b><br><img src=a.png>
  <p>Last</p>
  <script>if (a < b) { "<p>" }</script>
</body>
</html>
"""
DATA = """<?xml version="1.0"?>
<w:doc xmlns:w="urn:w" xmlns="urn:d">
  <!-- first -->
  <w:p w:id="1">a &amp; b<w:b/></w:p>
  <w:p w:id="2"><![CDATA[x < y]]></w:p>
  <note x="1"/>
</w:doc>
"""


def edited(kind, text, method, target, *words, **options):
    doc = kind(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def test_the_parts_have_names():
    doc = Html(PAGE)
    assert [doc.called(part) for part in doc.outline] == [
        "html",
        "html / head",
        "html / head / title",
        "html / body",
        "#menu",
        "#menu / li[1]",
        "#menu / li[1] / a",
        "#menu / li[2]",
        "#menu / li[2] / a",
        "html / body / p[1]",
        "html / body / p[1] / b",
        "html / body / p[1] / br",
        "html / body / p[1] / img",
        "html / body / p[2]",
        "html / body / script",
    ]
    doc = Xml(DATA)
    assert [doc.called(part) for part in doc.outline] == [
        *("w:doc", "w:doc / w:p[1]", "w:doc / w:p[1] / w:b", "w:doc / w:p[2]", "w:doc / note")
    ]


def test_each_kind_keeps_the_contract():
    hold(Html, "<main>\n  <h1>A</h1>\n  <!-- b -->\n  <p id=x>c</p>\n  <ul></ul>\n</main>\n")
    hold(Xml, "<a>\n  <b x='1'>t</b>\n  <c/>\n</a>\n")


def test_edits_go_where_they_belong():
    assert edited(Html, PAGE, "body", "#menu / li[1] / a", "Start") == PAGE.replace("Home", "Start")
    new = edited(Html, PAGE, "append", "#menu", "<li>\n  x\n</li>")
    assert "New</a></li>\n    <li>\n      x\n    </li>\n  </ul>" in new
    assert edited(Html, PAGE, "append", "p[2]", "<i>!</i>") == PAGE.replace("Last", "Last<i>!</i>")
    assert edited(Html, PAGE, "delete", "#menu") == PAGE.replace(
        PAGE[PAGE.index("  <!-- the") : PAGE.index("  <p>One")], ""
    )
    assert edited(Html, PAGE, "delete", "br") == PAGE.replace("<br>", "")
    with pytest.raises(Refused, match="holds nothing of its own"):
        edited(Html, PAGE, "body", "br", "x")


def test_xpath_sees_the_document(work, run):
    (work / "a.html").write_text(PAGE)
    (work / "a.xml").write_text(DATA)

    def found(file, path):
        code, out, _ = run("xpath", file, path)
        assert code == 0
        return out.splitlines()

    assert found("a.html", "//li[2]/a/@href") == ["a.html:8  attribute        /new"]
    assert found("a.html", "string(//title)") == ["a.html: Shop & more"]
    assert found("a.html", "//comment()") == ["a.html:5  comment          <!-- the menu -->"]
    assert found("a.html", "count(//p)") == ["a.html: 2"]
    assert found("a.xml", "//w:p[@w:id='2']/text()") == ["a.xml: x < y"]
    assert found("a.xml", "//w:p[1]/@w:id") == ["a.xml:4  attribute        1"]
    assert "w:p w:id='1' 'a & b'" in run("tree", "a.xml")[1]
    assert run("replace", "a.html", "//li[2]/a/@href", "--new", "/old")[0] == 0
    assert (work / "a.html").read_text() == PAGE.replace("/new", "/old")
    assert run("replace", "a.html", "//li/a/@href", "--new", "#", "--all")[0] == 0
    assert (work / "a.html").read_text().count('href="#"') == 2


def test_words_are_told_apart():
    words = [
        (word.what, PAGE[start:end])
        for word in Html(PAGE).words()
        for start, end in [word.inside or (0, 0)]
    ]
    assert ("attribute", "menu") in words
    assert ("attribute", "a.png") in words
    assert ("comment", " the menu ") in words
    assert ("text", "Last") in words


def test_a_file_that_would_break_is_refused(work, run):
    (work / "a.xml").write_text(DATA)
    (work / "a.html").write_text(PAGE)
    for words, says in (
        (("a.xml", "note", "--new", "<note x='1' x='2'/>"), "Attribute x redefined"),
        (("a.xml", "note", "--new", "<note>&nope;</note>"), "Entity 'nope' not defined"),
        (("a.html", "p[2]", "--new", "<p>a</p></div>"), "</div> closes nothing"),
        (("a.html", "p[2]", "--new", '<p id="menu">a</p>'), "#menu is written twice"),
    ):
        code, _, err = run("replace", *words)
        assert (code, says in err) == (1, True), err
    assert (work / "a.xml").read_text() == DATA


def test_a_declared_encoding_is_kept_to(work, run):
    raw = '<?xml version="1.0" encoding="iso-8859-1"?>\n<a><b>Zoé</b></a>\n'.encode("latin-1")
    (work / "a.xml").write_bytes(raw)
    assert run("append", "a.xml", "b", "--new", "!")[0] == 0
    assert (work / "a.xml").read_bytes() == raw.replace(b"</b>", b"!</b>")
    raw = "<meta charset=latin-1>\n<p>Zoé</p>\n".encode("latin-1")
    (work / "a.html").write_bytes(raw)
    assert run("append", "a.html", "p", "--new", "!")[0] == 0
    assert (work / "a.html").read_bytes() == raw.replace(b"</p>", b"!</p>")


def test_nothing_outside_the_text_is_read(work):
    (work / "secret.txt").write_text("hidden")
    text = f'<!DOCTYPE a [<!ENTITY x SYSTEM "{(work / "secret.txt").as_uri()}">]>\n<a>&x;</a>\n'
    doc = Xml(text)
    assert not list(doc.errors())
    assert "hidden" not in doc.picture.drawn(0, len(text))


def test_xml_names_with_a_prefix_of_xml_itself(work, run):
    (work / "a.xml").write_text('<a xmlns="urn:a" xml:lang="en"><b/></a>\n')
    assert run("xpath", "a.xml", "string(//a/@xml:lang)")[1] == "a.xml: en\n"
    assert run("xpath", "a.xml", "count(//a/@*)")[1] == "a.xml: 1\n"
