"""One full name instead of another, in every file that uses it."""

from argparse import ArgumentParser, Namespace
from collections.abc import Iterable

from treedit.command import Change
from treedit.project import Files
from treedit.python.kind import Python
from treedit.python.repointing import lengthened, repointed, starred
from treedit.text import Refused


class Repoint(Change):
    """Make every use of one full Python name a use of another, and mend the imports.

    Only uses change, not where the name is made. In NEW a colon says where the module ends:
    pathlib:Path.cwd. Without one the last word is the name.
    """

    name = "repoint"
    needs = Python
    example = "treedit repoint src app.old.Client app.net.Client"

    def arguments(self, parser: ArgumentParser) -> None:
        """Take both names."""
        parser.add_argument("old", metavar="OLD", help="the full name now: module.name")
        parser.add_argument("new", metavar="NEW", help="the full name from now on")

    def change(self, files: Files, options: Namespace, text: str) -> Iterable[str]:
        """Change each file that uses it."""
        del text
        old, new = options.old, options.new
        module, colon, rest = new.partition(":")
        if not colon:
            module, _, rest = new.rpartition(".")
        if "." not in old or not module or not all(map(str.isidentifier, rest.split("."))):
            raise Refused("both names are a module and what is in it, such as app.net.Client")
        count = 0
        for file in files:
            if old.rpartition(".")[2] not in file.text:
                continue
            if new.startswith(old + "."):
                changed = lengthened(file.now, old, new.removeprefix(old))
            else:
                changed = repointed(file.now, old, module, tuple(rest.split(".")))
            if starred(changed, old):
                yield f"{file.name} has {old} from `import *`; that is yours to change"
            if changed is not file.now:
                file.become(changed)
                count += 1
        yield f"{count} files changed"
