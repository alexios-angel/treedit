"""JSON and TOML by key."""

import json
import tomllib

import pytest

from treedit import Refused
from treedit.kinds.data import Json, Toml
from treedit.testing import hold

JSON = """{
  "name": "käse",
  "a.b": {"on": true},
  "codes": {
    "404": "gone",
    "500": "broken"
  },
  "steps": [
    {"run": "make"},
    {"run": "make test"}
  ],
  "sizes": [1, 2, 3]
}
"""
TOML = """# the project
name = "demo"
tool."my.key" = 1

# where it runs
[server]
host = "example.org"  # changes
ports = [80, 443]
limits = { cpu = 2, mem = "1G" }

[server.log]
level = "info"

[[job]]
run = "a"

[[job]]
run = "b"
needs = [
    "x",
    "y",
]
"""


def edited(kind, text, method, target, *words, **options):
    doc = kind(text)
    new = doc.edited(getattr(doc, method)(doc.find(target), *words, **options))
    assert not list(new.errors()), new.text
    return new.text


@pytest.mark.parametrize(("kind", "text"), [(Json, JSON), (Toml, TOML)])
def test_the_contract(kind, text):
    hold(kind, text)


@pytest.mark.parametrize("target", ["codes.404", "steps.1.run", '"a.b".on', "sizes.2"])
def test_json_paths(target):
    assert Json(JSON).called(Json(JSON).find(target)) == target


@pytest.mark.parametrize(
    "target", ["server.log.level", 'tool."my.key"', "job.1.needs.0", "server.limits.cpu"]
)
def test_toml_paths(target):
    assert Toml(TOML).called(Toml(TOML).find(target)) == target


def test_a_key_gets_a_new_value():
    assert edited(Json, JSON, "body", "codes.404", '"lost"') == JSON.replace("gone", "lost")
    assert edited(Json, JSON, "body", "codes", "{}") == JSON.replace(
        '{\n    "404": "gone",\n    "500": "broken"\n  }', "{}"
    )
    assert edited(Toml, TOML, "body", "server.ports", "[1]") == TOML.replace("[80, 443]", "[1]")


@pytest.mark.parametrize("target", ["name", "a.b", "codes.500", "steps.1", "sizes.2", "sizes.0"])
def test_json_deletes_with_the_right_comma(target):
    target = '"a.b"' if target == "a.b" else target
    held, want = json.loads(edited(Json, JSON, "delete", target)), json.loads(JSON)
    *above, last = ["a.b"] if target == '"a.b"' else target.split(".")
    inner = want[above[0]] if above else want
    del inner[int(last) if isinstance(inner, list) else last]
    assert held == want


def test_json_adds_with_the_right_comma():
    assert edited(Json, JSON, "append", "sizes", "4") == JSON.replace("2, 3]", "2, 3, 4]")
    new = edited(Json, JSON, "append", "codes", '"600": "odd",')
    assert new == JSON.replace('"broken"\n', '"broken",\n    "600": "odd"\n')
    new = edited(Json, JSON, "append", "", '"last": 1')
    assert new == JSON.replace("3]\n", '3],\n  "last": 1\n')
    new = edited(Json, JSON, "insert", "name", '"v": 1', after=True)
    assert new == JSON.replace('"käse",\n', '"käse",\n  "v": 1,\n')
    new = edited(Json, JSON, "insert", "codes.500", '"v": 1', after=False)
    assert new == JSON.replace('    "500"', '    "v": 1,\n    "500"')
    assert edited(Json, "{}\n", "append", "", '"a": 1') == '{\n    "a": 1\n}\n'
    assert edited(Json, '{"a": []}', "append", "a", "1") == '{"a": [\n    1\n]}'


def test_toml_adds_where_it_counts():
    new = edited(Toml, TOML, "append", "", "last = 1")
    assert tomllib.loads(new)["last"] == 1
    assert edited(Toml, "[a]\n", "append", "", "last = 1") == "last = 1\n\n[a]\n"
    new = edited(Toml, TOML, "append", "server", "tls = true")
    assert new == TOML.replace('"1G" }\n', '"1G" }\ntls = true\n')
    new = edited(Toml, TOML, "append", "job.1.needs", '"z"')
    assert new == TOML.replace('"y",\n', '"y",\n    "z",\n')
    new = edited(Toml, TOML, "append", "", "[new]\nx = 1")
    assert new == TOML + "\n[new]\nx = 1\n"


def test_toml_takes_a_table_out_with_its_comment():
    new = edited(Toml, TOML, "delete", "server")
    assert new == TOML.replace(TOML[TOML.index("# where") : TOML.index("[server.log]")], "")


@pytest.mark.parametrize(
    ("kind", "name", "text", "line"),
    [
        (Json, "a.json", '{\n"a": 1\n"b": 2}', 3),
        (Json, "a.json", "// x\n{}", 1),
        (Json, "tsconfig.json", "// x\n{}", 0),
        (Json, "a.jsonc", "// x\n{}", 0),
        (Json, "a.jsonc", '{\n"a": }', 2),
        (Toml, "a.toml", "a = 1\na = 2\n", 2),
        (Toml, "a.toml", "a = ", 1),
    ],
)
def test_errors(tmp_path, kind, name, text, line):
    found = [problem.line for problem in kind(text, tmp_path / name).errors()]
    assert found == ([line] if line else [])


def test_the_syntax_check_counts_a_moved_mistake_as_old(work, run):
    (work / "a.toml").write_text("[a]\nb = 1\nc = = 2\n")
    assert run("insert-before", "a.toml", "1-1", "--new", "x = 1")[0] == 0
    code, _, err = run("body", "a.toml", "2-2", "--new", "x")
    assert code == 1, err


def test_an_edit_that_breaks_the_file_is_refused(work, run):
    (work / "a.json").write_text(JSON, "utf-8")
    code, _, err = run("body", "a.json", "codes", "--new", "{")
    assert (code, "that would break the json in a.json, line" in err) == (1, True)
    code, _, err = run("append", "a.json", "codes", "--new", '"404": 1')
    assert (code, "codes.404 is written twice" in err) == (1, True)
    with pytest.raises(Refused, match=r"did you mean codes.404"):
        Json(JSON).find("codes.40")
