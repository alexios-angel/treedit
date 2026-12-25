"""Refuse an edit that brings in what a project's own semgrep rules find."""

import json
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

from treedit.check import Check, Located, Texts, difference, more_than_nothing
from treedit.extras import program
from treedit.text import Problem, Refused


class Semgrep(Check):
    """What semgrep finds with the rule files that the settings name. It has to be installed."""

    name = "semgrep"
    on = False

    def __init__(
        self, folder: Path = Path(), rules: list[str] | None = None, seconds: int = 60
    ) -> None:
        """Take rule files, as paths from the folder of the settings."""
        more_than_nothing("semgrep", seconds=seconds)
        self.seconds = seconds
        self.rules = [folder.resolve() / rule for rule in rules or ()]
        for path in self.rules:
            if not path.is_file():  # a name of semgrep's registry would be fetched from the network
                raise Refused(f"there is no file {path} with semgrep rules")
        if not self.rules:
            raise Refused(
                'semgrep needs rules: [tool.treedit.checks.semgrep] rules = ["rules.yaml"]'
            )

    def problems(self, files: Texts) -> Iterator[Located]:
        """Give what the rules find in some files."""
        yield from self.gained({}, files)

    def gained(self, before: Texts, after: Texts) -> list[Located]:
        """Return the new findings. One run reads the old and the new texts."""
        found: tuple[list[Located], list[Located]] = [], []
        with tempfile.TemporaryDirectory() as folder:
            places = {}
            for old, files in enumerate((before, after)):
                for number, (path, doc) in enumerate(files.items()):
                    copy = Path(folder, str(old), str(number), path.name)
                    copy.parent.mkdir(parents=True)
                    copy.write_text(doc.text, "utf-8")
                    places[str(old), str(number)] = found[old], path
            for result in self._run(folder):
                when, number = Path(result["path"]).parts[-3:-1]
                held, path = places[when, number]
                rule = result["check_id"].rpartition(".")[2]
                words = f"{result['extra']['message']} ({rule})"
                held.append((path, Problem(result["start"]["line"], words)))
        return difference(*found)

    def _run(self, folder: str) -> list[dict]:
        semgrep = program("semgrep")
        if semgrep is None:
            raise Refused("semgrep is not on PATH, or only in this project, and is asked for")
        rules = [word for path in self.rules for word in ("--config", str(path))]
        how = ["--json", "--quiet", "--metrics=off", "--disable-version-check"]
        try:
            done = subprocess.run(
                [semgrep, "scan", *rules, *how, "."],
                cwd=folder,
                capture_output=True,
                encoding="utf-8",
                stdin=subprocess.DEVNULL,
                timeout=self.seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refused(f"semgrep did not finish: {error}") from None
        try:
            return json.loads(done.stdout)["results"]
        except (ValueError, KeyError):
            said = (done.stderr or done.stdout).strip().splitlines()
            raise Refused(f"semgrep failed: {said[-1] if said else done.returncode}") from None
