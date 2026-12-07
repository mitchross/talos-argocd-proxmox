import unittest

from bank import Account, audit, transfer
from coop import explore


class Visible(unittest.TestCase):
    def test_one_transfer(self):
        def build():
            a, b = Account(1, 100), Account(2, 0)
            return [transfer(a, b, 30)], lambda out: self.assertEqual((a.balance, b.balance), (70, 30))
        report = explore(build)
        self.assertTrue(report.ok, report.errors)

    def test_opposite_transfers_never_deadlock(self):
        def build():
            a, b = Account(1, 100), Account(2, 100)
            return [transfer(a, b, 10), transfer(b, a, 20)], lambda out: None
        report = explore(build)
        self.assertEqual(report.deadlocks, [])
        self.assertTrue(report.ok, report.errors[:1])

    def test_audit_sees_the_total(self):
        def build():
            a, b, seen = Account(1, 50), Account(2, 50), []
            return [transfer(a, b, 5), audit([a, b], seen)], lambda out: self.assertEqual(seen, [100])
        self.assertTrue(explore(build).ok)
