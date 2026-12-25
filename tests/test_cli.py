"""The command line: output, exit codes, scripts, settings, plug-ins."""

import json
from importlib.metadata import EntryPoint, entry_points

import pytest
from conftest import EXAMPLES, INI

import treedit
from treedit.check import CHECKS
from treedit.command import COMMANDS
from treedit.kind import KINDS
from treedit.settings import known


def test_show_outline_and_search(ini, run):
    assert run("show", "a.ini", "server.port") == (0, "    4  port = 8080\n", "")
    code, out, _ = run("outline", ".")
    assert (code, out.split("\n")[1]) == (0, "    2-4     section    server")
    code, out, _ = run("search", "a.ini", "DATA", "-i", "--json")
    row = {
        "file": "a.ini",
        "line": 7,
        "kind": "text",
        "in": "paths.data",
        "text": "data = /srv/data",
    }
    assert json.loads(out)["results"] == [row]
    assert run("search", "a.ini", "nowhere") == (0, "", "treedit: nothing found\n")


def test_tree_and_xpath(ini, run):
    assert run("tree", "a.ini", "server")[1] == (
        "section name='server'\n  key name='host'\n  key name='port'\n"
    )
    assert (
        run("xpath", "a.ini", "//key[@name='port']")[1] == "a.ini:4  key              port = 8080\n"
    )
    assert run("xpath", "a.ini", "count(//key)")[1] == "a.ini: 4\n"
    code, _, err = run("search", "a.ini", "port", "--at", "count(//key)")
    assert (code, "gives a value and not a place" in err) == (1, True)


def test_sub_changes_what_search_shows(ini, run):
    where = ["a.ini", r"= /(\w+)", "--at", "//section[@name='paths']"]
    assert len(run("search", *where)[1].splitlines()) == 2
    where.insert(2, r"= /mnt/\1")
    code, out, _ = run("sub", *where)
    assert (code, "2 places changed" in out) == (0, True)
    assert ini.read_text() == INI.replace("/srv", "/mnt/srv")
    assert "cannot be the new text" in run("sub", "a.ini", "port", r"\2")[2]
    assert "not a regular expression" in run("sub", "a.ini", "(", "x")[2]


def test_replace_all(ini, run):
    code, out, _ = run("replace", "a.ini", "//key[contains(@name, 'a')]", "--all", "--new", "x = 1")
    assert (code, "written twice" in out) == (0, False)
    assert ini.read_text() == INI.replace("data = /srv/data", "x = 1")


def test_a_dry_run_shows_and_saves_nothing(ini, run):
    code, out, _ = run("delete", "a.ini", "server.port", "--dry-run", "--json")
    told = json.loads(out)
    assert (code, told["saved"], told["dry_run"]) == (0, [], True)
    assert told["changed"][0]["parts"] == [{"name": "server.port", "kind": "key", "how": "removed"}]
    assert "-port = 8080" in told["changed"][0]["diff"]
    assert ini.read_text() == INI


def test_a_mistake_is_refused_unless_allowed(ini, run):
    words = ["append", "a.ini", "server", "--new", "port = 1"]
    code, _, err = run(*words)
    assert (code, "a.ini:5: server.port is written twice" in err) == (1, True)
    assert ini.read_text() == INI
    assert run(*words, "--dry-run")[0] == 1
    assert run(*words, "--allow-problems")[0] == 0
    assert (
        run("body", "a.ini", "server.host", "--new", "x")[0] == 0
    )  # an old mistake does not count


def test_nothing_changed_is_a_failure(ini, run):
    assert run("body", "a.ini", "server.port", "--new", "8080")[::2] == (
        1,
        "treedit body: nothing changed\n",
    )


@pytest.mark.parametrize(
    ("words", "says"),
    [
        (["show"], "FILES"),
        (["nonsense"], "invalid choice"),
        ([], "COMMAND"),
        (["body", "a.ini", "x", "--new", "1", "--with", "f"], "not allowed with"),
    ],
)
def test_wrong_use_ends_with_2(run, words, says):
    code, _, err = run(*words)
    assert (code, says in err) == (2, True)


def test_failures_are_one_line_and_1(ini, run):
    assert run("show", "b.ini") == (1, "", "treedit show: there is no file or folder b.ini\n")
    code, out, err = run("show", "a.ini", "nothing", "--json")
    assert (code, err, json.loads(out)["ok"]) == (1, "", False)
    (ini.parent / "b.ini").write_bytes(b"\xff[x]")
    code, _, err = run("show", "b.ini")
    assert (code, "b.ini is not utf-8 text" in err) == (1, True)
    code, out, err = run("outline", ".")
    assert (code, "left out b.ini: b.ini is not utf-8 text" in err, "a.ini" in out) == (
        0,
        True,
        True,
    )


# ---- scripts ----
SCRIPT = """
=== body a.ini server.port
9090
=== append a.ini ''
[web]
x = 1

=== swap a.ini --old /srv/data --new C:\\data
"""


def test_a_script_is_one_change(ini, run):
    assert run("apply", stdin=SCRIPT)[0] == 0
    new = INI.replace("8080", "9090").replace("/srv/data", "C:\\data") + "\n[web]\nx = 1\n"
    assert ini.read_text() == new


@pytest.mark.parametrize(
    ("last", "says"),
    [
        ("=== delete a.ini nothing", "edit 4 (delete a.ini nothing): there is no 'nothing' here"),
        ("=== show a.ini", "edit 4 (show a.ini): show changes nothing"),
        ("=== delete", "the following arguments are required"),
        ("=== delete 'a.ini", "cannot be read (No closing quotation)"),
        ("=== delete --help", "commands that change files"),
    ],
)
def test_a_script_with_one_wrong_line_changes_nothing(ini, run, last, says):
    code, _, err = run("apply", stdin=SCRIPT + last)
    assert (code, says in err) == (1, True)
    assert ini.read_text() == INI


def test_a_script_with_another_mark(work, run):
    (work / "a.txt").write_text("x")
    (work / "edits").write_text("@@ replace a.txt ''\n=== kept\n")
    assert run("apply", "--with", "edits", "--mark", "@@")[0] == 0
    assert (work / "a.txt").read_text() == "=== kept"
    assert "a script starts with" in run("apply", stdin="hello")[2]
    assert "the script is empty" in run("apply", stdin="")[2]


# ---- settings ----
def settings(work, text):
    (work / "pyproject.toml").write_text("[tool.treedit]\n" + text)


def test_settings_give_an_ending_to_a_kind_and_turn_a_check_off(ini, run, work):
    settings(work, 'endings = {".conf" = "ini"}\nchecks = {duplicates = false}')
    ini.rename("a.conf")
    assert run("append", "a.conf", "server", "--new", "port = 1")[0] == 0


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("colour = 1", "[tool.treedit] does not know 'colour'; it knows: checks, endings"),
        ("checks = {dup = true}", "[tool.treedit.checks] does not know 'dup'; it knows: "),
        (
            "checks = {long-lines = {size = 1}}",
            "[tool.treedit.checks.long-lines] does not know 'size'",
        ),
        ("checks = {duplicates = 'x'}", "has to be true, false or a table"),
        ("endings = {tpl = 'ini'}", '".tpl" = "html"'),
        ("endings = {'.tpl' = 'nokind'}", "nokind"),
    ],
)
def test_a_setting_that_is_not_known_is_an_error(ini, run, work, text, says):
    treedit.register(EXAMPLES["LongLines"])
    settings(work, text)
    code, _, err = run("outline", "a.ini")
    assert (code, says in err) == (1, True), err


def test_broken_settings_can_still_be_mended(ini, run, work):
    settings(work, "x = = 1")
    code, _, err = run("show", "a.ini", "server.port")
    assert (code, "no settings were read" in err) == (0, True)


def test_a_check_of_somebody_else_has_settings(ini, run, work):
    treedit.register(EXAMPLES["LongLines"])
    settings(work, "checks = {long-lines = {limit = 10}}")
    code, _, err = run("append", "a.ini", "server", "--new", "password = none")
    assert (code, "longer than 10: password = none" in err) == (1, True)
    assert run("append", "a.ini", "server", "--new", "x = 1")[0] == 0


def test_a_check_that_runs_the_files_cannot_be_turned_on_by_settings(ini, run, work):
    @treedit.register
    class Runs(treedit.Check):
        name = "runs"
        on = False
        runs_code = True

        def problems(self, files):
            return [
                (path, treedit.Problem(1, "ran")) for path, doc in files.items() if "%" in doc.text
            ]

    settings(work, "checks = {runs = true}")
    assert "only --also runs can ask for it" in run("outline", "a.ini")[2]
    settings(work, "")
    assert run("sub", "a.ini", "8080", "1", "--dry-run")[0] == 0
    assert "a.ini:1: ran" in run("sub", "a.ini", "8080", "%", "--also", "runs")[2]


# ---- what others add ----
def test_a_command_that_a_kind_cannot_do_says_so(ini, run):
    code, _, err = run("import", "a.ini", "x")
    assert (code, "a.ini: this does not work on ini files, only on:" in err) == (1, True)


def test_the_example_commands(ini, run):
    treedit.register(EXAMPLES["Long"])
    treedit.register(EXAMPLES["Upper"])
    assert run("long", "a.ini", 2) == (0, "a.ini:2  server\na.ini:6  paths\n", "")
    code, out, _ = run("upper", "a.ini", "server.host")
    assert (code, "server.host is in capitals" in out) == (0, True)
    assert "EXAMPLE.ORG" in ini.read_text()


def test_a_broken_plug_in_is_one_line_and_the_rest_works(ini, run, monkeypatch):
    broken = EntryPoint("toml9", "no_such_module:Kind", "treedit.kinds")

    def found(group):
        return [*entry_points(group=group), *([broken] if group == "treedit.kinds" else [])]

    monkeypatch.setattr("treedit.registry.entry_points", found)
    KINDS.reset()
    treedit.register(EXAMPLES["Ini"])
    code, _, err = run("show", "a.ini", "server.port")
    KINDS.reset()
    said = "left out toml9 of an unknown package: ModuleNotFoundError: No module named"
    assert (code, err) == (0, f"treedit: {said} 'no_such_module'\n")


def test_a_package_that_is_broken_is_one_line_for_all_it_brings(ini, run, monkeypatch):
    def found(group):
        two = [EntryPoint(name, "no_such_module:X", group) for name in ("one", "two")]
        return [*entry_points(group=group), *two]

    monkeypatch.setattr("treedit.registry.entry_points", found)
    for table in (KINDS, COMMANDS, CHECKS):
        table.reset()
    treedit.register(EXAMPLES["Ini"])
    code, _, err = run("show", "a.ini", "server.port")
    for table in (KINDS, COMMANDS, CHECKS):
        table.reset()
    assert (code, err.count("\n")) == (0, 1)
    table = CHECKS
    table.left_out["syntax"] = "a package", "ImportError"  # a check of treedit has the name too
    known("[here]", ["syntax"], table)
    table.reset()
    assert "left out one, two of an unknown package: " in err


def test_what_is_not_a_part_of_treedit_is_not_registered():
    with pytest.raises(TypeError, match="int is not a subclass"):
        treedit.register(int)  # ty: ignore[invalid-argument-type] -- the wrong type is the point

    class Half(treedit.Kind):
        name = "half"

    with pytest.raises(TypeError, match="Half does not say its parts"):
        treedit.register(Half)


def test_every_command_has_an_example_and_every_change_its_options(run, capsys):
    for name, made in COMMANDS.items():
        assert made.example.startswith(f"treedit {name} "), name
        with pytest.raises(SystemExit):
            run(name, "--help")
        said = capsys.readouterr().out
        assert "--json" in said
        assert ("--dry-run" in said) == issubclass(made, treedit.Change)


def test_too_many_words_show_how_the_command_is_used(run):
    code, _, err = run("rename", "a.py", "one", "two", "three")
    assert (code, err.startswith("usage: treedit rename ")) == (2, True), err
    assert "treedit: unrecognized arguments: three" in err
