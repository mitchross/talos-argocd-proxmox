"""Next fire time for classic 5-field cron expressions (Vixie cron semantics). Stdlib only.

The scheduler calls next_fire() after every run to decide when to wake up next.
"""
from datetime import datetime, timedelta

MONTHS = {n: i + 1 for i, n in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
DAYS = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}
MACROS = {"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
          "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *"}
# (low, high, names) per field: minute, hour, day of month, month, day of week
FIELDS = [(0, 59, {}), (0, 23, {}), (1, 31, {}), (1, 12, MONTHS), (0, 7, DAYS)]


def parse_field(text, low, high, names):
    """Values one field allows. TODO: lists, ranges, steps, names."""
    if text == "*":
        return set(range(low, high + 1))
    return {int(text)}


def next_fire(expr, after):
    """Smallest whole-minute datetime strictly after `after` that matches `expr`.

    TODO: this first draft walks minute by minute, ignores the day-of-month / day-of-week rule, never
    validates anything and can spin forever on an expression that never fires.
    """
    fields = [parse_field(p, *spec) for p, spec in zip(expr.split(), FIELDS)]
    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    while True:
        if (t.minute in fields[0] and t.hour in fields[1] and t.day in fields[2] and t.month in fields[3]
                and (t.weekday() + 1) % 7 in fields[4]):
            return t
        t += timedelta(minutes=1)
