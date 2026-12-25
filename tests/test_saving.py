"""All files or none, and only the files that were given."""

import os
import signal
import subprocess
import sys
import time

import pytest
from conftest import EXAMPLES, INI

import treedit
from treedit import Project, Refused, saving

STOP = pytest.mark.skipif(os.name == "nt", reason="Windows has no such signal")
LINKS = pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")


@pytest.fixture
def five(work):
    treedit.register(EXAMPLES["Ini"])
    paths = [work / f"{n}.ini" for n in range(5)]
    for n, path in enumerate(paths):
        path.write_text(INI)
        path.chmod(0o640 + n)
        os.utime(path, ns=(10**18, 10**18 + n))
    return paths


def snapshot(folder):
    found = {}
    for path in folder.rglob("*"):
        if path.is_file():
            stat = path.stat()
            found[path] = (path.read_bytes(), stat.st_mode, stat.st_mtime_ns)
    return found


@pytest.mark.parametrize(
    "wrong", [OSError("no space left"), KeyboardInterrupt()], ids=["disk", "stop"]
)
def test_when_the_third_of_five_cannot_be_written_all_are_as_before(work, five, monkeypatch, wrong):
    was, write, count = snapshot(work), saving._replace, []
    project = Project()
    for path in five:
        project.open(path).body("server.port", "1")

    def failing(path, data):
        count.append(path)
        write(path, data)
        if len(count) == 3:
            raise wrong

    monkeypatch.setattr(saving, "_replace", failing)
    with pytest.raises(type(wrong)):
        project.save()
    assert snapshot(work) == was


def test_a_failed_check_puts_everything_back(work, five, run):
    was = snapshot(work)
    check = f'"{sys.executable}" -c "print(5); raise SystemExit(3)"'
    code, _, err = run("body", "0.ini", "server.port", "--new", "1", "--check", check)
    assert code == 1
    assert "exit code 3), and every file that treedit changed is as it was" in err
    assert "\n5" in err
    assert snapshot(work) == was


def test_the_check_sees_the_new_text(five, run):
    check = f"\"{sys.executable}\" -c \"assert '9090' in open('0.ini').read()\""
    assert run("body", "0.ini", "server.port", "--new", "9090", "--check", check)[0] == 0
    assert "9090" in five[0].read_text()
    if os.name != "nt":
        assert five[0].stat().st_mode & 0o777 == 0o640


def test_new_folders_and_moves_are_undone(work, five):
    was = snapshot(work)

    def late():
        assert (work / "a/b/x.ini").exists()
        raise OSError("late")

    with pytest.raises(OSError, match="late"):
        saving.save([(five[0], work / "a/b/x.ini")], {work / "c/d/new.ini": b"x"}, None, late)
    assert snapshot(work) == was
    assert not (work / "a").exists()
    assert not (work / "c").exists()


def test_nothing_is_left_beside_the_files(work, five, run):
    run("body", "0.ini", "server.port", "--new", "1")
    assert sorted(p.name for p in work.iterdir()) == [p.name for p in five]


def test_a_file_that_somebody_changed_meanwhile_is_not_written_over(five):
    project = Project()
    project.open(five[0]).body("server.port", "1")
    five[0].write_text("theirs")
    with pytest.raises(Refused, match="changed by another program"):
        project.save()
    assert five[0].read_text() == "theirs"


def test_a_file_that_may_not_be_written_stays(five, run, monkeypatch):
    monkeypatch.setattr(os, "access", lambda *_: False)
    assert "may not be written" in run("body", "0.ini", "server.port", "--new", "1")[2]
    assert five[0].read_text() == INI


@LINKS
def test_a_link_stays_a_link_and_its_file_is_changed(work, five, run):
    link = work / "link.ini"
    link.symlink_to("0.ini")
    assert run("body", "link.ini", "server.port", "--new", "1")[0] == 0
    assert link.is_symlink()
    assert "port = 1" in five[0].read_text()


@LINKS
@pytest.mark.parametrize("given", ["inside", "inside/*.ini"])
def test_a_link_in_a_folder_does_not_lead_out_of_it(work, five, run, given):
    (work / "inside").mkdir()
    (work / "inside/own.ini").write_text(INI)
    (work / "inside/link.ini").symlink_to(five[0])
    (work / "inside/way").symlink_to(work, target_is_directory=True)
    assert run("sub", given, "8080", "1")[0] == 0
    assert "port = 1" in (work / "inside/own.ini").read_text()
    assert five[0].read_text() == INI


def test_only_the_files_given_are_changed(work, five, run):
    treedit.register(EXAMPLES["LinkedIni"])
    was = snapshot(work)
    assert run("sub", "0.ini", "8080", "1")[0] == 0
    now = snapshot(work)
    assert [path.name for path in was if now[path] != was[path]] == ["0.ini"]


@STOP
@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_program_that_is_stopped_puts_the_files_back(work, sent):
    (work / "a.txt").write_text("one\n")
    was = snapshot(work)
    code = "import pathlib, time; pathlib.Path('seen').touch(); time.sleep(9)"
    wait = f'"{sys.executable}" -c "{code}"'
    words = ["swap", "a.txt", "--old", "one", "--new", "two", "--check", "exec " + wait]
    start = (  # a shell can start the tests with Ctrl+C switched off, and programs inherit that
        "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
        "from treedit.cli import main; sys.exit(main())"
    )
    program = subprocess.Popen([sys.executable, "-c", start, *words], stderr=subprocess.PIPE)
    for _ in range(200):
        if (work / "seen").exists():
            break
        time.sleep(0.05)
    program.send_signal(sent)
    err = program.communicate(timeout=20)[1]
    (work / "seen").unlink()
    assert (program.returncode, b"nothing was saved" in err) == (1, True)
    assert snapshot(work) == was
