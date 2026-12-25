"""Python keeps its meaning: each case runs the program before and after, or is refused."""

import subprocess
import sys

import pytest

RUN = "import main"


def ran(folder):
    done = subprocess.run(
        [sys.executable, "-B", "-c", RUN], cwd=folder, capture_output=True, text=True, timeout=30
    )
    return done.returncode, done.stdout, done.stderr


def tried(work, run, files, *words):
    """Run a command on some files. The program prints the same afterwards, refused or not."""
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    before = ran(work)
    assert before[0] == 0, before[2]
    code, out, err = run(*words)
    if code:
        assert {name: (work / name).read_text() for name in files} == files
    assert ran(work) == before
    return code, out, err


# ---- move ----
GUARDED = """import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decimal import Decimal
try:
    import missing_module as quick
except ImportError:
    quick = None


def one(x: "Decimal") -> "Decimal":
    return x


def two():
    return quick


def three():
    return json.dumps(1)
"""


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("one", "Decimal is imported inside a block (line 5"),
        ("two", "quick is given a value more than once"),
        ("three", ""),
    ],
)
def test_move_and_guarded_imports(name, says, work, run):
    main = "import a\nprint(a.one(1), a.two(), a.three())\n"
    uses = "from a import one, two, three\n"
    files = {"a.py": GUARDED, "main.py": main, "use.py": uses}
    code, _, err = tried(work, run, files, "move", "a.py", name, "b.py", "--across", ".")
    assert (code, says in err) == (1 if says else 0, True), err


STATE = """count = 0
LIMIT = 5
names = []
late: int


def add():
    global count
    count += 1
    names.append(count)
    return count


def seen():
    return count, LIMIT, names


def start():
    global late
    late = 7


def show():
    return late


def only():
    global alone
    alone = 1
    return alone
"""


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("add", "count is given a value more than once"),
        ("seen", "count is given a value more than once"),
        ("count", "count is given a value more than once"),
        ("start", "late is given a value"),
        ("show", "late is given a value"),
        ("only", "alone is given a value inside a function"),
        ("LIMIT", ""),
        ("names", ""),
    ],
)
def test_move_and_shared_state(name, says, work, run):
    main = "import a\na.add()\na.start()\nprint(a.only(), a.alone)\n"
    main += "print(a.add(), a.seen(), a.show(), a.count, a.LIMIT)\n"
    files = {"a.py": STATE, "main.py": main}
    code, _, err = tried(work, run, files, "move", "a.py", name, "b.py", "--across", ".")
    assert (code, says in err) == (1 if says else 0, True), err


def test_move_and_a_name_that_another_file_sets(work, run):
    files = {
        "a.py": "size = 1\n\n\ndef get():\n    return size\n",
        "main.py": "import a\n\na.size = 5\nprint(a.get())\n",
    }
    for name in ("size", "get"):
        code, _, err = tried(work, run, files, "move", "a.py", name, "b.py", "--across", ".")
        assert (code, "main.py gives a.size another value (line 3)" in err) == (1, True), err


CIRCLES = {
    "through a third file": (
        {
            "a.py": "import c\n\n\ndef helper():\n    return 1\n\n\ndef top():\n    return c.x\n",
            "c.py": "from b import y\n\nx = y\n",
            "b.py": "y = 2\n",
            "main.py": "import b\nimport a\nprint(a.top(), a.helper())\n",
        },
        ["a.py", "top", "b.py"],
        "b -> c -> b",
    ),
    "through the package": (
        {
            "pkg/__init__.py": "from pkg.a import helper, other\n\nNAME = 1\n",
            "pkg/a.py": "def helper():\n    return 1\n\n\ndef other():\n    return helper()\n",
            "b.py": "from pkg import NAME\n",
            "main.py": "import pkg\nimport b\nprint(pkg.other(), b.NAME)\n",
        },
        ["pkg/a.py", "helper", "b.py"],
        "b -> pkg -> ",
    ),
    "the two themselves": (
        {
            "a.py": "HEAT = 3\n\n\ndef helper():\n    return HEAT\n\n\nx = helper()\n",
            "main.py": "import a\nprint(a.x)\n",
        },
        ["a.py", "helper", "b.py"],
        "Move HEAT first",
    ),
}


@pytest.mark.parametrize("across", [["--across", "."], []], ids=["across", "alone"])
@pytest.mark.parametrize("case", CIRCLES)
def test_move_makes_no_circle(case, across, work, run):
    files, words, says = CIRCLES[case]
    code, _, err = tried(work, run, files, "move", *words, *across)
    assert (code, "import each other in a circle" in err, says in err) == (1, True, True), err


def test_move_takes_no_name_that_means_something_there(work, run):
    files = {
        "a.py": "import json as js\n\nHEAT = 1\n\n\ndef one():\n    return HEAT\n\n\n"
        "def two():\n    return js.dumps(2)\n\n\ndef open():\n    return 3\n",
        "b.py": "HEAT = 5\njs = 6\n\n\ndef read():\n    return open(__file__).read(4)\n",
        "main.py": "import a, b\nprint(a.one(), a.two(), b.HEAT, b.js, b.read())\n",
    }
    for name, taken in (("one", "HEAT"), ("two", "js"), ("open", "open")):
        code, _, err = tried(work, run, files, "move", "a.py", name, "b.py", "--across", ".")
        assert (code, f"{taken} is something else in b.py" in err) == (1, True), err


def test_move_and_annotations_that_are_not_read(work, run):
    head = "from __future__ import annotations\n\n\n"
    files = {
        "a.py": f"{head}def one(x: Later) -> Later:\n    return x\n\n\nclass Later: ...\n",
        "b.py": "x = 1\n",
        "main.py": "import a, b\nprint(a.one(3), b.x)\n",
    }
    code, _, err = tried(work, run, files, "move", "a.py", "one", "b.py", "--across", ".")
    assert (code, "`from __future__ import annotations`" in err) == (1, True), err


LEFT = {
    "a.py": "from pathlib import Path\n\n\ndef helper():\n"
    "    return Path(__file__).suffix, __name__ != 'x'\n\n\ndef other():\n    return 1\n",
    "main.py": "import a\nfrom unittest.mock import patch\n\nwith patch('a.other'):\n"
    "    print(a.helper(), 'a.helper')\n",
    "pyproject.toml": '[project.scripts]\nrun = "a:helper"\n',
    "docs/notes.cfg": "see a.helper\nand data.helper\n",
    "photo.bin": "a.helper \0",
}


def test_move_lists_what_it_leaves(work, run):
    code, out, err = tried(
        work, run, LEFT, "move", "a.py", "helper", "b.py", "--across", ".", "--json"
    )
    assert code == 0, err
    for says in (
        "a.helper is still written at docs/notes.cfg:1, main.py:5, pyproject.toml:2; look",
        "what moved uses __file__ and __name__, which mean another file now",
    ):
        assert says in out, out


# ---- relocate ----
def test_relocate_and_a_local_name(work, run):
    files = {
        "shop/__init__.py": "",
        "shop/oven.py": "HEAT = 3\n",
        "main.py": "from shop import oven\nimport shop.oven\n\n\ndef f(stove):\n"
        "    return oven.HEAT + stove + shop.oven.HEAT\n\n\nprint(f(1))\n",
    }
    words = ["relocate", "shop/oven.py", "shop/stove.py", "--across", "."]
    code, _, err = tried(work, run, files, *words)
    assert code == 0, err
    assert "from shop import stove as oven\n" in (work / "main.py").read_text()


@pytest.mark.parametrize(
    ("main", "says"),
    [
        ("import oven\n\n\ndef f(stove):\n    return oven.HEAT + stove\n\n\nprint(f(1))\n", ""),
        ("import oven\n\nstove = 1\nprint(oven.HEAT + stove)\n", ""),
        ("import oven\n\n\ndef f(stove):\n    return stove\n\n\nprint(f(1), oven.HEAT)\n", ""),
        ("import oven as o\n\n\ndef f(stove):\n    return o.HEAT + stove\n\n\nprint(f(1))\n", ""),
    ],
)
def test_relocate_and_a_plain_import(main, says, work, run):
    files = {"oven.py": "HEAT = 3\n", "main.py": main}
    code, _, err = tried(work, run, files, "relocate", "oven.py", "stove.py", "--across", ".")
    assert (code, says in err) == (1 if says else 0, True), err


def test_relocate_hides_no_builtin_and_no_package(work, run):
    files = {
        "shop/__init__.py": "",
        "shop/oven.py": "HEAT = 3\n",
        "back/__init__.py": "",
        "main.py": "from shop import oven\nprint(list('ab'), oven.HEAT)\n",
        "two.py": "import shop.oven\n\n\ndef f(back):\n    return shop.oven.HEAT + back\n",
    }
    code, _, err = tried(
        work, run, files, "relocate", "shop/oven.py", "shop/list.py", "--across", "."
    )
    assert code == 0, err
    files |= {"main.py": "import two\nprint(two.f(1))\n"}
    (work / "shop/list.py").unlink()
    code, _, err = tried(work, run, files, "relocate", "shop/oven.py", "back", "--across", ".")
    assert (code, "back is something else in two.py" in err) == (1, True), err


def test_relocate_lists_what_it_leaves(work, run):
    files = LEFT | {
        "main.py": "import a\nprint(a.other(), 'see a.py')\n",
        "a.py": LEFT["a.py"] + "\n\nif __name__ == '__main__':\n    print(1)\n",
    }
    code, out, err = tried(work, run, files, "relocate", "a.py", "c.py", "--across", ".", "--json")
    assert code == 0, err
    for says in (
        "a is still written at docs/notes.cfg:1, main.py:2, pyproject.toml:2; look",
        "c.py uses __file__ and __name__, which mean another file now",
    ):
        assert says in out, out


# ---- rename ----
def test_rename_keeps_the_name_that_another_package_has(work, run):
    files = {
        "a.py": "try:\n    from json import loads\nexcept ImportError:\n    def loads(x):\n"
        "        return x\n\n\ndef read():\n    return loads('1')\n",
        "b.py": "from a import loads as l2\nfrom a import loads\nimport a\n"
        "__all__ = ['loads']\nx = [loads('2'), l2('3'), a.loads('4')]\n",
        "main.py": "import a, b\nprint(a.read(), b.x, b.loads('5'))\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "loads", "parse", "--across", ".")
    assert code == 0, err
    new = (work / "a.py").read_text()
    assert "    from json import loads as parse\n" in new
    assert "    def parse(x):\n" in new
    assert "b.parse('5')" in (work / "main.py").read_text()


FAMILY = {
    "base.py": "class Base:\n    size = 1\n\n    def start(self):\n        return 'start'\n\n"
    "    def run(self):\n        return 'run'\n",
    "sub.py": "from base import Base\n\n\nclass Sub(Base):\n    size = 2\n\n    def own(self):\n"
    "        return 'own'\n\n    def run(self):\n        return super().run() + 'sub'\n",
    "main.py": "from base import Base\nfrom sub import Sub\n\ns = Sub()\n"
    "print(s.start(), s.own(), s.run(), Base().run(), s.size)\n",
}


@pytest.mark.parametrize(
    ("file", "old", "new", "says"),
    [
        ("sub.py", "Sub.own", "start", "start is taken by the class Base (base.py:4)"),
        ("base.py", "Base.start", "own", "own is taken by the class Sub (sub.py:7)"),
        ("base.py", "Base.run", "go", ""),
        ("sub.py", "Sub.run", "go", ""),
        ("base.py", "Base.size", "width", "size is also set in the class Sub (sub.py:5)"),
        ("sub.py", "Sub.own", "mine", ""),
    ],
)
def test_rename_in_a_family_of_classes(file, old, new, says, work, run):
    code, _, err = tried(work, run, FAMILY, "rename", file, old, new, "--across", ".")
    assert (code, says in err) == (1 if says else 0, True), err


def test_rename_says_what_it_cannot_see(work, run):
    files = {
        "a.py": "import argparse\n\n\nclass A(argparse.Action):\n    def __init__(self):\n"
        "        self.__x = 1\n\n    def get(self, count):\n"
        "        return f'{count=} {self.__x}'\n",
        "main.py": "import a\nprint(a.A()._A__x)\n",
    }
    code, out, err = tried(work, run, files, "rename", "a.py", "A.get", "take", "--across", ".")
    assert code == 0, err
    assert "A comes from argparse.Action, which is not in the files given" in out
    code, out, err = run("rename", "a.py", "A.__x", "__y", "--across", ".")
    assert code == 0, err
    assert "_A__x is still written at main.py:2" in out
    code, out, err = run("rename", "a.py", "A.take.count", "number")
    assert code == 0, err
    assert "a.py:9 prints the name itself, as {count=}" in out


def test_rename_a_property_with_a_setter(work, run):
    files = {
        "a.py": "class A:\n    @property\n    def size(self):\n        return self._s\n\n"
        "    @size.setter\n    def size(self, value):\n        self._s = value\n\n"
        "    @size.deleter\n    def size(self):\n        del self._s\n",
        "main.py": "from a import A\n\none = A()\none.size = 4\nprint(one.size)\ndel one.size\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "A.size", "width", "--across", ".")
    assert code == 0, err
    assert (work / "a.py").read_text().count("width") == 5


def test_rename_says_whether_a_name_is_taken_or_wrong(work, run):
    (work / "a.py").write_text(
        "one = 1  # not two\ntwo = 2\n\n\ndef f(three):\n    return one + three\n"
    )
    for new, says in (
        ("two", "two is taken (a.py:2)"),
        ("three", "three is taken (a.py:5)"),
        ("no good", "'no good' is not a name that Python can have"),
        ("class", "'class' is not a name that Python can have"),
    ):
        code, _, err = run("rename", "a.py", "one", new)
        assert (code, says in err) == (1, True), err


# ---- all of them ----
@pytest.mark.parametrize(
    "words",
    [
        ["rename", "a.py", "one", "two"],
        ["move", "a.py", "one", "b.py"],
        ["delete", "a.py", "one"],
        ["relocate", "a.py", "c.py"],
    ],
    ids=lambda words: words[0],
)
def test_without_across_it_says_so(words, work, run):
    (work / "a.py").write_text("def one():\n    return 1\n")
    code, out, _ = run(*words, "--dry-run")
    assert (code, "only a.py was searched; give the others with --across" in out) == (0, True), out
    code, out, _ = run(*words, "--dry-run", "--across", ".")
    assert (code, "was searched" in out) == (0, False)


FUTURE = "from __future__ import annotations\n"
ALLOWED = {
    "both files leave annotations unread": {
        "a.py": f"{FUTURE}\n\ndef helper(x: int) -> int:\n    return x\n",
        "b.py": f"{FUTURE}\nx = 1\n",
        "main.py": "import b\nimport a\nprint(a.helper(1))\n",
    },
    "a circle that was there and works": {
        "a.py": "import c\n\n\ndef helper():\n    return 1\n\n\ndef top():\n    return helper()\n",
        "c.py": "import a\n",
        "main.py": "import a\nprint(a.top(), a.helper())\n",
    },
    "a circle for types only": {
        "a.py": "def helper():\n    return 1\n\n\ndef top():\n    return helper()\n",
        "b.py": "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import a\n",
        "main.py": "import b\nimport a\nprint(a.top(), a.helper())\n",
    },
    "a circle in a function": {
        "a.py": "def helper():\n    return 1\n\n\ndef top():\n    return helper()\n",
        "b.py": "def late():\n    import a\n\n    return a.top()\n",
        "main.py": "import b\nimport a\nprint(a.top(), a.helper(), b.late())\n",
    },
}


@pytest.mark.parametrize("name", ALLOWED)
def test_move_goes_on_where_it_is_safe(name, work, run):
    code, _, err = tried(
        work, run, ALLOWED[name], "move", "a.py", "helper", "b.py", "--across", "."
    )
    assert code == 0, err
    assert "def helper" in (work / "b.py").read_text()
    assert (work / "b.py").read_text().count(FUTURE) <= 1


def test_no_note_where_there_is_nothing_to_look_at(work, run):
    files = {
        "a.py": "import abc\nfrom typing import Generic, TypeVar\n\nT = TypeVar('T')\n\n\n"
        "class Box(abc.ABC, Generic[T]):\n    def run(self):\n        return 1\n\n\n"
        "if __name__ == '__main__':\n    print(Box().run())\n",
        "main.py": "import a\nprint(bool(a.Box()))\n",
    }
    for name, text in files.items():
        (work / name).write_text(text)
    for words in (["rename", "a.py", "Box.run", "go"], ["relocate", "a.py", "c.py"]):
        code, out, err = run(*words, "--across", "main.py")
        assert code == 0, err
        assert "comes from" not in out
        assert "mean another file" not in out
    assert ran(work)[:2] == (0, "True\n")


def test_rename_to_a_name_of_a_built_in_class(work, run):
    files = {
        "a.py": "class Bag(dict):\n    def size(self):\n        return len(self)\n",
        "main.py": "import a\nprint(a.Bag(x=1).size(), a.Bag(x=1).get('x'))\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "Bag.size", "get", "--across", ".")
    assert (code, "get is a name of the built-in class dict" in err) == (1, True), err


def test_rename_finds_a_base_that_is_passed_on_or_has_a_type(work, run):
    files = {
        "a.py": "from typing import Generic, TypeVar\n\nT = TypeVar('T')\n\n\n"
        "class Base(Generic[T]):\n    def run(self):\n        return 1\n",
        "b.py": "from a import Base\n",
        "main.py": "from b import Base\n\n\nclass Sub(Base[int]):\n"
        "    def go(self):\n        return self.run()\n\n\nprint(Sub().go())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "Base.run", "go", "--across", ".")
    assert (code, "go is taken by the class Sub (main.py:5)" in err) == (1, True), err
