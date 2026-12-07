# Concurrency: fix the transfer deadlock

`bank.py` moves money between accounts. Every transfer and audit runs as a task under `coop.py`, a cooperative
scheduler that runs the tasks through **every** possible interleaving (read its docstring; do not change it).
Operations found that opposite transfers can freeze each other, and a failed transfer sometimes leaves an
account locked forever. Rewrite `bank.py` (keep `Account`, `InsufficientFunds`, `transfer` and `audit` and
their signatures) so that, for any mix of concurrent transfers and audits over any accounts, in every
interleaving:

1. **No deadlock**, including transfers in opposite directions, transfer chains and cycles (a->b, b->c, c->a),
   and audits running beside transfers. Accounts can be passed in any order and were created in any order;
   `Account.id` is a unique int.
2. **No global lock.** Use the per-account locks. Two transfers on disjoint pairs of accounts must be able to
   hold their locks at the same time (the scheduler measures this as `Report.max_holders`).
3. **Funds are checked under the locks.** A transfer that would make the source negative raises
   `InsufficientFunds`, changes no balance and releases every lock it took. No balance ever goes negative, in
   any interleaving: two transfers racing for the same money cannot both succeed.
4. **Validation first.** `amount` must be an `int` (not a `bool`) greater than 0, and `src` must not be `dst`;
   otherwise raise `ValueError` before acquiring any lock.
5. **Audits are consistent.** `audit(accounts, out)` holds every listed account's lock while it reads, so it
   always appends the true total. `accounts` holds distinct accounts in any order.
6. Every task releases every lock it acquired, on every path, and never releases a lock it does not hold.
   A transfer debits the source before it credits the destination, and still yields at least one `STEP` between the
   debit and the credit.

Only `bank.py` may change. Standard library only.
