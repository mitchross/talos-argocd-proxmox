Here are the changed files.

### FILE: migrate/migrations.py
```python
"""Every schema migration, oldest first. Never edit one that has shipped: add a new one."""
from collections import namedtuple

Migration = namedtuple("Migration", "version name sql")

MIGRATIONS = [
    Migration(1, "create_users_orders", """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT ''
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
    note TEXT NOT NULL DEFAULT ''
);
"""),
    Migration(2, "orders_updated_at", """
ALTER TABLE orders ADD COLUMN updated_at TEXT NOT NULL DEFAULT '1970-01-01T00:00:00';
CREATE TRIGGER orders_touch AFTER UPDATE OF total_cents, note ON orders
BEGIN
    UPDATE orders SET updated_at = strftime('%Y-%m-%dT%H:%M:%S', 'now') WHERE id = NEW.id;
    SELECT CASE WHEN NEW.note = 'x;y' THEN 1 END;
END;
"""),
    Migration(3, "normalise_emails", """
ALTER TABLE users ADD COLUMN email_norm TEXT;
UPDATE users SET email_norm = lower(trim(email));
CREATE UNIQUE INDEX users_email_norm ON users(email_norm);
"""),
]
```

### FILE: migrate/runner.py
```python
"""Apply pending migrations to a sqlite3 connection and record them in schema_migrations."""
import hashlib
import sqlite3

from .migrations import MIGRATIONS


class MigrationError(Exception):
    """A migration could not be applied; `version` is the migration's number, or None."""

    def __init__(self, message, version=None):
        super().__init__(message)
        self.version = version


def checksum(migration):
    return hashlib.sha256(migration.sql.encode("utf-8")).hexdigest()


def ensure_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations ("
                 "version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL)")


def applied_versions(conn):
    """{version: checksum} of every migration recorded as applied."""
    ensure_table(conn)
    return dict(conn.execute("SELECT version, checksum FROM schema_migrations"))


def split_sql(sql):
    """Complete statements in order; semicolons inside strings and trigger bodies stay put."""
    out, buf = [], ""
    for ch in sql:
        buf += ch
        if ch == ";" and sqlite3.complete_statement(buf):
            if buf.strip() != ";":
                out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _check_list(migrations):
    last = 0
    for m in migrations:
        if not isinstance(m.version, int) or isinstance(m.version, bool) or m.version <= last:
            raise MigrationError(f"migration versions must be strictly increasing positive ints (at {m.version!r})")
        last = m.version


def _apply(conn, m):
    try:
        conn.execute("BEGIN IMMEDIATE")
        for stmt in split_sql(m.sql):
            conn.execute(stmt)
        conn.execute("INSERT INTO schema_migrations (version, name, checksum) VALUES (?, ?, ?)",
                     (m.version, m.name, checksum(m)))
        conn.execute("COMMIT")
    except BaseException as e:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(e, Exception):
            raise MigrationError(f"migration {m.version} ({m.name}) failed: {e}", m.version) from e
        raise


def migrate(conn, target=None, migrations=None):
    """Apply every pending migration up to target (inclusive; None = all). Returns the versions applied, in order."""
    migrations = list(MIGRATIONS if migrations is None else migrations)
    _check_list(migrations)
    if conn.in_transaction:
        raise MigrationError("the connection has an open transaction; commit or roll back first")
    old = conn.isolation_level
    conn.isolation_level = None
    try:
        applied = applied_versions(conn)
        known = {m.version: m for m in migrations}
        for version in sorted(applied):
            if version not in known:
                raise MigrationError(f"database has migration {version}, which the code does not know", version)
            if applied[version] != checksum(known[version]):
                raise MigrationError(f"migration {version} changed after it was applied", version)
        done = []
        for m in migrations:
            if target is not None and m.version > target:
                break
            if m.version in applied:
                continue
            _apply(conn, m)
            done.append(m.version)
        return done
    finally:
        conn.isolation_level = old
```
