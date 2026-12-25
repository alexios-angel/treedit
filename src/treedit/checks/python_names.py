"""Refuse an edit that leaves a Python name undefined."""

import ast
import warnings
from collections.abc import Iterator

from pyflakes import checker, messages

from treedit.check import Check, Located, Texts
from treedit.text import Problem

SAID = {
    messages.UndefinedName: "undefined name",
    messages.UndefinedLocal: "a local that is used before it has a value:",
    messages.UndefinedExport: "__all__ names what is not there:",
    messages.DuplicateArgument: "an argument that is written twice:",
    messages.RedefinedWhileUnused: "defined twice, the first never used:",
}


class PythonNames(Check):
    """What pyflakes calls a mistake with names; matters of style are not its job here."""

    name = "names"

    def problems(self, files: Texts) -> Iterator[Located]:
        """Give the mistakes in each Python file that can be read."""
        for path, doc in files.items():
            if doc.name != "python":
                continue
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(doc.text)
            except (SyntaxError, ValueError):  # the syntax check speaks of that
                continue
            found = checker.Checker(tree, str(path)).messages
            for one in sorted(found, key=lambda message: message.lineno):
                words = SAID.get(type(one))
                again = isinstance(one, messages.RedefinedWhileUnused)
                if again and doc.lines.words(one.lineno).lstrip().startswith(("import ", "from ")):
                    continue  # an import written twice is untidy and not wrong
                if words:
                    yield path, Problem(one.lineno, f"{words} {one.message_args[0]}")
