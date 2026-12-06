import sqlite3
import unittest

from migrate import applied_versions, migrate


class Visible(unittest.TestCase):
    def test_fresh_database(self):
        conn = sqlite3.connect(":memory:")
        self.assertEqual(migrate(conn), [1, 2, 3])
        cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
        self.assertIn("email_norm", cols)

    def test_rerun_is_a_no_op(self):
        conn = sqlite3.connect(":memory:")
        migrate(conn)
        self.assertEqual(migrate(conn), [])
        self.assertEqual(sorted(applied_versions(conn)), [1, 2, 3])
