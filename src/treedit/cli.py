"""The command line: the parser made from the table of commands, and `main`."""

import argparse
import errno
import io
import json
import os
import signal
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import version
from pathlib import Path
from types import FrameType
from typing import Any, NoReturn, TextIO, cast

from treedit import runner, topics
from treedit.check import CHECKS
from treedit.command import COMMANDS, Change, Command
from treedit.kind import KINDS
from treedit.registry import left_out
from treedit.saving import STOPPING
from treedit.text import Refused, broken

FILES = "a file, a folder, or a quoted pattern such as 'src/**/*.py'"


class Usage(Exception):
    """A command line that cannot be read."""

    def __init__(self, usage: str, message: str) -> None:
        """Keep the usage line and what is wrong."""
        super().__init__(message)
        self.usage = usage


class Parser(argparse.ArgumentParser):
    """A parser that raises `Usage`, so that a script can say which of its lines is wrong."""

    def __init__(self, **how: Any) -> None:
        """Take whole options only: `--all` could mean `--allow-problems`."""
        super().__init__(**how, allow_abbrev=False)
        self.commands: Mapping[str, Parser] = {}

    def read(self, words: Sequence[str] | None) -> argparse.Namespace:
        """Read a command line. What is too much is an error of the command, with its usage."""
        options, more = self.parse_known_args(words)
        if more:
            self.commands[options.command].error(f"unrecognized arguments: {' '.join(more)}")
        return options

    def error(self, message: str) -> NoReturn:
        """Raise instead of ending the program."""
        if message.startswith("unrecognized arguments"):
            message += " (FILES is one file, one folder, or one pattern in quotes)"
        raise Usage(self.format_usage(), message)


def parser() -> Parser:
    """Build the parser from the commands there are."""
    top = Parser(
        prog="treedit",
        description="Edit code and documents by structure: name a part, not a line number.",
        epilog="treedit help lists topics with examples. rename, refs, move, relocate and delete "
        "look in other files only when you name them: --across src tests. "
        "Exit codes: 0 done, 1 failed, 2 misused.",
    )
    top.add_argument("--version", action="version", version=f"treedit {version('treedit')}")
    subs = top.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for name, made in sorted(COMMANDS.items()):
        try:
            _add(Parser().add_subparsers(), name, made)  # a try, so that a failure leaves nothing
        except Exception as error:  # a plug-in can fail in any way
            COMMANDS.leave_out(name, error)
        else:
            _add(subs, name, made)
    script = subs.add_parser(
        "apply",
        help="Run many changing commands as one: all of them, or none.",
        description="Run many changing commands as one: all of them, or none. "
        "Each is a line `=== COMMAND ...` with its new text under it.",
        epilog="example: treedit apply --with edits.txt --dry-run",
    )
    script.add_argument("--with", dest="source", type=Path, help="the script; else standard input")
    script.add_argument("--mark", default="===", help="what a command line starts with")
    _changing(script)
    told = subs.add_parser(
        "help",
        help="Explain a topic, with examples.",
        description="Explain a topic, with examples.",
        epilog="example: treedit help targets",
    )
    told.add_argument("topic", nargs="?", choices=topics.names(), help="left out: the list of them")
    top.commands = subs.choices
    return top


def _add(subs: "argparse._SubParsersAction[Parser]", name: str, made: type[Command]) -> None:
    said = (made.__doc__ or "").strip()
    example = f"example: {made.example}" if made.example else None
    first = said.split("\n")[0]
    sub = subs.add_parser(name, help=first, description=said, epilog=example)
    sub.add_argument("files", metavar="FILES", help=FILES)
    made().arguments(sub)
    if issubclass(made, Change):
        if made.takes_text:
            new = sub.add_mutually_exclusive_group()
            new.add_argument(
                "--new",
                help="the new text; --new=--x when it starts with a dash; "
                "without --new and --with: standard input",
            )
            new.add_argument("--with", dest="source", type=Path, help="a file with the new text")
        _changing(sub)
    else:
        _json(sub)


def _changing(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--dry-run", action="store_true", help="show the difference and save nothing")
    sub.add_argument(
        "--check",
        metavar="COMMAND",
        help="a shell command to run on the result; when it fails, all files are put back",
    )
    sub.add_argument(
        "--also", action="append", default=[], metavar="CHECK", help="ask this check too"
    )
    sub.add_argument(
        "--allow-problems", action="store_true", help="save even what the checks would refuse"
    )
    _json(sub)


def _json(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--json", action="store_true", help="print one JSON object")


def _stop(number: int, frame: FrameType | None) -> NoReturn:
    """Turn a request to end into an exception, once; a second one could stop the clearing up."""
    del number, frame
    for each in STOPPING:
        signal.signal(each, signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; return its exit code."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # Windows would use an old code page
            stream.reconfigure(encoding="utf-8")
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # a file name need not be UTF-8
            stream.reconfigure(errors="backslashreplace")
    held = {number: signal.getsignal(number) for number in STOPPING}
    for number, before in held.items():
        if before is not signal.SIG_IGN:  # as `nohup` sets it
            signal.signal(number, _stop)
    told: runner.Told = {}
    try:
        try:
            code = _printed(argv, told)
        finally:  # a program that ends takes no signal any more: what it did, it has said
            _handle(held if argv is not None else dict.fromkeys(held, signal.SIG_IGN))
    except KeyboardInterrupt:
        code = 0 if told.get("saved") else 1
        what = "after the files were saved" if told.get("saved") else "nothing was saved"
        _print(f"treedit: stopped; {what}", sys.stderr)
        _handle(held)
    return code


def _printed(argv: Sequence[str] | None, told: runner.Told) -> int:
    try:
        try:
            return _main(argv, told)
        finally:
            _print("", sys.stdout)  # what `--help` left; argparse prints by itself
    except OSError as error:
        what = "; the files were saved" if told.get("saved") else ""
        _print(f"treedit: the output cannot be written: {error}{what}", sys.stderr)
        return 1


def _handle(handlers: Mapping[int, Any]) -> None:
    for number, handler in handlers.items():
        signal.signal(number, handler)


def _main(argv: Sequence[str] | None, told: runner.Told) -> int:
    top = parser()
    try:
        options = top.read(argv)
    except Usage as error:
        _print(f"{error.usage}treedit: {error}", sys.stderr)
        return 2
    if options.command == "help":
        _say(topics.text(options.topic))
        return 0
    told |= {"ok": True, "command": options.command}
    say = _quiet if options.json else _say
    try:
        runner.run(options, told, say, lambda words: _step(top, words))
    except Exception as error:
        why = str(error) if isinstance(error, Refused | OSError) else f"it failed: {broken(error)}"
        told.update(ok=False, error=why)
    warnings = left_out((KINDS, COMMANDS, CHECKS))
    warnings += cast("list[str]", told.pop("warnings", []))
    for warning in warnings:
        _print(f"treedit: {warning}", sys.stderr)
    if not told["ok"] and not options.json:
        _print(f"treedit {options.command}: {told['error']}", sys.stderr)
    if options.json:
        _say(json.dumps(told, indent=2, ensure_ascii=False, default=str))
    return 0 if told["ok"] else 1


def _quiet(words: str) -> None:
    del words  # `--json` prints everything at the end


def _say(words: str) -> None:
    if words:
        _print(words, sys.stdout)


def _print(words: str, stream: TextIO | None) -> None:
    """Print at once. When nobody reads any more, as after `| head`, go on without printing."""
    if stream is None:  # it was closed before the start
        return
    try:
        print(words, end="\n" * bool(words and not words.endswith("\n")), file=stream, flush=True)
    except OSError as error:
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, stream.fileno())
        os.close(nowhere)
        if error.errno not in (errno.EPIPE, errno.EINVAL):  # the second is what Windows says
            raise  # such as a full disk


def _step(top: Parser, words: Sequence[str]) -> argparse.Namespace:
    """Read one line of a script the way a command line is read."""
    try:
        options = top.read(words)
    except Usage as error:
        raise Refused(str(error)) from None
    except SystemExit:  # --help or --version
        raise Refused("a script holds commands that change files") from None
    for name in ("dry_run", "check", "also", "allow_problems", "json"):
        if getattr(options, name, None) not in (None, False, []):
            raise Refused(f"--{name.replace('_', '-')} is for apply itself, not for one edit")
    return options
