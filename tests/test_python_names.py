"""Python names across files: refs, rename, move, relocate and repoint. The files are really run."""

import subprocess
import sys

import pytest

OVEN = '''"""The oven."""

import os
from .units import DEGREES
from . import units

__all__ = ["bake", "Tray"]
HEAT = 3


def bake(count, heat=1):
    """bake things."""
    total = count * heat * HEAT * DEGREES * units.DEGREES  # bake for long
    return total + len(os.sep) - 1


def again(bake):
    return [bake for bake in range(bake)]


class Tray:
    heat = HEAT

    def fill(self, count):
        self.count = count
        return self.fill(0) if count > 5 else bake(self.heat)


def both():
    count = bake(2, heat=HEAT) + bake(count=1)
    return count
'''
FILES = {
    "shop/__init__.py": 'from shop.oven import Tray, bake\n\n__all__ = ["Tray", "bake"]\n',
    "shop/oven.py": OVEN,
    "shop/units.py": "DEGREES = 1\n",
    "shop/sub/__init__.py": "",
    "use.py": """import importlib

import shop.oven
import shop.oven as fire
from shop import bake, oven
from shop.oven import bake as b


def work(thing=None, words="shop.oven"):
    print("bake", file=__import__("sys").stderr)
    late = importlib.import_module("shop.oven")
    more = thing.bake if thing else 0
    return [bake(1), b(2), fire.bake(3), oven.bake(4), shop.oven.bake(5), late.HEAT, more]


def shadow():
    bake = 5
    return bake
""",
    "late.py": """def late():
    from shop.oven import bake

    oven = 5  # a local of the same spelling
    return bake(oven)
""",
}


@pytest.fixture
def shop(work):
    for name, text in FILES.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    return work


def result(folder, code="import use, late; print(use.work(), late.late())"):
    """Run the files in a Python of their own."""
    done = subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True)
    assert not done.returncode, done.stderr
    return done.stdout


def texts(folder):
    return {p.relative_to(folder).as_posix(): p.read_text() for p in folder.rglob("*.py")}


# ---- refs and rename ----
def test_refs_follow_imports_and_not_words(shop, run):
    code, out, _ = run("refs", "shop/oven.py", "bake", "--across", ".")
    assert code == 0
    places = [line.split()[0] for line in out.splitlines() if ".py:" in line]
    oven, late, use = [7, 11, 26, 30, 30], [2, 5], [5, 6, 13, 13, 13, 13]
    assert places == [
        *(f"shop/oven.py:{line}" for line in oven),
        *(f"late.py:{line}" for line in late),
        *(f"use.py:{line}" for line in use),
        *("shop/__init__.py:1", "shop/__init__.py:3"),
    ]


def test_rename_reaches_every_use(shop, run):
    before = result(shop)
    code, out, _ = run("rename", "shop/oven.py", "bake", "roast", "--across", ".")
    assert code == 0
    new = texts(shop)
    assert result(shop) == before
    assert '__all__ = ["roast", "Tray"]' in new["shop/oven.py"]
    assert "roast(2, heat=HEAT) + roast(count=1)" in new["shop/oven.py"]
    assert "def again(bake):\n    return [bake for bake in range(bake)]" in new["shop/oven.py"]
    assert "from shop.oven import roast as b\n" in new["use.py"]
    assert "[roast(1), b(2), fire.roast(3), oven.roast(4), shop.oven.roast(5)" in new["use.py"]
    assert "thing.bake" in new["use.py"]
    assert "    bake = 5\n    return bake" in new["use.py"]
    assert "bake is still written at shop/oven.py:12" in out


@pytest.mark.parametrize(
    ("old", "new", "after"),
    [
        ("bake.count", "n", ["def bake(n, heat=1)", "total = n * heat", "bake(n=1)"]),
        ("both.count", "sum_", ["sum_ = bake(2", "return sum_\n", "def bake(count,"]),
        ("Tray.fill", "load", ["def load(self", "self.load(0)"]),
        ("Tray.heat", "warm", ["warm = HEAT", "bake(self.warm)", "heat=HEAT"]),
        ("Tray.count", "seen", ["self.seen = count"]),
    ],
)
def test_rename_inside_a_function_or_a_class(shop, run, old, new, after):
    before = result(shop)
    assert run("rename", "shop/oven.py", old, new)[0] == 0
    text = (shop / "shop/oven.py").read_text()
    assert [words for words in after if words not in text] == []
    assert result(shop) == before


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("bake", "HEAT", "taken"),
        ("bake.count", "HEAT", "taken"),  # it would hide the HEAT that bake reads
        ("nothing", "x", "'nothing' is not a name at the top of the file"),
        ("both.nothing", "x", "not a name in both"),
        ("missing.x", "y", "no function or class is called missing"),
        ("bake", "not valid", "is not a name that Python can have"),
    ],
)
def test_a_rename_that_changes_a_meaning_is_refused(shop, run, old, new, says):
    code, _, err = run("rename", "shop/oven.py", old, new, "--across", ".")
    assert (code, says in err) == (1, True), err
    assert texts(shop) == FILES


def test_an_imported_name_gets_an_as(shop, run):
    before = result(shop)
    assert run("rename", "late.py", "late", "later")[0] == 0
    assert run("rename", "late.py", "later", "late")[0] == 0
    assert run("rename", "use.py", "bake", "cook")[0] == 0
    text = (shop / "use.py").read_text()
    assert "from shop import bake as cook, oven\n" in text
    assert "[cook(1), b(2), fire.bake(3)" in text
    assert result(shop) == before


def test_a_file_python_cannot_read_stops_a_rename_that_would_miss_it(shop, run):
    (shop / "broken.py").write_text("bake(:\n")
    code, _, err = run("rename", "shop/oven.py", "bake", "roast", "--across", ".")
    assert (code, "this Python cannot read broken.py (line 1" in err) == (1, True)
    assert (shop / "use.py").read_text() == FILES["use.py"]


def test_a_part_in_use_is_not_deleted(shop, run):
    code, _, err = run("delete", "shop/oven.py", "bake", "--across", ".")
    assert (code, "late.py:2" in err) == (1, True)


# ---- move ----
def test_a_function_moves_with_its_imports(shop, run):
    before = result(shop, "import use; print(use.shadow(), use.b(2))")
    code, _, err = run("move", "shop/oven.py", "bake", "shop/heat.py", "--across", ".")
    assert (code, "cannot be loaded. Move HEAT first" in err) == (1, True)
    assert run("move", "shop/oven.py", "HEAT", "shop/units.py", "--across", ".")[0] == 0
    code, _, err = run("move", "shop/oven.py", "bake", "shop/heat.py", "--across", ".")
    assert code == 0, err
    new = texts(shop)
    assert new["shop/heat.py"].startswith(
        "import os\nfrom shop import units\nfrom shop.units import DEGREES, HEAT\n\n\ndef bake("
    )
    assert "from .heat import bake\n" in new["shop/oven.py"]
    assert "from shop.heat import bake\n" in new["shop/__init__.py"]
    assert "from shop.heat import bake as b\n" in new["use.py"]
    use = "[bake(1), b(2), shop.heat.bake(3), shop.heat.bake(4), shop.heat.bake(5)"
    assert use in new["use.py"]
    assert "    from shop.heat import bake\n\n    oven = 5" in new["late.py"]
    assert result(shop, "import use; print(use.shadow(), use.b(2))") == before


def test_a_variable_moves_and_layout_stays(shop, run):
    (shop / "use.py").write_text(
        "from shop.oven import (\n    HEAT,\n    Tray,  # flat\n    bake,\n)\n\n"
        "def work():\n    return bake(HEAT), Tray.heat\n"
    )
    before = result(shop)
    assert run("move", "shop/oven.py", "HEAT", "shop/units.py", "--across", ".")[0] == 0
    new = texts(shop)
    assert new["shop/units.py"] == "DEGREES = 1\nHEAT = 3\n"
    assert new["use.py"].startswith(
        "from shop.oven import (\n    Tray,  # flat\n    bake,\n)\nfrom shop.units import HEAT\n"
    )
    assert "from .units import DEGREES, HEAT\n" in new["shop/oven.py"]
    assert result(shop) == before


def test_a_part_comes_home_and_its_import_goes(shop, run):
    before = result(shop)
    run("move", "shop/oven.py", "again", "shop/units.py", "--across", ".")
    (shop / "shop/oven.py").write_text(
        (shop / "shop/oven.py")
        .read_text()
        .replace("import os\n", "import os\nfrom .units import again\n")
    )
    assert run("move", "shop/units.py", "again", "shop/oven.py", "--across", ".")[0] == 0
    text = (shop / "shop/oven.py").read_text()
    assert "def again(bake):" in text
    assert "import again" not in text
    assert (shop / "shop/units.py").read_text() == "DEGREES = 1\n"
    assert result(shop) == before


def test_a_method_moves_into_a_class(shop, run):
    (shop / "shop/racks.py").write_text("class Rack:\n    heat = 1\n")
    code, _, err = run("move", "shop/oven.py", "Tray.fill", "shop/racks.py")
    assert (code, "say the class it goes to" in err) == (1, True)
    code, _, err = run("move", "shop/oven.py", "Tray.fill", "shop/racks.py", "--into", "Rack")
    assert code == 0, err
    text = (shop / "shop/racks.py").read_text()
    assert "    heat = 1\n\n    def fill(self, count):\n" in text
    assert "from shop.oven import bake\n" in text
    assert "class Tray:\n    heat = HEAT\n\n\ndef both" in (shop / "shop/oven.py").read_text()


def test_a_move_that_cannot_be_is_refused(shop, run):
    (shop / "taken.py").write_text("def both(): ...\n")
    for words, says in (
        (("shop/oven.py", "both", "taken.py"), "both is there already"),
        (("shop/oven.py", "both", "notes.md"), "cannot go to a markdown file"),
        (("shop/oven.py", "Tray", "shop/oven.py", "--into", "Tray"), "cannot go into itself"),
    ):
        code, _, err = run("move", *words)
        assert (code, says in err) == (1, True), err
    assert not (shop / "notes.md").exists()


def test_a_star_import_that_brought_the_name_gets_its_new_home(work, run):
    (work / "a.py").write_text("def one():\n    return 1\n\n\nTWO = 2\n")
    (work / "star.py").write_text("from a import *\n\nprint(one(), TWO)\n")
    assert run("move", "a.py", "one", "b.py", "--across", ".")[0] == 0
    assert (work / "star.py").read_text().startswith("from a import *\nfrom b import one\n")
    assert result(work, "import star") == "1 2\n"


# ---- relocate ----
def test_a_file_gets_another_name(shop, run):
    before = result(shop)
    code, out, err = run("relocate", "shop/oven.py", "shop/stove.py", "--across", ".", "--dry-run")
    assert code == 0, err
    assert texts(shop) == FILES
    code, out, _ = run("relocate", "shop/oven.py", "shop/stove.py", "--across", ".")
    assert code == 0
    assert "shop.oven is now shop.stove; 3 other files changed" in out
    new = texts(shop)
    assert "shop/oven.py" not in new
    assert new["shop/stove.py"] == OVEN
    assert (
        "import shop.stove\nimport shop.stove as fire\nfrom shop import bake, stove\n"
        in new["use.py"]
    )
    assert 'import_module("shop.stove")' in new["use.py"]
    assert "stove.bake(4), shop.stove.bake(5)" in new["use.py"]
    assert 'words="shop.oven"' in new["use.py"]
    assert "shop.oven is still written at use.py:9" in out
    assert "    oven = 5  # a local" in new["late.py"]
    assert result(shop) == before


def test_a_file_goes_to_another_package(shop, run):
    before = result(shop)
    assert run("relocate", "shop/oven.py", "shop/sub", "--across", ".")[0] == 0
    new = texts(shop)
    assert "from ..units import DEGREES\nfrom .. import units\n" in new["shop/sub/oven.py"]
    assert "from shop.sub import oven\n" in new["use.py"]
    assert result(shop) == before


def test_a_package_moves_with_all_in_it(shop, run):
    (shop / "shop/sub/deep.py").write_text(
        "from ..units import DEGREES\nfrom . import twin\nfrom shop.sub.twin import TWO\n\n"
        "def deep():\n    return DEGREES + twin.TWO + TWO\n"
    )
    (shop / "shop/sub/twin.py").write_text("TWO = 2\n")
    (shop / "main.py").write_text(
        "import shop.sub.deep\nfrom shop.sub import deep as d, twin\nfrom shop import sub\n\n"
        "print(shop.sub.deep.deep(), d.deep(), twin.TWO, sub.twin.TWO)\n"
    )
    before = result(shop, "import main")
    code, out, err = run("relocate", "shop/sub", "shop/back/inner", "--across", ".")
    assert code == 0, err
    assert "shop/back is new in a package, so it gets an __init__.py" in out
    new = texts(shop)
    assert new["shop/back/__init__.py"] == ""
    assert new["shop/back/inner/deep.py"].startswith(
        "from ...units import DEGREES\nfrom . import twin\nfrom shop.back.inner.twin import TWO\n"
    )
    assert "from shop.back import inner\n" in new["main.py"]
    assert not (shop / "shop/sub").exists()
    assert result(shop, "import main") == before


def test_a_relocate_that_fails_its_check_is_put_back(shop, run):
    code, _, _ = run("relocate", "shop/sub", "shop/a/b", "--across", ".", "--check", "exit 3")
    assert code == 1
    assert texts(shop) == FILES
    assert not (shop / "shop/a").exists()


def test_a_relocate_that_cannot_be_is_refused(shop, run):
    (shop / "notes.md").write_text("# A\n")
    for words, says in (
        (("shop/units.py", "shop/oven.py"), "is there already"),
        (("shop/units.py", "shop/units.txt"), "has to end in .py"),
        (("shop", "shop/sub/inner"), "cannot go into itself"),
        (("notes.md", "more.md"), "only on: python"),
    ):
        code, _, err = run("relocate", *words)
        assert (code, says in err) == (1, True), err
    assert texts(shop) == FILES


# ---- repoint ----
WAYS = """import os
import os.path as p
from os import path
from os.path import join
from os.path import join as j, basename


def work():
    def inner():
        from os.path import join

        return join("i", "n")

    first = [os.path.join("a", "b"), p.join("c", "d"), path.join("e", "f"), join("g", "h")]
    return [*first, j("k", "l"), basename("/x/y"), inner(), os.sep, "os.path.join"]
"""


def slashes(text):
    """Windows joins with other ones than posixpath."""
    return text.replace("\\\\", "/").replace("\\", "/")


def test_a_name_is_replaced_however_it_is_imported(work, run):
    (work / "a.py").write_text(WAYS)
    before = result(work, "import a; print(a.work())")
    assert run("repoint", "a.py", "os.path.join", "posixpath.join")[0] == 0
    text = (work / "a.py").read_text()
    assert 'posixpath.join("a", "b"), posixpath.join("c", "d"), join("e", "f")' in text
    assert "import os.path as p" not in text
    assert "from os import path" not in text
    assert "import os\n" in text
    assert "from os.path import basename\n" in text
    assert '"os.path.join"]' in text
    assert slashes(result(work, "import a; print(a.work())")) == slashes(before)


def test_a_colon_says_where_the_module_ends(work, run):
    (work / "a.py").write_text(
        "import os\nfrom os import getcwd\n\nprint(str(os.getcwd()), str(getcwd()))\n"
    )
    before = result(work, "import a")
    assert run("repoint", "a.py", "os.getcwd", "pathlib:Path.cwd")[0] == 0
    text = (work / "a.py").read_text()
    assert "import os" not in text
    assert "print(str(pathlib.Path.cwd()), str(Path.cwd()))" in text
    assert result(work, "import a") == before


def test_a_new_name_never_hides_another(work, run):
    (work / "a.py").write_text(
        "from os import path\nfrom shlex import join\n\nprint(path.join('a', 'b'), join(['c d']))\n"
    )
    before = result(work, "import a")
    assert run("repoint", "a.py", "os.path.join", "posixpath.join")[0] == 0
    assert "posixpath.join('a', 'b'), join(" in (work / "a.py").read_text()
    assert slashes(result(work, "import a")) == slashes(before)
    inner = "from os import getcwd\n\n\ndef f(Path):\n    return getcwd(), Path\n"
    (work / "b.py").write_text(inner)
    code, _, err = run("repoint", "b.py", "os.getcwd", "pathlib:Path.cwd")
    assert (code, "Path is something else in b.py" in err) == (1, True)


def test_a_name_can_get_longer(shop, run):
    assert run("repoint", ".", "shop.oven.Tray", "shop.oven.Tray.Flat")[0] == 1  # nobody uses it
    (shop / "a.py").write_text(
        "from shop import oven\nfrom shop.oven import Tray as T\n\nx = [oven.Tray, T]\n"
    )
    assert run("repoint", "a.py", "shop.oven.Tray", "shop.oven.Tray.Flat")[0] == 0
    assert "x = [oven.Tray.Flat, T.Flat]" in (shop / "a.py").read_text()


def test_a_repoint_that_cannot_be_is_refused(work, run):
    (work / "a.py").write_text("from os import getcwd\n\nPath = 3\nprint(getcwd(), Path)\n")
    code, _, err = run("repoint", "a.py", "os.getcwd", "pathlib.Path")
    assert (code, "Path is something else in a.py" in err) == (1, True)
    for old, new in (("getcwd", "a.b"), ("os.getcwd", "b"), ("os.getcwd", "a.b-c")):
        assert run("repoint", "a.py", old, new)[0] == 1
    (work / "b.py").write_text("from os import *\n\nprint(getcwd())\n")
    code, _, err = run("repoint", "b.py", "os.getcwd", "pathlib:Path.cwd")
    assert "b.py has os.getcwd from `import *`" in err
