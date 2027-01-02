"""Check a restored Deal Scout database or compare two read-only volume trees."""
import argparse
import hashlib
import sqlite3
import stat
from contextlib import closing
from pathlib import Path


def manifest(root):
    files = {}

    def visit(directory):
        for path in directory.iterdir():
            if path == root / "lost+found":
                continue
            info = path.lstat()
            digest = None
            if stat.S_ISDIR(info.st_mode):
                visit(path)
            elif stat.S_ISREG(info.st_mode):
                if info.st_size and path.name.endswith(("-wal", "-journal")):
                    raise ValueError("Checkpoint SQLite and stop all writers before backup")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                raise ValueError("Unexpected link or special file")
            files[path.relative_to(root)] = (info.st_uid, info.st_gid, info.st_mode, digest)

    visit(root)
    db = root / "deals.db"
    if not db.stat().st_size:
        raise ValueError("Empty database")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if not conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table'").fetchone():
            raise ValueError("No SQLite tables")
    return files


def compare(source, restored):
    if source.samefile(restored):
        raise ValueError("Expected distinct volumes")
    expected = manifest(source)
    if expected != manifest(restored):
        raise ValueError("Contents, ownership or mode mismatch")
    print(f"Matched {len(expected)} entries and SQLite integrity on both mounts")


def verify(restored, expected_bytes):
    files = manifest(restored)
    size = sum((restored / path).stat().st_size for path, info in files.items() if info[-1])
    if size != expected_bytes or size <= 0:
        raise ValueError("Restored byte count differs from the scheduled backup")
    uid, gid, _, digest = files[Path("deals.db")]
    if (uid, gid) != (1000, 1000):
        raise ValueError("Unexpected restored database owner")
    print(f"SQLite integrity passed, {size} bytes restored, database SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("restored", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", type=Path)
    mode.add_argument("--expected-bytes", type=int)
    args = parser.parse_args()
    if args.source:
        compare(args.source.resolve(), args.restored.resolve())
    else:
        verify(args.restored.resolve(), args.expected_bytes)
