"""The one promise: all files are saved, or every file that treedit changed is as it was."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

import treedit
from treedit import Refused, saving

POSIX = pytest.mark.skipif(os.name == "nt", reason="needs a shell and signals of its own")
pytestmark = POSIX
BACK = "every file that treedit changed is as it was"
MET = "was changed while the check ran"
FILES = {
    "a.py": "import os\n\n\ndef helper():\n    return os.sep\n\n\ndef other():\n    return 1\n",
    "m.py": "import a\nfrom a import helper\n\nprint(helper(), a.other())\n",
    "p/__init__.py": "",
    "p/x.py": "V = 1\n\n\ndef f():\n    return V\n",
    "p/data.txt": "data\n",
    "q.py": "from p.x import f\n\nprint(f())\n",
}
MOVE = ["move", "a.py", "helper", "new/b.py", "--across", "m.py"]
RENAME = ["rename", "a.py", "helper", "assist", "--across", "m.py"]
FILE = ["relocate", "a.py", "z.py", "--across", "m.py"]
DEEP = ["relocate", "a.py", "sub/z.py", "--across", "m.py"]
FOLDER = ["relocate", "p", "r", "--across", "q.py"]
BY_NAME = {"move": MOVE, "rename": RENAME, "file": FILE, "deep": DEEP, "folder": FOLDER}


@pytest.fixture
def box(work, monkeypatch):
    """A folder with the files, and one of its own for the copies."""
    (work / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work / "tmp"))
    monkeypatch.setenv("TMPDIR", str(work / "tmp"))
    monkeypatch.chdir(work)
    (work / "box").mkdir()
    monkeypatch.chdir(work / "box")
    for name, text in FILES.items():
        (work / "box" / name).parent.mkdir(exist_ok=True)
        (work / "box" / name).write_text(text)
    (work / "box/p/x.py").chmod(0o640)
    return work / "box"


def snapshot(folder):
    """Return every file with its mode and its bytes."""
    return {
        path.relative_to(folder).as_posix(): (path.stat().st_mode, path.read_bytes())
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


@pytest.mark.parametrize("name", BY_NAME)
@pytest.mark.parametrize(
    "check",
    [
        "false",
        "kill -9 $$",
        "find . -name '*.py' -delete; false",
        "for f in $(find . -name '*.py'); do echo '# more' >> $f; done; false",
        "for f in $(find . -name '*.py'); do cp $f t; mv t $f; done; false",
        "for f in $(find . -name '*.py'); do echo x > t; mv t $f; done; false",
        "chmod 600 $(find . -name '*.py'); false",
        "rm -rf new sub r z.py; false",
        "rm -rf a.py m.py p q.py; false",
        "mkdir -p p/__pycache__ && touch p/__pycache__/x.pyc; false",
        f"'{sys.executable}' -m compileall -q .; false",
        "echo x > a.py; false",
        "rm -rf a.py z.py p; mkdir a.py z.py p; false",
    ],
)
def test_whatever_a_check_does_the_files_come_back(name, check, box, run):
    was = snapshot(box)
    code, _, err = run(*BY_NAME[name], "--check", check)
    assert (code, BACK in err) == (1, True), err
    ours = ("p/", "q.py") if name == "folder" else ("a.py", "m.py")  # the others are the check's
    now = snapshot(box)
    assert [one for one in was if one.startswith(ours) and now.get(one) != was[one]] == []
    assert now.keys() <= {*was, "t"}
    others = "echo" in check and (name, check) != ("folder", "echo x > a.py; false")
    assert (MET in err, bool(list((box.parent / "tmp").iterdir()))) == (others, others), err


def kept(name, err):
    """Return the file that keeps what somebody else made of a path."""
    found = re.search(rf"^{re.escape(name)} {MET}; that version is in (.*)$", err, re.M)
    assert found, err
    return Path(found[1])


def test_what_somebody_saves_while_the_check_runs_is_kept(box, run):
    was = snapshot(box)

    def edit():
        with (box / "a.py").open("a") as file:
            file.write("NOTE = 1\n")

    threading.Timer(0.3, edit).start()
    code, _, err = run(*RENAME, "--check", "sleep 0.8; false")
    assert (code, BACK in err) == (1, True), err
    assert snapshot(box) == was
    text = kept("a.py", err).read_text()
    assert "def assist" in text
    assert text.endswith("NOTE = 1\n")
    assert "m.py " + MET not in err


@pytest.mark.parametrize("name", ["z.py", "a.py"])
def test_a_file_that_moved_and_was_changed_is_kept(name, box, run):
    err = run(*FILE, "--check", f"echo '# mine' >> {name}; false")[2]
    assert kept(name, err).read_text().endswith("# mine\n")
    assert (box / "a.py").read_text() == FILES["a.py"]
    assert not (box / "z.py").exists()


def test_a_file_of_others_in_a_new_folder_stays(box, run):
    err = run(*MOVE, "--check", "echo mine > new/notes.txt; echo x > new/b.py; false")[2]
    assert (box / "new/notes.txt").read_text() == "mine\n"
    assert kept("new/b.py", err).read_text() == "x\n"
    assert not (box / "new/b.py").exists()


def test_a_stop_tells_what_was_kept(box, run):
    check = "echo x > a.py; kill -TERM $PPID; sleep 5"
    code, _, err = run(*RENAME, "--check", check)
    assert (code, "it was stopped" in err, BACK in err) == (1, True, True), err
    assert kept("a.py", err).read_text() == "x\n"


@pytest.mark.parametrize("where", ["r", "p"])
@pytest.mark.parametrize("text", ["KEEP", FILES["p/x.py"]])
def test_no_step_goes_through_a_link(where, text, box, run):
    was = snapshot(box)
    other = box.parent / "other"
    other.mkdir()
    (other / "x.py").write_text(text)
    code, _, err = run(*FOLDER, "--check", f"rm -rf r; ln -s ../other {where}; false")
    assert (code, BACK in err) == (1, True), err
    assert [(one.name, one.read_text()) for one in other.iterdir()] == [("x.py", text)]
    assert snapshot(box) == was
    assert (box / "p").is_dir()
    assert not (box / "p").is_symlink()
    assert not os.path.lexists(box / "r")
    assert str(kept(where, err).readlink()) == "../other"


def test_a_file_that_became_a_link_does_not_reach_the_other_file(box, run):
    other = box.parent / "keep"
    other.write_text("KEEP")
    err = run(*RENAME, "--check", "ln -sf ../keep a.py; false")[2]
    assert str(kept("a.py", err).readlink()) == "../keep"
    assert (other.read_text(), (box / "a.py").read_text()) == ("KEEP", FILES["a.py"])


@pytest.mark.parametrize(
    ("words", "check", "name"),
    [
        (RENAME, "rm a.py", "a.py"),
        (RENAME, "rm a.py; mkdir a.py", "a.py"),
        (FOLDER, "rm -rf r", "r"),
    ],
)
def test_a_check_that_takes_a_file_away_and_goes_well(words, check, name, box, run):
    was = snapshot(box)
    code, _, err = run(*words, "--check", check)
    assert (code, f"the check went well, but {name} is gone after it" in err) == (1, True), err
    assert snapshot(box) == was


@pytest.mark.parametrize("end", ["true", "false"])
def test_only_the_shell_of_a_check_is_waited_for(end, box, run):
    start = time.monotonic()
    code, _, err = run(*RENAME, "--check", f"sleep 9 & echo $! > ../pid; echo said; {end}")
    assert (code, "said" in err) == ((0, False) if end == "true" else (1, True))
    assert time.monotonic() - start < 5
    with pytest.raises(ProcessLookupError):
        os.kill(int((box.parent / "pid").read_text()), 0)


def test_a_mode_and_a_link_come_back_too(box, run):
    was = snapshot(box)
    text = "printf '%s' \"$OLD\" > a.py; chmod 600 a.py; false"
    os.environ["OLD"] = FILES["a.py"]
    try:
        assert BACK in run(*RENAME, "--check", text)[2]
    finally:
        del os.environ["OLD"]
    assert snapshot(box) == was
    (box / "p/link").symlink_to("x.py")
    check = "mkdir -p p; ln -s data.txt p/link; false"
    assert BACK in run(*FOLDER, "--check", check)[2]
    assert os.readlink(box / "p/link") == "x.py"  # noqa: PTH115 -- as it is written


def test_the_files_and_folders_of_a_check_stay(box, run):
    was = snapshot(box)
    assert run(*FOLDER, "--check", "echo x > r/report; mkdir r/sub; false")[0] == 1
    assert (box / "r/report").read_text() == "x\n"
    assert {name: held for name, held in snapshot(box).items() if name != "r/report"} == was
    assert (box / "p/x.py").exists()


@pytest.mark.parametrize(
    ("words", "check", "lost"),
    [
        (FILE, "mkdir a.py; touch a.py/x; false", ["a.py"]),
        (RENAME, "rm a.py; mkdir a.py; touch a.py/x; false", ["a.py"]),
        (FOLDER, "echo x > p; false", ["p/x.py", "p/__init__.py", "p/data.txt"]),
    ],
)
def test_what_does_not_come_back_is_named_with_its_copy(words, check, lost, box, run):
    code, _, err = run(*words, "--check", check)
    assert (code, "is as it was" in err) == (1, False), err
    for name in lost:
        copy = re.search(rf"^  {name}\b.*: its copy is (.*)$", err, re.M)
        assert copy, err
        assert Path(copy[1]).read_text() == FILES[name]
    assert (box / "m.py").read_text() == FILES["m.py"]


def test_a_new_file_that_cannot_go_is_named(box, run):
    code, _, err = run(*FILE, "--check", "rm z.py; mkdir z.py; touch z.py/x; false")
    assert (code, "is as it was" in err, "  z.py was not there before" in err) == (1, False, True)
    assert (box / "a.py").read_text() == FILES["a.py"]


def test_nothing_is_begun_when_there_can_be_no_copy(box, run):
    os.mkfifo(box / "p/pipe")
    was = snapshot(box)
    code, _, err = run(*FOLDER)
    assert (code, "p/pipe is no file or folder" in err) == (1, True), err
    assert snapshot(box) == was


def test_links_and_modes_in_a_folder_come_back(box, run):
    (box / "p/link").symlink_to("x.py")
    (box / "p/lost").symlink_to("nowhere")
    (box / "p").chmod(0o750)
    os.utime(box / "p", ns=(10**18, 10**18))
    assert BACK in run(*FOLDER, "--check", "rm -rf r; false")[2]
    assert [str((box / f"p/{name}").readlink()) for name in ("link", "lost")] == ["x.py", "nowhere"]
    held = (box / "p").stat()
    assert (held.st_mode & 0o777, held.st_mtime_ns) == (0o750, 10**18)


# ---- signals ----
SLOW = """import pathlib, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN if 'deaf' in sys.argv else signal.SIG_DFL)
pathlib.Path('../seen').touch()
time.sleep({wait})
for name in ('a.py', 'm.py'):
    open(name, 'a').write('# late')
pathlib.Path('../wrote').touch()
"""


def until(path):
    for _ in range(200):
        if path.exists():
            return
        time.sleep(0.05)
    raise AssertionError(f"{path} did not come")


@pytest.mark.parametrize(
    ("sent", "check"),
    [
        (signal.SIGTERM, "{} slow.py && true"),
        (getattr(signal, "SIGHUP", None), "{} slow.py && true"),  # Windows has none
        (signal.SIGINT, "{} slow.py && true"),
        (signal.SIGTERM, "{} slow.py deaf & wait"),
    ],
)
def test_a_check_is_ended_before_the_files_come_back(box, sent, check):
    (box / "slow.py").write_text(SLOW.format(wait=2.8 if "deaf" in check else 0.6))
    was = snapshot(box)
    start = (
        "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
        "signal.signal(signal.SIGHUP, signal.SIG_DFL); "
        "from treedit.cli import main; sys.exit(main())"
    )
    words = [*RENAME, "--check", check.format(f"'{sys.executable}'")]
    program = subprocess.Popen([sys.executable, "-c", start, *words], stderr=subprocess.PIPE)
    until(box.parent / "seen")
    program.send_signal(sent)
    err = program.communicate(timeout=20)[1].decode()
    assert (program.returncode, "stopped; nothing was saved" in err) == (1, True), err
    assert snapshot(box) == was
    time.sleep(0.8)
    assert snapshot(box) == was
    assert not (box.parent / "wrote").exists()


def test_what_a_failed_check_left_running_is_ended_too(box, run):
    (box / "slow.py").write_text(SLOW.format(wait=0.7))
    was = snapshot(box)
    late = f"'{sys.executable}' slow.py >/dev/null 2>&1 &"
    wait = "while [ ! -e ../seen ]; do sleep 0.02; done; false"
    assert BACK in run(*RENAME, "--check", f"{late} {wait}")[2]
    time.sleep(1)
    assert snapshot(box) == was


@pytest.mark.parametrize(
    ("words", "fails", "step"),
    [
        (MOVE, False, 5),
        (RENAME, False, 3),
        (FOLDER, False, 4),
        ([*FOLDER, "--check", "false"], True, 11),
    ],
    ids=["move", "rename", "folder", "failing"],
)
def test_a_signal_at_any_line_leaves_all_old_or_all_new(box, words, fails, step):
    done = subprocess.run(
        [sys.executable, Path(__file__).with_name("every_line.py")],
        input=json.dumps([FILES, words, fails, step]),
        capture_output=True,
        cwd=box.parent / "tmp",
        env={**os.environ, "TMPDIR": str(box.parent)},
        text=True,
        timeout=100,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")
    counts = done.stdout.splitlines()[-1]
    assert "\nwrong" not in done.stdout, done.stdout
    found = json.loads(counts)
    assert found["old"] > (20 if fails else 1)
    assert fails or found["new"] > 20
    assert not list(box.parent.glob("treedit-*"))


def test_a_signal_while_saving_comes_after_it(work, monkeypatch):
    (work / "a.txt").write_text("one\n")
    project = treedit.Project()
    project.open("a.txt").body("", "two\n")
    write = saving._write

    def sends(*given):
        os.kill(os.getpid(), signal.SIGINT)
        write(*given)

    monkeypatch.setattr(saving, "_write", sends)
    with pytest.raises(KeyboardInterrupt):
        project.save()
    assert (work / "a.txt").read_text() == "two\n"
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_the_undo_looks_at_the_result_and_does_not_trust_itself(box, monkeypatch):
    monkeypatch.setattr(saving.Was, "put_back", lambda self: None)
    project = treedit.Project()
    project.open("a.py").append("", "x = 1")
    with pytest.raises(Refused, match=r"exit code 1\)(.|\n)*a.py is not as it was: its copy is"):
        project.save("false")
