"""CSS and SCSS."""

import pytest

from treedit import Refused
from treedit.kinds.styles import Css, Scss
from treedit.names import rename, uses
from treedit.testing import hold

SITE = """@charset "utf-8";
@import url("base.css");

/* The box. */
.card, #top > p.card:hover {
  color: red !important;
  --gap: 4px;
  background: url(x.card);
}

.card .hover { margin: 0 var(--gap); animation: spin 1s }

@media print {
  .card { color: black }
}

@keyframes spin {
  from { top: 0 }
  50% { top: 1px }
}
"""
SCSS = """@use "sass:math";
$gap: 4px !default; // $gap is the space

@mixin box($side, $gap: 2) {
  padding: math.div($side, 2);
}

%plain { margin: 0; }

.card {
  @include box($gap);
  @extend %plain;
  width: calc(#{$gap} + 1px);
  &:hover { color: red; }
  .title-#{$gap} { color: blue }
}
.big { @extend .card; }
"""


def edited(kind, text, method, target, *words, **options):
    doc = kind(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def test_the_parts_have_names():
    doc = Css(SITE)
    names = [(part.what, doc.called(part)) for part in doc.outline]
    top = ".card, #top > p.card:hover"
    assert names == [
        ("rule", top),
        ("declaration", f"{top} / color"),
        ("variable", f"{top} / --gap"),
        ("declaration", f"{top} / background"),
        ("rule", ".card .hover"),
        ("declaration", ".card .hover / margin"),
        ("declaration", ".card .hover / animation"),
        ("media", "@media print"),
        ("rule", "@media print / .card"),
        ("declaration", "@media print / .card / color"),
        ("keyframes", "@keyframes spin"),
        ("rule", "@keyframes spin / from"),
        ("declaration", "@keyframes spin / from / top"),
        ("rule", "@keyframes spin / 50%"),
        ("declaration", "@keyframes spin / 50% / top"),
    ]
    doc = Scss(SCSS)
    names = [doc.called(part) for part in doc.outline]
    assert {"$gap", "@mixin box", "%plain", ".card / width", ".card / &:hover"} <= {*names}
    assert ".card / .title-#{$gap} / color" in names


def test_each_kind_keeps_the_contract():
    hold(Css, SITE)
    hold(Scss, SCSS)


def test_edits_go_where_they_belong():
    assert edited(Css, SITE, "body", ".card .hover / margin", "1px") == SITE.replace(
        "0 var(--gap)", "1px"
    )
    assert edited(Css, SITE, "delete", "50%") == SITE.replace("  50% { top: 1px }\n", "")
    new = edited(Css, SITE, "append", "@media print", "p { top: 0 }")
    assert "  .card { color: black }\n  p { top: 0 }\n}" in new


def test_a_declaration_gets_the_semicolon_it_lacks():
    text = "a { color: red }\nb {\n  color: red\n}\n"
    new = edited(Css, text, "append", "a", "top: 0;")
    assert new.startswith("a {\n  color: red;\n  top: 0;\n}\n")
    assert "b {\n  color: red;\n  top: 0;\n}\n" in edited(Css, text, "append", "b", "top: 0;")
    assert "b {\n  color: red;\n  top: 0;\n}\n" in edited(
        Css, text, "insert", "b / color", "top: 0;", after=True
    )


def test_a_name_is_what_its_mark_says():
    def lines(name, kind=Css, text=SITE):
        return [text.count("\n", 0, place.start) + 1 for place in uses(kind(text), name)]

    assert lines(".card") == [5, 5, 11, 14]  # and not the `.card` of the url
    assert lines(".hover") == [11]  # and not `:hover`
    assert lines("#top") == [5]
    assert lines("--gap") == [7, 11]
    assert lines("@spin") == [11, 17]
    assert lines("$gap", Scss, SCSS) == [2, 4, 11, 13, 15]
    assert lines("%plain", Scss, SCSS) == [8, 12]
    assert lines(".card", Scss, SCSS) == [10, 17]
    assert lines("@box", Scss, SCSS) == [4, 11]


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        (".card", ".hover", "taken"),
        (".card", "a b", "cannot be written there"),
        (".none", "x", "there is no .none here"),
        ("card", "x", "say what 'card' names"),
    ],
)
def test_a_wrong_rename_is_refused(old, new, says):
    with pytest.raises(Refused, match=says):
        rename(Css(SITE), old, new)


def test_a_class_is_renamed_in_pages_too(work, run):
    (work / "site.css").write_text(SITE)
    (work / "more.scss").write_text(SCSS)
    page = '<p class="big card" id="card">card</p>\n<a class=card title="card">x</a>\n'
    (work / "page.html").write_text(page)
    assert run("rename", "site.css", ".card", "panel", "--across", ".")[0] == 0
    assert (work / "page.html").read_text() == (
        '<p class="big panel" id="card">card</p>\n<a class=panel title="card">x</a>\n'
    )
    assert "@extend .panel;" in (work / "more.scss").read_text()
    assert "url(x.card)" in (work / "site.css").read_text()
    assert run("rename", "page.html", "#card", "#main")[0] == 0
    assert 'id="main"' in (work / "page.html").read_text()


def test_mistakes(work, run):
    assert not list(Scss(SCSS).errors())
    for text in ("a { b: c", "a } b", "a { b: 'x }", "a { b: (c] }", "a {} /* b"):
        assert list(Scss(text).errors()), text
    assert not list(Scss("a { b: url(x'y); c: '}'; } // it's {\n").errors())
    (work / "a.css").write_text(SITE)
    code, _, err = run("body", "a.css", "@media print", "--new", "a { b: c")
    assert (code, "break the css" in err) == (1, True)
