Here are the changed files.

### FILE: patchit.py
```python
"""Apply a unified diff to one file's text, exactly like a strict `patch` (no fuzz). Stdlib only."""
import re

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(Exception):
    """Raised when the patch is malformed or does not apply; `hunk` is the 1-based hunk number or None."""

    def __init__(self, message, hunk=None):
        super().__init__(message)
        self.hunk = hunk


def _parse(patch):
    """List of hunks: (old_start, old_count, old_lines, old_noeol, new_lines, new_noeol)."""
    hunks, lines, i = [], patch.split("\n"), 0
    if lines and lines[-1] == "":
        lines.pop()
    while i < len(lines):
        line = lines[i]
        m = HUNK.match(line)
        if not m:
            if line.startswith("--- ") and hunks:
                raise PatchError("only one file per patch is supported")
            i += 1
            continue
        n = len(hunks) + 1
        a, b = int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1
        d = int(m.group(4)) if m.group(4) is not None else 1
        old, new, old_noeol, new_noeol, last = [], [], False, False, None
        i += 1
        while i < len(lines) and (len(old) < b or len(new) < d or lines[i].startswith("\\")):
            body = lines[i]
            if body.startswith("\\"):
                if last is None:
                    raise PatchError("no-newline marker before any line", n)
                if last in (" ", "-"):
                    old_noeol = True
                if last in (" ", "+"):
                    new_noeol = True
            elif body == "" or body[0] == " ":
                old.append(body[1:]); new.append(body[1:]); last = " "
            elif body[0] == "-":
                old.append(body[1:]); last = "-"
            elif body[0] == "+":
                new.append(body[1:]); last = "+"
            else:
                raise PatchError(f"bad line in hunk: {body!r}", n)
            i += 1
        if len(old) != b or len(new) != d:
            raise PatchError("hunk line counts do not match its header", n)
        hunks.append((a, b, old, old_noeol, new, new_noeol))
    if not hunks:
        raise PatchError("no hunks")
    return hunks


def apply_patch(original, patch):
    """Return the patched text; raise PatchError (with .hunk) when a hunk does not apply."""
    hunks = _parse(patch)
    lines = original.split("\n")
    eol = True
    if lines[-1] == "":
        lines.pop()
    else:
        eol = False
    delta, floor = 0, 0
    for n, (a, b, old, old_noeol, new, new_noeol) in enumerate(hunks, 1):
        base = a - 1 if b > 0 else a
        expected = base + delta

        def fits(p):
            if p < floor or p + len(old) > len(lines) or lines[p:p + len(old)] != old:
                return False
            at_end = p + len(old) == len(lines)
            if old and at_end and old_noeol == eol:
                return False
            if old_noeol and not at_end:
                return False
            return True

        if not old:
            pos = expected if floor <= expected <= len(lines) else None
        else:
            pos = None
            for dist in range(0, len(lines) + 1):
                for p in (expected - dist, expected + dist) if dist else (expected,):
                    if fits(p):
                        pos = p
                        break
                if pos is not None:
                    break
        if pos is None:
            raise PatchError(f"hunk #{n} does not apply", n)
        at_end = pos + len(old) == len(lines)
        if new_noeol and not at_end:
            raise PatchError(f"hunk #{n} drops the final newline before the end of the file", n)
        lines[pos:pos + len(old)] = new
        if at_end:
            eol = not new_noeol if new else True
        delta = pos - base + len(new) - len(old)
        floor = pos + len(new)
    if not lines:
        return ""
    return "\n".join(lines) + ("\n" if eol else "")
```
