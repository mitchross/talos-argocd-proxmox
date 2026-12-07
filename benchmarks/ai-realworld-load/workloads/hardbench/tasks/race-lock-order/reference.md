Here are the changed files.

### FILE: bank.py
```python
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


def _ordered(accounts):
    # One global lock order for every task: ascending account id.
    return sorted(accounts, key=lambda a: a.id)


def transfer(src, dst, amount):
    """Task: move amount from src to dst."""
    if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
        raise ValueError(f"amount must be a positive int, got {amount!r}")
    if src is dst:
        raise ValueError("cannot transfer to the same account")
    held = []
    try:
        for a in _ordered([src, dst]):
            yield Acquire(a.lock)
            held.append(a)
        if src.balance < amount:
            raise InsufficientFunds(f"{src.id} has {src.balance}, needs {amount}")
        src.balance -= amount
        yield STEP
        dst.balance += amount
        yield STEP
    finally:
        for a in reversed(held):
            yield Release(a.lock)


def audit(accounts, out):
    """Task: append to out the sum of all balances, read while holding every account's lock."""
    held = []
    try:
        for a in _ordered(accounts):
            yield Acquire(a.lock)
            held.append(a)
        total = 0
        for a in accounts:
            total += a.balance
            yield STEP
        out.append(total)
    finally:
        for a in reversed(held):
            yield Release(a.lock)
```
