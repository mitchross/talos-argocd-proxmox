# Async: make single-flight survive cancellation

`singleflight.py` collapses concurrent identical async calls: while a fetch for a key is in flight, other
callers for the same key wait for it instead of starting their own. In production, clients that disconnect get
their request task cancelled, and since then whole herds of requests fail or hang at once. Our timeout wrapper
(`asyncio.wait_for(group.do(...), 2)`) makes it worse.

Rewrite `singleflight.py` so `Group` keeps its API (`Group()`, `await group.do(key, fn)`, `group.in_flight(key)`)
and meets this contract. `fn` is a zero-argument callable returning an awaitable.

1. **Sharing.** While a call for `key` is in flight, every `do(key, ...)` joins it: `fn` runs once and every
   caller gets the same result, or the same exception instance raised. Different keys never interact.
2. **No leader.** Every caller is equal, including the one that started the call. Cancelling any caller
   (directly, or through `wait_for` / `asyncio.timeout`) raises `CancelledError` in that caller only. The shared
   call keeps running and the other callers still get its result. `fn` must not see a cancellation while any
   caller is still waiting.
3. **Nobody left.** When the last waiting caller is cancelled, cancel the shared call (no orphan work) and
   free the key at once: a `do(key, ...)` made after that point starts a new call, even if the old one is still
   unwinding.
4. **Done means gone.** When the call finishes, by result or exception, the key is freed, so the next `do`
   runs `fn` again. Results are not cached. `in_flight(key)` is true exactly while a call for `key` is shared.
5. **Clean.** No "exception was never retrieved" or "Task was destroyed but it is pending" warnings, also when
   every caller was cancelled before the call failed.
6. If `fn` itself is cancelled from inside (it raises `CancelledError` while callers still wait), every caller
   gets `CancelledError` and the key is freed.

Hidden tests drive exact interleavings with `asyncio.Event`s. Only `singleflight.py` may change. Standard
library only.
