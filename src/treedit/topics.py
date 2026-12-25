"""The texts of `treedit help`: a file in the folder `help` for each topic, and what there is."""

from collections.abc import Iterator
from importlib.resources import files
from pathlib import PurePath

from treedit.check import CHECKS
from treedit.command import COMMANDS
from treedit.kind import KINDS

TEXTS = files("treedit") / "help"


def names() -> list[str]:
    """Return the topics."""
    return sorted(["kinds", *(PurePath(one.name).stem for one in TEXTS.iterdir())])


def text(topic: str | None) -> str:
    """Return the text of a topic, or the list of them."""
    if topic is None:
        return "\n".join(["treedit help TOPIC explains one of these, with examples:", *_list()])
    if topic == "kinds":
        return "\n".join(_kinds())
    said = (TEXTS / f"{topic}.md").read_text("utf-8").rstrip("\n")
    return "\n".join([said, *_checks()]) if topic == "checks" else said


def _list() -> Iterator[str]:
    for name in names():
        yield f"    {name:10} {text(name).partition(chr(10))[0]}"


def _checks() -> Iterator[str]:
    for name, check in sorted(CHECKS.items()):
        how = "on" if check.on else "only with --also" if check.runs_code else "off"
        yield f"    {name:14} {how:16} {_first_line(check)}"


def _kinds() -> Iterator[str]:
    """Say what each kind reads, and which commands need more than parts."""
    yield "The kinds of files, with their endings and what they can do besides what all can."
    yield ""
    needs = {name: made.needs for name, made in sorted(COMMANDS.items())}
    for name, kind in sorted(KINDS.items()):
        able = [command for command, need in needs.items() if issubclass(kind, need)]
        more = [command for command in able if not issubclass(KINDS["text"], needs[command])]
        yield f"    {name:12} {' '.join(kind.endings) or 'every other text'}"
        yield f"    {'':12} {', '.join(more) or 'nothing more'}"


def _first_line(thing: type) -> str:
    return (thing.__doc__ or "").strip().partition("\n")[0]
