"""Apply pending migrations to a sqlite3 connection and record them in schema_migrations."""
import hashlib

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


def migrate(conn, target=None, migrations=None):
    """Apply every pending migration up to target (inclusive; None = all). Returns the versions applied, in order."""
    migrations = MIGRATIONS if migrations is None else migrations
    applied = applied_versions(conn)
    done = []
    for m in migrations:
        if target is not None and m.version > target:
            break
        if m.version in applied:
            continue
        try:
            conn.executescript(m.sql)
        except Exception as e:
            raise MigrationError(f"migration {m.version} ({m.name}) failed: {e}", m.version) from e
        conn.execute("INSERT INTO schema_migrations (version, name, checksum) VALUES (?, ?, ?)",
                     (m.version, m.name, checksum(m)))
        conn.commit()
        done.append(m.version)
    return done
