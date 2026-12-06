# Migrations: add one, and make the runner safe

`migrate/` applies schema migrations to our orders database (sqlite3 from the standard library). Last week a
migration failed halfway through in production and left a half-migrated schema that the next deploy could not
fix. Do two things.

## 1. Add migration 3

Append `Migration(3, "normalise_emails", ...)` to `MIGRATIONS`. It must, in this order:

- add a column `email_norm TEXT` to `users`;
- set `email_norm` to `lower(trim(email))` for every existing row;
- create a UNIQUE index named `users_email_norm` on `users(email_norm)`.

On a database where two users' emails differ only by case or surrounding spaces, the index cannot be created.
That must fail cleanly (see below) so an operator can merge the duplicate accounts and rerun.

## 2. Make `migrate()` atomic and safe

Keep the signature `migrate(conn, target=None, migrations=None)`, the return value (versions applied by this
call, in order), `applied_versions(conn)`, `checksum()` and `MigrationError`. New rules:

1. **One transaction per migration.** All statements of a migration and its `schema_migrations` row commit
   together or not at all. If any statement fails, every change that migration made (tables, columns,
   indexes, triggers, data) is rolled back, its row is not recorded, and `migrate` raises `MigrationError` with
   `.version` set to that migration's number and the original exception as `__cause__`. Migrations that
   completed earlier in the same call stay applied. Note: `sqlite3.Connection.executescript()` commits any
   open transaction before it runs, so it cannot be used inside one.
2. **Statements.** Migration SQL holds several statements separated by `;`. Semicolons can also appear inside
   string literals and inside `CREATE TRIGGER ... BEGIN ... END;` bodies (migration 2 has both). Split
   correctly: `sqlite3.complete_statement()` helps.
3. **Idempotent.** A rerun applies only what is missing and returns `[]` when nothing is.
4. **Checksums.** Before applying anything, compare the checksum of every already-applied migration with the
   code. If one differs, or the database records a version the code does not know, raise `MigrationError`
   (`.version` = that version) and change nothing.
5. **Validate the list.** Versions in `migrations` must be strictly increasing positive integers; otherwise raise
   `MigrationError` (`.version` = None) before touching the database.
6. **The caller's transaction.** If `conn.in_transaction` is already true when `migrate` is called, raise
   `MigrationError` without committing or rolling back the caller's work.
7. **Leave the connection as you found it.** `conn.isolation_level` must be the same after `migrate` returns or
   raises.

Change only files under `migrate/`. Standard library only.
