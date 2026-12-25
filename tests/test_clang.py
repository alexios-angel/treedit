"""C and C++."""

import json

import pytest

from treedit import Refused
from treedit.clang.kind import C, Cpp, Header
from treedit.clang.library import flags_for
from treedit.names import rename, uses
from treedit.testing import hold

APP = """#include "shapes.h"
#define LIMIT 3
#define SQ(x) ((x) * (x))

namespace shop {

/// A box.
template <class T> struct Box : Base {
  T value{};
  Box();
  ~Box();
  virtual int run(int count) const;
};

template <class T> Box<T>::Box() : value() {}

struct Kid : Box<int> {
  int run(int count) const override { return count + LIMIT; }
};

enum class Colour { Red, Green = 2 };

/** Adds up. */
static int helper(int count) {
  int total = SQ(count) + LIMIT;
  const char *said = "old words";
  auto raw = R"x(old raw)x"; // old note
  return total;
}

}  // namespace shop

int main() {
  shop::Kid kid;
  shop::Box<int> *box = &kid;
  return shop::helper(2) + box->run(1) + (int)shop::Colour::Red;
}
"""


def edited(method, target, *words, text=APP, **options):
    doc = Cpp(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def test_parts_are_named_by_where_they_belong():
    doc = Cpp(APP)
    rows = [(part.what, doc.called(part)) for part in doc.outline]
    assert rows == [
        ("macro", "LIMIT"),
        ("macro", "SQ"),
        ("namespace", "shop"),
        ("class", "shop::Box"),
        ("field", "shop::Box::value"),
        ("method", "shop::Box::Box"),
        ("method", "shop::Box::~Box"),
        ("method", "shop::Box::run"),
        ("method", "shop::Box::Box"),
        ("struct", "shop::Kid"),
        ("method", "shop::Kid::run"),
        ("enum", "shop::Colour"),
        ("constant", "shop::Colour::Red"),
        ("constant", "shop::Colour::Green"),
        ("function", "shop::helper"),
        ("function", "main"),
    ]


def test_each_kind_keeps_the_contract():
    hold(
        Cpp,
        "namespace a {\n\n// One.\nint one() { return 1; }\n\nstruct B {\n  int c = 1;\n};\n\n}\n",
    )
    hold(C, "#define N 3\nstatic int käse = 1;\n\nint f(int a) {\n  return a;\n}\n")
    hold(Header, "#pragma once\nstruct point {\n  int x;\n  int y;\n};\nint shift(int by);\n")


def test_a_name_means_the_definition():
    doc = Cpp(APP)
    part = doc.find("Box::Box")
    assert APP[part.start : part.end].startswith("template <class T> Box<T>::Box()")
    assert doc.find("Box").what == "class"
    text = "int f(int);\nint f(int a) { return a; }\n"
    assert Cpp(text).find("f").start == text.index("int f(int a)")
    with pytest.raises(Refused, match="could be: f"):  # two different things
        Cpp("int f(int);\nint f(double);\n").find("f")


def test_edits_go_where_they_belong():
    assert "static int helper(int count) {\n  return count;\n}" in edited(
        "body", "helper", "return count;"
    )
    assert "LIMIT; }\n\n  int more = 0;\n};" in edited("append", "Kid", "int more = 0;") or (
        "LIMIT; }\n  int more = 0;\n};" in edited("append", "Kid", "int more = 0;")
    )
    assert edited("body", "LIMIT", "4") == APP.replace("LIMIT 3", "LIMIT 4")
    assert edited("body", "Green", "5") == APP.replace("= 2", "= 5")
    assert edited("body", "SQ", "x") == APP.replace("((x) * (x))", "x")
    assert edited("delete", "helper") == APP.replace(
        APP[APP.index("/** Adds") : APP.index("}  // namespace")], ""
    )
    doc = Cpp(APP)
    assert "/** Start. */\nint main" in doc.edited(doc.with_doc(doc.find("main"), "Start.")).text


def test_includes():
    doc = Cpp(APP)
    new = doc.edited(doc.added_import("#include <vector>")).text
    assert new.startswith('#include "shapes.h"\n#include <vector>\n#define')
    assert doc.added_import('#include  "shapes.h"') == []
    head = "// A.\n#pragma once\nint x;\n"
    one = Header(head)
    assert one.edited(one.added_import("#include <a.h>")).text == (
        "// A.\n#pragma once\n#include <a.h>\n\nint x;\n"
    )
    with pytest.raises(Refused, match="write the whole line"):
        doc.added_import("vector")


def renamed(old, new, text=APP):
    doc = Cpp(text)
    return rename(doc, old, new)[doc].text


def test_rename_follows_what_the_compiler_ties_together():
    new = renamed("helper::count", "n")
    assert "helper(int n)" in new
    assert "SQ(n)" in new
    assert "run(int count)" in new
    new = renamed("Box::run", "go")  # its override, and the call through an instance
    assert new.count("go(int count)") == 2
    assert "box->go(1)" in new
    new = renamed("shop::Box", "Crate")
    assert "Crate<T>::Crate() : value()" in new
    assert "~Crate();" in new
    assert "struct Kid : Crate<int>" in new
    assert "shop::Crate<int> *box" in new
    assert renamed("LIMIT", "MOST").count("MOST") == 3
    assert len(uses(Cpp(APP), "Colour::Red")) == 2


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("helper::total", "said", "taken"),
        ("helper::total", "count", "taken"),
        ("main", "1st", "cannot be written there"),
        ("helper::nothing", "x", "declares 0 things called nothing"),
        ("nothing", "x", "there is no 'nothing' here"),
    ],
)
def test_a_wrong_rename_is_refused(old, new, says):
    with pytest.raises(Refused, match=says):
        renamed(old, new)


def test_words_and_xpath():
    doc = Cpp(APP)
    words = [(word.what, APP[slice(*(word.inside or (0, 0)))]) for word in doc.words()]
    assert ("string", "old words") in words
    assert ("string", "old raw") in words
    assert ("comment", " old note") in words
    found = doc.picture.places("//call_expr[@name='helper']")
    assert [APP[one.start : one.end] for one in found] == ["shop::helper(2)"]


@pytest.fixture
def shapes(work):
    (work / "util.h").write_text(
        "#define STEP 2\nstruct point { int x; int y; };\nint shift(struct point *at, int by);\n"
    )
    (work / "util.c").write_text(
        '#include "util.h"\n\n// Moves it.\nint shift(struct point *at, int by) {\n'
        "  at->x += by * STEP;\n  return at->x;\n}\n"
    )
    (work / "main.c").write_text(
        '#include "util.h"\nstatic int twice(struct point *p) { return shift(p, STEP); }\n'
        'int shifty = 1; /* shift */\nconst char *a = "shift";\n'
    )
    return work


def test_a_name_is_followed_across_files(shapes, run):
    code, out, err = run("rename", "util.h", "shift", "push", "--across", ".")
    assert code == 0, err
    assert "shift is still written at main.c:3, main.c:4" in out
    assert run("rename", "util.h", "point::x", "left", "--across", ".")[0] == 0
    assert run("rename", "util.h", "STEP", "PACE", "--across", ".")[0] == 0
    assert "return push(p, PACE);" in (shapes / "main.c").read_text()
    assert "at->left += by * PACE;\n  return at->left;" in (shapes / "util.c").read_text()


def test_a_function_moves_between_a_header_and_a_source(shapes, run):
    code, out, err = run("move", "main.c", "twice", "util.h")
    assert code == 0, err
    assert (shapes / "util.h").read_text().endswith("{ return shift(p, STEP); }\n")
    assert "yours to mend" in out


def test_what_cannot_be_read_is_refused(shapes, run):
    code, _, err = run("body", "util.c", "shift", "--new", "return (by;")
    assert (code, "break the c in util.c, line 5: expected ')'" in err) == (1, True), err
    # A header that is not there makes its names look wrong, and must not stop other edits.
    (shapes / "a.c").write_text('#include "nowhere.h"\nint main(void) { return 0; }\n')
    assert run("body", "a.c", "main", "--new", "thing_t made = make(); return made.size;")[0] == 0
    assert run("body", "a.c", "main", "--new", "return (0;")[0] == 1


def test_a_header_is_what_is_written_in_it():
    assert Header("struct point { int class; };\n").find("point::class").what == "field"
    assert Header("namespace a { class B { public: void run(); }; }\n").find("B::run")


def test_flags_come_from_the_project(work):
    (work / "include").mkdir()
    (work / "include/deep.h").write_text("#define DEPTH 7\n")
    (work / "compile_flags.txt").write_text("-Iinclude\n-DEXTRA\n")
    (work / "src").mkdir()
    text = "#include <deep.h>\n#ifdef EXTRA\nint extra(void) { return DEPTH; }\n#endif\n"
    (work / "src/a.c").write_text(text)
    doc = C(text, work / "src/a.c")
    assert [doc.called(part) for part in doc.outline] == ["extra"]
    assert not list(doc.errors())
    (work / "compile_flags.txt").unlink()
    assert not C(text, work / "src/a.c").outline
    entry = {
        "directory": str(work),
        "file": "src/a.c",
        "command": "cc -Iinclude -DEXTRA -c src/a.c",
    }
    (work / "build").mkdir()
    (work / "build/compile_commands.json").write_text(json.dumps([entry]))
    assert C(text, work / "src/a.c").outline
    assert Header(text, work / "src/a.h").outline  # a header is not listed, and gets those of a.c


def test_flags_that_load_code_are_left_out(work):
    flags = "-Xclang -load -Xclang ./evil.so -fplugin=./evil.so -isystem inc -std=c11 -DA -o x.o"
    entry = {"directory": str(work), "file": "a.c", "command": f"./evil {flags} a.c"}
    (work / "compile_commands.json").write_text(json.dumps([entry]))
    said = flags_for(work.resolve() / "a.c", "c")
    assert said[-5:] == ["-isystem", "inc", "-std=c11", "-DA", f"-working-directory={work}"]
    assert "evil" not in " ".join(said)
    said = flags_for(work.resolve() / "a.h", "c")  # not listed, so the newest standard counts
    assert "-DA" in said
    assert "-std=c11" not in said
    (work / "compile_commands.json").write_text("{")
    assert flags_for(work.resolve() / "a.c", "c")[-1] == "-std=c2x"
