"""JavaScript and TypeScript."""

import pytest

from treedit import Refused
from treedit.kinds.script import JavaScript, Tsx, TypeScript
from treedit.names import rename, uses
from treedit.testing import hold

APP = """#!/usr/bin/env node
import { load } from "./load";

// How many at once.
export const LIMIT = 3;
let first = 1, second = [2];

/** One build. */
export class Build<T> extends Base {
  #seen = 0;
  size: number = LIMIT;

  constructor(private readonly folder: string) { super(); }

  get seen() { return this.#seen; }

  run(times = 1): T {
    const text = `
one
  ${times}
`;
    return helper(text, { LIMIT });
  }
}

export function helper(text: string, size: { LIMIT: number }) {
  const LIMIT = size.LIMIT;
  for (const LIMIT of [1]) { load(LIMIT); }
  return text.trim() + LIMIT;
}

export const twice = async (n: number) => n * 2;
const loud = function () { return "HEY"; };

interface Shape {
  side: number;
  area(): number;
}
enum Colour { Red, Blue = "b" }
type Pair<K> = { [P in keyof K]: P };
namespace Tools { export function cut() {} }
"""


def edited(method, target, *words, text=APP, **options):
    doc = TypeScript(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def renamed(old, new, text=APP):
    doc = TypeScript(text)
    return rename(doc, old, new)[doc].text


def test_the_parts_have_names():
    doc = TypeScript(APP)
    assert [(part.what, doc.called(part), part.about) for part in doc.outline] == [
        ("const", "LIMIT", "3"),
        ("let", "first", "1"),
        ("let", "second", "[2]"),
        ("class", "Build", ""),
        ("field", "Build.#seen", "0"),
        ("field", "Build.size", "LIMIT"),
        ("method", "Build.constructor", "(private readonly folder: string)"),
        ("method", "Build.seen", "()"),
        ("method", "Build.run", "(times = 1): T"),
        ("function", "helper", "(text: string, size: { LIMIT: number })"),
        ("function", "twice", "(n: number)"),
        ("function", "loud", "()"),
        ("interface", "Shape", ""),
        ("field", "Shape.side", ""),
        ("method", "Shape.area", "(): number"),
        ("enum", "Colour", ""),
        ("type", "Pair", ""),
        ("namespace", "Tools", ""),
        ("function", "Tools.cut", "()"),
    ]


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        (TypeScript, APP.replace("first = 1, second", "second")),
        (
            JavaScript,
            "export default class A { x = 1; static go() {} }\nfunction b(a) { return a }\n",
        ),
        (
            Tsx,
            "export const Card = ({ name }: Props) => <p title={name}>Hi {name}</p>;\nlet a;\n",
        ),
    ],
)
def test_each_kind_keeps_the_contract(kind, text):
    hold(kind, text)


def test_edits_go_where_they_belong():
    assert edited("body", "helper", "return 1;") == APP[: APP.index("  const LIMIT")] + (
        "  return 1;\n" + APP[APP.index("}\n\nexport const twice") :]
    )
    assert edited("body", "twice", "n + n") == APP.replace("n * 2", "n + n")
    assert edited("body", "LIMIT", "4") == APP.replace("LIMIT = 3", "LIMIT = 4")
    assert edited("delete", "LIMIT") == APP.replace(
        "// How many at once.\nexport const LIMIT = 3;\n", ""
    )
    assert "\nlet second = [2];\n" in edited("delete", "first")
    assert "\nlet first = 1;\n" in edited("delete", "second")
    assert edited("delete", "b", text="let a = 1, b = 2, c;\n") == "let a = 1, c;\n"
    new = edited("append", "Build", "stop() {}")
    assert "  }\n\n  stop() {}\n}\n" in new
    new = edited("replace", "Build.run", "run() {\n  return `\nleft\n`;\n}")
    assert "\n  run() {\n    return `\nleft\n`;\n  }\n}" in new


def test_a_description_and_an_import():
    doc = TypeScript(APP)
    new = doc.edited(doc.with_doc(doc.find("Build"), "A build.\n\nMore.")).text
    assert "/**\n * A build.\n *\n * More.\n */\nexport class Build" in new
    assert "One build." not in new
    new = doc.edited(doc.with_doc(doc.find("Build.run"), "Run it.")).text
    assert "  /** Run it. */\n  run(times" in new
    new = doc.edited(doc.added_import('import fs from "fs";')).text
    assert 'from "./load";\nimport fs from "fs";\n' in new
    assert doc.added_import('import { load }  from "./load";') == []
    assert JavaScript("#!/bin/node\nx()\n").added_import('import "a";')[0].start == 12


def test_rename_keeps_to_the_scopes():
    new = renamed("LIMIT", "MOST")
    assert "export const MOST = 3" in new
    assert "size: number = MOST;" in new
    assert "helper(text, { LIMIT: MOST })" in new
    assert "const LIMIT = size.LIMIT;\n  for (const LIMIT of [1]) { load(LIMIT); }" in new
    assert "trim() + LIMIT" in new
    new = renamed("helper.text", "words")
    assert "helper(words: string" in new
    assert "return words.trim()" in new
    assert "const text = `" in new
    new = renamed("Build.#seen", "#done")
    assert new.count("#done") == 2
    assert "get seen()" in new
    assert "import { load as open }" in renamed("load", "open")
    assert "open(LIMIT)" in renamed("load", "open")
    assert "type Pair<Q> = { [P in keyof Q]: P }" in renamed("Pair.K", "Q")


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("LIMIT", "first", "taken"),
        ("LIMIT", "times", None),  # `times` hides nothing where LIMIT is used
        ("LIMIT", "text", "taken"),  # run uses LIMIT where `text` is a local
        ("helper.LIMIT", "x", "made more than once, on lines 27, 28"),
        ("nothing", "x", "not a name at the top"),
        ("Build.nothing", "x", "there is no 'Build.nothing'"),
    ],
)
def test_a_rename_that_changes_a_meaning_is_refused(old, new, says):
    if says:
        with pytest.raises(Refused, match=says):
            renamed(old, new)
        return
    text = APP.replace("{ LIMIT });", "{});")
    assert "= times;" in renamed(old, new, text)


def test_patterns_and_hoisting():
    text = """const { a, b: { c }, ...rest } = x;
function f([a = 1], { c: d } = rest) { if (a) { var v = c; } return v + d; }
v(a, c, { a });
const g = function h() { return h; };
try { a() } catch (c) { c() }
for (var i of a) { i() }
i();
class A { static f() { return A } }
"""

    def lines(name):
        return [text.count("\n", 0, p.start) + 1 for p in uses(JavaScript(text), name)]

    assert lines("a") == [1, 3, 3, 5, 6]
    assert lines("c") == [1, 2, 3]
    assert lines("f.a") == [2, 2]
    assert lines("f.v") == [2, 2]
    assert lines("f.d") == [2, 2]
    assert lines("i") == [6, 6, 7]
    assert lines("rest") == [1, 2]
    assert lines("A") == [8, 8]
    doc = JavaScript(text)
    assert "const { a: z, b:" in rename(doc, "a", "z")[doc].text


FILES = {
    "src/core.ts": "export function helper() {}\nconst other = helper();\nexport { other };\n",
    "src/index.ts": 'export { helper } from "./core";\nexport * from "./more";\n',
    "src/use.tsx": 'import { helper, other as o } from "./core.js";\n'
    'import * as core from "./core";\nconst x = { helper, y: core.helper() };\n'
    "function f(helper) { helper(); }\n",
    "src/lone.ts": 'import { helper } from "core";\nhelper();\n',  # a package of this name
    "app/main.ts": 'import { helper as h } from "../src";\n'
    'import { helper } from "core";\nh(helper);\n',
}


def test_a_name_is_followed_across_files(work, run):
    for name, text in FILES.items():
        (work / name).parent.mkdir(exist_ok=True)
        (work / name).write_text(text)
    code, _, err = run("rename", "src/core.ts", "helper", "assist", "--across", ".")
    assert code == 0, err
    new = {name: (work / name).read_text() for name in FILES}
    assert new["src/core.ts"].startswith("export function assist() {}\nconst other = assist();")
    assert new["src/index.ts"].startswith("export { assist } from")
    assert new["src/use.tsx"] == (
        'import { assist, other as o } from "./core.js";\n'
        'import * as core from "./core";\nconst x = { helper: assist, y: core.assist() };\n'
        "function f(helper) { helper(); }\n"
    )
    assert new["app/main.ts"] == (
        'import { assist as h } from "../src";\nimport { helper } from "core";\nh(helper);\n'
    )
    assert new["src/lone.ts"] == FILES["src/lone.ts"]
    assert run("rename", "src/core.ts", "other", "more", "--across", ".")[0] == 0
    assert "import { assist, more as o }" in (work / "src/use.tsx").read_text()


def test_a_second_declaration_is_refused(work, run):
    (work / "a.js").write_text("const a = 1;\n")
    code, _, err = run("append", "a.js", "", "--new", "const a = 2;")
    assert (code, "a is written twice" in err) == (1, True)
    code, _, err = run("body", "a.js", "a", "--new", "(1")
    assert (code, "break the javascript in a.js, line 1" in err) == (1, True)
