"""The commands that change one part: replace, body, insert, append, delete, swap, doc, import."""

from argparse import ArgumentParser, Namespace
from collections.abc import Iterable

from treedit.command import Change
from treedit.commands.look import TARGET
from treedit.commands.others import across, searched, still_used
from treedit.kind import Docs, Imports
from treedit.names import Names
from treedit.project import Files
from treedit.swapping import halves
from treedit.text import Refused


class _OnePart(Change):
    takes_text = True

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target."""
        parser.add_argument("target", metavar="TARGET", help=f'{TARGET}; "" for the whole file')


class Replace(_OnePart):
    """Put new text in the place of a whole part."""

    name = "replace"
    example = "treedit replace settings.toml server.port --new 'port = 9090'"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target, and whether many are meant."""
        super().arguments(parser)
        parser.add_argument(
            "--all", action="store_true", help="every part the target means, in every file"
        )

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Replace the one part, or all of them."""
        if not options.all:
            files.having(options.target).replace(options.target, text)
            return
        count = 0
        for file in files:
            parts = file.now.all(options.target)
            count += len(parts)
            if parts:
                file.edit([one for part in parts for one in file.now.replace(part, text)])
        yield f"{count} places changed"


class Body(_OnePart):
    """Give a part a new value or new contents; its first line, brackets or tags stay."""

    name = "body"
    example = "treedit body src/build.py Build.run --new 'return 0'"

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Change what is inside."""
        files.having(options.target).body(options.target, text)
        return ()


class InsertAfter(_OnePart):
    """Put new text right after a part."""

    name = "insert-after"
    example = "treedit insert-after src/build.py Build.run --with stop.py"

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Insert below."""
        files.having(options.target).insert(options.target, text, after=True)
        return ()


class InsertBefore(_OnePart):
    """Put new text right before a part, above its comment."""

    name = "insert-before"
    example = "treedit insert-before README.md Install --new '## Needs'"

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Insert above."""
        files.having(options.target).insert(options.target, text, after=False)
        return ()


class Append(_OnePart):
    """Add new text at the end of what a part holds."""

    name = "append"
    example = "treedit append settings.toml server --new 'user = \"web\"'"

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Add at the end."""
        files.having(options.target).append(options.target, text)
        return ()


class Delete(_OnePart):
    """Take a part out, with the comment above it; refused while its name is still used."""

    name = "delete"
    example = "treedit delete src/build.py Build.old --across src"
    takes_text = False

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target, other files to look in, and whether to ask at all."""
        super().arguments(parser)
        across(parser)
        parser.add_argument("--force", action="store_true", help="even when it is still used")

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Take it out when nothing needs it."""
        del text
        file = files.having(options.target)
        if not options.force and (used := still_used(file, options)):
            raise Refused(f"it is still used at {', '.join(used)}; --force deletes it anyway")
        file.delete(options.target)
        asked = isinstance(file.now, Names) and not options.force
        return searched(file.name, options) if asked else ()


class Swap(_OnePart):
    """Put exact text in the place of exact text that is there once.

    Give --old and --new, or one text: the old words, a line =======, the new words.
    """

    name = "swap"
    example = "treedit swap src/build.py run --old 'retry(3)' --new 'retry(5)'"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take an optional target, the old text, and how many places are meant."""
        help_ = f"look only inside this part: {TARGET}"
        parser.add_argument("target", metavar="TARGET", nargs="?", default="", help=help_)
        parser.add_argument("--old", help="the exact text that is there now")
        parser.add_argument("--all", action="store_true", help="every place, not exactly one")

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Swap in the one file."""
        old, new = halves(text) if options.old is None else (options.old, text)
        file = files.having(options.target)
        file.swap(old, new, options.target, every=options.all)
        return ()


class Doc(Change):
    """Describe a part: its docstring in Python, the comment above it in other languages."""

    name = "doc"
    needs = Docs
    example = "treedit doc src/build.py Build.run 'Build everything that changed.'"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the target and the words."""
        parser.add_argument("target", metavar="TARGET", help=f'{TARGET}; "" for the file itself')
        parser.add_argument("words", metavar="WORDS", help="the description, without marks")

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Write the description."""
        del text
        if not options.words.strip():
            raise Refused("there are no words")
        file = files.having(options.target)
        assert isinstance(file.now, Docs)
        file.edit(file.now.with_doc(file.now.find(options.target), options.words))
        return ()


class Import(Change):
    """Add an import to every file that does not have it."""

    name = "import"
    needs = Imports
    example = "treedit import src/build.py 'from pathlib import Path'"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take the statement."""
        parser.add_argument("statement", metavar="STATEMENT", help="as the language writes it")

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Add it where it is missing."""
        del text
        for file in files:
            assert isinstance(file.now, Imports)
            if edits := file.now.added_import(options.statement):
                file.edit(edits)
            else:
                yield f"{file.name} has it already"
