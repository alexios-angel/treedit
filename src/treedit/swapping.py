"""Exact text for exact text."""

import difflib
import re

from treedit.kind import Kind, Part
from treedit.text import Edit, Refused

MARK = "======="


def swap(doc: Kind, part: Part, old: str, new: str, *, every: bool = False) -> list[Edit]:
    """Put `new` where `old` is in a part. It must be there once, unless `every` place is meant.

    The old text may be typed further left than it is in the file; then the new one moves too.
    """
    if not old.strip():
        raise Refused("there is no old text to look for")
    first = doc.lines.start(part.start) if doc.lines.leads(part.start) else part.start
    last = part.end + (doc.text[part.end : part.end + 1] == "\n")
    found: list[Edit] = []
    for match in re.finditer(re.escape(old.split("\n")[0]), doc.text[first:last]):
        at = first + match.start()
        pads = {"", doc.lines.indent(at)} if doc.lines.leads(at) else {""}
        for pad in sorted(pads, key=len):
            was, now = _shifted(old, pad), _shifted(new, pad)
            if doc.text.startswith(was, at) and at + len(was) <= last:
                found.append(Edit(at, at + len(was), now))
                break
    if len(found) == 1 or (found and every):
        return found
    where = repr(doc.called(part)) if part.path else "the file"
    if found:
        lines = ", ".join(str(doc.lines.number(edit.start)) for edit in found)
        raise Refused(
            f"the old text is in {where} {len(found)} times (lines {lines}); "
            "give more of the text around it, name the part it is in, or use --all"
        )
    lines = [line.strip() for line in doc.text[first:last].split("\n")]
    near = difflib.get_close_matches(old.strip().split("\n")[0], lines, n=1, cutoff=0.5)
    hint = f"; the closest line is: {near[0]}" if near else ""
    raise Refused(f"the old text is not in {where}{hint}")


def halves(text: str) -> tuple[str, str]:
    """Return the old and the new words of one text: old, a line =======, new."""
    lines = text.split("\n")
    if lines.count(MARK) != 1:
        raise Refused(f"the text of a swap is the old words, a line {MARK}, the new words")
    at = lines.index(MARK)
    return "\n".join(lines[:at]), "\n".join(lines[at + 1 :]).removesuffix("\n")


def _shifted(text: str, pad: str) -> str:
    first, *rest = text.split("\n")
    return "\n".join([first, *(pad + line if line.strip() else line for line in rest)])
