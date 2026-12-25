"""One run of treedit: do what was asked in memory, say what changed, and save it."""

import sys
from argparse import Namespace
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from treedit.check import switched_off
from treedit.command import COMMANDS, Change, Look
from treedit.project import Project, shown
from treedit.script import steps
from treedit.text import Refused, plain

Told = dict[str, object]
Say = Callable[[str], None]
MARKS = {"added": "+", "removed": "-", "changed": "~"}


def run(
    options: Namespace, told: Told, say: Say, read: Callable[[Sequence[str]], Namespace]
) -> None:
    """Run one command, or a script of them. `told` gets the facts for `--json`.

    `say` prints for people, and `read` reads one command line of a script.
    """
    project = Project(also=getattr(options, "also", ()))
    if getattr(options, "allow_problems", False):
        project.checks = []
    warnings: list[str] = []
    if off := switched_off(project.settings) if hasattr(options, "allow_problems") else []:
        where = shown(project.settings.folder / "pyproject.toml")
        warnings.append(f"{where} switches off the check {' and '.join(off)}")
    try:
        if options.command == "apply":
            notes = _script(project, options, read)
        else:
            command = COMMANDS[options.command]()
            if isinstance(command, Look):
                files = project.files(options.files, needs=command.needs)
                rows = list(command.rows(files, options))
                told["results"] = rows
                say("\n".join(command.lines(rows)))
                if not rows:
                    warnings.append("nothing found")
                return
            assert isinstance(command, Change)
            notes = _change(project, command, options, lambda: _text(options))
        _finish(project, options, notes, told, say)
    finally:
        told["warnings"] = [*warnings, *project.settings.warnings, *_left_out(project)]


def _script(
    project: Project, options: Namespace, read: Callable[[Sequence[str]], Namespace]
) -> list[str]:
    notes: list[str] = []
    script = _read(options.source) if options.source else _standard_input("a script")
    for number, (words, text) in enumerate(steps(script, options.mark), 1):
        try:
            step = read(words)
            command = COMMANDS[step.command]() if step.command in COMMANDS else None
            if not isinstance(command, Change):
                raise Refused(f"{step.command} changes nothing; run it on its own")
            given = getattr(step, "new", None) is not None or getattr(step, "source", None)
            notes += _change(
                project, command, step, lambda s=step, t=text, g=given: _text(s) if g else t
            )
        except Refused as error:
            line = " ".join(words)
            raise Refused(f"edit {number} ({line}): {error}\nnothing was saved") from None
    return list(dict.fromkeys(notes))


def _change(
    project: Project, command: Change, options: Namespace, text: Callable[[], str]
) -> list[str]:
    files = project.files(options.files, needs=command.needs)
    return list(command.change(files, options, text() if command.takes_text else ""))


def _text(options: Namespace) -> str:
    if options.new is not None:
        return plain(options.new)
    if options.source:
        return _read(options.source)
    return _standard_input("the new text")


def _standard_input(what: str) -> str:
    if sys.stdin is None or sys.stdin.isatty():
        raise Refused(f"give {what} with an option (see --help) or on standard input")
    try:
        return plain(sys.stdin.read())
    except UnicodeDecodeError as error:
        raise Refused(f"{what} on standard input is not UTF-8 ({error})") from None


def _read(path: Path) -> str:
    try:
        return plain(path.read_bytes().decode("utf-8-sig"))
    except UnicodeDecodeError as error:
        raise Refused(f"{path} is not UTF-8 text ({error})") from None


def _finish(project: Project, options: Namespace, notes: list[str], told: Told, say: Say) -> None:
    changed = project.changed
    if not changed and not project.moves:
        raise Refused("; ".join(["nothing changed", *notes]))
    told["changed"] = [
        {
            "file": file.name,
            "diff": file.diff(),
            "parts": [part._asdict() for part in file.changes()],
        }
        for file in changed
    ]
    told["moved"] = [{"from": shown(old), "to": shown(new)} for old, new in project.moves]
    told["notes"], told["saved"], told["dry_run"] = notes, [], options.dry_run
    for file in changed:
        say(file.diff())
    for old, new in project.moves:
        say(f"{shown(old)} -> {shown(new)}")
    for file in changed:
        said = [f"{MARKS[part.how]} {part.kind} {part.name}" for part in file.changes()]
        say(f"{file.name}: {', '.join(said)}" if said else "")
    say("\n".join(notes))
    if options.dry_run:
        if problems := project.problems():
            raise Refused("that would bring in a mistake:\n  " + "\n  ".join(problems))
        say("dry run: nothing was saved")
        return
    told["saved"] = project.saved  # filled at the moment when all is saved
    project.save(options.check)


def _left_out(project: Project) -> list[str]:
    """Return one line for each reason that files of a folder were left out for."""
    reasons = Counter(project.left_out.values())
    first = {why: path for path, why in reversed(project.left_out.items())}
    out = []
    for why, count in reasons.items():
        more = f" and {count - 1} more" if count > 1 else ""
        out.append(f"left out {shown(first[why])}{more}: {why}")
    return out
