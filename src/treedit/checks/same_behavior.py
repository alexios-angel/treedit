"""Ask CrossHair whether a changed Python function still gives the same results."""

import importlib.util
import os
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from treedit.check import Check, Located, Texts
from treedit.extras import Missing
from treedit.kind import Kind
from treedit.text import Problem, Refused

SECONDS = 60


class SameBehavior(Check):
    """An input for which a function gives another result than before the edit.

    CrossHair looks for one with a solver. The functions need types on their parameters, and the
    file is imported, so its code runs. That nothing was found is no proof.
    """

    name = "same-behavior"
    on = False
    runs_code = True

    def problems(self, files: Texts) -> Iterator[Located]:
        """Give nothing: one text alone cannot differ."""
        del files
        yield from ()

    def gained(self, before: Texts, after: Texts) -> list[Located]:
        """Compare each function that both texts have and whose own text is another."""
        if importlib.util.find_spec("crosshair") is None:
            raise Missing("same-behavior", "behavior")
        found = []
        for path, new in after.items():
            old = before.get(path)
            if old is None or new.name != "python":
                continue
            was, now = _functions(old), _functions(new)
            for name in was.keys() & now.keys():
                if was[name][1] != now[name][1] and (said := _differs(name, old, new)):
                    found.append((path, Problem(now[name][0], said)))
        return found


def _functions(doc: Kind) -> dict[str, tuple[int, str]]:
    """Return the line and the text of each function that has its name for itself."""
    count = Counter(doc.called(part) for part in doc.outline)
    return {
        doc.called(part): (doc.lines.number(part.start), doc.text[part.start : part.end])
        for part in doc.outline
        if part.what == "function" and count[doc.called(part)] == 1
    }


def _differs(name: str, old: Kind, new: Kind) -> str:
    """Return the input and both results, or nothing."""
    with tempfile.TemporaryDirectory() as folder:
        for module, doc in (("text_before", old), ("text_after", new)):
            Path(folder, f"{module}.py").write_text(doc.text, "utf-8")
        beside = [str(new.path.resolve().parent)] if new.path else []
        given = filter(None, [os.environ.get("PYTHONPATH")])
        path = os.pathsep.join([folder, *beside, *given])
        asked = ["diffbehavior", f"text_before.{name}", f"text_after.{name}"]
        try:
            done = subprocess.run(
                [sys.executable, "-m", "crosshair", *asked],
                cwd=folder,
                capture_output=True,
                encoding="utf-8",
                stdin=subprocess.DEVNULL,
                env={**os.environ, "PYTHONPATH": path},
                timeout=SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ""
    said = (done.stdout + done.stderr).strip()
    if done.returncode == 1 and "Given" in said:
        return f"{name} gives another result: {' '.join(said.split())}"
    if done.returncode:
        last = said.splitlines()[-1] if said else "it gave no reason"
        raise Refused(f"CrossHair cannot compare {name}: {last}")
    return ""
