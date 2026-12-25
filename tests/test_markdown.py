"""Markdown by section."""

import pytest

from treedit.kinds.markdown import Markdown
from treedit.testing import hold

TEXT = """---
title: Demo
---

# Demo

Hello.

## Install

Run `make`.

```sh
# not a heading
make
```

Notes
-----

> # quoted

<!-- TODO: more -->

## Use

### First steps

Käse.

# End
"""


def edited(method, target, *words, text=TEXT, **options):
    doc = Markdown(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def test_the_contract():
    hold(Markdown, TEXT)


def test_the_sections():
    doc = Markdown(TEXT)
    said = [(doc.called(part), part.what) for part in doc.outline]
    assert said == [
        ("front matter", "front matter"),
        ("Demo", "h1"),
        ("Demo / Install", "h2"),
        ("Demo / Notes", "h2"),
        ("Demo / Use", "h2"),
        ("Demo / Use / First steps", "h3"),
        ("End", "h1"),
    ]
    assert doc.find("Use / First steps") == doc.find("First steps")


def test_edits_keep_one_blank_line():
    assert edited("body", "Install", "Run it.\n\nTwice.") == (
        TEXT[: TEXT.index("Run `make`")] + "Run it.\n\nTwice.\n\n" + TEXT[TEXT.index("Notes") :]
    )
    assert edited("append", "First steps", "More.") == TEXT.replace("Käse.\n", "Käse.\n\nMore.\n")
    assert edited("body", "End", "Bye.") == TEXT + "\nBye.\n"
    assert edited("append", "End", "Bye.") == TEXT + "\nBye.\n"
    assert edited("append", "", "Bye.") == TEXT + "\nBye.\n"
    assert edited("insert", "Use", "## Needs", after=False) == TEXT.replace(
        "## Use", "## Needs\n\n## Use"
    )
    assert edited("insert", "Notes", "## Needs", after=True) == TEXT.replace(
        "## Use", "## Needs\n\n## Use"
    )
    assert edited("delete", "Use") == TEXT[: TEXT.index("## Use")] + "# End\n"
    assert edited("delete", "End") == TEXT[: TEXT.index("\n# End")]
    assert edited("body", "front matter", "title: X") == TEXT.replace("title: Demo", "title: X")


def test_a_block_of_code_that_is_never_closed(work, run):
    (work / "a.md").write_text("# A\n\nx\n")
    code, _, err = run("append", "a.md", "A", "--new", "```sh\nmake")
    assert (code, "a block of code is never closed" in err) == (1, True)


def test_search_tells_code_from_text(work, run):
    (work / "a.md").write_text(TEXT, "utf-8")
    assert run("search", "a.md", "make", "--in", "code")[1].startswith("a.md:15  code ")
    assert run("search", "a.md", "make", "--in", "text")[1].startswith("a.md:11  text ")
    assert "Notes" in run("search", "a.md", "TODO", "--in", "comment")[1]


def test_a_section_moves_to_another_file(work, run):
    (work / "a.md").write_text(TEXT, "utf-8")
    code, out, _ = run("move", "a.md", "Install", "docs/b.md")
    assert (code, "- h2 Demo / Install" in out, "+ h2 Install" in out) == (0, True, True)
    assert (work / "docs/b.md").read_text() == TEXT[
        TEXT.index("## Install") : TEXT.index("\nNotes")
    ]


@pytest.mark.parametrize("text", ["", "no heading\n", "#\n\nx\n", "Title\n===\n\n#### deep\n"])
def test_odd_files(text):
    assert isinstance(Markdown(text).outline, tuple)
