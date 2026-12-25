"""The contract of a check: what is wrong in some files, and so what an edit would bring in."""

import inspect
import json
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from types import UnionType
from typing import Any, ClassVar, Union, get_args, get_origin, get_type_hints

from treedit.kind import Kind
from treedit.registry import Table
from treedit.settings import Settings, known
from treedit.text import Problem, Refused, broken

Texts = Mapping[Path, Kind]
Located = tuple[Path, Problem]


class Check(ABC):
    """Something that finds mistakes. Edits that would bring in a new one are not saved.

    What its `__init__` takes by name is what a user can set in `[tool.treedit.checks.<name>]`.
    """

    name: ClassVar[str]  # what the settings call it: "duplicates"
    on: ClassVar[bool] = True  # False: only when the settings or `--also` ask for it
    each_edit: ClassVar[bool] = False  # True: asked after every edit, so the edit can be named
    runs_code: ClassVar[bool] = False  # True: it runs the files, so only `--also` can ask for it

    @abstractmethod
    def problems(self, files: Texts) -> Iterable[Located]:
        """Give what is wrong in the files, each with the file it is in.

        Files of a kind the check knows nothing of are passed over.
        """

    def gained(self, before: Texts, after: Texts) -> list[Located]:
        """Return what is wrong in `after` and was not in `before`.

        The same words in the same file are the same mistake, on whatever line it is now. A file
        that moves is under its new path in both. Override this only when the two have to be looked
        at together.
        """
        return difference(self.problems(before), self.problems(after))


def difference(before: Iterable[Located], after: Iterable[Located]) -> list[Located]:
    """Return the problems of `after` that are more than there were in `before`."""
    held = Counter((path, problem.words) for path, problem in before)
    new = []
    for path, problem in after:
        held[path, problem.words] -= 1
        if held[path, problem.words] < 0:
            new.append((path, problem))
    return new


CHECKS = Table("treedit.checks", Check)


def asked(settings: Settings, also: Collection[str] = ()) -> list[Check]:
    """Return the checks to ask: those that are on, and those that `also` names."""
    known("[tool.treedit.checks]", settings.checks, CHECKS)
    known("--also", also, CHECKS)
    made = []
    for name, check in CHECKS.items():
        value = settings.checks.get(name, check.on)
        if check.runs_code and name in settings.checks:
            raise Refused(f"{name} runs the files, so only --also {name} can ask for it")
        if value or name in also:
            try:
                made.append(_made(check, value if isinstance(value, dict) else {}, settings))
            except Refused:
                raise
            except Exception as error:  # a plug-in can fail in any way
                made.append(_Unmade(name, error))
    return made


def switched_off(settings: Settings) -> list[str]:
    """Return the checks that the settings switch off and that are on without them."""
    return [name for name, check in CHECKS.items() if check.on and not settings.checks.get(name, 1)]


class _Unmade(Check):
    """Stands for a check that could not be made: only an edit that would ask it is refused."""

    def __init__(self, name: str, error: Exception) -> None:
        self.failed = _failed(name, error)

    def problems(self, files: Texts) -> Iterable[Located]:
        """Say what went wrong when it was made."""
        del files
        raise self.failed


def gained(check: Check, before: Texts, after: Texts) -> list[Located]:
    """Ask a check what is newly wrong. One that fails itself has not said that all is well."""
    try:
        return check.gained(before, after)
    except Refused:
        raise
    except Exception as error:  # a plug-in can fail in any way
        raise _failed(check.name, error) from error


def _failed(name: str, error: Exception) -> Refused:
    return Refused(
        f"the check {name} failed: {broken(error)}. To go on without it, write {name} = false "
        "under [tool.treedit.checks], or save with --allow-problems"
    )


def _made(check: type[Check], given: Mapping[str, object], settings: Settings) -> Check:
    names = [name for name in inspect.signature(check).parameters if name != "folder"]
    known(f"[tool.treedit.checks.{check.name}]", given, names)
    hints = get_type_hints(check.__init__)
    for name, value in given.items():
        if not _fits(value, hints.get(name, object)):
            where = f"[tool.treedit.checks.{check.name}]"
            said = json.dumps(value, ensure_ascii=False, default=str)
            raise Refused(f"{where} {name} has to be {_typed(hints[name])}, not {said}")
    place = {"folder": settings.folder} if "folder" in inspect.signature(check).parameters else {}
    return check(**given, **place)


def more_than_nothing(where: str, **numbers: float) -> None:
    """Raise `Refused` for a limit in the settings that nothing can keep to."""
    for name, number in numbers.items():
        if number <= 0:
            raise Refused(f"[tool.treedit.checks.{where}] {name} has to be more than 0")


def _options(hint: Any) -> tuple[Any, ...]:
    return get_args(hint) if get_origin(hint) in (Union, UnionType) else (hint,)


def _fits(value: object, hint: Any) -> bool:
    for one in _options(hint):
        if get_origin(one) is list and isinstance(value, list):
            fits = all(_fits(item, get_args(one)[0]) for item in value)
        elif isinstance(value, bool):  # which Python counts as a number
            fits = one in (bool, object, Any)
        else:
            whole = one is float and isinstance(value, int)
            fits = whole or one is Any or isinstance(value, get_origin(one) or one)
        if fits:
            return True
    return False


WORDS = {str: "a text", bool: "true or false", int: "a whole number", float: "a number"}


def _typed(hint: Any) -> str:
    """Return what a setting has to be, in words."""
    said = []
    for one in _options(hint):
        if get_origin(one) is list and get_args(one)[0] in (str, int, float):
            said.append(f"a list of {WORDS[get_args(one)[0]].removeprefix('a ')}s")
        elif one is not type(None):
            said.append(WORDS.get(one) or getattr(one, "__name__", str(one)))
    return " or ".join(said)
