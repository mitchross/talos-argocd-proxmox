Here are the changed files.

### FILE: singleflight.py
```python
"""Collapse concurrent identical async calls into one (Go's singleflight, for asyncio).

The image service wraps every origin fetch in `group.do(url, lambda: fetch(url))`, so a thundering herd for the
same URL costs one origin request.
"""
import asyncio


class _Call:
    __slots__ = ("task", "waiters")

    def __init__(self, task):
        self.task = task
        self.waiters = 0


class Group:
    def __init__(self):
        self._calls = {}  # key -> _Call of the in-flight call

    def _free(self, key, call):
        if self._calls.get(key) is call:
            del self._calls[key]

    def _finished(self, key, call, task):
        self._free(key, call)
        if not task.cancelled():
            task.exception()  # mark retrieved, also when nobody is left to see it

    async def do(self, key, fn):
        """Run `await fn()` once per key at a time; every concurrent caller gets the same result or exception."""
        call = self._calls.get(key)
        if call is None:
            async def run():
                return await fn()

            call = _Call(asyncio.ensure_future(run()))
            self._calls[key] = call
            call.task.add_done_callback(lambda t, k=key, c=call: self._finished(k, c, t))
        call.waiters += 1
        try:
            return await asyncio.shield(call.task)
        except asyncio.CancelledError:
            if not call.task.done() and call.waiters == 1:
                call.task.cancel()
                self._free(key, call)
            raise
        finally:
            call.waiters -= 1

    def in_flight(self, key):
        return key in self._calls
```
