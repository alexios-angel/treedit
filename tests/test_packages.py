"""Names across packages: new folders, folders without __init__.py, `__all__`, and hidden names."""

import pytest
from test_meaning import ran, tried

ACROSS = ["--across", "."]
F = "def f():\n    return 1\n"


@pytest.mark.parametrize("dest", ["p/sub/b.py", "p/x/y/b.py"])
def test_a_move_to_a_new_folder_of_a_package_makes_packages(dest, work, run):
    files = {"p/__init__.py": "", "p/a.py": F, "main.py": "from p.a import f\nprint(f())\n"}
    code, _, err = tried(work, run, files, "move", "p/a.py", "f", dest, *ACROSS)
    assert code == 0, err
    name = dest.removesuffix(".py").replace("/", ".")
    assert f"from {name} import f" in (work / "main.py").read_text()
    assert (work / dest).with_name("__init__.py").read_text() == ""
    assert sorted(path.name for path in work.iterdir()) == ["main.py", "p"]


# ---- folders without __init__.py ----
@pytest.mark.parametrize(
    ("words", "says"),
    [
        (["move", "lib/a.py", "f", "lib/b.py"], "lib.b"),
        (["move", "lib/a.py", "f", "lib/deep/b.py"], "lib.deep.b"),
        (["move", "lib/a.py", "f", "top.py"], "top"),
        (["relocate", "lib/a.py", "lib/c.py"], "lib.c"),
        (["relocate", "lib/a.py", "other/c.py"], "other.c"),
        (["relocate", "lib", "new"], "new.a"),
        (["relocate", "lib", "in/new"], "in.new.a"),
    ],
)
def test_folders_without_init(words, says, work, run):
    if "in/new" in words:
        words, says = [*words[:2], "inner/new"], "inner.new.a"
    files = {
        "lib/a.py": f"from .k import K\n\n\n{F}\n\ndef g():\n    return f() + K\n",
        "lib/k.py": "K = 2\n",
        "main.py": "import lib.a\nfrom lib.a import f, g\nprint(lib.a.f(), f(), g())\n",
    }
    code, _, err = tried(work, run, files, *words, *ACROSS)
    assert code == 0, err
    assert says in (work / "main.py").read_text()


def test_a_new_folder_beside_the_files(work, run):
    files = {"a.py": F, "main.py": "from a import f\nprint(f())\n"}
    code, _, err = tried(work, run, files, "move", "a.py", "f", "lib/b.py", *ACROSS)
    assert code == 0, err
    assert "from lib.b import f" in (work / "main.py").read_text()


def test_a_file_that_is_imported_by_two_names_stays(work, run):
    files = {
        "lib/a.py": F,
        "lib/main.py": "from a import f\nprint(f())\n",
        "main.py": "from lib.a import f\nprint(f())\n",
    }
    for words in (["move", "lib/a.py", "f", "lib/b.py"], ["relocate", "lib/a.py", "lib/c.py"]):
        code, _, err = tried(work, run, files, *words, *ACROSS)
        assert (code, "a.py is imported by two names: a and lib.a" in err) == (1, True), err


# ---- __all__ ----
OWN = '__all__ = ["size"]\n\n\ndef size():\n    return a.size() + 1\n'


@pytest.mark.parametrize("more", ["", "from os.path import *\n"])
def test_a_rename_leaves_the_all_of_another_name(more, work, run):
    files = {
        "a.py": "def size():\n    return 1\n",
        "g.py": f"import a\n{more}\n{OWN}",
        "main.py": "from g import *\nprint(size())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "size", "brand", *ACROSS)
    assert code == 0, err
    assert '__all__ = ["size"]' in (work / "g.py").read_text()


def test_a_rename_follows_all_through_a_star(work, run):
    files = {
        "a.py": '__all__ = ["size"]\n\n\ndef size():\n    return 1\n',
        "g.py": 'from a import *\n\n__all__ = ["size"]\n',
        "main.py": "from g import *\nprint(size())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "size", "brand", *ACROSS)
    assert code == 0, err
    assert (work / "g.py").read_text().endswith('__all__ = ["brand"]\n')
    assert (work / "main.py").read_text().endswith("print(brand())\n")


# ---- private names ----
PRIVATE = (
    "class A:\n    def __init__(self):\n        self.__v = 1\n\n    def f(self):\n"
    "        return self.__v\n\n    def __g(self):\n        return 2\n\n    def h(self):\n"
    "        return self.__g()\n\n\nclass B(A):\n    pass\n\n\n"
    "class _A(A):\n    pass\n"
)


@pytest.mark.parametrize("name", ["f", "h", "__g"])
def test_a_method_with_private_names_stays_in_its_class(name, work, run):
    files = {"a.py": PRIVATE, "main.py": "import a\nprint(a.B().f(), a.B().h())\n"}
    words = ["move", "a.py", f"A.{name}", "a.py", "--into"]
    code, _, err = tried(work, run, files, *words, "B", *ACROSS)
    assert (code, "that Python ties to the class A" in err) == (1, True), err


# ---- notes ----
def test_what_has_to_run_and_is_not_imported_is_said(work, run):
    files = {
        "reg.py": "R = []\n\n\ndef register(f):\n    R.append(f)\n    return f\n\n\n"
        "class Base:\n    def __init_subclass__(cls):\n        R.append(cls)\n",
        "a.py": "from reg import Base, register\n\n\n@register\ndef one():\n    return 1\n\n\n"
        "class Two(Base):\n    pass\n\n\nclass Three(Exception):\n    pass\n",
        "main.py": "import a, reg\nprint(len(reg.R) >= 0)\n",
    }
    for name, says in (
        ("one", "nothing imports b.py, so the decorator of one may never run"),
        ("Two", "nothing imports b.py, so the base class of Two may never know of it"),
        ("Three", ""),
    ):
        code, out, err = tried(work, run, files, "move", "a.py", name, "b.py", *ACROSS)
        assert code == 0, err
        assert says in out if says else "nothing imports" not in out
        (work / "b.py").unlink()


def test_a_name_in_a_string_that_the_part_uses_is_said(work, run):
    files = {
        "a.py": "from os import getcwd\n\n\ndef helper():\n    return 1\n\n\n"
        "def f():\n    return helper(), bool(getcwd())\n",
        "main.py": "from unittest.mock import patch\nimport a\n"
        "for name in ('a.helper', 'a.getcwd'):\n    with patch(name, lambda: 9):\n"
        "        print(bool(a.f()))\n",
    }
    code, out, err = tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)
    assert code == 0, err
    assert "main.py:3 says 'a.helper', and what moved has its own helper now" in out
    assert "main.py:3 says 'a.getcwd', and what moved has its own getcwd now" in out


@pytest.mark.parametrize(
    "words", [["move", "a.py", "f", "random.py"], ["relocate", "a.py", "random.py"]]
)
def test_a_new_file_with_the_name_of_a_module_of_python_is_said(words, work, run):
    files = {"a.py": F, "main.py": "import a\nprint(a.f())\n"}
    code, out, err = tried(work, run, files, *words, *ACROSS)
    assert code == 0, err
    assert "random is also a module of Python itself, and random.py can hide it" in out


# ---- hidden names ----
@pytest.mark.parametrize("star", ["from a import *", "from b import *"])
def test_a_rename_that_a_star_would_hide_is_refused(star, work, run):
    tool = "def tool():\n    return 5\n"
    files = {
        "a.py": "def helper():\n    return 1\n",
        "b.py": "from a import *\n",
        "m.py": f"{tool}\n\n{star}\n",
        "main.py": "import m\nprint(m.tool())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "helper", "tool", *ACROSS)
    assert (code, f"tool is something else in m.py, which has `{star}`" in err) == (1, True), err


def test_a_move_that_a_star_would_hide_is_refused(work, run):
    files = {
        "a.py": "def tool():\n    return 1\n",
        "b.py": "Z = 1\n",
        "m.py": "def tool():\n    return 5\n\n\nfrom b import *\n",
        "main.py": "import m, a\nprint(m.tool(), a.tool())\n",
    }
    code, _, err = tried(work, run, files, "move", "a.py", "tool", "b.py", *ACROSS)
    assert (code, "tool is something else in m.py, which has `from b import *`" in err) == (1, True)


@pytest.mark.parametrize("init", ["from .core import size\n", "from .core import *\n"])
@pytest.mark.parametrize(
    "words", [["relocate", "p/core.py", "p/size.py"], ["move", "p/core.py", "two", "p/size.py"]]
)
def test_a_module_does_not_take_a_name_of_its_package(init, words, work, run):
    files = {
        "p/__init__.py": init,
        "p/core.py": "def size():\n    return 1\n\n\ndef two():\n    return 2\n",
        "main.py": "import p\nimport p.core as c\nprint(p.size(), c.two())\n",
    }
    code, _, err = tried(work, run, files, *words, *ACROSS)
    assert (code, "the package p has a size already" in err) == (1, True), err


def test_a_rename_does_not_take_the_name_of_a_module_of_the_package(work, run):
    files = {
        "p/__init__.py": "from .core import f\n",
        "p/core.py": F,
        "p/beta.py": "x = 1\n",
        "main.py": "import p.beta\nprint(p.f(), p.beta.x)\n",
    }
    code, _, err = tried(work, run, files, "rename", "p/core.py", "f", "beta", *ACROSS)
    assert (code, "beta is also a module of the package p" in err) == (1, True), err


# ---- not too strict ----
@pytest.mark.parametrize("name", ["A.f", "C.x", "D"])
def test_the_only_statement_leaves_pass(name, work, run):
    text = (
        "class A:\n    # about f\n    def f(self):\n        return 1\n\n\n"
        "class C:\n    x = 1\n\n\nif True:\n    class D:\n        y = 1\n\n\nz = 1\n"
    )
    files = {"a.py": text, "main.py": "import a\nprint(a.z)\n"}
    code, _, err = tried(work, run, files, "delete", "a.py", name, *ACROSS)
    assert code == 0, err
    assert (work / "a.py").read_text().count("    pass\n") == 1
    assert "about f" not in (work / "a.py").read_text() or name != "A.f"


def test_the_only_method_can_move(work, run):
    files = {
        "a.py": "class A:\n    def f(self):\n        return 1\n\n\nclass B:\n    z = 1\n",
        "main.py": "import a\nprint(a.B.z)\n",
    }
    code, _, err = tried(work, run, files, "move", "a.py", "A.f", "a.py", "--into", "B", *ACROSS)
    assert code == 0, err
    assert (work / "a.py").read_text().startswith("class A:\n    pass\n\n\nclass B:\n    z = 1\n")


def test_a_star_that_is_the_cause_is_named(work, run):
    files = {
        "a.py": "def h():\n    return 1\n",
        "b.py": "from a import *\n\n\ndef f():\n    return h()\n",
        "main.py": "import b\nprint(b.f())\n",
    }
    code, _, err = tried(work, run, files, "move", "b.py", "f", "c.py", *ACROSS)
    assert (code, "h can come from `from a import *` (b.py:1)" in err) == (1, True), err
    code, _, err = tried(work, run, files, "move", "a.py", "h", "b.py", *ACROSS)
    assert (code, "h can come from `from a import *` (b.py:1)" in err) == (1, True), err


# ---- JavaScript ----
def test_a_part_does_not_move_to_a_file_that_imports_it(work, run):
    (work / "a.js").write_text("export function b() {\n  return 1;\n}\n")
    (work / "c.js").write_text('import { b } from "./a.js";\n\nconsole.log(b());\n')
    was = (work / "c.js").read_text()
    code, _, err = run("move", "a.js", "b", "c.js")
    assert (code, "c.js has a b already (line 1)" in err) == (1, True), err
    assert (work / "c.js").read_text() == was
    assert run("move", "a.js", "b", "d.js")[0] == 0
    (work / "e.js").write_text("class A {\n  b() {\n    return 1;\n  }\n}\n")
    with (work / "c.js").open("a") as file:
        file.write("\nclass C {\n}\n")
    code, _, err = run("move", "e.js", "A.b", "c.js", "--into", "C")
    assert code == 0, err


# ---- a script of several ----
def test_a_script_that_moves_a_package_and_then_a_part(work, run):
    files = {"p/__init__.py": "", "p/a.py": F, "main.py": "from p.a import f\nprint(f())\n"}
    for name, text in files.items():
        (work / name).parent.mkdir(exist_ok=True)
        (work / name).write_text(text)
    before = ran(work)
    script = "=== relocate p r --across main.py\n=== move r/a.py f r/b.py --across main.py\n"
    code, _, err = run("apply", stdin=script)
    assert (code, ran(work)) == (0, before) or code == 1, err


def test_a_rename_says_where_the_new_name_is_asked_for_already(work, run):
    (work / "a.py").write_text("class Item:\n    def run(self):\n        return 1\n")
    main = 'import a\nprint(getattr(a.Item(), "half", 0))\nprint("half")\n'
    (work / "main.py").write_text(main)
    code, out, err = run("rename", "a.py", "Item.run", "half", *ACROSS)
    said = "main.py:2 asks for 'half' with getattr; look whether it finds this one now"
    assert (code, said in out, "main.py:3" in out) == (0, True, False), out + err


# ---- a name from more than one place ----
STAR = "from a import *\n"
TRY = "try:\n    from a import f\nexcept ImportError:\n"


@pytest.mark.parametrize(
    ("other", "says"),
    [
        ("from a import f\nfrom b import f\n", "from a import g as f\nfrom b import f\n"),
        ("from b import f\nfrom a import f\n", "from b import f\nfrom a import g as f\n"),
        (f"{TRY}    def f():\n        return 0\n", "    from a import g as f\n"),
        (
            "try:\n    from a import f\nexcept ImportError:\n    f = None\n",
            " from a import g as f\n",
        ),
        (
            "import a\nfrom a import f as k\nfrom b import f\nfrom a import f\nk(), a.f()\n",
            "from a import g as k\nfrom b import f\nfrom a import g as f\nk(), a.g()\n",
        ),
        (f"from b import f\n{STAR}", ""),
        (f"{STAR}from b import f\n", ""),
        (f"{STAR}from b import *\n", ""),
        (f"from b import *\n{STAR}", ""),
        (f"def f():\n    return 0\n\n\n{STAR}", ""),
    ],
)
def test_a_name_that_has_more_than_one_source(other, says, work, run):
    files = {
        "a.py": F,
        "b.py": "def f():\n    return 2\n",
        "m.py": f"{other}print(f())\n",
        "main.py": "import a, m\nprint(a.f(), m.f())\n" if says else "import a, m\nprint(a.f())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "f", "g", *ACROSS)
    assert (code, "f can come from more than one place in m.py" in err) == (int(not says), not says)
    assert says in (work / "m.py").read_text()


@pytest.mark.parametrize(
    "other", ["from a import f\nfrom b import f\n", f"from b import f\n{STAR}"]
)
def test_a_name_that_has_more_than_one_source_does_not_move(other, work, run):
    files = {"a.py": F, "b.py": "def f():\n    return 2\n", "new.py": "", "m.py": f"{other}f()\n"}
    files["main.py"] = "import a, m\nprint(a.f(), m.f())\n"
    code, _, err = tried(work, run, files, "move", "a.py", "f", "new.py", *ACROSS)
    assert (code, "f can come from more than one place in m.py" in err) == (1, True), err


def test_the_argument_of_a_lambda_is_its_own(work, run):
    text = 'n = 5\nk = lambda n: n + 1\nt = lambda n: f"{n:>{n}}"\nprint(n, k(n=1), t(n=3))\n'
    code, _, err = tried(work, run, {"main.py": text}, "rename", "main.py", "n", "m")
    assert (code, "k = lambda n: n + 1\n" in (work / "main.py").read_text()) == (0, True), err
    text = "n = 5\nk = lambda x: n + x + n\nprint(k(1))\n"
    code, _, err = tried(work, run, {"main.py": text}, "rename", "main.py", "n", "x")
    assert (code, "x is taken (main.py:2)" in err) == (1, True), err


def test_a_base_class_that_comes_by_a_star(work, run):
    files = {
        "a.py": "class Base:\n    def run(self):\n        return 1\n",
        "b.py": "from a import *\n",
        "main.py": "from b import *\n\n\nclass Sub(Base):\n    def run(self):\n"
        "        return super().run() + 1\n\n\nprint(Sub().run(), Base().run())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "Base.run", "go", *ACROSS)
    assert (code, "super().go()" in (work / "main.py").read_text()) == (0, True), err


def test_what_all_leaves_out_comes_by_no_star(work, run):
    files = {
        "d.py": "def f():\n    return 3\n",
        "e.py": "from d import *\nfrom b import *\n\nprint(f(), g())\n",
        "a.py": F,
        "b.py": '__all__ = ["g"]\n\n\ndef f():\n    return 2\n\n\ndef g():\n    return f()\n',
        "c.py": "from a import *\nfrom b import *\n\nprint(f(), g())\n",
        "main.py": "import c, e\n",
    }
    assert tried(work, run, files, "rename", "b.py", "f", "last", *ACROSS)[0] == 0
    code, _, err = tried(work, run, files, "rename", "a.py", "f", "first", *ACROSS)
    assert (code, "print(first(), g())" in (work / "c.py").read_text()) == (0, True), err


def test_two_imports_as_one_name(work, run):
    files = {
        "a.py": F,
        "b.py": "def f():\n    return 2\n",
        "main.py": "from b import f as x\nfrom a import f as x\n\nprint(x())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "f", "g", *ACROSS)
    assert code == 0, err
    assert "from b import f as x\nfrom a import g as x\n" in (work / "main.py").read_text()


def test_what_a_star_may_hide_does_not_go_along(work, run):
    files = {
        "a.py": F,
        "b.py": "def f():\n    return 2\n",
        "main.py": "from a import f\nfrom b import *\n\n\ndef two():\n    return f() + 1\n\n\n"
        "print(two())\n",
    }
    code, _, err = tried(work, run, files, "move", "main.py", "two", "new.py", *ACROSS)
    assert (code, "f can come from more than one place in main.py" in err) == (1, True), err


def test_a_base_class_that_is_made_here_and_comes_by_a_star(work, run):
    base = "class Base:\n    def run(self):\n        return 1\n"
    files = {
        "a.py": base,
        "main.py": f"from a import *\n\n\n{base}\n\nclass Sub(Base):\n    def run(self):\n"
        "        return super().run() + 1\n\n\nprint(Sub().run(), Base().run())\n",
    }
    code, _, err = tried(work, run, files, "rename", "main.py", "Base.run", "go", *ACROSS)
    assert (code, (work / "a.py").read_text()) == (0, base), err


def test_a_new_name_that_trades_one_place_for_another(work, run):
    text = 'n = 1\n\n\ndef f(len):\n    return n\n\n\nprint(len("ab"), f(0))\n'
    code, _, err = tried(work, run, {"main.py": text}, "rename", "main.py", "n", "len")
    assert (code, "len is taken (main.py:4)" in err) == (1, True), err


def test_a_script_goes_on_where_files_will_be(work, run):
    for name in ("a.py", "p/x.py", "b.py"):
        (work / name).parent.mkdir(exist_ok=True)
        (work / name).write_text(f"NAME = {name!r}\n")
    (work / "p/__init__.py").write_text("")
    script = "=== relocate p r\n=== rename r/x.py NAME OTHER\n"
    code, _, err = run("apply", stdin=script)
    assert (code, "r/x.py gets this path by an earlier edit" in err) == (1, True), err
    script = "=== relocate p r\n=== relocate r/x.py r/y.py\n"
    code, _, err = run("apply", stdin=script)
    assert (code, "r/x.py gets this path by an earlier edit" in err) == (1, True), err
    script = "=== relocate p r\n=== relocate a.py z.py\n=== relocate b.py a.py\n"
    script += "=== sub . NAME NEW\n"
    assert run("apply", stdin=script)[0] == 0
    found = {p.relative_to(work).as_posix(): p.read_text() for p in work.rglob("*.py")}
    assert found == {
        "a.py": "NEW = 'b.py'\n",
        "r/__init__.py": "",
        "r/x.py": "NEW = 'p/x.py'\n",
        "z.py": "NEW = 'a.py'\n",
    }


def test_a_broken_file_without_the_name_is_no_trouble(work, run):
    (work / "a.py").write_text(F)
    (work / "b.py").write_text("def (:\n")
    assert run("rename", "a.py", "f", "first", *ACROSS)[0] == 0
    (work / "b.py").write_text("def (: first\n")
    code, _, err = run("rename", "a.py", "first", "g", *ACROSS)
    assert (code, "this Python cannot read b.py" in err) == (1, True), err


def test_the_only_part_of_a_file_leaves_nothing(work, run):
    (work / "a.py").write_text(F)
    assert run("delete", "a.py", "f")[0] == 0
    assert (work / "a.py").read_text().strip() == ""


def test_a_class_that_has_more_than_one_source(work, run):
    base = "class Base:\n    def {}(self):\n        return 1\n"
    files = {
        "a.py": base.format("run"),
        "b.py": base.format("run"),
        "m.py": "from b import Base\nfrom a import *\n",
        "main.py": "from m import Base\n\nprint(Base().run())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "Base.run", "go", *ACROSS)
    assert (code, "Base can come from more than one place in main.py" in err) == (1, True), err


def test_a_part_that_needs_its_new_file_when_that_is_loaded(work, run):
    files = {
        "b.py": "SIZE = 1\n",
        "main.py": "import b\n\n\nclass Two:\n    size = b.SIZE\n\n\ndef f():\n"
        "    return b.SIZE\n\n\nprint(Two.size, f())\n",
    }
    code, _, err = tried(work, run, files, "move", "main.py", "Two", "b.py")
    assert (code, "line 5 of main.py uses b by its full name" in err) == (1, True), err
    assert tried(work, run, files, "move", "main.py", "f", "b.py")[0] == 0


@pytest.mark.parametrize(
    "words",
    [
        ["move", "x/a.py", "f", "x/b.py"],
        ["rename", "x/a.py", "f", "h"],
        ["relocate", "x/a.py", "x/c.py"],
        ["relocate", "x/lib", "x/more"],
    ],
)
def test_two_programs_with_files_of_one_name(words, work, run):
    main = "from a import f, g\nfrom lib.z import f as f2\n\nprint(f(), g(), f2())\n"
    for name in ("x", "y"):
        for file, text in (("a.py", f"{F}\n\ndef g():\n    return 2\n"), ("main.py", main)):
            (work / name / "lib").mkdir(parents=True, exist_ok=True)
            (work / name / file).write_text(text)
        (work / name / "lib/z.py").write_text(F)
        (work / name / "a").mkdir()  # for Python a file goes before a plain folder
    before, mine = ran(work / "x"), (work / "y/main.py").read_text()
    code, _, err = run(*words, *ACROSS)
    assert (code, ran(work / "x"), ran(work / "y")) == (0, before, before), err
    assert (work / "x/main.py").read_text() != main
    assert (work / "y/main.py").read_text() == mine


def test_a_file_with_the_name_of_a_module_of_python(work, run):
    files = {
        "main.py": "import json\nfrom tools.json import f\n\nprint(json.dumps(1), f())\n",
        "tools/json.py": f"{F}\n\ndef g():\n    return 2\n",
    }
    code, _, err = tried(work, run, files, "move", "tools/json.py", "f", "tools/b.py", *ACROSS)
    assert (code, "from tools.b import f\n" in (work / "main.py").read_text()) == (0, True), err


def test_the_name_that_others_import_a_file_by(work, run):
    files = {
        "lib/a.py": F,
        "lib/b.py": "K = 2\n",
        "main.py": "import sys\n\nsys.path.insert(0, 'lib')\n"
        "from lib.a import f\nfrom b import K\n\nprint(f(), K)\n",
    }
    assert tried(work, run, files, "relocate", "lib/a.py", "lib/c.py", *ACROSS)[0] == 0
    assert "from lib.a" not in (work / "main.py").read_text()


def test_a_file_in_a_package_has_no_short_name(work, run):
    files = {
        "pk/__init__.py": "",
        "pk/core.py": F,
        "main.py": "from pk.core import f\n\ntry:\n    import core\nexcept ImportError:\n"
        "    core = None\nprint(f(), core)\n",
    }
    code, _, err = tried(work, run, files, "move", "pk/core.py", "f", "pk/new.py", *ACROSS)
    assert code == 0, err


def test_a_new_folder_outside_a_package_stays_plain(work, run):
    files = {"a.py": F, "main.py": "from a import f\n\nprint(f())\n"}
    assert tried(work, run, files, "move", "a.py", "f", "lib/b.py", *ACROSS)[0] == 0
    assert not (work / "lib/__init__.py").exists()


def test_a_star_does_not_hide_what_python_brings(work, run):
    files = {
        "a.py": F,
        "main.py": "from a import *\n\n\ndef two():\n    return len('ab')\n\n\nprint(two(), f())\n",
    }
    assert tried(work, run, files, "move", "main.py", "two", "b.py")[0] == 0


def test_names_with_two_lines_that_python_does_not_tie(work, run):
    text = (
        "class A:\n    def f(self):\n        class In:\n            def g(self):\n"
        "                self.__v = self.__class__.__name__\n                return self.__v\n\n"
        "        return In().g(), self.__class__.__name__\n\n\n"
        "class B(A):\n    pass\n\n\nprint(B().f())\n"
    )
    code, _, err = tried(
        work, run, {"main.py": text}, "move", "main.py", "A.f", "main.py", "--into", "B"
    )
    assert code == 0, err


def test_a_name_that_only_a_star_brings_is_not_of_this_file(work, run):
    files = {"a.py": F, "main.py": "from a import *\n\nprint(f())\n"}
    code, _, err = tried(work, run, files, "rename", "main.py", "f", "sum", *ACROSS)
    said = "f can come from `from a import *` (main.py:1); start from the file that makes it"
    assert (code, said in err) == (1, True), err


def test_what_a_file_needs_early_does_not_go_to_its_end(work, run):
    files = {
        "a.py": "K = 1\n",
        "b.py": "K = 5\n",
        "main.py": "from b import *\nfrom a import K\n\nX = K + 1\nprint(X)\n",
    }
    code, _, err = tried(work, run, files, "move", "a.py", "K", "main.py", *ACROSS)
    assert (code, "main.py needs K on line 4 already" in err) == (1, True), err
    files["main.py"] = "from b import *\nfrom a import K\n\n\ndef f():\n    return K\n"
    assert tried(work, run, files, "move", "a.py", "K", "main.py", *ACROSS)[0] == 0


TOOL = "def tool():\n    return 5\n"


@pytest.mark.parametrize(
    ("home", "other", "new", "code"),
    [
        (F, f"{TOOL}\n\nfrom a import *\n", "tool", 1),
        (F, f"{TOOL}\n\nfrom a import *\n", "_tool", 0),
        (f'__all__ = ["g"]\ng = 1\n\n\n{F}', f"{TOOL}\n\nfrom a import *\n", "tool", 0),
        (F, "from b import *\nfrom a import *\n", "tool", 1),
        (F, "from a import f as k\nfrom a import *\n\ntool = f\n", "g", 0),
        (F, "from a import f as f2\nfrom a import *\nfrom c import *\n\ntool = f2\n", "g", 1),
    ],
)
def test_what_a_star_can_hide(home, other, new, code, work, run):
    files = {
        "a.py": home,
        "b.py": TOOL,
        "c.py": "def f():\n    return 3\n",
        "m.py": other,
        "main.py": "import m, a\nprint(m.tool())\n",
    }
    assert tried(work, run, files, "rename", "a.py", "f", new, *ACROSS)[0] == code


def test_a_decorator_in_a_file_that_is_loaded_needs_no_note(work, run):
    (work / "p").mkdir()
    (work / "p/__init__.py").write_text("")
    (work / "p/b.py").write_text("B = 1\n")
    one = "@atexit.register\ndef one():\n    return 1\n"
    (work / "a.py").write_text(f"import atexit\n\n\n{one}")
    (work / "main.py").write_text("import p.b\n\nprint(p.b.B)\n")
    code, out, _ = run("move", "a.py", "one", "p/__init__.py", *ACROSS, "--dry-run")
    assert (code, "may never run" in out) == (0, False), out
    code, out, _ = run("move", "a.py", "one", "p/c.py", *ACROSS, "--dry-run")
    assert (code, "may never run" in out) == (0, True), out


def test_a_module_whose_name_no_star_brings(work, run):
    files = {
        "p/__init__.py": "from .core import *\n",
        "p/core.py": "_size = 1\ntwo = 2\n",
        "main.py": "import p\nprint(p.two)\n",
    }
    assert tried(work, run, files, "relocate", "p/core.py", "p/_size.py", *ACROSS)[0] == 0


def test_a_class_that_takes_a_name_from_outside_as_its_own(work, run):
    use = "\n\nclass C:\n    size = size\n\n\nprint(C.size)\n"
    files = {"a.py": f"size = 1\n{use}", "main.py": f"from a import size\n{use}"}
    code, _, err = tried(work, run, files, "rename", "a.py", "size", "big", *ACROSS)
    assert (code, (work / "main.py").read_text().count("size = big")) == (0, 1), err


def test_a_new_module_name_that_a_star_passes_on(work, run):
    files = {
        "p/__init__.py": "",
        "p/core.py": F,
        "p/b.py": "from . import core\n\ndef two():\n    return core.f() + 1\n",
        "p/c.py": "from p.d import size\nfrom p.b import *\n\nprint(size(), two())\n",
        "p/d.py": "def size():\n    return 9\n",
        "main.py": "import p.c\n",
    }
    code, _, err = tried(work, run, files, "relocate", "p/core.py", "p/size.py", *ACROSS)
    assert (code, "size is something else in c.py" in err) == (1, True), err
    assert tried(work, run, files, "relocate", "p/core.py", "p/more.py", *ACROSS)[0] == 0


@pytest.mark.parametrize("body", ["def f(x=b.K):\n    return x\n", "f = lambda x=b.K: x\n"])
def test_a_default_is_read_when_the_file_is_loaded(body, work, run):
    files = {"b.py": "K = 1\n", "main.py": f"import b\n\n\n{body}\n\nprint(f())\n"}
    code, _, err = tried(work, run, files, "move", "main.py", "f", "b.py")
    assert (code, "uses b by its full name" in err) == (1, True), err


def test_a_move_that_the_star_of_another_file_hides(work, run):
    files = {
        "a.py": "def tool():\n    return 1\n",
        "b.py": "B = 1\n",
        "c.py": TOOL,
        "m.py": "from c import *\nfrom b import *\n",
        "main.py": "from m import tool\n\nprint(tool())\n",
    }
    code, _, err = tried(work, run, files, "move", "a.py", "tool", "b.py", *ACROSS)
    assert (code, "m.py has tool from c.py by `import *`" in err) == (1, True), err


def test_lines_go_as_they_are(work, run):
    (work / "a.py").write_text(F)
    code, _, err = run("delete", "a.py", "2-2")
    assert (code, "would break the python in a.py" in err) == (1, True), err


def test_what_a_lambda_uses_is_read_later(work, run):
    files = {"b.py": "K = 1\n", "main.py": "import b\n\nf = lambda: b.K\n\nprint(f())\n"}
    code, _, err = tried(work, run, files, "move", "main.py", "f", "b.py")
    assert code == 0, err


def test_a_base_class_that_can_be_one_of_two(work, run):
    base = "class Base:\n    def run(self):\n        return 1\n"
    files = {
        "a.py": base,
        "b.py": base,
        "main.py": "from a import Base\nfrom b import Base\n\n\nclass Sub(Base):\n"
        "    def run(self):\n        return super().run() + 1\n\n\nprint(Sub().run())\n",
    }
    for words in (["main.py", "Sub.run"], ["b.py", "Base.run"]):
        code, _, err = tried(work, run, files, "rename", *words, "go", *ACROSS)
        assert code == 1, err


def test_a_member_of_a_family_whose_other_class_can_be_one_of_two(work, run):
    files = {
        "a.py": "class Top:\n    def run(self):\n        return 1\n",
        "b.py": "from a import Top\n\n\nclass Low(Top):\n    pass\n",
        "c.py": "def Low():\n    return 3\n",
        "main.py": "from c import Low\nfrom b import *\n\nprint(Low().run())\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "Top.run", "go", *ACROSS)
    assert (code, "Low can come from more than one place in main.py" in err) == (1, True), err


def test_a_class_with_a_field_of_its_own_name(work, run):
    files = {
        "a.py": "class size:\n    size: int = 2\n\n    def run(self):\n        return self.size\n"
        "\n\ndef out():\n    return size().run()\n",
        "main.py": "from a import size\n\nprint(size().run(), size.size)\n",
    }
    code, _, err = tried(work, run, files, "rename", "a.py", "size", "big", *ACROSS)
    assert code == 0, err
    assert (work / "a.py").read_text().startswith("class big:\n    size: int = 2\n")


@pytest.mark.parametrize("use", ["from a import f as g", "import a", "import a as g"])
def test_a_part_does_not_move_to_a_file_that_calls_it_something_else(use, work, run):
    said = "g" if use.startswith("from") else f"{use.split()[-1]}.f"
    files = {"a.py": F, "b.py": f"{use}\n\n\ndef two():\n    return {said}() + 1\n"}
    files["main.py"] = "from b import two\n\nprint(two())\n"
    code, _, err = tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)
    assert (code, f"b.py calls it {said}" in err) == (1, True), err


def test_an_import_as_that_nothing_uses_goes(work, run):
    files = {"a.py": F, "main.py": "from a import f as g\n\nprint(1)\n"}
    assert tried(work, run, files, "move", "a.py", "f", "main.py", *ACROSS)[0] == 0
    assert "import" not in (work / "main.py").read_text()


# ---- imports that go along ----
PACKAGES = """import os
import os.path
import xml.dom
import xml.etree.ElementTree


def one():
    return os.path.join("a", "b")


def two():
    return os.sep


def three():
    return xml.etree.ElementTree.Element("a").tag


def four():
    return len(os.sep) + len(xml.dom.__name__)
"""


@pytest.mark.parametrize(
    ("name", "goes"),
    [
        ("one", ["import os.path"]),
        ("two", ["import os"]),
        ("three", ["import xml.etree.ElementTree"]),
        ("four", ["import os", "import xml.dom"]),
    ],
)
def test_two_imports_of_one_package_are_no_two_values(name, goes, work, run):
    calls = ", ".join(f"a.{one}()" for one in ("one", "two", "three", "four") if one != name)
    main = f"import a\nfrom a import {name}\n\nprint({name}(), {calls})\n"
    files = {"a.py": PACKAGES, "main.py": main}
    code, _, err = tried(work, run, files, "move", "a.py", name, "b.py", *ACROSS)
    assert code == 0, err
    lines = (work / "b.py").read_text().splitlines()
    assert sorted(line for line in lines if line.startswith("import")) == goes


def test_a_package_that_is_used_as_a_value_takes_all_its_imports(work, run):
    a = "import os\nimport os.path\n\n\ndef f():\n    return [os][0].sep\n"
    files = {"a.py": a, "main.py": "from a import f\n\nprint(f())\n"}
    assert tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)[0] == 0
    assert (work / "b.py").read_text().startswith("import os\nimport os.path\n")


def test_an_import_in_a_try_can_be_put_there_by_hand(work, run):
    a = "try:\n    import tomllib\nexcept ImportError:\n    tomllib = None\n\n\n"
    a += "def f():\n    return tomllib.loads('a = 1')\n"
    files = {"a.py": a, "main.py": "from a import f\n\nprint(f())\n", "b.py": "B = 1\n"}
    code, _, err = tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)
    assert (code, "import it there by hand first" in err) == (1, True), err
    files["b.py"] = "import json as tomllib\n\nB = tomllib\n"
    assert tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)[0] == 1
    files["b.py"] = "import tomllib\n\nB = 1\n"
    code, _, err = tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)
    assert code == 0, err


# ---- what a user has to look at ----
def test_imports_that_nothing_uses_any_more_are_one_note(work, run):
    a = "import json\nimport os\nimport sys\nfrom re import sub as swap\n\n\n"
    a += (
        "def f():\n    return swap('a', os.curdir, json.dumps('a'))\n\n\n"
        "def g():\n    return os.curdir\n"
    )
    files = {"a.py": a, "main.py": "from a import f\n\nprint(f())\n"}
    (work / "a.py").write_text(a)
    code, out, _ = run("move", "a.py", "f", "b.py", *ACROSS, "--dry-run")
    assert (code, out.count("no longer uses")) == (0, 1), out
    assert "a.py no longer uses its import of json, swap; take it out" in out
    assert "no longer uses" not in run("move", "a.py", "g", "b.py", *ACROSS, "--dry-run")[1]
    assert tried(work, run, files, "move", "a.py", "f", "b.py", *ACROSS)[0] == 0


def test_a_method_in_another_class_is_no_more_in_the_old_one(work, run):
    a = "class A:\n    def run(self, n=1):\n        return self.run(0) if n else 1\n\n    x = 1\n"
    (work / "a.py").write_text(f"{a}\n\nclass B:\n    y = 1\n\n\nprint(A().run())\n")
    (work / "main.py").write_text("import a\n\none = a.A()\none.run()\n")
    code, out, _ = run("move", "a.py", "A.run", "a.py", "--into", "B", *ACROSS, "--dry-run")
    assert (code, "look: .run is used at a.py:12, main.py:4; A has it no more" in out) == (0, True)
    (work / "b.py").write_text("class C:\n    z = 1\n")
    code, out, _ = run("move", "a.py", "A.run", "b.py", "--into", "C", *ACROSS, "--dry-run")
    assert (code, "look: .run is used at a.py:9, main.py:4; A has it no more" in out) == (0, True)
    assert "look:" not in run("move", "a.py", "A.x", "a.py", "--into", "B", "--dry-run")[1]


def test_every_place_that_is_left_to_the_user_is_told(work, run):
    (work / "a.py").write_text(F)
    (work / "notes.txt").write_text("f\n" * 21)
    code, out, _ = run("rename", "a.py", "f", "go", "--across", "notes.txt")
    assert (code, "notes.txt:21; look whether" in out) == (0, True), out
