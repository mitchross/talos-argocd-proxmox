"""Apply a unified diff to one file's text, exactly like a strict `patch` (no fuzz). Stdlib only.

Used by the config-sync job to replay reviewed diffs onto files fetched from the source of truth.
"""
import re

HUNK = re.compile(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@")


class PatchError(Exception):
    """Raised when the patch is malformed or does not apply; `hunk` is the 1-based hunk number or None."""

    def __init__(self, message, hunk=None):
        super().__init__(message)
        self.hunk = hunk


def apply_patch(original, patch):
    """Return the patched text.

    First draft: one hunk at its exact line number, no offsets, no validation, no end-of-file handling.
    """
    lines = original.splitlines()
    out, hunk_lines, start = [], [], None
    for line in patch.splitlines():
        m = HUNK.match(line)
        if m:
            start = int(m.group(1)) - 1
            continue
        if start is not None and line[:1] in (" ", "-", "+"):
            hunk_lines.append(line)
    if start is None:
        raise PatchError("no hunks")
    old = [l[1:] for l in hunk_lines if l[0] in " -"]
    new = [l[1:] for l in hunk_lines if l[0] in " +"]
    if lines[start:start + len(old)] != old:
        raise PatchError("hunk #1 does not apply", 1)
    lines[start:start + len(old)] = new
    return "\n".join(lines) + "\n"
