"""The contracts, each kept by a small kind; the first ones are the examples of extending.md."""

import re
from typing import ClassVar

import pytest
from conftest import EXAMPLES, INI

from treedit import Edit, Part, Refused, TreeKind, moving, names
from treedit.moving import Moved
from treedit.testing import hold

Ini, Go, LinkedIni = (EXAMPLES[name] for name in ("Ini", "Go", "LinkedIni"))

GO = """package main

import "fmt"

// Server answers requests.
type Server struct {
\tHost string
}

// Run starts it.
func (s *Server) Run() error {
\tfmt.Println(`a
  b`, s.Host) // käse
\treturn nil
}

func main() {}
"""


class Yaml(TreeKind):
    name = "yaml"
    endings = (".yaml",)
    grammar = "tree_sitter_yaml"
    nodes: ClassVar = {"block_mapping_pair": "key"}
    comments = ("comment",)


class Needs(Ini):
    """An INI file that says at its top which files its sections use: `; needs a.ini:server`."""

    name = "needs"

    def added_import(self, statement):
        line = f"; needs {statement}"
        return [] if line in self.text.split("\n") else [Edit(0, 0, line + "\n")]

    def moved(self, part, there, into, others):
        texts = moving.plainly(self, part, there, into)
        old, new = (f"{doc.path}:{part.name}" for doc in (self, there))
        for doc in others:
            if old in doc.text:
                texts[doc] = type(doc)(doc.text.replace(old, new), doc.path)
        return Moved(texts, (f"{part.name} moved",))


@pytest.mark.parametrize(
    ("kind", "sample"),
    [
        (Ini, INI),
        (LinkedIni, INI),
        (Needs, INI),
        (Go, GO),
        (Yaml, "# deploy\nimage: web\nenv:\n  PORT: 80\n  NAME: käse\nlast: 1\n"),
    ],
    ids=["ini", "linked", "needs", "go", "yaml"],
)
def test_each_kind_keeps_its_contract(kind, sample):
    hold(kind, sample)


def test_a_kind_whose_parts_are_off_is_told_so():
    class Wrong(Ini):
        def parts(self):
            for part in super().parts():
                yield Part(part.path, part.what, part.start + 3, part.end + 3)

    with pytest.raises(AssertionError):
        hold(Wrong, INI)


def test_two_parts_that_overlap_are_told():
    class Wrong(Ini):
        def parts(self):
            return [Part(("a",), "section", 0, 9), Part(("b",), "section", 5, 20)]

    with pytest.raises(AssertionError, match="partly inside another"):
        hold(Wrong, INI)


def test_an_import_goes_after_the_others_once():
    doc = Go(GO)
    new = doc.edited(doc.added_import('import "os"'))
    assert new.text == GO.replace('"fmt"\n', '"fmt"\nimport "os"\n')
    assert new.added_import('import  "os"') == []
    assert Go("").edited(Go("").added_import('import "os"')).text == 'import "os"\n'


def test_a_description_is_written_and_reworded():
    doc = Go(GO)
    new = doc.edited(doc.with_doc(doc.find("main"), "Main starts all.\nIt never ends."))
    assert "}\n\n// Main starts all.\n// It never ends.\nfunc main" in new.text
    again = new.edited(new.with_doc(new.find("main"), "Main is short."))
    assert again.text == GO.replace("func main", "// Main is short.\nfunc main")


def test_a_move_mends_the_files_that_use_the_part():
    a, b, c = (
        Needs(INI, "a.ini"),
        Needs("[web]\nx = 1\n", "b.ini"),
        Needs("; needs a.ini:paths\n", "c"),
    )
    texts, notes, *_ = moving.move(a, a.find("paths"), b, b.find(""), [c])
    assert texts[a].text == INI.split("\n[paths]")[0]
    assert texts[b].text == "[web]\nx = 1\n\n[paths]\ndata = /srv/data\nlogs = /srv/logs\n"
    assert texts[c].text == "; needs b.ini:paths\n"
    assert notes == ("paths moved",)


def test_a_kind_without_moves_moves_the_text_and_its_comment():
    a, b = Go(GO), Go("package b\n")
    texts, notes, *_ = moving.move(a, a.find("Run"), b, b.find(""))
    assert "Run" not in texts[a].text
    assert (
        "\n\n// Run starts it.\nfunc (s *Server) Run() error {\n\tfmt.Println(`a\n  b`"
        in texts[b].text
    )
    assert notes == ("what imports or exports it is yours to mend",)


def test_a_move_inside_one_file():
    doc = Ini(INI)
    new = moving.move(doc, doc.find("server"), doc, doc.find(""))[0][doc].text
    assert new.index("[paths]") < new.index("[server]")
    with pytest.raises(Refused, match="into itself"):
        moving.move(doc, doc.find("server"), doc, doc.find("server"))
    with pytest.raises(Refused, match="cannot go to a go file"):
        moving.move(doc, doc.find("server"), Go(""), Go("").find(""))


def test_names_follow_from_places():
    text = "[a]\nroot = /srv\ndata = %(root)s/data\n\n[b]\nroot = /www\n"
    doc = LinkedIni(text)
    assert names.rename(doc, "a.root", "top")[doc].text == text.replace("root", "top", 2)
    assert names.rename(doc, "a.root", "a.top")[doc].text == text.replace("root", "top", 2)
    for wrong in ("data", "x=y"):
        with pytest.raises(Refused, match=re.escape(f"a.root cannot become a.{wrong}")):
            names.rename(doc, "a.root", wrong)
    with pytest.raises(Refused, match="cannot follow names in ini"):
        names.rename(Ini(text), "a.root", "top")


def test_lines_inside_a_string_keep_their_indentation():
    doc = Go(GO)
    new = doc.edited(doc.body(doc.find("main"), "x := `one\n two`\nif x {\n\ty()\n}")).text
    assert new.endswith("func main() {\n\tx := `one\n two`\n\tif x {\n\t\ty()\n\t}\n}\n")


def test_yaml_holds_what_is_under_a_key():
    doc = Yaml("env:\n  PORT: 80\n")
    assert (
        doc.edited(doc.append(doc.find("env"), "NAME: x")).text == "env:\n  PORT: 80\n  NAME: x\n"
    )


def test_xpath_uses_the_names_of_the_grammar():
    doc = Go(GO)
    assert doc.find("//method_declaration[@name='Run']") == doc.find("Run")
    assert doc.picture.select("count(//call_expression)") == ["1"]
    assert doc.picture.select("//call_expression/@function") == ["fmt.Println"]
    with pytest.raises(Refused, match="not an XPath"):
        doc.find("//[")


def test_a_kind_that_finds_no_place_of_a_name():
    class Blind(LinkedIni):
        """A kind that never finds a name."""

        def places(self, name, others):
            return ()

    with pytest.raises(Refused, match="'server' is used nowhere"):
        names.rename(Blind(INI), "server", "host")
