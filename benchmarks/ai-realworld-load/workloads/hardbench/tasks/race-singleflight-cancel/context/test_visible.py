import asyncio
import unittest

from singleflight import Group


class Visible(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_callers_share_one_call(self):
        g, calls, gate = Group(), [], asyncio.Event()

        async def fetch():
            calls.append(1)
            await gate.wait()
            return "png"

        tasks = [asyncio.create_task(g.do("u", fetch)) for _ in range(3)]
        await asyncio.sleep(0)
        gate.set()
        self.assertEqual(await asyncio.gather(*tasks), ["png"] * 3)
        self.assertEqual(len(calls), 1)
        self.assertFalse(g.in_flight("u"))
