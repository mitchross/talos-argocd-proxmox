# Storage: add pagination

The `store` package (below) hides three storage backends behind `Store`: an in-memory dict, SQLite and a
directory of JSON files. `store/service.py` holds the callers used by the admin CLI and the nightly backup. Some
prefixes now hold millions of documents, and `list_items()` loads all of them at once. Add **cursor-based
pagination** to the interface, every backend and the callers, without breaking anything that exists.

## Contract

`Store.list_page(prefix="", limit=100, cursor=None) -> Page`

- `Page` is a `typing.NamedTuple` with fields `items` (a list of `(key, doc)` tuples) and `next_cursor`
  (`str` or `None`). Define it in `store/base.py` and export it from `store` as well.
- Items are the documents whose key starts with `prefix`, compared exactly and case-sensitively, in ascending
  Python string order of the key: the same order and the same set as `list_items(prefix)`. Keys can hold any
  character, including `%`, `_`, `/`, spaces and non-ASCII text.
- A page holds at most `limit` items. `limit` must be an `int` (not a `bool`) from 1 to 1000; anything else
  raises `ValueError`.
- `next_cursor` is `None` exactly when no matching item follows the page, so a caller never receives an empty
  page with a cursor or a cursor that leads to an empty page. Otherwise it is an opaque string; passing it back
  with the same prefix returns the next page.
- The cursor marks a position in key order, not an offset: documents added, changed or deleted between calls
  never cause a document that exists for the whole walk to be skipped or repeated, and new documents after the
  position show up.
- A cursor that was not produced by this store's `list_page` for the same prefix raises `ValueError`. That covers
  garbage, edited cursors, cursors from another prefix, and cursors from another store instance, even one that
  holds the same data. Treat a cursor like a session token: someone who has seen valid cursors must not be able to
  make a new one. A cursor from a store instance is not expected to work after a restart.
- For stateless signed cursors, a caller may inject a private key by setting `store.cursor_key` to nonempty
  `bytes` before issuing any cursor; use that key rather than a global or hard-coded key. Without an injected
  key, generate a private random key for that instance. A stateful registry of cryptographically random tokens
  mapped to `(prefix, last_key)` is also valid: it need not use `cursor_key`, since its tokens are private to
  each instance and are rejected by every other instance.
- `MemoryStore`, `SqliteStore` and `DirStore` each implement `list_page` natively: they must not call
  `list_items` or load every matching document. SQLite must do the filtering, ordering and limiting in SQL. The
  directory backend may list file names but reads at most `limit` documents per page.
- `Store` itself provides a working `list_page` built on `list_items`, so third-party backends that only
  implement the four abstract methods keep working.

## Callers

In `store/service.py` add `iter_items(store, prefix="", page_size=100)`, a generator of `(key, doc)` that walks
the pages. `export_all(store, prefix, out, page_size=100)` and `count(store, prefix="", page_size=1000)` must
use it instead of `list_items`, with the same output and return values as before. `list_items` itself stays.

Change only files under `store/`. Standard library only.
