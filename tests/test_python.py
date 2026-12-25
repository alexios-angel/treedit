"""Python files by function, class and variable."""

import pytest

from treedit import Refused
from treedit.python.kind import Python
from treedit.testing import hold

FUTURE = "from __future__ import annotations"

BUILD = '''"""Build a site."""

import os
from pathlib import Path

LIMIT = 3  # pages at once


class Build:
    """One build."""

    folder: Path = Path("out")

    def __init__(self, name):
        self.name = name

    @property
    def size(self):
        """How big it is."""
        return self._size

    @size.setter
    def size(self, value):
        self._size = value

    # Slow, so it is asked for once.
    def run(self, times=1):
        text = """
one
  two
"""
        return helper(text) * times


def helper(text):
    # Trailing blanks only.
    return text.rstrip()


if os.name == "nt":
    def colour(): return ""
else:
    async def colour():
        return "red"
'''


def doc(text=BUILD):
    return Python(text)


def edited(method, target, *words, text=BUILD, **options):
    one = doc(text)
    return one.edited(getattr(one, method)(one.find(target), *words, **options)).text


def test_the_parts_have_names():
    rows = [(part.what, doc().called(part)) for part in doc().outline]
    assert rows == [
        ("variable", "LIMIT"),
        ("class", "Build"),
        ("variable", "Build.folder"),
        ("function", "Build.__init__"),
        ("function", "Build.size"),
        ("function", "Build.size"),
        ("function", "Build.run"),
        ("function", "helper"),
        ("function", "colour"),
        ("function", "colour"),
    ]


def test_it_keeps_the_contract():
    hold(Python, BUILD)


def test_a_line_in_a_setter_is_that_setter():
    one = doc()
    part = one.find("23")
    assert one.text[part.start : part.end].startswith("@size.setter\n")
    with pytest.raises(Refused, match=r"could be: Build.size \(line 17\); Build.size \(line 22\)"):
        one.find("size")


def test_a_body_keeps_the_docstring_and_the_comment_above():
    new = edited("body", "Build", "pass")
    assert '    """One build."""\n\n    pass\n\n\ndef helper' in new
    assert edited("body", "helper", "x = 1\nreturn x") == BUILD.replace(
        "    # Trailing blanks only.\n    return text.rstrip()", "    x = 1\n    return x"
    )
    only = 'def f():\n    """Say."""\n'
    assert edited("body", "f", "return 1", text=only) == only + "    return 1\n"
    assert edited("body", "f", '"""New."""\nreturn 1', text=only) == (
        'def f():\n    """New."""\n    return 1\n'
    )


def test_text_in_a_long_string_keeps_its_indentation():
    new = 'def run(self):\n    return """\nleft\n    """\n'
    assert '    def run(self):\n        return """\nleft\n    """\n' in edited(
        "replace", "Build.run", new
    )


def test_neighbours_stay_apart():
    new = edited("insert", "23", "def more(self):\n    return 1", after=True)
    assert "value\n\n    def more(self):\n        return 1\n\n    # Slow" in new
    new = edited("append", "", "def last(): ...")
    assert new.endswith('        return "red"\n\n\ndef last(): ...\n')
    assert "Slow" not in edited("delete", "Build.run")
    assert edited("delete", "helper") == BUILD.replace(
        "def helper(text):\n    # Trailing blanks only.\n    return text.rstrip()\n\n\n", ""
    )


def test_a_docstring_is_written_where_it_belongs():
    def said(target, words, text=BUILD):
        one = doc(text)
        return one.edited(one.with_doc(one.find(target), words)).text

    assert said("Build", "All of it.") == BUILD.replace("One build.", "All of it.")
    assert 'def helper(text):\n    """Cut."""\n    # Trailing' in said("helper", "Cut.")
    line = str(BUILD[: BUILD.index("def colour")].count("\n") + 1)
    assert (
        'def colour():\n        """Say.\n\n        More.\n        """\n        return ""'
        in said(line, "Say.\n\nMore.")
    )
    assert said("", "New.", text="#!/bin/python\nx = 1\n") == '#!/bin/python\n"""New."""\n\nx = 1\n'
    for words in (r"A \d.", 'It says "no"', "ends with \\"):
        new = said("helper", words)
        assert not list(doc(new).errors())
    with pytest.raises(Refused, match="a variable has no docstring"):
        said("LIMIT", "x")
    with pytest.raises(Refused, match="cannot hold"):
        said("helper", 'a """ b')


@pytest.mark.parametrize(
    ("text", "statement", "after"),
    [
        ("import os\n\nx = 1\n", "import re", "import os\nimport re\n\nx = 1\n"),
        ("from a import b\n", "from a import c", "from a import b, c\n"),
        ("from a import (\n    b,\n)\n", "from a import c", "from a import (\n    b, c,\n)\n"),
        ("from a import b as c\n", "from a import b", "from a import b as c, b\n"),
        ("import os\n", "import os", "import os\n"),
        ("from os import path\n", "import path", "from os import path\nimport path\n"),
        ('"""Doc."""\nx = 1\n', "import re", '"""Doc."""\n\nimport re\n\nx = 1\n'),
        ("x = 1\n", "import re", "import re\n\nx = 1\n"),
        ("#!/bin/sh\n# two\nx = 1\n", "import re", "#!/bin/sh\n# two\nimport re\n\nx = 1\n"),
        ("", "import re", "import re\n"),
        ("import os\n", FUTURE, FUTURE + "\n\nimport os\n"),
        ("from .a import b\n", "from ..a import b", "from .a import b\nfrom ..a import b\n"),
    ],
)
def test_an_import_goes_where_it_belongs(text, statement, after):
    one = doc(text)
    assert one.edited(one.added_import(statement)).text == after


def test_what_is_no_import_is_refused():
    for words in ("x = 1", "import", "import a; import b"):
        with pytest.raises(Refused, match="is not one Python import"):
            doc().added_import(words)


def test_words_know_docstrings():
    words = [(word.what, doc().text[slice(*word.inside)]) for word in doc().words()]
    assert ("docstring", "How big it is.") in words
    assert ("string", "red") in words
    assert ("comment", " pages at once") in words
    assert ("string", "\none\n  two\n") in words


def test_errors_are_what_python_says():
    assert [p.line for p in doc("x = 1\ndef f(:\n    pass\n").errors()] == [2]
    assert list(doc("return 1\n").errors())
    assert not list(doc("x = '\\d'\n").errors())  # a warning is no error


def test_a_coding_line_is_kept_to(work, run):
    raw = "# -*- coding: latin-1 -*-\nNAME = 'Zoé'\nx = 1\n".encode("latin-1")
    (work / "a.py").write_bytes(raw)
    assert run("body", "a.py", "x", "--new", "2")[0] == 0
    assert (work / "a.py").read_bytes() == raw.replace(b"x = 1", b"x = 2")
    code, _, err = run("body", "a.py", "x", "--new", "'\N{SNOWMAN}'")
    assert code == 1
    assert "cannot be written as iso-8859-1" in err
    assert run("swap", "a.py", "--new", "latin-1\n=======\nutf-8")[0] == 0
    assert (work / "a.py").read_bytes().decode("utf-8").startswith("# -*- coding: utf-8")


def test_a_new_mistake_with_names_is_refused(work, run):
    (work / "a.py").write_text("import os\n\n\ndef f(a):\n    return a\n\n\nprint(f(nothing))\n")
    code, _, err = run("body", "a.py", "f", "--new", "return b")
    assert (code, "a.py:5: undefined name b" in err) == (1, True)
    assert run("body", "a.py", "f", "--new", "return nothing")[0] == 1  # one more than there was
    assert run("body", "a.py", "f", "--new", "return a + 1")[0] == 0
    code, _, err = run("append", "a.py", "", "--new", "def f(): ...\ndef g(x, x): ...")
    assert code == 1
