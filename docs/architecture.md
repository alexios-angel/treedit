# How treedit is put together

treedit changes files by structure. You name a part (a function, a section, a key), it works out
where that part is, and it writes the change only when every file of the change can be saved and
none of them gained a mistake.

This page says which parts the program has, what may import what, and why it is cut that way. To
add something, [extending.md](extending.md) is enough; you do not need this page for it.

## One edit, from start to end

`treedit replace settings.toml server.port --new "port = 9090"` goes this way:

1. `cli` reads the command line. The commands it offers come from a table, not from a list in it.
2. `project` opens the file. `disk` reads its bytes and remembers its encoding, its line endings and
   its time. The table of kinds says which kind the ending `.toml` belongs to.
3. The kind tells its **parts**. `find` looks up the part that `server.port` means.
4. `blocks` says which characters change, as a list of **edits**. An edit is a start, an end and the
   new text. Everything outside the edits stays as it was.
5. The kind reads the new text. The syntax check looks at it at once, so that in a script of twenty
   edits the wrong one can be named.
6. When all edits are made, the other checks compare the files as they were with the files as they
   would be. Anything newly wrong stops the change.
7. `saving` writes all files or none.

## The three contracts

Everything that can be added is a class that keeps one of three contracts.

| Contract | Entry point group | What you write | What you get |
| --- | --- | --- | --- |
| `Kind` | `treedit.kinds` | `parts()`: each part with its name and place | 14 commands, see below |
| `Look`, `Change` | `treedit.commands` | `rows()`, or `change()` | options, `--json`, `--dry-run`, checking and saving, use in scripts |
| `Check` | `treedit.checks` | `problems()`: what is wrong in some files | the comparison of before and after, settings, refusal |

What ships with treedit is listed as entry points in its own `pyproject.toml` and is loaded the same
way as what others add. No list of built-in parts exists anywhere else. When two have one name, the
later one counts: treedit's own come first, then installed packages, then `treedit.register(...)`.
One that cannot be loaded gives one line on standard error, and the rest works.

### What a kind gets, step by step

One method is required. Each further one switches on more, and none has to be there. A command that a
kind cannot do says so in one line, with the kinds that can.

| A kind says | and gets |
| --- | --- |
| `parts()` | `outline`, `show`, `search`, `tree`, `xpath`, `replace`, `insert-after`, `insert-before`, `delete`, `swap`, `sub`, `move`; and `body` and `append` for parts that give `value` or `inside` |
| `errors()` | the syntax check |
| `unique` | the check for things written twice |
| `words()` | `search --in` and `sub --in` for strings and comments |
| `places()` | `refs`, `rename`, and a `delete` that refuses while a name is in use |
| `doubts()` | what a `rename` says of the places it cannot be sure of |
| `added_import()` | `import` |
| `with_doc()` | `doc` |
| `moved()` | a `move` that mends the imports |

For a language that has a tree-sitter grammar there is a second way in: `TreeKind`. Name the grammar
and say which of its nodes are parts, and it gives `parts()`, `words()` and `errors()`. That takes 8
to 10 lines for Go, Rust, Java or YAML.

## The layers

A module imports only from the lines above its own. `tests/test_layers.py` reads the imports and
fails when one goes the other way.

| | Modules | Job |
| --- | --- | --- |
| 1 | `text` | the words the rest is written in: `Part`, `Edit`, `Problem`, `Refused`; lines; making edits |
| 2 | `registry`, `disk`, `saving`, `settings`, `extras` | the table of a contract; finding and reading files; all or nothing; `[tool.treedit]`; the line for a missing extra |
| 3 | `blocks`, `picture` | where new text goes; a text as XML for XPath |
| 4 | `kind` | the contract of a kind, and finding a target |
| 5 | `tree`, `names`, `moving`, `swapping`, `check`, `changes`, `testing` | what can be said about any kind |
| 6 | `kinds/`, `python/`, `clang/` | the kinds that ship with treedit |
| 7 | `checks/` | the checks that ship with it |
| 8 | `project` | files opened, edited and saved together |
| 9 | `command` | the contract of a command |
| 10 | `commands/` | the commands that ship with it, for all kinds |
| 11 | `python/commands/` | the commands that only Python has |
| 12 | `script`, `topics`, `runner`, `cli` | `apply`, `help`, and the command line |

A command that makes sense for one kind only, such as `repoint` for Python, lives with that kind. The
rest of the program never asks which kind it has. If you are about to write
`if isinstance(doc, Python)` in a layer above 6, a small contract is missing.

Only the names in `treedit.__all__` and in `treedit.testing` are public. Every other module can
change in any version.

## Why it is cut this way

**A kind gives places, never changes.** It says where its parts are and answers with edits. It does
not write, check or print. So a kind is a few functions from text to numbers, which is easy to write
and easy to test, and all kinds share one way of saving.

**A kind object never changes.** An edit makes a new text, and the new text gets a new object. Nothing
has to be kept in step. Reading a file again costs little: all 653 files of Python's standard library
take 4 seconds, about 6 milliseconds each.

**Names need one method.** `places()` says where a name is made and used, across files if the kind
can. Listing the uses is printing them. Renaming is putting the new name there and asking again: if
the places are not the same ones, it was taken, or it cannot be written there, and the rename is
refused. No kind has to know that rule.

**Python is read by three things, each for what it does best.** tree-sitter gives the parts, because
it also reads a file that is half broken. It agrees with Python's own parser on the name and first
line of all 18,661 functions and classes of the standard library. Python's `compile` says whether a
file is right, because the grammar lags behind new syntax. rope follows names, because it also
knows what `build.run()` means when `build` is an object.

**C and C++ are read by a compiler.** What a name means there depends on headers, templates and
overloads, so a grammar cannot tell. libclang can, and gives each declaration one name that is the same
in every file. The kind keeps the same contract as the others; only `parts()` comes from somewhere else.

**Checks compare.** A file may have had a hundred problems before you came. A check says what is wrong
in a set of files; the count before is taken from the count after, and only the rest stops an edit.

**All or nothing is one function.** `saving.save` first copies everything that will change or move, with
its mode and time, to a new folder among the temporary files. If the third of five files fails, or
`--check` fails, or somebody presses Ctrl+C or closes the terminal, each path is made what its copy says.
Where the new files are by then, and what a check did to them, does not matter. Then every path is compared
with its copy: is it there, its mode, its bytes. Only when all are equal does treedit say that every file
it changed is as it was. If one is not, the message names it with its copy, and the copies stay. A file that
holds neither its old bytes nor those that treedit wrote was changed by somebody else: that version is kept
beside the copies, and the message says where. A new folder goes again only when it is empty, because what
others wrote there is not treedit's to delete. A folder that has become a link is made a folder again, and
nothing behind the link is touched.

A signal waits until everything is saved or put back, so the message always says what is true. It counts
at once while the check runs. The check has a session of its own and writes to a file, not to a pipe. So
treedit waits for its shell only, and then ends all that it left running, before the first file comes back.

**What cannot be shown to be safe is refused.** A move in Python can change what a program does without
any mistake that a check would see: a constant that is now set twice, an import that runs in another
order. `python/safety.py` and `python/classes.py` look for the cases we know and refuse with the reason.
What may be meant, such as a decorator in a file that nothing imports, is a note and no refusal.

**A folder without `__init__.py` gets its name from its users.** Nothing in `lib/a.py` says whether it is
`lib.a` or `a`. So `python/module.py` first reads how the given files import each other, and that is the
name. A file that is imported by two names is two modules for Python, and does not move.

## What is installed

The base reads Python, Markdown, JSON, TOML and plain text and takes about 18 MB. The rest is extra.

| | Packages | Licences | Size |
| --- | --- | --- | --- |
| base | tree-sitter, four grammars, lxml, pyflakes, rope and its three | MIT, BSD, Apache-2.0; rope and pytoolconfig: LGPL-3.0-or-later | 18 MB |
| `web` | grammars for JavaScript, TypeScript, CSS, SCSS, HTML, XML | MIT | 5 MB |
| `c` | libclang | Apache-2.0 | 64 MB |
| `behavior` | crosshair-tool, z3-solver | MIT | 96 MB |

Without an extra, a file that needs it gets one line and exit code 1:

```
treedit outline: app.ts: reading typescript needs an extra; install "treedit[web]"
```

When a folder was given, such files are left out, and one line says how many.

semgrep and language servers are not packages of treedit. They are programs you may have. They run
only when the settings turn their check on.

## Settings

Settings are in the `pyproject.toml` nearest to the folder you are in. An unknown key is an error that
lists the known ones.

```toml
[tool.treedit.endings]
".tpl" = "html"

[tool.treedit.checks]
duplicates = false                                # off
servers = { kinds = ["python"], memory = 2000 }   # on, with what it takes
semgrep = { rules = ["rules.yaml"] }
```

What a check takes by name in its `__init__` is what its table can hold, so a check of yours has
settings without further work. An unknown name or a wrong type is refused.

## What a stranger's project can do

You may use treedit on a project that you do not trust, so settings cannot name a program and cannot
load code:

- A language server is found by its name on PATH (`ty`, `clangd`) or in the environment
  (`TREEDIT_SERVER_JAVASCRIPT`). A program that lies in the project is not taken, even when PATH names
  a folder of the project. The project starts at the nearest folder with `.git`, else at the nearest with
  a `pyproject.toml`, else it is the current folder. A server given with its full path is taken.
- For C and C++, the `clang` on PATH, found in the same way, is run once as `clang -print-resource-dir`,
  to use its library and headers. Nothing of the project is given to it.
- Settings can switch checks off. treedit says so at each edit when one is normally on.
- `python -m treedit` lets Python look for modules in the current folder first, and a project can have a
  file there with the name of one. The command `treedit` does not. Use that one.
- semgrep gets rule files that exist in the project, never the name of a set of rules to fetch.
- A check with `runs_code` can only be asked for on the command line.
- Of the flags in `compile_commands.json` only those are used that say how to read the text. Others can
  make the compiler load a plug-in.
- rope works in a copy in a temporary folder, without the settings that a project can have for it.
- XML is read without anything it refers to.

Turning `servers` or `semgrep` on does start a program that you have, and it reads its own settings in
the project.

## What it does not do

- It does not format. New text gets the indentation of the place it goes to, and stays as typed
  otherwise. Use your formatter in `--check`, or after.
- It does not know types. A rename in Python follows what rope can work out; a call through
  `getattr` or a name in a string is listed as "still written", not changed.
- `move` mends imports in Python only. For other kinds it moves the text and tells you.
- It does not judge C and C++ names that do not exist. That is for `servers`, or a build in `--check`.
- It works on text files. For a change of single characters without structure, `sed` is quicker.
