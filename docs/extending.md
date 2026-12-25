# Extending treedit

You can add a kind of file, a command or a check. Each is one class. This page has a complete example
of every one; a test runs them.

- [A kind of file](#a-kind-of-file)
- [A language with a grammar](#a-language-with-a-grammar)
- [What a kind can do more](#what-a-kind-can-do-more)
- [A command](#a-command)
- [A check](#a-check)
- [Share it](#share-it)

## A kind of file

Say where the parts are. That is all a kind has to do. This one teaches treedit INI files:

```python
"""INI files for treedit: sections, and the keys in them."""

from collections.abc import Iterator

from treedit import Kind, Part


class Ini(Kind):
    """An INI file."""

    name = "ini"
    endings = (".ini", ".cfg")
    unique = ("section", "key")

    def parts(self) -> Iterator[Part]:
        """Give each section, and each key in it."""
        heads = [(at, line) for at, line in self.rows() if line.startswith("[")]
        ends = [at for at, _ in heads[1:]] + [len(self.text)]
        for (start, head), end in zip(heads, ends, strict=True):
            section = head.strip("[] ")
            under = start + len(head)
            yield Part((section,), "section", start, end, inside=(under, end))
            for at, line in self.rows(under, end):
                key, equals, value = line.partition("=")
                if equals and key[0] not in ";#":
                    last = at + len(line)
                    place = (last - len(value.lstrip()), last)
                    yield Part((section, key.strip()), "key", at, last, value=place)
```

A `Part` has:

| | |
| --- | --- |
| `path` | the names it is in, then its own: `("server", "port")`, typed as `server.port` |
| `what` | what a person calls it: `section`, `key`. An XPath uses this word too |
| `start`, `end` | where it is. Places are counted in characters from the start of `self.text` |
| `value` | where its value is, when it is a name with a value |
| `inside` | where its contents are, when it holds other things |
| `about` | a few words for `treedit outline`, such as a short value |

`self.rows(start, end)` gives each line with the place where it starts. Lines always end with `\n`
here; treedit puts the endings of the file back when it saves. Two parts must be apart or one inside
the other, and you can give them in any order.

With this, `outline`, `show`, `search`, `tree`, `xpath`, `replace`, `body`, `append`,
`insert-after`, `insert-before`, `delete`, `swap`, `sub` and `move` work on INI files. `unique` says
which parts may be there only once under one name, and the `duplicates` check refuses a second one.

Hold your kind to its contract with one line in a test:

```python
from treedit.testing import hold


def test_the_contract():
    hold(Ini, "[server]\nhost = example.org\nport = 8080\n\n[paths]\ndata = /srv/data\n")
```

When something is off, `hold` says what: a part that reaches into another, or a neighbour that changes
when a part is deleted.

If the edits do not come out as your format wants them, override the one method that is different.
`gap` says how many blank lines go between two parts, `step` how deep one level is, and `replace`,
`body`, `append`, `insert` and `delete` each return a list of `Edit(start, end, new)`.

## A language with a grammar

When a [tree-sitter](https://tree-sitter.github.io) grammar exists for the language, a table is enough.
This is Go, with the package `tree-sitter-go`:

```python
from treedit import DocAbove, ImportLines


class Go(ImportLines, DocAbove):
    """Go source files."""

    name = "go"
    endings = (".go",)
    grammar = "tree_sitter_go"
    nodes = {
        "function_declaration": "function",
        "method_declaration": "method",
        "type_spec": "type",
    }
    around = ("type_declaration",)
    strings = ("interpreted_string_literal", "raw_string_literal")
    comments = ("comment",)
    imports = ("import_declaration",)
    doc_marks = ("// ", "// ", "")
```

Write `class Go(TreeKind)` when you want only the parts, the strings and comments, and the syntax
check. `ImportLines` adds `import`, `DocAbove` adds `doc`. To find the names of the nodes, start with an
empty table and print the tree with `treedit tree FILE`. `around` are nodes that belong to the one part
inside them, such as `export` in JavaScript. When a table cannot say what a part is, override
`part_of(node, path)`.

## What a kind can do more

Each method below adds commands. None is needed. Signatures and results are in the docstrings of
`Kind`, `Words`, `Names`, `Doubts`, `Imports`, `Docs` and `Moves` in the package `treedit`.

| Method | Contract | Adds |
| --- | --- | --- |
| `errors()` | `Kind` | the syntax check |
| `encoding(raw)` | `Kind` | files that say their encoding themselves |
| `words()` | `Words` | `--in comment` and `--in string` for `search` and `sub`; a comment goes with the part under it |
| `places(name, others)` | `Names` | `refs`, `rename`, and a `delete` that refuses while the name is used |
| `doubts(name, new, others)` | `Doubts` | notes below a `rename` on what `places` can miss, and a way to refuse one |
| `added_import(statement)` | `Imports` | `import` |
| `with_doc(part, words)` | `Docs` | `doc` |
| `moved(part, there, into, others)` | `Moves` | a `move` that mends what uses the part |

Here the INI kind learns its names. In a value, `%(port)s` stands for the key `port` of the same
section:

```python
import re
from collections.abc import Iterator, Sequence

from treedit import Kind, Place


class LinkedIni(Ini):
    """An INI file whose values can name other keys."""

    name = "linked-ini"
    endings = (".linked.ini",)

    def places(self, name: str, others: Sequence[Kind]) -> Iterator[Place]:
        """Give the key itself, and each %(key)s in its section."""
        key = self.find(name)
        section = self.find(key.path[0])
        yield Place(self, key.start, key.start + len(key.name))
        link = re.compile(rf"%\(({re.escape(key.name)})\)s")
        for found in link.finditer(self.text, section.start, section.end):
            yield Place(self, *found.span(1))
```

You do not write the rename. treedit puts the new name at each place and asks `places` again. When these
are not the same places, the new name was taken, and the rename is refused.

## A command

A command that shows something is a `Look`: it gives rows, and `--json` prints them as they are. A
command that edits is a `Change`: it edits files in memory. The difference, the checks, `--dry-run`,
`--check` and the saving are done for it, and it works in scripts for `treedit apply`.

```python
from argparse import ArgumentParser, Namespace
from collections.abc import Iterator

from treedit import Change, Files, Look


class Long(Look):
    """List the parts with more lines than a limit."""

    name = "long"

    def arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("limit", type=int)

    def rows(self, files: Files, options: Namespace) -> Iterator[dict[str, object]]:
        for file in files:
            doc = file.now
            for part in doc.outline:
                first, last = doc.lines.number(part.start), doc.lines.number(part.end)
                if last - first >= options.limit:
                    yield {"file": file.name, "line": first, "text": doc.called(part)}


class Upper(Change):
    """Write the value of a part in capitals."""

    name = "upper"

    def arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("target")

    def change(self, files: Files, options: Namespace, text: str) -> Iterator[str]:
        file = files.having(options.target)
        part = file.now.find(options.target)
        start, end = part.value or (part.start, part.end)
        file.body(options.target, file.text[start:end].upper())
        yield f"{file.now.called(part)} is in capitals"
```

`needs` names a contract, such as `needs = Words`. A file whose kind does not keep it is refused with
one line that says which kinds do. Set `takes_text = True` to get new text from `--new`, `--with` or
standard input.

## A check

A check says what is wrong in some files. treedit asks it about the files as they were and as they would
be, and refuses the edit when there is something new.

```python
from collections.abc import Iterator, Mapping
from pathlib import Path

from treedit import Check, Kind, Problem


class LongLines(Check):
    """Lines that are longer than a limit."""

    name = "long-lines"

    def __init__(self, limit: int = 100) -> None:
        self.limit = limit

    def problems(self, files: Mapping[Path, Kind]) -> Iterator[tuple[Path, Problem]]:
        for path, doc in files.items():
            for at, line in doc.rows():
                if len(line) > self.limit:
                    words = f"longer than {self.limit}: {line.strip()[:30]}"
                    yield path, Problem(doc.lines.number(at), words)
```

What `__init__` takes by name can be set in a project, here with
`[tool.treedit.checks.long-lines]` and `limit = 80`. Give the same words for the same mistake: treedit
counts them to see what is new. Set `on = False` for a check that has to be asked for with `--also` or
in the settings, and `runs_code = True` when it runs the files, so that only `--also` can ask for it.

A check that fails with an error of its own stops the edit, because it did not say that all is well.
The message names it and says how to switch it off.

## Share it

From Python, for a script of your own:

```python
import treedit

treedit.register(Ini)
assert treedit.Project().open("settings.ini").now.name == "ini"
```

For everybody, make a small package. It is a folder with two files:

```text
treedit-ini/
    pyproject.toml
    src/treedit_ini/__init__.py
```

The classes `Ini`, `Long`, `Upper` and `LongLines` from above go into `__init__.py`. `pyproject.toml` names them:

```toml
[project]
name = "treedit-ini"
version = "0.1.0"
description = "INI files for treedit"
requires-python = ">=3.11"
dependencies = ["treedit"]

[project.entry-points."treedit.kinds"]
ini = "treedit_ini:Ini"

[project.entry-points."treedit.commands"]
long = "treedit_ini:Long"
upper = "treedit_ini:Upper"

[project.entry-points."treedit.checks"]
long-lines = "treedit_ini:LongLines"

[build-system]
requires = ["uv_build>=0.12,<0.13"]
build-backend = "uv_build"
```

Then install both. Here `treedit` and `treedit-ini` are folders on your computer, side by side:

```sh
uv tool install ./treedit --with ./treedit-ini
```

This takes a copy. After a change in `treedit-ini`, run it again with `--reinstall`; or give
`--with-editable ./treedit-ini` in place of `--with ./treedit-ini`, and each change counts at once.

`treedit outline settings.ini` and `treedit long . 20` now work in every folder. If two packages use one
name, the later one counts, and yours counts before treedit's own. When a package cannot be
loaded, treedit says so in one line that starts with `left out`, however many classes it brings, and
the rest goes on. When settings name one of them, the command stops, and its error has the reason too.
