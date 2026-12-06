Here are the changed files.

### FILE: cronnext.py
```python
"""Next fire time for classic 5-field cron expressions (Vixie cron semantics). Stdlib only."""
from datetime import datetime, timedelta

MONTHS = {n: i + 1 for i, n in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
DAYS = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}
MACROS = {"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
          "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *"}
# (low, high, names) per field: minute, hour, day of month, month, day of week
FIELDS = [(0, 59, {}), (0, 23, {}), (1, 31, {}), (1, 12, MONTHS), (0, 7, DAYS)]
HORIZON_DAYS = 28 * 366


def _value(text, low, high, names):
    text = text.lower()
    if text in names:
        return names[text]
    if not text.isdigit():
        raise ValueError(f"bad value {text!r}")
    v = int(text)
    if not low <= v <= high:
        raise ValueError(f"{v} out of range {low}-{high}")
    return v


def parse_field(text, low, high, names):
    """(set of values, star) for one field; star is True when the field text starts with '*'."""
    if not text:
        raise ValueError("empty field")
    out = set()
    for item in text.split(","):
        base, _, step = item.partition("/")
        if _:
            if not step.isdigit() or int(step) < 1:
                raise ValueError(f"bad step in {item!r}")
            step = int(step)
        else:
            step = 1
        if base == "*":
            a, b = low, high
        elif "-" in base:
            left, right = base.split("-", 1)
            a, b = _value(left, low, high, names), _value(right, low, high, names)
            if a > b:
                raise ValueError(f"reversed range {item!r}")
        else:
            a = _value(base, low, high, names)
            b = high if _ else a
        out.update(range(a, b + 1, step))
    return out, text.startswith("*")


def parse(expr):
    expr = MACROS.get(expr.strip().lower(), expr)
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError("need 5 fields")
    fields = [parse_field(p, *spec) for p, spec in zip(parts, FIELDS)]
    dow, dow_star = fields[4]
    if 7 in dow:
        dow = (dow - {7}) | {0}
    fields[4] = (dow, dow_star)
    return fields


def _day_ok(day, fields):
    (dom, dom_star), (months, _), (dow, dow_star) = fields[2], fields[3], fields[4]
    if day.month not in months:
        return False
    d_ok, w_ok = day.day in dom, (day.weekday() + 1) % 7 in dow
    return (d_ok and w_ok) if (dom_star or dow_star) else (d_ok or w_ok)


def next_fire(expr, after):
    """Smallest whole-minute datetime strictly after `after` that matches `expr`."""
    fields = parse(expr)
    minutes, hours = sorted(fields[0][0]), sorted(fields[1][0])
    start = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = start.replace(hour=0, minute=0)
    for i in range(HORIZON_DAYS):
        if _day_ok(day, fields):
            for h in hours:
                for m in minutes:
                    t = day.replace(hour=h, minute=m)
                    if t >= start:
                        return t
        day += timedelta(days=1)
    raise ValueError(f"{expr!r} never fires")
```
