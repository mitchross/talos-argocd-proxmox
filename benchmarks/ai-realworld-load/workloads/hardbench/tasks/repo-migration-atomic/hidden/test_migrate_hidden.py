import sqlite3
import unittest

from migrate import MigrationError, applied_versions, migrate
from migrate.migrations import MIGRATIONS, Migration


def cols(conn, table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def names(conn, kind):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))}


def seeded(emails):
    conn = sqlite3.connect(":memory:")
    migrate(conn, target=2)
    conn.executemany("INSERT INTO users (email, name) VALUES (?, ?)", [(e, e) for e in emails])
    conn.commit()
    return conn


class Migration3(unittest.TestCase):
    def test_backfill_and_unique_index(self):
        conn = seeded([" Ann@Example.com ", "bob@example.com"])
        self.assertEqual(migrate(conn), [3])
        self.assertEqual([r[0] for r in conn.execute("SELECT email_norm FROM users ORDER BY id")],
                         ["ann@example.com", "bob@example.com"])
        self.assertIn("users_email_norm", names(conn, "index"))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO users (email, email_norm) VALUES ('x', 'bob@example.com')")

    def test_duplicates_roll_back_everything(self):
        conn = seeded(["ann@example.com", "  ANN@example.com", "carl@example.com"])
        with self.assertRaises(MigrationError) as cm:
            migrate(conn)
        self.assertEqual(cm.exception.version, 3)
        self.assertIsInstance(cm.exception.__cause__, sqlite3.Error)
        self.assertNotIn("email_norm", cols(conn, "users"))
        self.assertNotIn("users_email_norm", names(conn, "index"))
        self.assertEqual(sorted(applied_versions(conn)), [1, 2])
        self.assertFalse(conn.in_transaction)
        conn.execute("DELETE FROM users WHERE email = '  ANN@example.com'")
        conn.commit()
        self.assertEqual(migrate(conn), [3])
        self.assertEqual(sorted(applied_versions(conn)), [1, 2, 3])


class Atomic(unittest.TestCase):
    def test_failed_migration_leaves_no_trace_and_earlier_ones_stay(self):
        ms = [Migration(1, "a", "CREATE TABLE a (x);"),
              Migration(2, "b", "CREATE TABLE b (x);\nINSERT INTO a VALUES (1);\nCREATE INDEX b_x ON b(x);\n"
                                "CREATE TRIGGER t AFTER INSERT ON a BEGIN SELECT 1; END;\nINSERT INTO nope VALUES (1);")]
        conn = sqlite3.connect(":memory:")
        with self.assertRaises(MigrationError) as cm:
            migrate(conn, migrations=ms)
        self.assertEqual(cm.exception.version, 2)
        self.assertEqual(sorted(applied_versions(conn)), [1])
        self.assertEqual(names(conn, "table") - {"schema_migrations"}, {"a"})
        self.assertEqual(names(conn, "index") | names(conn, "trigger"), set())
        self.assertEqual(conn.execute("SELECT count(*) FROM a").fetchone(), (0,))

    def test_failure_in_a_later_migration_keeps_rows_of_earlier_ones_in_same_call(self):
        ms = [Migration(1, "a", "CREATE TABLE a (x); INSERT INTO a VALUES ('k;v');"),
              Migration(5, "b", "INSERT INTO a VALUES (2); SELECT * FROM missing;")]
        conn = sqlite3.connect(":memory:")
        with self.assertRaises(MigrationError):
            migrate(conn, migrations=ms)
        self.assertEqual([r[0] for r in conn.execute("SELECT x FROM a")], ["k;v"])

    def test_semicolons_in_triggers_and_strings(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn)
        self.assertIn("orders_touch", names(conn, "trigger"))
        conn.execute("INSERT INTO users (id, email) VALUES (1, 'a@b')")
        conn.execute("INSERT INTO orders (id, user_id, total_cents) VALUES (1, 1, 100)")
        conn.execute("UPDATE orders SET note = 'x;y' WHERE id = 1")
        self.assertNotEqual(conn.execute("SELECT updated_at FROM orders").fetchone()[0], "1970-01-01T00:00:00")
        ms = [Migration(1, "s", "CREATE TABLE s (v TEXT);\nINSERT INTO s VALUES ('a;b'), ('-- ;');\n"
                                "/* ; */ INSERT INTO s VALUES (\"c;\");")]
        other = sqlite3.connect(":memory:")
        other.execute("PRAGMA legacy_alter_table = 0")
        migrate(other, migrations=ms)
        self.assertEqual(sorted(r[0] for r in other.execute("SELECT v FROM s")), ["-- ;", "a;b", "c;"])


class Safety(unittest.TestCase):
    def test_rerun_and_target(self):
        conn = sqlite3.connect(":memory:")
        self.assertEqual(migrate(conn, target=1), [1])
        self.assertEqual(migrate(conn, target=1), [])
        self.assertEqual(migrate(conn), [2, 3])
        self.assertEqual(migrate(conn), [])

    def test_checksum_mismatch_changes_nothing(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn, target=1)
        edited = [Migration(1, MIGRATIONS[0].name, MIGRATIONS[0].sql + "\n")] + list(MIGRATIONS[1:])
        with self.assertRaises(MigrationError) as cm:
            migrate(conn, migrations=edited)
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(sorted(applied_versions(conn)), [1])
        self.assertNotIn("updated_at", cols(conn, "orders"))

    def test_unknown_applied_version(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn)
        with self.assertRaises(MigrationError) as cm:
            migrate(conn, migrations=MIGRATIONS[:2])
        self.assertEqual(cm.exception.version, 3)

    def test_bad_lists_touch_nothing(self):
        for ms in ([MIGRATIONS[1], MIGRATIONS[0]], [MIGRATIONS[0], MIGRATIONS[0]],
                   [Migration(0, "zero", "CREATE TABLE z (x);")], [Migration("1", "s", "CREATE TABLE z (x);")]):
            with self.subTest(versions=[m.version for m in ms]):
                conn = sqlite3.connect(":memory:")
                with self.assertRaises(MigrationError) as cm:
                    migrate(conn, migrations=ms)
                self.assertIsNone(cm.exception.version)
                self.assertEqual(names(conn, "table"), set())

    def test_open_transaction_is_refused_and_kept(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn, target=1)
        conn.execute("INSERT INTO users (email) VALUES ('pending@x')")
        self.assertTrue(conn.in_transaction)
        with self.assertRaises(MigrationError):
            migrate(conn)
        self.assertTrue(conn.in_transaction)
        conn.rollback()
        self.assertEqual(conn.execute("SELECT count(*) FROM users").fetchone(), (0,))
        self.assertEqual(sorted(applied_versions(conn)), [1])

    def test_isolation_level_is_restored(self):
        for level in ("", "DEFERRED", None):
            with self.subTest(level=level):
                conn = sqlite3.connect(":memory:", isolation_level=level)
                migrate(conn)
                self.assertEqual(conn.isolation_level, level)
                with self.assertRaises(MigrationError):
                    migrate(conn, migrations=list(MIGRATIONS) + [Migration(9, "bad", "SELECT * FROM nope;")])
                self.assertEqual(conn.isolation_level, level)
                self.assertFalse(conn.in_transaction)
