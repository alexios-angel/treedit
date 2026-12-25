"""The documents say what is true: their examples run, and everything there is stands in them."""

import argparse
import re
import shlex
import tomllib
from importlib.resources import files
from pathlib import Path

import pytest
from conftest import DOCS, EXAMPLES, INI, blocks

import treedit
from treedit import topics
from treedit.check import CHECKS
from treedit.cli import parser
from treedit.command import COMMANDS
from treedit.kind import KINDS
from treedit.project import Project

ROOT = DOCS.parent
README = (ROOT / "README.md").read_text("utf-8")
EXTENDING = (DOCS / "extending.md").read_text("utf-8")
ARCHITECTURE = (DOCS / "architecture.md").read_text("utf-8")
PACKAGE = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
TOPICS = sorted(one.name.removesuffix(".md") for one in (files("treedit") / "help").iterdir())

# What the examples of `treedit help` are about.
FILES = {
    "app.py": '''import os


class Build:
    """Build."""

    pages = ()

    def run(self):
        """Run."""
        old = "old"
        # one
        # two
        # three
        return old

    def stop(self):
        timeout = 1
        return timeout


def clamp(a):
    return a


def helper(x):
    return x + 1


def main(count):
    """Say it."""
    print(helper(count))
    for one in range(count):
        if one > 2:
            print("more", one)
        else:
            print("less", one)
    return os.getcwd()


# more
X = [
    1,
    2,
    3,
]
''',
    "tools.py": "class Runner:\n    size = 1\n",
    "src/app/__init__.py": "",
    "src/app/core.py": 'import os\n\nHERE = os.getcwd()\nAGE = "old"\n',
    "src/app/old.py": "class Client:\n    pass\n",
    "src/app/net.py": "class Client:\n    pass\n",
    "src/app/use.py": "from app.old import Client\n\nprint(Client())\n",
    "src/job.py": "class Build:\n    def run(self):\n        return 1  # TODO\n",
    "tests/test_it.py": "import app.core\n\nprint(app.core.HERE)\n",
    "app.ts": "function helper(x: number) { return x; }\n"
    "class Build { run() { return helper(1); } }\n"
    "function main(count: number) { return count; }\n",
    "site.css": ".card {\n  color: red;\n  --gap: 1px;\n  margin: var(--gap);\n}\n",
    "page.html": '<ul id="menu" class="card"><li>A</li><li>B</li></ul>\n<img src="a.png">\n',
    "app.cpp": "namespace shop {\nstruct Box {\n    int run();\n};\n"
    "int Box::run() { return 1; }\n}\n",
    "app.c": "#define LIMIT 3\nint printf(const char *, ...);\n"
    'int main(void) { return printf("%d", LIMIT); }\n',
    "util.h": "void push(int);\n",
    "settings.toml": "[server]\nport = 80\n",
    "package.json": '{\n  "scripts": {\n    "test": "x"\n  }\n}\n',
    "data.json": '{"users": [{"name": "Ann"}]}\n',
    "README.md": "# App\n\n## Install\n\nOld.\n\n## Use\n\n### From Python\n\nSo.\n",
}


def commands(text):
    """Return the command lines among the indented examples of a text."""
    lines = re.findall(r"^ {4}(treedit .+)$", text, re.M)
    return [shlex.split(re.split(r" {2,}", line)[0])[1:] for line in lines]


HELPED = [
    pytest.param(topic, words, id=f"{topic}-{at}")
    for topic in TOPICS
    for at, words in enumerate(commands(topics.text(topic)))
]


def test_the_readme_shows_what_happens(work, run):
    """Each file, command and result of the README, in the order in which they stand there."""
    step = re.compile(
        r"^`(?P<name>[\w.]+)` holds:\n\n```\w+\n(?P<text>.*?)^```"
        r"|^```console\n(?P<console>.*?)^```"
        r"|^```python\n(?P<python>.*?)^```",
        re.M | re.S,
    )
    seen = []
    for found in step.finditer(README):
        if found["name"]:
            Path(found["name"]).write_text(found["text"])
        elif found["python"]:
            exec(compile(found["python"], "README.md", "exec"), {})
        else:
            for one in re.split(r"^\$ treedit ", found["console"], flags=re.M)[1:]:
                line = re.match(r"(?:.|\n> )*", one)
                assert line
                words = shlex.split(line[0].replace("\n> ", "\n"))
                code, out, err = run(*words)
                printed = [row.rstrip() for row in (out + err).splitlines()]
                assert printed == one[line.end() + 1 :].splitlines(), words
                seen.append((words[0], code))
    assert dict(seen) == {"outline": 0, "show": 0, "rename": 0, "body": 1, "apply": 0}
    text = Path("site.py").read_text()
    assert "def stop(self)" in text
    assert "def convert(page)" in text


def test_the_settings_in_the_documents_are_right(work, run):
    for name in ("README.md", "docs/architecture.md"):
        found = [one for one in blocks(ROOT / name, "toml") if "[tool.treedit" in one]
        assert found, name
        (work / "pyproject.toml").write_text(found[0])
        (work / "rules.yaml").write_text("rules: []\n")
        (work / "a.tpl").write_text("<p id='a'>x</p>\n")
        assert Project().open("a.tpl").now.name == "html"
        code, _, err = run("body", "a.tpl", "#a", "--new", "y", "--dry-run")
        assert (code, err) == (0, "") or "semgrep" in err or "ty" in err, err


@pytest.mark.parametrize(("topic", "words"), HELPED)
def test_the_examples_of_help_work(topic, words, work, run):
    for name, text in FILES.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    options = parser().parse_args(words)
    if options.command == "apply":
        return  # its script has a test of its own
    if getattr(options, "check", "") or "same-behavior" in getattr(options, "also", ()):
        return  # another program
    code, out, err = run(*words)
    assert (code, err) == (0, ""), err
    assert out.strip()


def test_the_script_in_help_works(work, run):
    (work / "app.py").write_text(FILES["app.py"])
    script = topics.text("apply").partition("under it:\n\n")[2].partition("\n\nAbove")[0]
    script = script.replace(" --across src tests", "")
    code, _, err = run("apply", stdin=re.sub(r"^ {4}", "", script, flags=re.M))
    assert (code, err) == (0, "")
    text = (work / "app.py").read_text()
    assert "timeout = 5" in text
    assert "page.write()" in text
    assert "print(assist(count))" in text


def test_every_command_and_option_is_in_the_readme():
    top = parser()
    subs = next(one for one in top._actions if isinstance(one, argparse._SubParsersAction))
    for name, sub in subs.choices.items():
        assert re.search(rf"^\| .*`{name}\b", README, re.M), name
        for action in sub._actions:
            for option in action.option_strings:
                if option not in ("-h", "--help") and option.startswith("--"):
                    assert f"`{option}" in README, f"{name} {option}"


def test_every_example_of_a_command_can_be_typed():
    for name, made in COMMANDS.items():
        assert made.example, name
        words = shlex.split(made.example)
        assert words[0] == "treedit"
        assert parser().parse_args(words[1:]).command == name


def test_the_readme_names_only_what_there_is():
    for name in re.findall(r"^\| `([a-z][a-z-]*)", README.partition("\n## Commands")[2], re.M):
        known = {*COMMANDS, *CHECKS, "apply", "help"}
        assert name in known, name
    for topic in re.findall(r"treedit help ([a-z]+)", README):
        assert topic in topics.names()


def test_checks_extras_and_kinds_are_written_down():
    for name in CHECKS:
        assert f"| `{name}` |" in README, name
    for name in PACKAGE["optional-dependencies"]:
        assert f"`{name}`" in README, name
        assert f"| `{name}` |" in ARCHITECTURE, name
    said = topics.text("kinds")
    for kind in KINDS.values():
        assert kind.name in said
        assert all(ending in said for ending in kind.endings)


def test_every_point_of_extension_is_explained(work):
    for group in PACKAGE["entry-points"]:
        assert f'"{group}"' in EXTENDING
        assert f"`{group}`" in ARCHITECTURE
    for name in ("Words", "Names", "Doubts", "Imports", "Docs", "Moves"):
        methods = [one for one in vars(getattr(treedit, name)) if not one.startswith("_")]
        assert methods, name
        for method in methods:
            assert re.search(rf"\| `{method}\(.*\| `{name}` \|", EXTENDING), method
    for name, made in EXAMPLES.items():
        if isinstance(made, type) and made.__module__ == "builtins":
            assert f"class {name}(" in EXTENDING
    Path("settings.ini").write_text(INI)
    last = blocks(DOCS / "extending.md", "python")[-1]
    exec(compile(last, "extending.md", "exec"), dict(EXAMPLES))


def test_links_lead_somewhere():
    for page in (*ROOT.glob("*.md"), *DOCS.glob("*.md")):
        for link in re.findall(r"\]\(([^)#]+)[^)]*\)", page.read_text("utf-8")):
            if "://" not in link:
                assert (page.parent / link).exists(), f"{page.name}: {link}"


def test_the_layers_named_in_the_architecture_are_there():
    table = ARCHITECTURE.partition("## The layers")[2].partition("\n\nA command that")[0]
    named = set(re.findall(r"`([\w/]+)`", table))
    source = ROOT / "src" / "treedit"
    there = {one.stem for one in source.glob("[!_]*.py")}
    folders = {f"{one.name}/" for one in source.iterdir() if (one / "__init__.py").exists()}
    assert there | folders <= named
