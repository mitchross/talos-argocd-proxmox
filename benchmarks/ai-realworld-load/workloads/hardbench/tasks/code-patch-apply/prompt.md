# Patch: make `apply_patch` exact

`patchit.py` is used by a config-sync job to replay reviewed unified diffs onto files. The first draft only
handles the happy path. Rewrite `patchit.py` so `apply_patch(original, patch)` behaves like a strict GNU
`patch` with no fuzz, for a single file. Keep the `PatchError` class and its `hunk` attribute.

## Contract

`apply_patch(original: str, patch: str) -> str` returns the new text or raises `PatchError`.

**Text model.** Split text on `\n` only. A `\r` is ordinary line content (CRLF files keep their `\r`, and a
patch without `\r` does not match them). A file either ends with `\n` or it does not; preserve that unless a
hunk changes the last line. The empty string is an empty file; a result with no lines is `""`.

**Patch layout.** Anything before the first hunk (`diff --git`, `index`, `--- a/x`, `+++ b/x`, ...) is
ignored. Each hunk starts with `@@ -A[,B] +C[,D] @@` and may carry section text after the second `@@`. A
missing count means 1. `B` = 0 means the hunk inserts after old line `A` (`A` = 0: at the top). The body
lines are:

- ` text`: context, on both sides;
- `-text`: only in the old file; `+text`: only in the new file;
- a completely empty line: a context line whose text is empty (some tools strip the single space);
- `\ No newline at end of file`: not a line itself; it says the body line just before it has no trailing
  newline. After a `-` line it describes the old file, after a `+` line the new file, after a context line
  both. It may follow the last line of a hunk.

A hunk ends exactly when it has supplied `B` old-side lines and `D` new-side lines (context counts on both
sides), plus a directly following marker if present. So inside a hunk, `--- x` is a removed line whose text is
`-- x`. Wrong counts, a line with any other first character inside a hunk, or a patch with no hunks raise
`PatchError` (`hunk` = that hunk's number where there is one). Lines between hunks that are not hunk headers
are ignored, except that a second `--- ` file header after the first hunk is an error (one file only).

**Placing a hunk.** The expected position is the hunk's old start plus the net shift of every earlier hunk,
including any offset at which an earlier hunk was found. If the old-side lines are not there, search outward
from the expected position: distance 1 before, distance 1 after, distance 2 before, and so on; the first match
wins. A hunk may never start before the end of the region the previous hunk produced (no overlaps, no going
backwards). A no-newline marker on the old side is part of the match: it only matches the file's last line
when the file really lacks a final newline, and a hunk whose old side reaches the last line of a file that
lacks a final newline must carry that marker. Pure insertions (`B` = 0) go at their expected position. If a
hunk cannot be placed, raise `PatchError` with `hunk` set to its 1-based number.

**End of file.** When a hunk replaces the last line(s) of the file, the result ends with a newline unless the
new side's last line carries the marker. A new-side marker anywhere but at the end of the result is an error.

`apply_patch` must not modify its inputs. Only `patchit.py` may change. Standard library only.
