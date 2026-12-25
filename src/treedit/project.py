"""Files opened together, edited in memory, and saved together or not at all."""

import contextlib
import difflib
import os
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from weakref import WeakValueDictionary

from treedit.changes import Changed, changes
from treedit.check import Check, asked, gained
from treedit.disk import Source, matching, real, shown, walk
from treedit.kind import KINDS, Kind, kind_for
from treedit.moving import Moved, move
from treedit.names import doubts, rename
from treedit.saving import save
from treedit.settings import Settings, known
from treedit.swapping import swap
from treedit.text import Edit, Refused, plain

LONG = 2_000_000  # bytes; a longer file is no text that somebody wrote


class File:
    """One file: as it was read (`before`), and with the edits made so far (`now`)."""

    def __init__(self, project: "Project", path: Path, kind: type[Kind], source: Source) -> None:
        """Take what was read. Use `Project.open` to get one."""
        self.project, self.path, self.source = project, path, source
        self.before = self.now = kind(source.text, path)

    @property
    def text(self) -> str:
        """The text with the edits made so far."""
        return self.now.text

    @property
    def name(self) -> str:
        """The path as a user would write it from here."""
        return shown(self.path)

    @property
    def changed(self) -> bool:
        """Whether the text is not what it was; a new file counts even when it is empty."""
        return self.text != self.before.text

    def become(self, new: Kind) -> None:
        """Take a new text; refused when a check that is asked at every edit finds a mistake."""
        for check in self.project.checks:
            if check.each_edit and (
                found := gained(check, {self.path: self.now}, {self.path: new})
            ):
                line, words = found[0][1]
                raise Refused(
                    f"that would break the {new.name} in {self.name}, line {line}: {words}"
                )
        self.now = new
        self.project.keep(self)

    def edit(self, edits: Iterable[Edit]) -> None:
        """Make some edits as one."""
        self.become(self.now.edited(edits))

    def replace(self, target: str, new: str) -> None:
        """Put new text in the place of a whole part."""
        self.edit(self.now.replace(self.now.find(target), new))

    def body(self, target: str, new: str) -> None:
        """Give a part a new value or new contents."""
        self.edit(self.now.body(self.now.find(target), new))

    def insert(self, target: str, new: str, *, after: bool = True) -> None:
        """Put new text beside a part."""
        self.edit(self.now.insert(self.now.find(target), new, after=after))

    def append(self, target: str, new: str) -> None:
        """Add new text at the end of what a part holds."""
        self.edit(self.now.append(self.now.find(target), new))

    def delete(self, target: str) -> None:
        """Take a part out."""
        self.edit(self.now.delete(self.now.find(target)))

    def swap(self, old: str, new: str, target: str = "", *, every: bool = False) -> None:
        """Put exact text in the place of exact text that is there once."""
        part = self.now.find(target)
        self.edit(swap(self.now, part, plain(old), plain(new), every=every))

    def diff(self) -> str:
        """Return the edits made so far as a unified diff."""
        old, new = (text.splitlines(keepends=True) for text in (self.before.text, self.text))
        was = shown(self.before.path) if self.before.path else self.name
        out = []
        for line in difflib.unified_diff(old, new, was, self.name, n=2):
            out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
        return "".join(out)

    def changes(self) -> list[Changed]:
        """Return the parts that were added, removed or changed."""
        return changes(self.before, self.now)


class Files:
    """The files that one command was given."""

    def __init__(self, project: "Project", paths: Mapping[Path, bool], needs: type = Kind) -> None:
        """Take the files, and for each whether it was named and not only found in a folder."""
        self.project = project
        self.paths: Sequence[Path] = []
        for path, named in paths.items():
            kind = project.kind(path)
            if issubclass(kind, needs):
                self.paths.append(path)
            elif named:
                able = ", ".join(sorted(k.name for k in KINDS.values() if issubclass(k, needs)))
                raise Refused(
                    f"{shown(path)}: this does not work on {kind.name} files, only on: {able}"
                )
        self._named = {path for path, named in paths.items() if named}

    def __iter__(self) -> Iterator[File]:
        """Give every file; one from a folder that cannot be read is left out with a warning."""
        for path in self.paths:
            try:
                file = self.project.open(path)
                if path not in self._named:
                    file.now.outline  # noqa: B018 -- a kind that fails does so here
            except (Refused, OSError) as error:
                if path in self._named:
                    raise
                self.project.left_out.setdefault(path, str(error))
            else:
                yield file

    def one(self) -> File:
        """Return the only file; refused when a folder was given."""
        if len(self.paths) != 1:
            raise Refused(f"name one file; that is {len(self.paths)} files")
        return self.project.open(self.paths[0])

    def having(self, target: str) -> File:
        """Return the one file that has the part a target means."""
        found, refused = [], []
        for file in self:
            try:
                file.now.find(target)
                found.append(file)
            except Refused as error:
                refused.append(error)
        if len(found) == 1:
            return found[0]
        if found:
            names = ", ".join(file.name for file in found[:6])
            raise Refused(f"{target!r} is in {len(found)} files ({names}); name one of them")
        if len(refused) == 1:
            raise refused[0]
        raise Refused(f"no file of {len(self.paths)} has {target!r}")


class Project:
    """Files that are edited as one. Nothing is written before `save`."""

    def __init__(
        self,
        settings: Settings | None = None,
        also: Collection[str] = (),
    ) -> None:
        """Start with no files. The settings are those of the folder you are in when left out.

        `also` names checks to ask besides those that are on.
        """
        self.settings = settings or Settings.near(Path.cwd())
        known("[tool.treedit.endings]", self.settings.endings.values(), KINDS)
        self.checks: list[Check] = asked(self.settings, also)
        self.left_out: dict[Path, str] = {}  # files of a folder that could not be read, and why
        self._held: dict[Path, File] = {}  # the files with edits
        self._seen: WeakValueDictionary[Path, File] = WeakValueDictionary()  # the others in use
        self._moves: list[tuple[Path, Path]] = []
        self.saved: list[str] = []  # what the last save wrote or moved; empty until it is done

    # ---- files ----
    def kind(self, path: Path) -> type[Kind]:
        """Return the kind that a file is read as."""
        return kind_for(path, self.settings.endings)

    def open(self, path: str | Path) -> File:
        """Return one file, the same object each time. A file that is not there yet starts empty."""
        path = real(path)
        file = self._held.get(path) or self._seen.get(path)
        if file is None:
            kind, there = self.kind(path), self._on_disk(path)
            if there.exists() and not there.is_file():
                raise Refused(f"{shown(path)} is no file")
            kind.ready()
            source = Source.read(there, kind.encoding) if there.is_file() else Source("")
            file = self._seen[path] = File(self, path, kind, source)
            if there != path:  # it will move there when the project is saved
                file.before = kind(source.text, there)
        return file

    def keep(self, file: File) -> None:
        """Remember a file that has edits, until they are saved."""
        self._held[file.path] = file

    def exists(self, path: Path) -> bool:
        """Say whether a file is there, on disk or made by an edit of this project."""
        path = real(path)
        return path in self._held or (self._now(path) == path and self._on_disk(path).exists())

    def files(self, *given: str | Path, needs: type = Kind) -> Files:
        """Return the files of some paths, folders or patterns such as `src/**/*.py`.

        A folder gives its files of every known kind, without hidden ones and links that lead out of
        it. `needs` is a contract; files of a folder whose kind does not keep it are passed over.
        """
        found = self._found(given)
        known = {path for path in found if found[path] or self.kind(path).name != "text"}
        return Files(self, {path: found[path] for path in found if path in known}, needs)

    def texts(self, *given: str | Path) -> Iterator[tuple[str, str]]:
        """Give the name and the text of each file of some paths, also of kinds that nobody knows.

        A file with edits has them. What is no text, or very long, is passed over.
        """
        for path in self._found(given):
            if file := self._held.get(path):
                yield file.name, file.text
                continue
            there = self._on_disk(path)
            with contextlib.suppress(OSError, UnicodeDecodeError):
                raw = there.read_bytes() if there.stat().st_size < LONG else b"\0"
                if b"\0" not in raw:
                    yield shown(path), raw.decode("utf-8")

    def _found(self, given: Iterable[str | Path]) -> dict[Path, bool]:
        """Return the files of some paths, and for each whether it was named itself."""
        found: dict[Path, bool] = {}
        for one in given:
            path = Path(one)
            if not str(one):
                raise Refused("an empty name is no file; . is the folder you are in")
            if path.is_dir():
                for inner in walk(path):
                    found.setdefault(self._now(inner), False)
            elif self.exists(path):
                found[real(path)] = True
            elif many := matching(str(one)):
                found |= dict.fromkeys(map(self._now, many), True)
            else:
                raise Refused(f"there is no file or folder {one}")
        return found

    # ---- edits that reach several files ----
    def rename(self, home: File, old: str, new: str, others: Sequence[File] = ()) -> Sequence[str]:
        """Give a name of one file another one, and everything that uses it in the others too.

        Return what a user should look at.
        """
        self.settled(home, *others)
        texts = [file.now for file in others]
        notes = doubts(home.now, old, new, texts)
        self._become((home, *others), rename(home.now, old, new, texts))
        return notes

    def move(
        self, home: File, target: str, there: File, into: str = "", others: Sequence[File] = ()
    ) -> Moved:
        """Move a part to the end of a part of another file; return what a user should look at."""
        self.settled(home, there, *others)
        parts = home.now.find(target), there.now.find(into)
        moved = move(home.now, parts[0], there.now, parts[1], [f.now for f in others])
        self._become(dict.fromkeys((home, there, *others)), moved.texts)
        for path in moved.beside:
            self.keep(self.open(path))
        return moved

    def settled(self, *files: File) -> None:
        """Refuse files that an earlier edit gives another path: on disk are the old names yet."""
        for file in files:
            if self._on_disk(file.path) != file.path:
                raise Refused(
                    f"{file.name} gets this path by an earlier edit of the same script, so its "
                    "names cannot be followed yet; put this edit first, or into a second script"
                )

    def _become(self, files: Iterable[File], texts: Mapping[Kind, Kind]) -> None:
        for file in files:
            new = texts.get(file.now, file.now)
            if new is not file.now:
                file.become(new)

    def relocate(self, old: Path, new: Path) -> None:
        """Give a file or a folder another path when the project is saved."""
        old, new = real(old), real(new)
        self._moves.append((old, new))
        for path, file in [*self._held.items(), *self._seen.items()]:
            if path == old or old in path.parents:
                file.path = new / path.relative_to(old) if path != old else new
                file.now = type(file.now)(file.text, file.path)
                held = self._held if path in self._held else self._seen
                held[file.path] = held.pop(path)

    def _now(self, path: Path) -> Path:
        """Return where a file of the disk will be."""
        for old, new in self._moves:
            if path == old or old in path.parents:
                path = new / path.relative_to(old) if path != old else new
        return path

    def _on_disk(self, path: Path) -> Path:
        for old, new in reversed(self._moves):
            if path == new or new in path.parents:
                path = old / path.relative_to(new) if path != new else old
        return path

    # ---- what changed ----
    @property
    def changed(self) -> list[File]:
        """The files whose text is not what it was."""
        return [file for file in self._held.values() if file.changed or file.source.stamp is None]

    @property
    def moves(self) -> Sequence[tuple[Path, Path]]:
        """The files and folders that will have another path: the old one and the new one."""
        return self._moves

    def problems(self) -> list[str]:
        """Return what the checks find that the files did not have before."""
        files = {file.path: file for file in self.changed}
        before = {path: file.before for path, file in files.items() if file.source.stamp}
        after = {path: file.now for path, file in files.items()}
        found = [one for check in self.checks for one in gained(check, before, after)]
        return [f"{shown(path)}:{line}: {words}" for path, (line, words) in found]

    def save(self, check: str | None = None) -> list[File]:
        """Write every changed file, or none of them; return the ones written.

        `check` is a shell command to run on the result. When it fails, all is put back.
        """
        if check is not None and not check.strip():
            raise Refused("the command to check with is empty")
        if problems := self.problems():
            raise Refused(
                "that would bring in a mistake, so nothing was saved:\n  " + "\n  ".join(problems)
            )
        changed = self.changed
        for file in changed:
            self._untouched(file)
        writes = {
            file.path: file.source.rewritten(file.text, file.now.encoding) for file in changed
        }
        self.saved.clear()
        save(self._moves, writes, check, lambda: self._saved(changed))
        return changed

    def _saved(self, changed: Sequence[File]) -> None:
        """Start again from what is on disk now."""
        sources = [Source.read(file.path, file.now.encoding) for file in changed]
        for file, source in zip(changed, sources, strict=True):
            file.source, file.before = source, file.now
            self._seen[file.path] = file
        names = [file.name for file in changed] + [shown(new) for _, new in self._moves]
        self.saved += dict.fromkeys(names)
        self._moves.clear()
        self._held.clear()

    def _untouched(self, file: File) -> None:
        """Refuse to write over what somebody else wrote since the file was read."""
        there = self._on_disk(file.path)
        now = there.stat() if there.exists() else None
        if (now and (now.st_mtime_ns, now.st_size)) != file.source.stamp:
            raise Refused(f"{file.name} was changed by another program meanwhile; run this again")
        if now and not os.access(there, os.W_OK):
            raise Refused(f"{file.name} may not be written to")
