"""What goes wrong around treedit: closed pipes, odd files, empty words, plug-ins that fail."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import treedit
from treedit.command import COMMANDS

FULL = Path("/dev/full")
COMMAND = [sys.executable, "-m", "treedit"]
links = pytest.mark.skipif(os.name == "nt", reason="Windows has no such files")


def ask(*words, **more):
    """Run treedit as a program of its own."""
    return subprocess.run([*COMMAND, *words], capture_output=True, timeout=60, check=False, **more)


def one_line(err):
    assert "Traceback" not in err
    assert len(err.splitlines()) == 1, err


@pytest.mark.parametrize("words", [["--help"], ["help", "web"], ["search", ".", "a"], ["x"]])
def test_nobody_reads_the_output(words, work):
    (work / "a.md").write_text("a line of words\n" * 20_000)
    read, write = os.pipe()
    os.close(read)
    done = subprocess.run([*COMMAND, *words], stdout=write, stderr=subprocess.PIPE, timeout=60)
    os.close(write)
    assert done.returncode == (2 if words == ["x"] else 0)
    assert b"Traceback" not in done.stderr
    assert b"BrokenPipe" not in done.stderr


def test_an_edit_is_saved_when_nobody_reads_the_difference(work):
    (work / "a.md").write_text("old words\n" * 20_000)
    read, write = os.pipe()
    os.close(read)
    words = ["sub", "a.md", "old", "new"]
    done = subprocess.run([*COMMAND, *words], stdout=write, stderr=subprocess.PIPE, timeout=60)
    os.close(write)
    assert (done.returncode, done.stderr) == (0, b"")
    assert (work / "a.md").read_text() == "new words\n" * 20_000


@pytest.mark.skipif(not FULL.exists(), reason="only Linux has a full disk to try")
@pytest.mark.parametrize("words", [["--help"], ["outline", "a.md"], ["outline", "a.md", "--json"]])
def test_output_that_cannot_be_written(words, work):
    (work / "a.md").write_text("# A\n")
    with FULL.open("w") as full:
        done = subprocess.run([*COMMAND, *words], stdout=full, stderr=subprocess.PIPE, timeout=60)
    assert done.returncode == 1
    one_line(done.stderr.decode())


def test_output_is_utf_8_whatever_the_computer_uses(work):
    (work / "a.md").write_text("# Größe →\n", "utf-8")
    environment = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    assert "Größe →".encode() in ask("outline", "a.md", env=environment).stdout


@links
def test_a_name_that_is_not_utf_8(work):
    name = os.fsdecode(b"b\xff.md")
    try:
        (work / name).write_text("# Title\n")
    except OSError:
        pytest.skip("this disk takes only UTF-8 names")
    done = ask("outline", ".")
    assert done.returncode == 0
    assert b"Title" in done.stdout
    assert ask("append", name, "", "--new", "x").returncode == 0
    assert (work / name).read_text() == "# Title\n\nx\n"
    one_line(ask("show", os.fsdecode(b"\xff"), "a").stderr.decode())


@links
def test_pipes_and_circles_are_no_files(work, run):
    (work / "a.md").write_text("# A\n")
    os.mkfifo(work / "pipe.md")
    (work / "round.md").symlink_to("round.md")
    (work / "round").symlink_to(".")
    code, out, err = run("outline", ".")
    assert (code, out.splitlines()[0], err) == (0, "a.md", "")
    for name, says in (("pipe.md", "is no file"), ("round.md", "there is no file")):
        code, _, err = run("append", name, "", "--new", "x")
        assert (code, says in err) == (1, True)
        one_line(err)
    assert (work / "pipe.md").is_fifo()


@pytest.mark.parametrize(
    "words",
    [
        ["outline", ""],
        ["sub", "", "A", "B"],
        ["append", "a.md", "A", "--new", "x", "--check", ""],
        ["append", "a.md", "A", "--new", "x", "--also", ""],
        ["append", "a.md", "A", "--with", ""],
        ["append", "a.md", "A", "--with", "folder"],
        ["apply", "--with", "a.md", "--mark", ""],
        ["move", "a.md", "A", ""],
        ["move", "a.md", "A", "folder"],
        ["relocate", "a.py", ""],
        ["relocate", "", "b.py"],
        ["rename", "a.py", "a", ""],
        ["rename", "a.py", "", "b"],
        ["rename", "a.py", "a", "b", "--across", ""],
        ["search", "a.md", "A", "--at", ""],
        ["refs", "a.py", ""],
        ["repoint", "a.py", "", "x.y"],
        ["import", "a.py", ""],
        ["xpath", "a.py", ""],
    ],
    ids=" ".join,
)
def test_empty_words_and_folders_are_refused(words, work, run):
    (work / "a.md").write_text("# A\n")
    (work / "a.py").write_text("a = 1\n")
    (work / "folder").mkdir()
    code, _, err = run(*words)
    assert code == 1
    one_line(err)
    assert sorted(one.name for one in work.iterdir()) == ["a.md", "a.py", "folder"]
    assert (work / "a.md").read_text() == "# A\n"
    assert (work / "a.py").read_text() == "a = 1\n"


def test_input_that_is_not_utf_8(work):
    (work / "a.md").write_text("# A\n")
    (work / "new").write_bytes(b"\xff\xfe\xff")
    for done in (
        ask("append", "a.md", "A", input=b"\xff"),
        ask("append", "a.md", "A", "--with", "new"),
        ask("apply", "--with", "new"),
    ):
        assert done.returncode == 1
        one_line(done.stderr.decode())


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root may write")
def test_what_may_not_be_written(work, run):
    folder = work / "shut"
    folder.mkdir()
    file = folder / "a.md"
    file.write_text("# A\n")
    folder.chmod(0o500)
    try:
        code, _, err = run("append", "shut/a.md", "A", "--new", "x")
        one_line(err)
        assert (code, file.read_text()) == (1, "# A\n")
        code, _, err = run("move", "shut/a.md", "A", "shut/new/b.md")
        one_line(err)
        assert (code, file.read_text()) == (1, "# A\n")
    finally:
        folder.chmod(0o700)
    file.chmod(0o400)
    code, _, err = run("append", "shut/a.md", "A", "--new", "x")
    one_line(err)
    assert (code, file.read_text()) == (1, "# A\n")


# ---- plug-ins that fail ----
class Boom(treedit.Kind):
    """A kind that fails when it reads."""

    name = "boom"
    endings = (".boom",)

    def parts(self):
        return [{}["parts"]]


class BoomLook(treedit.Look):
    """A command that fails when it runs."""

    name = "boom-look"

    def rows(self, files, options):
        return 1 // 0


class BoomOptions(BoomLook):
    """A command whose options cannot be made."""

    name = "boom-options"

    def arguments(self, parser):
        parser.add_argument("--json")


def test_a_kind_that_fails(work, run):
    treedit.register(Boom)
    (work / "a.boom").write_text("x\n")
    (work / "a.md").write_text("# A\n")
    code, out, err = run("outline", ".")
    assert (code, out.splitlines()[0]) == (0, "a.md")
    assert "the kind boom failed: KeyError: 'parts'" in err
    one_line(err)
    code, _, err = run("outline", "a.boom")
    assert code == 1
    one_line(err)


def test_commands_that_fail(work, run):
    treedit.register(BoomLook)
    treedit.register(BoomOptions)
    (work / "a.md").write_text("# A\n")
    code, out, err = run("outline", "a.md")
    assert (code, "A" in out) == (0, True)
    assert "left out boom-options" in err
    one_line(err)
    COMMANDS.left_out.clear()
    code, _, err = run("boom-look", "a.md")
    assert code == 1
    assert "treedit boom-look: it failed: ZeroDivisionError" in err.splitlines()[-1]


def test_endings_have_to_be_a_tuple():
    with pytest.raises(TypeError, match=r"has to be a tuple: \(\"\.x\",\)"):
        type("Slip", (treedit.TreeKind,), {"name": "slip", "endings": ".x"})
