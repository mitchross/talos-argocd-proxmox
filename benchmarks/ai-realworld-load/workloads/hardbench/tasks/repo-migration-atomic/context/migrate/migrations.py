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
]
