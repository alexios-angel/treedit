"""All or nothing, and no more than asked: undoing, signals, options, line ends, crashing checks."""

import os
import signal
import subprocess
import sys
import time

import pytest

import treedit

POSIX = pytest.mark.skipif(os.name == "nt", reason="Windows has no such signals")
COMPILE = f'"{sys.executable}" -m compileall -q new && exit 3'
HOME = "import os\n\n\ndef helper():\n    return os.sep\n\n\ndef other():\n    return 1\n"


def test_a_check_that_leaves_files_does_not_stop_the_undoing(work, run):
    (work / "a.py").write_text(HOME)
    code, _, err = run("move", "a.py", "helper", "new/b.py", "--check", COMPILE)
    assert (code, "the check failed (exit code 3)" in err) == (1, True), err
    assert (work / "a.py").read_text() == HOME
    assert sorted(p.name for p in work.iterdir()) == ["a.py", "new"]
    assert [p.name for p in (work / "new").iterdir()] == ["__pycache__"]  # the check's own


@pytest.mark.parametrize(
    "option", ["--dry-run", "--json", "--allow-problems", "--check 'exit 0'", "--also names"]
)
def test_options_of_the_whole_are_refused_in_a_script(option, work, run):
    (work / "a.py").write_text(HOME)
    code, _, err = run("apply", stdin=f"=== rename a.py other more {option}\n")
    assert (code, f"{option.split()[0]} is for apply itself" in err) == (1, True), err
    assert (work / "a.py").read_text() == HOME


def test_options_are_not_guessed(work, run):
    (work / "a.py").write_text(HOME)
    for words in (["body", "a.py", "other", "--all"], ["delete", "a.py", "other", "--forc"]):
        code, _, err = run(*words)
        assert (code, "unrecognized arguments: " + words[-1] in err) == (2, True)
    assert run("--vers")[0] == 2


@pytest.mark.parametrize("ends", ["\n", "\r\n"])
def test_new_text_with_ends_of_windows(ends, work, run):
    def there():
        raw = (work / "a.txt").read_bytes().decode()
        assert "\r" not in raw.replace(ends, "\n")
        return raw.replace(ends, "\n")

    (work / "a.txt").write_bytes(f"one{ends}two{ends}".encode())
    assert run("append", "a.txt", "", "--new", "three\r\nfour")[0] == 0
    assert there() == "one\ntwo\nthree\nfour\n"
    assert run("swap", "a.txt", stdin="two\r\nthree\r\n=======\r\n2\r\n3\r\n")[0] == 0
    assert there() == "one\n2\n3\nfour\n"
    assert run("swap", "a.txt", "--old", "2\r\n3", "--new", "x\r\ny")[0] == 0
    assert run("sub", "a.txt", "four", "4\r\n5")[0] == 0
    assert run("apply", stdin='=== append a.txt ""\r\nsix\r\nseven\r\n')[0] == 0
    assert there() == "one\nx\ny\n4\n5\nsix\nseven\n"
    project = treedit.Project()
    project.open("a.txt").replace("1", "0\r\n1")
    project.save()
    assert there().startswith("0\n1\nx\n")


def held(work, *before, sent, more=()):
    """Stop treedit with a signal while its check runs; return what it said."""
    (work / "a.txt").write_text("one\n")
    code = "import pathlib, time; pathlib.Path('seen').touch(); time.sleep(1.5)"
    words = ["swap", "a.txt", "--old", "one", "--new", "two"]
    words += ["--check", f'exec "{sys.executable}" -c "{code}"']
    start = (
        f"import signal, sys; {'; '.join(before)}\nfrom treedit.cli import main; sys.exit(main())"
    )
    program = subprocess.Popen([sys.executable, "-c", start, *words], stderr=subprocess.PIPE)
    for _ in range(200):
        if (work / "seen").exists():
            break
        time.sleep(0.05)
    program.send_signal(sent)
    err = program.communicate(timeout=20)[1]
    return program.returncode, err.decode(), (work / "a.txt").read_text()


@POSIX
def test_a_closed_terminal_puts_the_files_back(work):
    default = "signal.signal(signal.SIGHUP, signal.SIG_DFL)"
    code, err, text = held(work, default, sent=signal.SIGHUP)
    assert (code, "nothing was saved" in err, text) == (1, True, "one\n")


@POSIX
def test_nohup_is_respected(work):
    ignore = "signal.signal(signal.SIGHUP, signal.SIG_IGN)"
    assert held(work, ignore, sent=signal.SIGHUP) == (0, "", "two\n")


# ---- checks that crash ----
class Crash(treedit.Check):
    """A check that fails when it is asked."""

    name = "crash"

    def problems(self, files):
        raise ZeroDivisionError("oh\nno")


class CrashMade(Crash):
    """A check that cannot be made."""

    name = "crash-made"

    def __init__(self):
        raise OSError("no such thing")


@pytest.mark.parametrize(
    ("check", "says"), [(Crash, "ZeroDivisionError: oh no"), (CrashMade, "OSError: no such thing")]
)
def test_a_check_that_crashes_refuses_the_edit(check, says, work, run):
    treedit.register(check)
    (work / "a.py").write_text("a = 1\n")
    code, _, err = run("append", "a.py", "", "--new", "b = 2")
    assert (code, (work / "a.py").read_text()) == (1, "a = 1\n")
    assert f"the check {check.name} failed: {says}" in err
    assert f"{check.name} = false under [tool.treedit.checks]" in err
    assert run("outline", "a.py")[0] == 0  # nothing to check there
    assert run("append", "a.py", "", "--new", "b = 2", "--allow-problems")[0] == 0
    (work / "pyproject.toml").write_text(f"[tool.treedit.checks]\n{check.name} = false\n")
    assert run("append", "a.py", "", "--new", "c = 3")[0] == 0
