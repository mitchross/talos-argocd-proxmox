"""Collapse concurrent identical async calls into one (Go's singleflight, for asyncio).

The image service wraps every origin fetch in `group.do(url, lambda: fetch(url))`, so a thundering herd for the
same URL costs one origin request.
"""
import asyncio


class Group:
    def __init__(self):
        self._calls = {}  # key -> future of the in-flight call

    async def do(self, key, fn):
        """Run `await fn()` once per key at a time; every concurrent caller gets the same result or exception."""
        if key in self._calls:
            return await self._calls[key]
        fut = asyncio.get_running_loop().create_future()
        self._calls[key] = fut
        try:
            result = await fn()
        except Exception as e:
            fut.set_exception(e)
            raise
        else:
            fut.set_result(result)
            return result
        finally:
            del self._calls[key]

    def in_flight(self, key):
        return key in self._calls
