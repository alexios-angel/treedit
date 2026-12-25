"""What the tests share: the examples of the documentation, and a place to work in."""

import re
from pathlib import Path

import pytest

import treedit
from treedit.check import CHECKS
from treedit.cli import main
from treedit.command import COMMANDS
from treedit.kind import KINDS

DOCS = Path(__file__).parent.parent / "docs"

INI = """; how the service runs
[server]
host = example.org
port = 8080

[paths]
data = /srv/data
logs = /srv/logs
"""


def blocks(path, language):
    """Return the blocks of one language in a Markdown file."""
    return re.findall(rf"^```{language}\n(.*?)^```", path.read_text("utf-8"), re.M | re.S)


def examples():
    """Run the examples of extending.md that make classes, and return the names they make."""
    made = {}
    for block in blocks(DOCS / "extending.md", "python"):
        if "\nclass " in block:
            exec(compile(block, "extending.md", "exec"), made)
    return made


EXAMPLES = examples()


@pytest.fixture(autouse=True)
def tables():
    """Give each test the parts that ship with treedit and nothing that another test added."""
    yield
    for table in (KINDS, COMMANDS, CHECKS):
        table._registered.clear()
        table.left_out.clear()


@pytest.fixture
def work(tmp_path, monkeypatch):
    """An empty folder to work in."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def ini(work):
    """A file of the example kind, which is known."""
    treedit.register(EXAMPLES["Ini"])
    path = work / "a.ini"
    path.write_text(INI)
    return path


@pytest.fixture
def run(capsys, monkeypatch):
    """Run a command line; return its exit code, what it printed, and what it complained of."""

    def command(*words, stdin=None):
        if stdin is not None:
            import io

            monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        capsys.readouterr()
        code = main([str(word) for word in words])
        said = capsys.readouterr()
        return code, said.out, said.err

    return command
