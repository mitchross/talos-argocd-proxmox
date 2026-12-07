"""Account transfers and audits as cooperative tasks (see coop.py)."""
from coop import STEP, Acquire, Lock, Release


class InsufficientFunds(Exception):
    pass


class Account:
    def __init__(self, id, balance):
        self.id = id  # unique int
        self.balance = balance
        self.lock = Lock(f"account-{id}")

    def __repr__(self):
        return f"Account({self.id}, {self.balance})"


def transfer(src, dst, amount):
    """Task: move amount from src to dst."""
    yield Acquire(src.lock)
    yield Acquire(dst.lock)
    if src.balance < amount:
        raise InsufficientFunds(f"{src.id} has {src.balance}, needs {amount}")
    src.balance -= amount
    yield STEP
    dst.balance += amount
    yield STEP
    yield Release(dst.lock)
    yield Release(src.lock)


def audit(accounts, out):
    """Task: append to out the sum of all balances, read while holding every account's lock."""
    for a in accounts:
        yield Acquire(a.lock)
    total = 0
    for a in accounts:
        total += a.balance
        yield STEP
    out.append(total)
    for a in reversed(accounts):
        yield Release(a.lock)
