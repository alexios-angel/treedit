# treedit

treedit changes code and documents by structure. You name a function, a class, a section, a key or an
element, and not the number of a line. Several edits are saved as one, or not at all, and an edit that
would bring in a mistake is refused. It is a command for people and for programs such as coding agents,
and a Python library.

## An example

`site.py` holds:

```python
from pathlib import Path


class Build:
    def __init__(self, folder):
        self.folder = Path(folder)

    def run(self):
        for page in self.folder.glob("*.txt"):
            write(page)


def write(page):
    page.with_suffix(".html").write_text(page.read_text())
```

What is in it, and what is one part of it?

```console
$ treedit outline site.py
site.py
    4-10    class      Build
    5-6     function   Build.__init__  (self, folder)
    8-10    function   Build.run  (self)
   13-14    function   write  (page)
$ treedit show site.py Build.run
    8      def run(self):
    9          for page in self.folder.glob("*.txt"):
   10              write(page)
```

Give a name another one, with everything that uses it. treedit shows the difference and saves:

```console
$ treedit rename site.py write render
--- site.py
+++ site.py
@@ -8,7 +8,7 @@
     def run(self):
         for page in self.folder.glob("*.txt"):
-            write(page)
+            render(page)


-def write(page):
+def render(page):
     page.with_suffix(".html").write_text(page.read_text())
site.py: - function write, ~ function Build.run, + function render
only site.py was searched; give the others with --across
```

Give a function a new body, typed at any depth. This one has a slip in it, so nothing is saved:

```console
$ treedit body site.py render --new "text = page.read_text().upper()
> page.with_suffix('.html').write_text(txt)"
--- site.py
+++ site.py
@@ -12,3 +12,4 @@

 def render(page):
-    page.with_suffix(".html").write_text(page.read_text())
+    text = page.read_text().upper()
+    page.with_suffix('.html').write_text(txt)
site.py: ~ function render
treedit body: that would bring in a mistake, so nothing was saved:
  site.py:15: undefined name txt
```

## Install

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/). Download this repository, and in its
folder run:

```sh
uv tool install ".[web,c]"
```

Leave out the part in brackets for a small install of about 18 MB. `web` adds JavaScript, TypeScript,
CSS, SCSS, HTML and XML (5 MB), `c` adds C and C++ (64 MB), and `behavior` a check that compares what a
function returns (96 MB). treedit says which one is missing when you need it.

## What it reads

| File | Parts | Follows names |
| --- | --- | --- |
| Python | functions, classes, variables of a module or class | yes, across files |
| JavaScript, TypeScript, with JSX | functions, classes and members, types, variables at the top | yes, across files |
| C, C++ | functions, types and members, variables, macros, namespaces | yes, across files |
| CSS, SCSS | rules, declarations, at-rules, mixins | classes, ids, variables; into HTML |
| HTML, XML | elements, by id or by path | classes and ids; into style sheets |
| JSON, TOML | keys, tables, items | no |
| Markdown | sections by heading | no |
| any other text | lines | no |

`treedit help kinds` prints what each kind of file can do, with the ones that other packages add.

## Targets

`TARGET` names a part:

| You type | It means |
| --- | --- |
| `Build.run`, or `run` when only one name ends so | a part by its name |
| `server.port`, `"a.b".c` | a key; quotes around a name that has a dot |
| `Install`, `"Use / From Python"` | a section by its headings |
| `shop::Box::run` | C++, as C++ writes it |
| `".card / color"` | a declaration in a rule |
| `"#menu / li[2]"` | the second `li` in the element with the id `menu` |
| `12` | the innermost part on line 12 |
| `10-20` | these lines |
| `"//call[@function='print']"` | what an XPath selects; `treedit tree FILE` prints the names |
| `""` | the whole file |

`FILES` is a file, a folder, or a quoted pattern such as `"src/**/*.py"`. In a folder, hidden files and
folders such as `node_modules` and `.venv` are passed over.

## Commands

These look, and change nothing. Each has `--json`.

| Command | |
| --- | --- |
| `outline FILES` | the parts, with their lines |
| `show FILES TARGET` | one part |
| `search FILES PATTERN` | where a regular expression is found, and in which part. `--in comment` looks only in comments, `--in string` in strings, `--at XPATH` inside what an XPath selects, `--ignore-case` or `-i` takes a and A as the same |
| `refs FILE NAME` | every place a name is made or used. `--across src tests` looks in other files too |
| `tree FILES [TARGET]` | the elements that an XPath can name. `--depth 2` prints two levels |
| `xpath FILES PATH` | what an XPath selects |
| `help [TOPIC]` | an explanation with examples |

These change files:

| Command | |
| --- | --- |
| `replace FILES TARGET` | new text for a whole part. `--all` does it to every part the target means |
| `body FILES TARGET` | a new value, or new contents. The first line, brackets or tags stay |
| `append FILES TARGET` | new text at the end of what a part holds |
| `insert-after FILES TARGET`, `insert-before FILES TARGET` | new text beside a part |
| `delete FILES TARGET` | take a part out. It is refused while its name is used; `--force` does it anyway |
| `swap FILES [TARGET]` | exact text for exact text that is there once. `--all` for every place. Without `--old` and `--new` it reads the two with `=======` between them |
| `sub FILES PATTERN REPL` | what `search` finds, replaced. It has the same options |
| `rename FILE NAME NEW` | another name, with everything that uses it. `--across src` for other files |
| `move FILES TARGET DEST` | a part to another file, or with `--into PART` into a part of it. In Python the imports follow |
| `relocate PATH DEST` | another path for a Python file or package, with every import of it |
| `repoint FILES OLD NEW` | in Python: every use of one full name becomes a use of another |
| `doc FILES TARGET WORDS` | the docstring, or the comment above a part |
| `import FILES STATEMENT` | an import, where it is missing |
| `apply` | many of these as one, see below. `--mark @@` when the text itself has lines with `===` |

New text comes from `--new TEXT`, from a file with `--with FILE`, or from standard input. All commands
that change files have these options:

| Option | |
| --- | --- |
| `--dry-run` | show the difference and save nothing |
| `--check COMMAND` | run a command on the result, such as your tests. When it fails, all files are put back. What the command made itself stays |
| `--also CHECK` | ask one more check, see below |
| `--allow-problems` | save even what the checks would refuse |
| `--json` | print one JSON object with the difference, the parts that changed and what was saved |

Exit codes: 0 done, 1 it failed or was refused, 2 the command line is wrong.

## Many edits as one

`treedit apply` reads a script. Each edit is a line that starts with `===`, with its new text under it.
Later edits see what earlier ones did. When one cannot be done, nothing is saved. The options in the
table above are for `apply` itself, and refused on the line of one edit.

`edits.txt` holds:

```text
=== rename site.py Build.folder source
=== swap site.py Build.run
glob("*.txt")
=======
rglob("*.txt")
=== append site.py ""
if __name__ == "__main__":
    Build("pages").run()
```

```console
$ treedit apply --with edits.txt
--- site.py
+++ site.py
@@ -4,8 +4,8 @@
 class Build:
     def __init__(self, folder):
-        self.folder = Path(folder)
+        self.source = Path(folder)

     def run(self):
-        for page in self.folder.glob("*.txt"):
+        for page in self.source.rglob("*.txt"):
             render(page)

@@ -13,2 +13,6 @@
 def render(page):
     page.with_suffix(".html").write_text(page.read_text())
+
+
+if __name__ == "__main__":
+    Build("pages").run()
site.py: ~ function Build.__init__, ~ function Build.run
folder is still written at site.py:5, site.py:6; look whether it is meant
only site.py was searched; give the others with --across
```

## Checks

An edit is compared with what was there. Mistakes that a file already had do not stop you; new ones do.
A check that fails with an error of its own stops the edit too, and the message says how to go on.

| Check | Finds | On |
| --- | --- | --- |
| `syntax` | what cannot be read any more | yes |
| `duplicates` | a key, a declaration or an id written twice | yes |
| `names` | undefined names in Python, by pyflakes | yes |
| `servers` | errors of a language server: `ty` for Python, `clangd` for C and C++ | no |
| `semgrep` | what your own semgrep rules find | no |
| `same-behavior` | an input for which a Python function gives another result, by CrossHair. It runs the file | only with `--also` |

Settings are in the nearest `pyproject.toml`:

```toml
[tool.treedit.endings]
".tpl" = "html"

[tool.treedit.checks]
duplicates = false
servers = { kinds = ["python"], seconds = 60, memory = 3000 }
semgrep = { rules = ["rules.yaml"] }
```

When the settings switch off a check that is normally on, treedit says so at each edit.

`servers = true` asks each server that is installed. A server that takes more than `memory` megabytes
is stopped (on Linux, where this can be read). To use another server, name it in the environment:
`TREEDIT_SERVER_JAVASCRIPT="typescript-language-server --stdio"`.

Settings cannot name a program to run, because they may come with a stranger's project. Turning
`servers` or `semgrep` on does start a program that you have installed, and that one reads its own
settings in the project. A program that lies in the project itself is not taken, even when a folder of
the project is on PATH, as with an active `.venv`.

In a project that you do not trust, use the command `treedit` and not `python -m treedit`: Python would
look for modules in the current folder first.

## From Python

```python
from treedit import Project, Refused

project = Project()
file = project.open("site.py")
for part in file.now.outline:
    print(part.what, file.now.called(part))

project.rename(file, "render", "convert")
file.append("Build", "def stop(self):\n    self.source = None")
print(file.diff())
try:
    project.save(check="python -m compileall -q site.py")
except Refused as error:
    print(error)
```

Nothing is written before `save`. The public names are those in `treedit.__all__`.

## Add your own

A new kind of file is one class with one method that says where the parts are, in about 25 lines.
Commands and checks are one class each. [docs/extending.md](docs/extending.md) has a complete example
of every one, and [docs/architecture.md](docs/architecture.md) says how treedit is put together.

## Good to know

- treedit does not format. New text gets the indentation of the place it goes to. Run your formatter
  after it, or in `--check`.
- Only the edited characters change. Line endings, the encoding and a missing last newline stay.
- A rename follows what can be known without running the program. In Python, a call through `getattr`
  or a name in a string is not changed, but listed as still written. In JavaScript and TypeScript, a
  member is followed through `this` only.
- Give the other files with `--across`. Without it only the named file is searched and changed, and
  treedit says so.
- When a rename or move in Python cannot be shown to keep the meaning, it is refused with the reason:
  a move that would make modules import each other in a circle, a name that is set in several places, a
  method that would get a name which a class above or below it has, a new name that an `import *`
  would hide.
- A Python folder without an `__init__.py` has no fixed name: `lib/a.py` is `lib.a` for one program and
  `a` for another. treedit takes the name that the files given with `--across` import it by.
  When two folders each have a `tools.py`, a file means the one nearest to it.
- What a move cannot know is a note below the change: a decorator in a file that nothing imports, a text
  such as `"a.helper"` that a test replaces, a new file that hides a module of Python itself. Code that
  goes to another file runs when that file is loaded, so with values that depend on each other's order,
  look at the result.
- An edit makes a new file under the old name. A hard link to it keeps the old text.
- When a `--check` fails or you stop it, each file that treedit changed is put back and compared with its
  copy. If one is not as it was, the message names the copy. The check gets no input from the keyboard.
- treedit waits only for the command of `--check` itself. What it left running in the background, such as
  a server for the tests, is ended after it, also when the check went well.
- Do not edit the files, and run no second treedit on them, while a check runs. There is no lock. When the
  check fails, what was written to them meanwhile, also by a formatter in the check, is taken out again;
  the message says where that version is kept.
- Elements, keys or blocks inside each other are fine up to some thousands of levels. 12,000 levels of
  HTML take about 5 seconds and 600 MB of memory, and it grows with the square.
- The Python that runs treedit has to be as new as the Python code it reads.
- The grammar for SCSS does not know all of the language, so there only brackets and quotes are checked.
- For C and C++, give the compiler's flags in `compile_commands.json` or `compile_flags.txt`. A header
  that is not found hides what its names mean. A name inside a `#define`, or in code that an `#if`
  leaves out, is not followed.
- Its tests pass on Linux, macOS and Windows. Those of signals, and of undoing what a `--check` did,
  run only on Linux and macOS.
- Another program is the better choice for: characters without structure (`sed`), one pattern of code
  over a whole codebase ([ast-grep](https://ast-grep.github.io)), and types that have to be followed
  through a big TypeScript or C++ project (your editor's language server).

Licence: [Apache-2.0 WITH LLVM-exception](LICENSE). It uses [rope](https://github.com/python-rope/rope),
which has the licence LGPL-3.0-or-later, as an installed package.
