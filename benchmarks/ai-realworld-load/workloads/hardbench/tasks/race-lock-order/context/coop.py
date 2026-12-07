"""A tiny cooperative scheduler that runs generator tasks through EVERY interleaving. No threads.

A task is a generator. It yields `Acquire(lock)`, `Release(lock)` or `STEP` (a plain switch point). The
scheduler runs one task at a time; before each step it may switch to any runnable task, and `explore` tries every
choice. A task blocked on `Acquire` is not runnable until the lock is free. Locks are not reentrant.
Do not change this file: the hidden tests use it as is.
"""
from collections import namedtuple

Acquire = namedtuple("Acquire", "lock")
Release = namedtuple("Release", "lock")
STEP = "step"


class Lock:
    def __init__(self, name):
        self.name = name
        self.owner = None

    def __repr__(self):
        return f"Lock({self.name!r})"


class Report:
    def __init__(self):
        self.runs = 0
        self.deadlocks = []  # schedules (lists of task indices) that ended with blocked tasks
        self.errors = []  # (schedule, message)
        self.max_holders = 0  # most tasks ever holding at least one lock at the same moment

    @property
    def ok(self):
        return not self.deadlocks and not self.errors


class _Task:
    def __init__(self, gen):
        self.gen, self.op, self.started, self.done = gen, None, False, False
        self.result, self.error, self.held = None, None, []


def _step(t, i):
    """Perform t's pending op, then run t to its next yield. Returns an error message or None."""
    if t.started:
        op = t.op
        if isinstance(op, Acquire):
            op.lock.owner = i
            t.held.append(op.lock)
        elif isinstance(op, Release):
            if op.lock.owner != i:
                return f"task {i} released {op.lock!r} it does not hold"
            op.lock.owner = None
            t.held.remove(op.lock)
        elif op != STEP:
            return f"task {i} yielded {op!r}"
    t.started = True
    try:
        t.op = next(t.gen)
    except StopIteration as stop:
        t.done, t.result = True, stop.value
    except Exception as e:  # noqa: BLE001 - a task's exception is its result
        t.done, t.error = True, e
    if t.done and t.held:
        return f"task {i} finished holding {t.held}"
    return None


def _runnable(tasks):
    return [i for i, t in enumerate(tasks)
            if not t.done and not (t.started and isinstance(t.op, Acquire) and t.op.lock.owner is not None)]


def explore(build, max_runs=200000):
    """build() -> (tasks, check); check(tasks_outcomes) may raise AssertionError. Returns a Report.

    tasks_outcomes is a list of (result, exception) per task, in task order.
    """
    report, stack = Report(), [[]]
    while stack:
        if report.runs >= max_runs:
            raise RuntimeError(f"more than {max_runs} interleavings")
        prefix = stack.pop()
        gens, check = build()
        tasks, schedule, error = [_Task(g) for g in gens], [], None
        while error is None:
            runnable = _runnable(tasks)
            if not runnable:
                if not all(t.done for t in tasks):
                    report.deadlocks.append(schedule)
                    error = "deadlock"
                break
            if len(schedule) < len(prefix):
                choice = prefix[len(schedule)]
            else:
                choice = runnable[0]
                stack.extend(schedule + [alt] for alt in reversed(runnable[1:]))
            schedule.append(choice)
            error = _step(tasks[choice], choice)
            report.max_holders = max(report.max_holders, sum(1 for t in tasks if t.held))
        report.runs += 1
        if error and error != "deadlock":
            report.errors.append((schedule, error))
        elif error is None:
            try:
                check([(t.result, t.error) for t in tasks])
            except AssertionError as e:
                report.errors.append((schedule, f"check failed: {e}"))
    return report
