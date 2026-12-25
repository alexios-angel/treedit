"""Python files: functions, classes, and the variables of modules and classes."""

import ast
import io
import re
import tokenize
import warnings
from collections.abc import Iterable, Iterator, Sequence

from tree_sitter import Node

from treedit.kind import Kind
from treedit.moving import Moved
from treedit.names import Place
from treedit.python import imports, moving, names
from treedit.python.module import Module, meaning_it, together
from treedit.text import Edges, Edit, Part, Problem, Refused
from treedit.tree import TreeKind

DEFINED = ("function_definition", "class_definition")
OPENS = ("def ", "async def ", "class ", "@")


class Python(TreeKind):
    """A Python file. tree-sitter gives its parts, and Python itself says whether it is right."""

    name = "python"
    endings = (".py", ".pyi", ".pyw")
    grammar = "tree_sitter_python"
    around = ("decorated_definition",)
    strings = ("string",)
    comments = ("comment",)

    @classmethod
    def encoding(cls, raw: bytes) -> str:
        """Return what the coding line says."""
        try:
            return tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
        except SyntaxError as error:
            raise Refused(f"the encoding cannot be told: {error.msg}") from None

    # ---- parts ----
    def part_of(self, node: Node, path: tuple[str, ...]) -> Part | None:
        """Return a function, a class, or a variable that belongs to a module or a class."""
        if node.type == "assignment":
            return self._variable(node, path)
        if node.type not in DEFINED:
            return None
        name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
        if not name or not body:
            return None
        what = "function" if node.type == DEFINED[0] else "class"
        start, end = self.edges(self.whole(node))
        first = next((c for c in node.children if c.type == "comment"), body)
        inside = (self.at(first.start_byte), end)
        parts = ("parameters", "return_type") if what == "function" else ("superclasses",)
        found = [node.child_by_field_name(part) for part in parts]
        about = " -> ".join(self.short(one) for one in found if one)
        return Part((*path, self.source(name)), what, start, end, None, inside, about)

    def _variable(self, node: Node, path: tuple[str, ...]) -> Part | None:
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        line = node.parent
        if not left or left.type != "identifier" or not line or line.type != "expression_statement":
            return None
        holder = line.parent
        while holder and holder.type not in (*DEFINED, "module"):
            holder = holder.parent
        if not holder or holder.type == DEFINED[0]:
            return None  # a local of a function has a name, and is no part
        value = self.edges(right) if right else None
        about = self.short(right) if right else ""
        return Part((*path, self.source(left)), "variable", *self.edges(line), value, None, about)

    def errors(self) -> Iterator[Problem]:
        """Give the first thing that the Python which runs treedit does not accept."""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(self.text, "text.py", "exec", dont_inherit=True)
        except SyntaxError as error:
            yield Problem(error.lineno or 1, error.msg)
        except (ValueError, RecursionError, MemoryError) as error:
            yield Problem(1, str(error) or "nested too deeply")

    def word_of(self, node: Node) -> str:
        """Tell docstrings from other strings."""
        if node.type == "string" and self._is_doc(node):
            return "docstring"
        return super().word_of(node)

    @staticmethod
    def _is_doc(node: Node) -> bool:
        line = node.parent
        holder = line.parent if line and line.type == "expression_statement" else None
        if not holder or holder.type not in ("module", "block"):
            return False
        above = holder.parent
        if above and above.type not in DEFINED:
            return False
        first = next((c for c in holder.named_children if c.type != "comment"), None)
        return first == line and line is not None and line.named_child_count == 1

    # ---- edits ----
    def gap(self, above: str, below: str, pad: str) -> int:
        """Return two blank lines around functions and classes, one inside a class."""
        if not any(text.lstrip().startswith(OPENS) for text in (above, below)):
            return 0
        if above.lstrip().startswith("#") and "\n" not in above.strip():
            return 0  # a comment is part of what is under it
        return 1 if pad else 2

    def under_heading(self) -> str:
        """Return one level: a body stands deeper than its first line."""
        return self.step()

    def step(self) -> str:
        """Return the indentation of the first body in the text."""
        for part in self.outline:
            if part.inside and self.lines.leads(part.inside[0]):
                own = self.lines.indent(part.start)
                return self.lines.indent(part.inside[0]).removeprefix(own)
        return super().step()

    def fill(self, part: Part, place: Edges, new: str) -> list[Edit]:
        """Give a function or class a new body. Its docstring stays unless the new body has one."""
        start, end = place
        if (doc := self.docstring(part)) and part.path and not new.lstrip().startswith(QUOTES):
            rest = self.text[doc[1] : end]
            start = doc[1] + len(rest) - len(rest.lstrip())
            if not rest.strip():
                pad = self.lines.indent(doc[0])
                return [Edit(doc[1], end, f"\n{pad}{self.shaped(new, pad)}")]
        return super().fill(part, (start, end), new or "pass")

    def delete(self, part: Part) -> list[Edit]:
        """Take a part out; `pass` stays when nothing else is in the block around it."""
        edits = super().delete(part)
        try:
            module = Module(self)
            node = module.statement_at(part.start)
        except Refused:  # a file that is broken, or lines
            return edits
        above = module.parents[node]
        blocks = [getattr(above, field, None) for field in ("body", "orelse", "finalbody")]
        if [node] not in blocks or isinstance(above, ast.Module):
            return edits
        return [Edit(self.lead(part), part.end, "pass")]

    # ---- docstrings ----
    def docstring(self, part: Part) -> Edges | None:
        """Return where the docstring of a part is; None when it has none."""
        inner = part.inside or (0, 0)
        for word in self.words():
            if word.what == "docstring" and self._holder(word) == (part if part.path else None):
                return (word.start, word.end) if word.start >= inner[0] else None
        return None

    def _holder(self, word: Part) -> Part | None:
        return self.inside(word.start)

    def with_doc(self, part: Part, words: str) -> list[Edit]:
        """Write the docstring of a function, a class or the module."""
        if part.path and part.what not in ("function", "class"):
            raise Refused(f"a {part.what} has no docstring")
        old = self.docstring(part)
        if not part.path:
            return self._module_doc(old, words)
        start = self.contents(part)[0]
        inner = self.inner(part, start)
        written = _quoted(words, inner)
        if old:
            return [Edit(*old, written)]
        if self.lines.leads(start):
            return [Edit(start, start, f"{written}\n{inner}")]
        colon = len(self.text[:start].rstrip())
        return [Edit(colon, start, f"\n{inner}{written}\n{inner}")]

    def _module_doc(self, old: Edges | None, words: str) -> list[Edit]:
        written = _quoted(words, "")
        if old:
            return [Edit(*old, written)]
        at = 0
        for start, line in self.rows():
            if not line.startswith("#"):
                break
            at = min(start + len(line) + 1, len(self.text))
        blank = "\n" if self.text[at:].strip() and not self.text[at:].startswith("\n") else ""
        return [Edit(at, at, f"{written}\n{blank}")]

    # ---- names and imports ----
    def places(self, name: str, others: Sequence[Kind]) -> Iterable[Place]:
        """Give the places that rope finds."""
        beside = self._readable(name, others)
        with together((self, *beside)):
            return list(names.places(self, name, self._meaning_it(beside)))

    def doubts(self, name: str, new: str, others: Sequence[Kind]) -> Iterable[str]:
        """Give what no rename can see, such as a base class that is not there."""
        beside = self._readable(name, others)
        with together((self, *beside)):
            return list(dict.fromkeys(names.doubts(self, name, new, self._meaning_it(beside))))

    def _meaning_it(self, others: Sequence[Kind]) -> list[Kind]:
        return meaning_it(others, Module(self).name, self.path)

    @staticmethod
    def _readable(name: str, others: Sequence[Kind]) -> list[Kind]:
        """Return the Python files, without broken ones that do not have the word at all."""
        word = re.compile(rf"\b{re.escape(name.rpartition('.')[2])}\b")
        docs = [doc for doc in others if isinstance(doc, Python)]
        return [doc for doc in docs if word.search(doc.text) or _can_be_read(doc)]

    def added_import(self, statement: str) -> list[Edit]:
        """Add an import where it belongs."""
        return imports.add_import(self, statement)

    def moved(self, part: Part, there: Kind, into: Part, others: Sequence[Kind]) -> Moved:
        """Move a part, and have its imports follow."""
        with together((self, there, *others)):
            return moving.moved(self, part, there, into, self._meaning_it(others))


QUOTES = ('"', "'", 'r"', "r'", 'R"', "R'")


def _quoted(words: str, pad: str) -> str:
    """Return words as a docstring at an indentation."""
    lines = [line.rstrip() for line in words.strip().split("\n")]
    prefix = 'r"""' if any("\\" in line for line in lines) else '"""'
    said = f"\n{pad}".join(lines).replace(f"\n{pad}\n", "\n\n")
    said = "\n".join(line if line.strip() else "" for line in said.split("\n"))
    if '"""' in said:
        raise Refused('a docstring cannot hold """')
    if len(lines) > 1:
        return f'{prefix}{said}\n{pad}"""'
    return (
        f'{prefix}{said[:-1]}\\""""'
        if said.endswith('"') and prefix[0] != "r"
        else (f'{prefix}{said}"""' if not said.endswith(('"', "\\")) else f'{prefix}{said} """')
    )


def _can_be_read(doc: Kind) -> bool:
    """Say whether this Python can read a text."""
    try:
        Module(doc)
    except Refused:
        return False
    return True
