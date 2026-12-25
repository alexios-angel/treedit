"""libclang, and how a file is compiled: which language, and which flags."""

import ctypes
import json
import shlex
import subprocess
from collections.abc import Iterable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

from treedit.extras import Missing, program

LANGUAGES = {"c": ["-xc", "-std=c2x"], "c++": ["-xc++", "-std=c++2c"]}
# Flags of a project that change how a text is read. Every other flag is left out: some of them,
# such as -fplugin, make the compiler load and run a file.
WITH_VALUE = ("-I", "-D", "-U", "-isystem", "-iquote", "-idirafter", "-include")
ALONE = {
    *("-m32", "-m64", "-pthread", "-fms-extensions", "-ffreestanding", "-fopenmp"),
    *("-fno-exceptions", "-fno-rtti", "-funsigned-char", "-fsigned-char"),
}


@cache
def library() -> tuple[Any, list[str]]:
    """Return `clang.cindex`, and the arguments that every file gets.

    An installed clang lends its library when it is as new as the bindings, because it knows newer
    standards, and its own headers such as `stddef.h`, which the libclang package does not have.
    """
    try:
        from clang import cindex  # the extra `c`
    except ModuleNotFoundError:
        raise Missing("reading C and C++", "c") from None
    always: list[str] = []
    if (found := program("clang")) and not cindex.Config.loaded:
        asked = [found, "-print-resource-dir"]
        done = subprocess.run(asked, capture_output=True, text=True, check=False, timeout=60)
        resource = Path(done.stdout.strip() or ".")  # .../lib/clang/22
        if (resource / "include").is_dir():
            always = [f"-resource-dir={resource}"]
        if resource.name.isdigit() and int(resource.name) >= 18:
            folders = resource.parent.parent, resource.parent.parent.parent / "bin"
            names = "libclang.so", "libclang.dylib", "libclang.dll"
            there = [f / name for f in folders for name in names if (f / name).is_file()]
            if there:
                cindex.Config.set_library_file(str(there[0]))
    _declare(cindex)
    return cindex, always


def _declare(cindex: Any) -> None:
    """Tell ctypes about the calls that the bindings leave out."""
    lib, cursor = cindex.conf.lib, cindex.Cursor
    pointer, number = ctypes.POINTER(cursor), ctypes.c_uint
    lib.clang_getNumOverloadedDecls.argtypes = [cursor]
    lib.clang_getNumOverloadedDecls.restype = number
    lib.clang_getOverloadedDecl.argtypes = [cursor, number]
    lib.clang_getOverloadedDecl.restype = cursor
    nothing = [ctypes.c_void_p] * 3
    lib.clang_getFileLocation.argtypes = [cindex.SourceLocation, *nothing, ctypes.POINTER(number)]
    many = [ctypes.POINTER(pointer), ctypes.POINTER(number)]
    lib.clang_getOverriddenCursors.argtypes = [cursor, *many]
    lib.clang_disposeOverriddenCursors.argtypes = [pointer]


def flags_for(path: Path | None, language: str) -> list[str]:
    """Return the compiler's arguments for a file.

    They are what the nearest `compile_commands.json` says of it, or the nearest
    `compile_flags.txt`, else the newest standard of the language.
    """
    always = library()[1]
    for folder in path.parents if path else ():
        for place in (folder, folder / "build"):
            if (place / "compile_commands.json").is_file():
                said = _command(place / "compile_commands.json", path)
                return [*always, *LANGUAGES[language], *said]
        if (folder / "compile_flags.txt").is_file():
            lines = (folder / "compile_flags.txt").read_text("utf-8").splitlines()
            said = [word for line in lines for word in _kept(filter(None, [line.strip()]))]
            return [*always, *LANGUAGES[language], *said, f"-working-directory={folder}"]
    return [*always, *LANGUAGES[language]]


def _command(database: Path, path: Path | None) -> list[str]:
    """Return the flags of a file; for one that is not listed, such as a header, of another."""
    try:
        entries = json.loads(database.read_text("utf-8"))
        files = {Path(one["directory"], one["file"]).resolve(): one for one in entries}
    except (ValueError, KeyError, TypeError):
        return []
    if not files or path is None:
        return []
    beside = next((one for file, one in files.items() if file.stem == path.stem), None)
    entry = files.get(path) or beside or next(iter(files.values()))
    words = entry.get("arguments") or shlex.split(entry.get("command", ""))
    kept = _kept(words[1:])
    if path not in files:
        kept = (word for word in kept if not word.startswith("-std="))
    return [*kept, f"-working-directory={entry['directory']}"]


def _kept(words: Iterable[str]) -> Iterator[str]:
    """Give the flags that only say how to read the text."""
    waiting = iter(words)
    for word in waiting:
        if word in WITH_VALUE:
            yield from (word, next(waiting, ""))
        elif word in ALONE or word.startswith(("-std=", *WITH_VALUE)):
            yield word


@cache
def index() -> Any:
    """Return the one index that all files are read with."""
    return library()[0].Index.create()
