"""Language servers, semgrep and CrossHair, mostly with stand-ins for the programs.

The tests with the mark `programs` ask the real ones, and hold the stand-ins to the same use.
"""

import shutil
import sys

import pytest

from treedit.checks.client import _memory

STAND_IN = r"""
import json, sys, time

HOW = sys.argv[1]

def send(message):
    raw = json.dumps({"jsonrpc": "2.0", **message}).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n%s" % (len(raw), raw))
    sys.stdout.buffer.flush()

def found(text):
    lines = enumerate(text.split("\n"))
    return [
        {"code": "bad", "message": f"bad {line.strip()}", "severity": 1 if "BAD" in line else 2,
         "range": {"start": {"line": n, "character": 0}, "end": {"line": n, "character": 1}}}
        for n, line in lines if "BAD" in line or "MEH" in line
    ]

texts = {}
while line := sys.stdin.buffer.readline():
    length = int(line.split(b":")[1])
    sys.stdin.buffer.readline()
    message = json.loads(sys.stdin.buffer.read(length))
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        if HOW == "stops":
            sys.exit(3)
        if HOW == "hangs":
            time.sleep(60)
        send({"id": 77, "method": "workspace/configuration", "params": {"items": [{}, {}]}})
        able = {"diagnosticProvider": {}} if HOW == "asked" else {}
        send({"id": message["id"], "result": {"capabilities": able}})
    elif "result" in message:
        assert message == {"jsonrpc": "2.0", "id": 77, "result": [None, None]}
    elif method in ("textDocument/didOpen", "textDocument/didChange"):
        document = params["textDocument"]
        change = params.get("contentChanges", [document])[0]
        texts[document["uri"]] = change["text"]
        if HOW == "sends":  # first what is quick to find, then all of it
            for items in ([], found(change["text"])):
                about = {"uri": document["uri"], "version": document["version"]}
                send({"method": "textDocument/publishDiagnostics",
                      "params": {**about, "diagnostics": items}})
                time.sleep(0.05)
    elif method == "textDocument/diagnostic":
        items = found(texts[params["textDocument"]["uri"]])
        send({"id": message["id"], "result": {"items": items}})
"""


@pytest.fixture
def server(work, monkeypatch):
    """Make a stand-in the server for Python; return how to choose what it does."""
    folder = work.parent / "server"
    folder.mkdir(exist_ok=True)
    (folder / "server.py").write_text(STAND_IN)
    (work / "a.py").write_text("x = 1  # BAD\ny = 2\n")

    def how(word, settings="servers = true\n"):
        command = f'"{sys.executable}" "{folder / "server.py"}" {word}'.replace("\\", "/")
        monkeypatch.setenv("TREEDIT_SERVER_PYTHON", command)
        (work / "pyproject.toml").write_text(f"[tool.treedit.checks]\n{settings}")

    return how


@pytest.mark.parametrize("how", ["asked", "sends"])
def test_a_new_error_of_a_server_stops_an_edit(work, run, server, how):
    server(how)
    assert run("body", "a.py", "y", "--new", "3  # MEH")[0] == 0  # a warning is no error
    code, _, err = run("body", "a.py", "y", "--new", "3  # BAD")
    assert (code, "a.py:2: bad y = 3  # BAD" in err) == (1, True), err
    assert (work / "a.py").read_text() == "x = 1  # BAD\ny = 3  # MEH\n"


@pytest.mark.parametrize(
    ("how", "settings", "says"),
    [
        ("stops", "servers = true\n", "stopped"),
        ("hangs", "servers = { seconds = 1 }\n", "did not answer in time"),
        ("asked", "servers = { memory = 1 }\n", "MB and was stopped; the limit is 1"),
        ("asked", 'servers = { kinds = ["toml"] }\n', "no language server for toml"),
        ("asked", 'servers = { command = "x" }\n', "does not know 'command'"),
        ("asked", 'servers = { seconds = "x" }\n', "seconds has to be a whole number"),
    ],
)
def test_a_server_that_fails_says_so(work, run, server, how, settings, says):
    if "memory" in settings and not _memory(1):
        pytest.skip("memory can be read on Linux only")
    server(how, settings)
    code, _, err = run("body", "a.py", "y", "--new", "3")
    assert (code, says in err) == (1, True), err
    assert (work / "a.py").read_text() == "x = 1  # BAD\ny = 2\n"


def test_a_server_that_is_missing(work, run, server, monkeypatch):
    server("asked")
    monkeypatch.setenv("TREEDIT_SERVER_PYTHON", "no-such-server")
    assert run("body", "a.py", "y", "--new", "3")[0] == 0  # nothing to ask
    server("asked", 'servers = { kinds = ["python"] }\n')
    monkeypatch.setenv("TREEDIT_SERVER_PYTHON", "no-such-server")
    code, _, err = run("body", "a.py", "y", "--new", "4")
    assert (code, "not on PATH, or only in this project; TREEDIT_SERVER_PYTHON" in err) == (1, True)


@pytest.mark.parametrize(
    "settings",
    [
        '[tool.treedit]\nserver = "evil"\n',
        '[tool.treedit.checks]\nservers = "evil"\n',
        '[tool.treedit.checks]\nservers = { python = ["evil"] }\n',
        '[tool.treedit.checks]\nsemgrep = { program = "evil", rules = ["r.yaml"] }\n',
        '[tool.treedit.checks]\nsemgrep = { rules = ["p/python"] }\n',
        "[tool.treedit.checks]\nsame-behavior = true\n",
        '[tool.treedit]\ncheck = "evil"\n',
    ],
)
def test_settings_cannot_name_a_program_or_run_the_files(work, run, settings):
    (work / "evil").write_text("#!/bin/sh\ntouch ran\n")
    (work / "evil").chmod(0o755)
    (work / "a.py").write_text("y = 2\n")
    (work / "pyproject.toml").write_text(settings)
    code, _, err = run("body", "a.py", "y", "--new", "3")
    assert (code, len(err.splitlines())) == (1, 1), err
    assert not (work / "ran").exists()
    assert (work / "a.py").read_text() == "y = 2\n"


SEMGREP = """#!{python}
import json, pathlib, sys
rules = [sys.argv[n + 1] for n, word in enumerate(sys.argv) if word == "--config"]
assert "--metrics=off" in sys.argv and all(pathlib.Path(rule).is_file() for rule in rules)
if "fails" in pathlib.Path(rules[0]).read_text():
    sys.exit("no such rule")
found = [
    {{"path": str(path), "check_id": "tmp.no-print", "start": {{"line": number}},
     "extra": {{"message": "print is for the terminal"}}}}
    for path in pathlib.Path().rglob("*.py")
    for number, line in enumerate(path.read_text().splitlines(), 1) if "print(" in line
]
print(json.dumps({{"results": found}}))
"""


@pytest.fixture
def rules(work):
    (work / "a.py").write_text("print(1)\ny = 2\n")
    (work / "rules.yaml").write_text(
        "rules:\n  - id: no-print\n    pattern: print(...)\n    languages: [python]\n"
        "    severity: ERROR\n    message: print is for the terminal\n"
    )
    (work / "pyproject.toml").write_text(
        '[tool.treedit.checks]\nsemgrep = { rules = ["rules.yaml"] }\n'
    )
    return work


def finds_only_the_new_one(rules, run):
    code, _, err = run("body", "a.py", "y", "--new", "print(2)")
    assert (code, "a.py:2: print is for the terminal (no-print)" in err) == (1, True), err
    assert "a.py:1" not in err
    assert run("body", "a.py", "y", "--new", "3")[0] == 0


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script with #!")
def test_what_semgrep_finds_stops_an_edit(rules, run, monkeypatch):
    folder = rules.parent / "bin"
    folder.mkdir()
    (folder / "semgrep").write_text(SEMGREP.format(python=sys.executable))
    (folder / "semgrep").chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    finds_only_the_new_one(rules, run)
    (rules / "rules.yaml").write_text("fails")
    code, _, err = run("body", "a.py", "y", "--new", "4")
    assert (code, "semgrep failed: no such rule" in err) == (1, True), err
    monkeypatch.setenv("PATH", "")
    code, _, err = run("body", "a.py", "y", "--new", "4")
    assert (code, "semgrep is not on PATH" in err) == (1, True)


def test_a_missing_extra_is_named(work, run, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    (work / "a.py").write_text("y = 2\n")
    code, _, err = run("body", "a.py", "y", "--new", "3", "--also", "same-behavior")
    assert (code, 'install "treedit[behavior]"' in err) == (1, True)


# ---- the real programs ----
def needs(name):
    return pytest.mark.skipif(shutil.which(name) is None, reason=f"{name} is not installed")


@pytest.mark.programs
@needs("ty")
def test_ty(work, run):
    (work / "pyproject.toml").write_text(
        '[tool.treedit.checks]\nservers = { kinds = ["python"] }\n'
    )
    (work / "a.py").write_text("def f(a: int) -> int:\n    return a\n\n\nx = f(1)\n")
    code, _, err = run("body", "a.py", "x", "--new", 'f("1")')
    assert (code, "a.py:5: " in err, "int" in err) == (1, True, True), err
    assert run("body", "a.py", "x", "--new", "f(2)")[0] == 0


@pytest.mark.programs
@needs("clangd")
def test_clangd(work, run):
    (work / "pyproject.toml").write_text("[tool.treedit.checks]\nservers = true\n")
    (work / "a.c").write_text("int f(int a) { return a; }\nint x = 1;\nint g(void) { return 1; }\n")
    code, _, err = run("body", "a.c", "g", "--new", "return h(1);")
    assert (code, "a.c:3: " in err) == (1, True), err
    assert run("body", "a.c", "g", "--new", "return f(1);")[0] == 0


@pytest.mark.programs
@needs("semgrep")
def test_semgrep(rules, run):
    finds_only_the_new_one(rules, run)


@pytest.mark.programs
def test_crosshair(work, run):
    pytest.importorskip("crosshair")
    text = "def clamp(a: int, top: int) -> int:\n    return min(a, top)\n"
    (work / "a.py").write_text(text)
    also = ("--also", "same-behavior")
    code, _, err = run("body", "a.py", "clamp", "--new", "return a", *also)
    assert (code, "clamp gives another result" in err) == (1, True), err
    same = "return a if a < top else top"
    assert run("body", "a.py", "clamp", "--new", same, *also)[0] == 0
