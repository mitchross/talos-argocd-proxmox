import asyncio
import gc
import unittest

from singleflight import Group


class Origin:
    """A fake fetch whose completion the test controls."""

    def __init__(self, result="png", error=None):
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.calls, self.cancelled, self.result, self.error = 0, 0, result, error

    async def __call__(self):
        self.calls += 1
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if self.error:
            raise self.error
        return f"{self.result}#{self.calls}"


async def settle(n=5):
    for _ in range(n):
        await asyncio.sleep(0)


def bounded(aw, seconds=2):
    # Every wait in these tests is event-driven, so a hang means a bug; fail in seconds, not at the grader timeout.
    return asyncio.wait_for(aw, seconds)


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.problems = []
        loop = asyncio.get_running_loop()
        self.prev = loop.get_exception_handler()
        loop.set_exception_handler(lambda l, ctx: self.problems.append(ctx.get("message")))

    async def asyncTearDown(self):
        await settle(10)
        gc.collect()
        await settle(2)
        asyncio.get_running_loop().set_exception_handler(self.prev)
        self.assertEqual(self.problems, [])


class Cancellation(Base):
    async def test_first_caller_cancelled_others_get_result(self):
        g, o = Group(), Origin()
        first = asyncio.create_task(g.do("k", o))
        await bounded(o.started.wait())
        rest = [asyncio.create_task(g.do("k", o)) for _ in range(3)]
        await settle()
        first.cancel()
        await settle()
        self.assertTrue(first.cancelled())
        self.assertEqual(o.cancelled, 0)
        self.assertTrue(g.in_flight("k"))
        o.release.set()
        self.assertEqual(await bounded(asyncio.gather(*rest)), ["png#1"] * 3)
        self.assertEqual(o.calls, 1)
        self.assertFalse(g.in_flight("k"))

    async def test_middle_caller_cancelled(self):
        g, o = Group(), Origin()
        a = asyncio.create_task(g.do("k", o))
        await bounded(o.started.wait())
        b = asyncio.create_task(g.do("k", o))
        c = asyncio.create_task(g.do("k", o))
        await settle()
        b.cancel()
        await settle()
        o.release.set()
        self.assertEqual(await bounded(a), "png#1")
        self.assertEqual(await bounded(c), "png#1")
        with self.assertRaises(asyncio.CancelledError):
            await bounded(b)
        self.assertEqual(o.cancelled, 0)

    async def test_wait_for_timeout_on_one_caller(self):
        g, o = Group(), Origin()
        slow = asyncio.create_task(g.do("k", o))
        await bounded(o.started.wait())
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(g.do("k", o), 0.01)
        self.assertEqual(o.cancelled, 0)
        o.release.set()
        self.assertEqual(await bounded(slow), "png#1")

    async def test_all_cancelled_cancels_the_call_and_frees_the_key(self):
        g, o = Group(), Origin()
        ts = [asyncio.create_task(g.do("k", o)) for _ in range(3)]
        await bounded(o.started.wait())
        await settle()
        for t in ts[:2]:
            t.cancel()
        await settle()
        self.assertEqual(o.cancelled, 0)
        ts[2].cancel()
        self.assertTrue(g.in_flight("k"))
        await asyncio.sleep(0)
        self.assertFalse(g.in_flight("k"))
        await settle()
        self.assertEqual(o.cancelled, 1)
        self.assertTrue(all(t.cancelled() for t in ts))

    async def test_new_call_while_old_one_unwinds(self):
        g = Group()
        unwinding, finish_unwind = asyncio.Event(), asyncio.Event()
        runs = []

        async def stubborn():
            runs.append("old")
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                unwinding.set()
                await finish_unwind.wait()
                raise

        async def fresh():
            runs.append("new")
            return "new"

        t = asyncio.create_task(g.do("k", stubborn))
        await settle()
        t.cancel()
        await bounded(unwinding.wait())
        self.assertFalse(g.in_flight("k"))
        self.assertEqual(await bounded(g.do("k", fresh)), "new")
        finish_unwind.set()
        await settle()
        self.assertEqual(runs, ["old", "new"])

    async def test_fn_cancelled_from_inside(self):
        g = Group()
        started = asyncio.Event()

        async def gives_up():
            started.set()
            await asyncio.sleep(0)
            raise asyncio.CancelledError()

        ts = [asyncio.create_task(g.do("k", gives_up)) for _ in range(2)]
        await bounded(started.wait())
        for t in ts:
            with self.assertRaises(asyncio.CancelledError):
                await bounded(t)
        self.assertFalse(g.in_flight("k"))


class Sharing(Base):
    async def test_same_exception_instance_and_no_caching(self):
        g, o = Group(), Origin(error=OSError("origin down"))
        ts = [asyncio.create_task(g.do("k", o)) for _ in range(3)]
        await bounded(o.started.wait())
        o.release.set()
        errors = await bounded(asyncio.gather(*ts, return_exceptions=True))
        self.assertIsInstance(errors[0], OSError)
        self.assertTrue(all(e is errors[0] for e in errors))
        o2 = Origin()
        o2.release.set()
        self.assertEqual(await bounded(g.do("k", o2)), "png#1")
        self.assertEqual(await bounded(g.do("k", o2)), "png#2")

    async def test_failure_after_everyone_left_is_quiet(self):
        g, o = Group(), Origin(error=ValueError("late"))
        t = asyncio.create_task(g.do("k", o))
        await bounded(o.started.wait())
        t.cancel()
        o.release.set()
        await settle()
        self.assertTrue(t.cancelled())

    async def test_keys_are_independent(self):
        g, a, b = Group(), Origin("a"), Origin("b")
        ta = asyncio.create_task(g.do("a", a))
        tb = asyncio.create_task(g.do("b", b))
        await bounded(a.started.wait())
        await bounded(b.started.wait())
        ta.cancel()
        await settle()
        self.assertEqual(a.cancelled, 1)
        self.assertEqual(b.cancelled, 0)
        b.release.set()
        self.assertEqual(await bounded(tb), "b#1")
        self.assertEqual((g.in_flight("a"), g.in_flight("b")), (False, False))

    async def test_late_joiner_after_completion_runs_again(self):
        g, o = Group(), Origin()
        o.release.set()
        self.assertEqual(await bounded(g.do("k", o)), "png#1")
        self.assertFalse(g.in_flight("k"))
        self.assertEqual(await bounded(asyncio.gather(g.do("k", o), g.do("k", o))), ["png#2", "png#2"])
