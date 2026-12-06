Here are the changed files.

### FILE: singleflight.py
```python
"""Collapse concurrent identical async calls into one (Go's singleflight, for asyncio).

The image service wraps every origin fetch in `group.do(url, lambda: fetch(url))`, so a thundering herd for the
same URL costs one origin request.
"""
import asyncio


class Group:
    def __init__(self):
        self._calls = {}  # key -> task of the in-flight call

    def _finished(self, key, task):
        if self._calls.get(key) is task:
            del self._calls[key]
        if not task.cancelled():
            task.exception()

    async def do(self, key, fn):
        """Run `await fn()` once per key at a time; every concurrent caller gets the same result or exception."""
        task = self._calls.get(key)
        if task is None:
            async def run():
                return await fn()

            task = asyncio.ensure_future(run())
            self._calls[key] = task
            task.add_done_callback(lambda t, k=key: self._finished(k, t))
        return await task

    def in_flight(self, key):
        return key in self._calls
```
