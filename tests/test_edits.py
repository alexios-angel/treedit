"""What an edit leaves alone, and where new text goes."""

import pytest
from conftest import EXAMPLES, INI

from treedit import Refused

Ini = EXAMPLES["Ini"]


@pytest.mark.parametrize(
    "raw",
    [
        INI.replace("\n", "\r\n").encode(),
        INI.rstrip("\n").encode(),
        b"\xef\xbb\xbf" + INI.replace("example", "käse").encode(),
        INI.encode("utf-16"),
        INI.replace("\n", "\r\n", 3).encode(),
        INI.replace("[paths]\n", "[paths]\r\n").replace("host", "\tho\rst").encode(),
        INI.replace("host", "ho\x0c\u2028st").encode(),
    ],
    ids=["crlf", "no last newline", "utf-8 mark", "utf-16", "mixed", "lone cr", "odd line ends"],
)
def test_every_other_byte_stays(ini, run, raw):
    ini.write_bytes(raw)
    assert run("body", "a.ini", "server.port", "--new", "9090")[0] == 0
    code = "utf-16-le" if raw.startswith(b"\xff\xfe") else "utf-8"
    assert ini.read_bytes() == raw.replace("8080".encode(code), "9090".encode(code))


def test_a_new_line_ends_as_its_file_does(ini, run):
    ini.write_bytes(INI.replace("\n", "\r\n").encode())
    run("append", "a.ini", "server", stdin="user = web\n")
    assert (
        ini.read_bytes()
        == INI.replace("8080\n", "8080\nuser = web\n").replace("\n", "\r\n").encode()
    )


def test_a_missing_last_newline_stays_missing(ini, run):
    ini.write_bytes(INI.rstrip("\n").encode())
    run("append", "a.ini", "paths", "--new", "tmp = /tmp")
    assert ini.read_bytes() == INI.encode() + b"tmp = /tmp"


def edited(method, target, *words, text=INI, **options):
    doc = Ini(text)
    return doc.edited(getattr(doc, method)(doc.find(target), *words, **options)).text


def test_replace_body_and_delete():
    assert edited("replace", "server.port", "port = 1") == INI.replace("8080", "1")
    assert edited("body", "server", "x = 1\ny = 2") == INI.replace(
        "host = example.org\nport = 8080", "x = 1\ny = 2"
    )
    assert edited("delete", "server.host") == INI.replace("host = example.org\n", "")
    assert edited("delete", "paths") == INI.split("\n[paths]")[0]
    assert (
        edited("delete", "server") == "; how the service runs\n\n[paths]" + INI.split("[paths]")[1]
    )


def test_insert_and_append():
    assert edited("insert", "server.host", "a = 1", after=True) == INI.replace(
        "org\n", "org\na = 1\n"
    )
    assert edited("insert", "server.host", "a = 1", after=False) == INI.replace(
        "host", "a = 1\nhost"
    )
    new = edited("insert", "server", "[web]\nx = 1\n", after=True)
    assert new == INI.replace("8080\n\n", "8080\n\n[web]\nx = 1\n\n")
    assert edited("append", "", "[web]\nx = 1") == INI + "\n[web]\nx = 1\n"
    assert edited("append", "", "x = 1", text="") == "x = 1\n"


def test_lines_are_a_target_and_new_text_goes_there_as_typed():
    assert edited("replace", "3-4", "  a = 1\n") == INI.replace(
        "host = example.org\nport = 8080", "  a = 1"
    )
    assert edited("delete", "1-2") == INI.partition("[server]\n")[2]
    assert edited("insert", "3-3", "x", after=True) == INI.replace("org\n", "org\nx\n")
    assert Ini(INI).find("1").what == "lines"
    assert Ini(INI).called(Ini(INI).find("3")) == "server.host"
    with pytest.raises(Refused, match="the last one is 9"):
        Ini(INI).find("8-10")


def test_a_target_that_is_not_there_or_not_one():
    doc = Ini(INI + "\n[web]\nport = 1\n")
    with pytest.raises(Refused, match=r"did you mean server.port"):
        doc.find("server.prt")
    with pytest.raises(Refused, match=r"could be: server.port \(line 4\); web.port \(line 11\)"):
        doc.find("port")
    with pytest.raises(Refused, match="selects 5 things"):
        doc.find("//key")
    assert doc.find("//section[@name='web']/key").path == ("web", "port")


@pytest.mark.parametrize("method", ["replace", "append"])
def test_nothing_is_no_new_text(method):
    with pytest.raises(Refused, match="no new text"):
        edited(method, "server", " \n")


def test_the_whole_file_is_not_deleted():
    with pytest.raises(Refused, match="whole file"):
        edited("delete", "")


def test_swap_wants_one_place(ini, run):
    assert run("swap", "a.ini", "--old", "8080", "--new", "1")[0] == 0
    code, _, err = run("swap", "a.ini", "--old", "/srv", "--new", "/data")
    assert (code, "2 times (lines 7, 8)" in err) == (1, True)
    assert run("swap", "a.ini", "paths.data", "--old", "/srv", "--new", "/data")[0] == 0
    assert run("swap", "a.ini", "--old", "s", "--new", "S", "--all")[0] == 0
    assert ini.read_text() == INI.replace("8080", "1").replace("/srv/data", "/data/data").replace(
        "s", "S"
    )
    assert "closest line is: port = 1" in run("swap", "a.ini", "--old", "port = 2", "--new", "x")[2]


def test_swap_reads_both_texts_from_one(ini, run):
    assert run("swap", "a.ini", stdin="host = example.org\nport\n=======\nport\n")[0] == 0
    assert ini.read_text() == INI.replace("host = example.org\n", "")
    assert "a line =======" in run("swap", "a.ini", stdin="x")[2]
    twice = "host\n=======\nport\n=======\nx\n"
    assert "a line =======" in run("swap", "a.ini", stdin=twice)[2]


def test_each_line_keeps_its_own_end_when_lines_move(work, run):
    (work / "a.txt").write_bytes(b"one\r\ntwo\nthree\r\nfour\n")
    assert run("insert-before", "a.txt", "1", "--new", "zero")[0] == 0
    assert (work / "a.txt").read_bytes() == b"zero\r\none\r\ntwo\nthree\r\nfour\n"
