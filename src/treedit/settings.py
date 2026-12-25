"""What a project sets for treedit: `[tool.treedit]` in the nearest `pyproject.toml`."""

import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from treedit.registry import Table
from treedit.text import Refused

Value = object


@dataclass(frozen=True)
class Settings:
    """The settings of a project. Nothing in them can name a program or load code."""

    endings: Mapping[str, str] = field(default_factory=dict)  # an ending, and the name of a kind
    checks: Mapping[str, Value] = field(default_factory=dict)  # on, off, or a table for the check
    folder: Path = Path()  # where the file is; paths in it start from here
    warnings: tuple[str, ...] = ()

    @classmethod
    def near(cls, folder: Path) -> "Settings":
        """Read the nearest `pyproject.toml`, from a folder upwards; without one all is default."""
        folder = folder.resolve()
        for place in (folder, *folder.parents):
            if (place / "pyproject.toml").is_file():
                return cls.read(place / "pyproject.toml")
        return cls()

    @classmethod
    def read(cls, path: Path) -> "Settings":
        """Read one file. One that is not TOML gives a warning, so that treedit can mend it."""
        try:
            whole = tomllib.loads(path.read_text("utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            return cls(warnings=(f"no settings were read: {path} is not TOML ({error})",))
        table = _table(_table(whole, "tool", ""), "treedit", "tool.")
        known("[tool.treedit]", table, ("endings", "checks"))
        endings, checks = (_table(table, name, "tool.treedit.") for name in ("endings", "checks"))
        for ending, kind in endings.items():
            if not ending.startswith(".") or not isinstance(kind, str):
                raise Refused('[tool.treedit.endings] holds lines like ".tpl" = "html"')
        for name, value in checks.items():
            if not isinstance(value, bool | dict):
                raise Refused(f"[tool.treedit.checks] {name} has to be true, false or a table")
        lower = {ending.lower(): kind for ending, kind in endings.items()}
        return cls(lower, checks, path.parent)


def _table(whole: Mapping[str, Any], name: str, above: str) -> Mapping[str, Any]:
    """Return the table of a name, empty when it is left out."""
    held = whole.get(name, {})
    if not isinstance(held, dict):
        raise Refused(f"[{above}{name}] has to be a table")
    return held


def known(where: str, given: Iterable[str], names: Iterable[str]) -> None:
    """Raise `Refused` for a name that is not known, with the ones that are."""
    out = names.left_out if isinstance(names, Table) else {}
    names = sorted(names)
    for name in given:
        if name in out and name not in names:
            raise Refused(f"{where} names {name!r}, which was left out: {out[name][1]}")
        if name not in names:
            said = ", ".join(names) if names else "nothing"
            raise Refused(f"{where} does not know {name!r}; it knows: {said}")
