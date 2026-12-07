import unittest

from bank import Account, InsufficientFunds, audit, transfer
from coop import STEP, explore


def balances(*accounts):
    return tuple(a.balance for a in accounts)


class Deadlock(unittest.TestCase):
    def check(self, build):
        report = explore(build)
        self.assertEqual(report.deadlocks[:1], [])
        self.assertEqual(report.errors[:1], [])
        self.assertGreater(report.runs, 1)
        return report

    def test_opposite_transfers_created_in_any_order(self):
        def build():
            b, a = Account(20, 100), Account(3, 100)
            def done(out):
                self.assertEqual(balances(a, b), (110, 90))
            return [transfer(a, b, 10), transfer(b, a, 20)], done
        self.check(build)

    def test_three_way_cycle(self):
        def build():
            a, b, c = Account(7, 50), Account(2, 50), Account(11, 50)
            def done(out):
                self.assertEqual(balances(a, b, c), (51, 48, 51))
            return [transfer(a, b, 1), transfer(b, c, 3), transfer(c, a, 2)], done
        self.check(build)

    def test_audits_beside_transfers_in_any_list_order(self):
        def build():
            a, b, c = Account(9, 30), Account(1, 30), Account(5, 30)
            seen = []
            def done(out):
                self.assertEqual(seen, [90])
                self.assertEqual(balances(a, b, c), (30, 34, 26))
            return [transfer(c, b, 4), audit([c, a, b], seen)], done
        self.check(build)


class Concurrency(unittest.TestCase):
    def test_disjoint_transfers_overlap(self):
        def build():
            a, b, c, d = Account(1, 10), Account(2, 10), Account(3, 10), Account(4, 10)
            return [transfer(a, b, 1), transfer(d, c, 1)], lambda out: None
        report = explore(build)
        self.assertTrue(report.ok)
        self.assertEqual(report.max_holders, 2)


class Funds(unittest.TestCase):
    def test_race_for_the_same_money(self):
        def build():
            a, b, c = Account(1, 100), Account(2, 0), Account(3, 0)
            def done(out):
                errors = [e for _, e in out]
                self.assertEqual(sum(isinstance(e, InsufficientFunds) for e in errors), 1, errors)
                self.assertEqual(sum(e is None for e in errors), 1)
                self.assertEqual(a.balance, 40)
                self.assertEqual(b.balance + c.balance, 60)
            return [transfer(a, b, 60), transfer(a, c, 60)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])

    def test_failed_transfer_releases_locks(self):
        def build():
            a, b, seen = Account(2, 5), Account(1, 5), []
            def done(out):
                self.assertIsInstance(out[0][1], InsufficientFunds)
                self.assertIsNone(out[1][1])
                self.assertEqual(balances(a, b), (6, 4))
                self.assertEqual(seen, [10])
            return [transfer(a, b, 50), transfer(b, a, 1), audit([a, b], seen)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])

    def test_never_negative_in_any_interleaving(self):
        def build():
            a, b = Account(1, 10), Account(2, 10)
            seen = []
            def done(out):
                self.assertGreaterEqual(min(balances(a, b)), 0)
                self.assertEqual(balances(a, b), (3, 17))
                self.assertEqual(seen, [20])
            return [transfer(a, b, 7), transfer(a, b, 7), audit([b, a], seen)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])

    def test_exact_balance_can_be_spent_once(self):
        def build():
            a, b, c = Account(4, 10), Account(1, 0), Account(9, 0)
            def done(out):
                errors = [e for _, e in out]
                self.assertEqual(sum(e is None for e in errors), 1, errors)
                self.assertEqual(sum(isinstance(e, InsufficientFunds) for e in errors), 1, errors)
                self.assertEqual((a.balance, b.balance + c.balance), (0, 10))
            return [transfer(a, b, 10), transfer(a, c, 10)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])

    def test_debit_and_credit_are_split_under_both_locks(self):
        # A lock-free observer must see the debited-not-yet-credited state, and only while both locks are held.
        seen = []

        def watch(a, b, log):
            for _ in range(10):
                log.append((a.balance, b.balance, a.lock.owner, b.lock.owner))
                yield STEP

        def build():
            a, b, log = Account(6, 10), Account(2, 10), []
            def done(out):
                self.assertIsNone(out[0][1])
                seen.extend(log)
            return [transfer(a, b, 4), watch(a, b, log)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])
        in_flight = [s for s in seen if s[:2] not in ((10, 10), (6, 14))]
        self.assertTrue(in_flight, "no STEP between the debit and the credit")
        self.assertEqual({s[:2] for s in in_flight}, {(6, 10)}, "the source must be debited before the destination is credited")
        self.assertEqual({s[2:] for s in in_flight}, {(0, 0)}, "money in flight without both locks held")


class Validation(unittest.TestCase):
    def test_bad_arguments_take_no_lock(self):
        a, b = Account(1, 10), Account(2, 10)
        for args in ((a, a, 5), (a, b, 0), (a, b, -3), (a, b, True), (a, b, 2.5), (a, b, "5")):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    next(transfer(*args))
                self.assertEqual((a.lock.owner, b.lock.owner), (None, None))

    def test_self_transfer_beside_others(self):
        def build():
            a, b = Account(1, 10), Account(2, 10)
            def done(out):
                self.assertIsInstance(out[0][1], ValueError)
                self.assertEqual(balances(a, b), (9, 11))
            return [transfer(a, a, 1), transfer(a, b, 1)], done
        report = explore(build)
        self.assertTrue(report.ok, report.errors[:1] or report.deadlocks[:1])
