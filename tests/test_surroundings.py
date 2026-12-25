"""What is around an edit: settings, programs on PATH, odd files, and tools that fail."""

import json
import os
import stat

import pytest

import treedit
from treedit import extras, saving
from treedit.cli import main

POSIX = pytest.mark.skipif(os.name == "nt", reason="files have no such modes on Windows")


# ---- settings ----
@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("tool = 3", "[tool] has to be a table"),
        ("tool.treedit = 3", "[tool.treedit] has to be a table"),
        ("[tool.treedit]\nchecks = 3", "[tool.treedit.checks] has to be a table"),
        ("[tool.treedit]\nendings = ['x']", "[tool.treedit.endings] has to be a table"),
        ("[tool.treedit.endings]\n'.x' = 3", '".tpl" = "html"'),
        ("servers = {seconds = true}", "seconds has to be a whole number, not true"),
        ("servers = {seconds = 1.5}", "seconds has to be a whole number, not 1.5"),
        ("servers = {seconds = 0}", "seconds has to be more than 0"),
        ("servers = {memory = -1}", "memory has to be more than 0"),
        ("servers = {kinds = 'python'}", 'kinds has to be a list of texts, not "python"'),
        ("servers = {kinds = ['python', 1]}", 'kinds has to be a list of texts, not ["python", 1]'),
        ("semgrep = {rules = [1]}", "rules has to be a list of texts, not [1]"),
        ("semgrep = {rules = ['r.yaml'], seconds = -5}", "seconds has to be more than 0"),
    ],
)
def test_a_wrong_setting_gets_one_clear_line(work, run, text, says):
    (work / "r.yaml").write_text("rules: []\n")
    (work / "a.txt").write_text("one\n")
    head = "" if text.startswith(("tool", "[")) else "[tool.treedit.checks]\n"
    (work / "pyproject.toml").write_text(head + text)
    code, _, err = run("outline", "a.txt")
    assert (code, says in err, len(err.splitlines())) == (1, True, 1), err


def test_a_number_may_be_whole_where_a_fraction_is_taken(work, run):
    @treedit.register
    class Slow(treedit.Check):
        name = "slow"

        def __init__(self, share: float = 0.5) -> None:
            self.share = share

        def problems(self, files):
            return ()

    (work / "a.txt").write_text("one\n")
    (work / "pyproject.toml").write_text("[tool.treedit.checks]\nslow = {share = 1}\n")
    assert run("outline", "a.txt")[0] == 0
    (work / "pyproject.toml").write_text("[tool.treedit.checks]\nslow = {share = true}\n")
    assert "share has to be a number, not true" in run("outline", "a.txt")[2]


def test_a_check_that_the_settings_switch_off_is_said(work, run):
    (work / "a.py").write_text("x = 1\n")
    (work / "pyproject.toml").write_text("[tool.treedit.checks]\nnames = false\nservers = false\n")
    code, _, err = run("body", "a.py", "x", "--new", "y")
    assert (code, err) == (0, "treedit: pyproject.toml switches off the check names\n")
    assert run("show", "a.py", "x")[2] == ""  # nothing is checked when nothing changes


# ---- programs ----
@pytest.fixture
def program(tmp_path):
    """Make a program in a folder below the one of the test."""

    def made(folder):
        path = tmp_path / folder / ("tool.exe" if os.name == "nt" else "tool")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    return made


@pytest.mark.parametrize("mark", ["pyproject.toml", ".git", ""])
def test_a_program_of_the_project_is_not_taken(tmp_path, monkeypatch, program, mark):
    theirs, mine = program("project/.venv/bin"), program("mine")
    here = tmp_path / "project"
    if mark:
        (here / mark).touch()
        here = here / "src" / "inner"
        here.mkdir(parents=True)
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(theirs.parent))
    assert extras.program("tool") is None
    monkeypatch.setenv("PATH", os.pathsep.join([str(theirs.parent), "", str(mine.parent)]))
    found = extras.program("tool")
    assert found and mine.samefile(found)  # Windows says tool.EXE
    assert extras.program(str(theirs)) == str(theirs)  # named in full, so it is meant


@POSIX
def test_a_link_does_not_hide_that_a_program_is_of_the_project(tmp_path, monkeypatch, program):
    theirs = program("project/bin")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "tool").symlink_to(theirs)
    monkeypatch.chdir(tmp_path / "project")
    monkeypatch.setenv("PATH", str(tmp_path / "out"))
    assert extras.program("tool") is None
    (tmp_path / "project" / "tool").symlink_to(program("mine"))
    monkeypatch.setenv("PATH", str(tmp_path / "project"))  # a link of the project's own making
    assert extras.program("tool") is None


def test_a_project_is_the_whole_repository(tmp_path, monkeypatch, program):
    theirs = program("project/bin")
    (tmp_path / "project" / ".git").mkdir()
    (tmp_path / "project" / "part").mkdir()
    (tmp_path / "project" / "part" / "pyproject.toml").touch()
    monkeypatch.chdir(tmp_path / "project" / "part")
    monkeypatch.setenv("PATH", str(theirs.parent))
    assert extras.program("tool") is None


# ---- files ----
@POSIX
def test_a_copy_beside_a_private_file_is_private(work, monkeypatch):
    path, seen = work / "a.txt", []
    path.write_text("secret")
    path.chmod(0o600)
    plain = saving._write

    def write(there, data, mode):
        plain(there, data, mode)
        seen.append(stat.S_IMODE(there.stat().st_mode))

    monkeypatch.setattr(saving, "_write", write)
    saving.save([], {path: b"new"}, None, list)
    assert (seen, stat.S_IMODE(path.stat().st_mode)) == ([0o600], 0o600)


@POSIX
def test_relocate_does_not_move_a_link(work, run):
    (work / "real.py").write_text("x = 1\n")
    (work / "link.py").symlink_to(work / "real.py")
    code, _, err = run("relocate", "link.py", "new.py")
    assert (code, "link.py is a link; name what it leads to: real.py" in err) == (1, True), err
    assert sorted(path.name for path in work.iterdir()) == ["link.py", "real.py"]


@pytest.mark.parametrize("word", ["NaN", "Infinity", "-Infinity", '{"c": NaN}'])
def test_json_has_no_such_number(work, run, word):
    (work / "a.json").write_text('{\n "a": 1,\n "b": "NaN"\n}\n')
    code, _, err = run("body", "a.json", "a", f"--new={word}")
    assert (code, "a.json, line 2" in err, "is not JSON" in err) == (1, True, True), err
    assert json.loads((work / "a.json").read_text())["a"] == 1


def test_json_that_has_such_a_number_can_be_edited(work, run):
    (work / "a.json").write_text('{"a": NaN, "b": 1}\n')
    assert "key        a  NaN" in run("outline", "a.json")[1]
    assert run("body", "a.json", "b", "--new", "2")[0] == 0
    assert run("body", "a.json", "b", "--new", "2,")[0] == 1
    assert run("append", "a.json", "", "--new", '"c": "NaN"')[0] == 0


def test_a_long_list_is_quick(work, run):
    many = 4000
    (work / "a.json").write_text(json.dumps([{"a": n} for n in range(many)], indent=1))
    seen = []
    plain = list.__getitem__

    class Counting(list):
        def __getitem__(self, at):
            seen.append(len(range(*at.indices(len(self)))) if isinstance(at, slice) else 1)
            return plain(self, at)

    doc = treedit.Project().open("a.json").now
    doc.__dict__["outline"] = Counting(doc.outline)
    from treedit.changes import changes

    assert changes(doc, doc) == []
    assert sum(seen) < 20 * many


# ---- names, by rope ----
def test_a_file_in_another_encoding_keeps_its_places(work, run):
    text = '# coding: latin-1\nword = "éüö"; one = 1\nprint(one)\n'
    (work / "a.py").write_text(text, "latin-1")
    (work / "b.py").write_text('# coding: latin-1\nimport a; s = "éüö"; print(a.one)\n', "latin-1")
    code, _, err = run("rename", "a.py", "one", "two", "--across", "b.py")
    assert code == 0, err
    assert (work / "a.py").read_text("latin-1") == text.replace("one", "two")
    assert (work / "b.py").read_text("latin-1").endswith('s = "éüö"; print(a.two)\n')


def test_a_failure_of_rope_names_the_file(work, run, monkeypatch):
    from rope.contrib import findit

    plain = findit.find_occurrences

    def fails(project, resource, offset, resources, **how):
        if any(one.name == "b.py" for one in resources):
            raise RecursionError("too deep")
        return plain(project, resource, offset, resources=resources, **how)

    monkeypatch.setattr(findit, "find_occurrences", fails)
    (work / "a.py").write_text("one = 1\n")
    (work / "b.py").write_text("import a\nprint(a.one)\n")
    code, _, err = run("rename", "a.py", "one", "two", "--across", "b.py")
    assert (code, "rope cannot follow one in b.py: RecursionError" in err) == (1, True), err
    assert "it failed" not in err
    assert (work / "a.py").read_text() == "one = 1\n"


def test_a_plug_in_that_fails_is_said_before_the_settings_that_name_it(work, run, monkeypatch):
    class Point:
        name, value, dist = "lost", "lost:Lost", None

        def load(self):
            raise ImportError("no such thing")

    from treedit import registry

    plain = registry.entry_points

    def points(group):
        return [*plain(group=group), Point()] if group == "treedit.checks" else plain(group=group)

    monkeypatch.setattr(registry, "entry_points", points)
    treedit.check.CHECKS.reset()
    (work / "a.txt").write_text("one\n")
    (work / "pyproject.toml").write_text("[tool.treedit.checks]\nlost = true\n")
    code, _, err = run("outline", "a.txt")
    treedit.check.CHECKS.reset()
    first, last = err.splitlines()
    assert (code, "left out lost" in first) == (1, True), err
    assert "names 'lost', which was left out: ImportError: no such thing" in last


@pytest.mark.parametrize(
    ("words", "says"), [(["--help"], "--across"), (["body", "-h"], "--new=--x")]
)
def test_the_help_says_what_people_miss(capsys, words, says):
    with pytest.raises(SystemExit):
        main(words)
    assert says in capsys.readouterr().out
