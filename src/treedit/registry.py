"""The table that a contract keeps of everything that fulfils it.

There is one door. What treedit brings itself is listed in its `pyproject.toml` as entry points,
like the parts of any other installed package; `register` adds one from Python. When two have one
name the later one is used: treedit's own come first, then installed ones, then registered ones.
"""

from collections.abc import Iterable, Iterator, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any, Generic, TypeVar

from treedit.text import broken

Contract = TypeVar("Contract")


class Table(Mapping[str, type[Contract]], Generic[Contract]):
    """The classes that fulfil one contract, by name; read when it is first looked into."""

    def __init__(self, group: str, contract: type[Contract]) -> None:
        """Say which entry points belong here, and what they have to be a subclass of."""
        self.group, self.contract = group, contract
        self.reset()

    def reset(self) -> None:
        """Forget everything; what is installed is read again when it is next needed."""
        self.left_out: dict[str, tuple[str, str]] = {}  # whose it is, and why it cannot be used
        self._registered: dict[str, type[Contract]] = {}
        self._installed: dict[str, type[Contract]] | None = None

    def register(self, thing: type[Contract]) -> type[Contract]:
        """Add a class, and return it so that this can be a decorator."""
        self._registered[self._name(thing)] = thing
        return thing

    def leave_out(self, name: str, error: Exception) -> None:
        """Go on without one that failed when it was used, and say so once."""
        self.left_out[name] = self[name].__module__, broken(error)

    def _name(self, thing: type[Contract]) -> str:
        if not (isinstance(thing, type) and issubclass(thing, self.contract)):
            raise TypeError(f"{thing!r} is not a subclass of {self.contract.__name__}")
        name = getattr(thing, "name", None)
        missing: list[str] = sorted(getattr(thing, "__abstractmethods__", ()))
        if missing or not isinstance(name, str):
            raise TypeError(f"{thing.__name__} does not say its {' and '.join(missing) or 'name'}")
        return name

    def _all(self) -> dict[str, type[Contract]]:
        if self._installed is None:
            self._installed = {}
            for point in sorted(
                entry_points(group=self.group), key=lambda p: _origin(p) != "treedit"
            ):
                try:
                    thing = point.load()
                    self._installed[self._name(thing)] = thing
                except Exception as error:
                    self.left_out[point.name] = _origin(point), broken(error)
        return self._installed | self._registered

    def __getitem__(self, name: str) -> type[Contract]:
        """Return the class of a name."""
        return self._all()[name]

    def __iter__(self) -> Iterator[str]:
        """Give the names."""
        return iter(self._all())

    def __len__(self) -> int:
        """Say how many there are."""
        return len(self._all())


def left_out(tables: Iterable[Table[Any]]) -> list[str]:
    """Return one line for each package that could not be used, with the reason."""
    found: dict[tuple[str, str], dict[str, None]] = {}
    for table in tables:
        for name, why in table.left_out.items():
            found.setdefault(why, {})[name] = None
    return [
        f"left out {', '.join(names)} of {whose}: {why}" for (whose, why), names in found.items()
    ]


def _origin(point: EntryPoint) -> str:
    return point.dist.name if point.dist else "an unknown package"
