"""Parts of treedit that are installed only when they are asked for."""

import os
import shutil
from pathlib import Path

from treedit.text import Refused


class Missing(Refused):
    """Something that is not installed; the message says how to get it."""

    def __init__(self, what: str, extra: str = "") -> None:
        """Say what cannot be done, and which extra of treedit brings what it needs."""
        how = f' needs an extra; install "treedit[{extra}]"' if extra else " is not installed"
        super().__init__(what + how)


def program(name: str) -> str | None:
    """Return where a program is on PATH, or None. One with its full path is taken as it is.

    The project may be a stranger's, so a program that lies in it is passed over, also when a
    folder of the project is on PATH. Windows looks in the current folder first.
    """
    if Path(name).is_absolute():
        return shutil.which(name)
    project = _project(Path.cwd())
    for folder in os.get_exec_path():
        found = shutil.which(name, path=folder)
        if found and not any(
            path.is_relative_to(project) for path in (Path(found).absolute(), Path(found).resolve())
        ):
            return found
    return None


def _project(here: Path) -> Path:
    """Return the folder of the project that a folder is in; the folder itself if none says so."""
    above = (here, *here.parents)
    for mark in (".git", "pyproject.toml"):
        if found := next((folder for folder in above if (folder / mark).exists()), None):
            return found
    return here
