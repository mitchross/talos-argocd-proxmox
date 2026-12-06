# Cron: finish `next_fire`

`cronnext.py` holds a first draft of the scheduler's "when do I run next?" function. It is slow, ignores most of
the syntax and loops forever on some inputs. Rewrite `cronnext.py` so `next_fire(expr, after)` follows the
contract below exactly. Hidden tests will check many edge cases; the visible test file shows the style.

## Contract

`next_fire(expr: str, after: datetime) -> datetime`

- Returns the smallest datetime that is **strictly later** than `after`, has `second == 0` and
  `microsecond == 0`, and matches `expr`. `after` is naive (no time zone, no DST) and may carry seconds and
  microseconds.
- `expr` has exactly five whitespace-separated fields: minute (0-59), hour (0-23), day of month (1-31),
  month (1-12), day of week (0-7, where both 0 and 7 mean Sunday). Anything else raises `ValueError`.
- Each field is a comma-separated list of items. An item is one of:
  - `*`: every value of the field;
  - `N`: one value;
  - `A-B`: inclusive range, `A <= B` required (no wrap-around; `5-1` is an error);
  - any of the above followed by `/S` with integer `S >= 1`: every S-th value. `*/S` starts at the field's
    lowest value, `A-B/S` starts at A, and `N/S` means `N-<field max>/S`.
- Month names `JAN`-`DEC` and day names `SUN`-`SAT` are accepted case-insensitively wherever a number is,
  including in ranges (`mon-fri`). Names are not valid in the other fields.
- A day-of-week range may end at 7, so `5-7` is Friday, Saturday and Sunday.
- Macros replace the whole expression: `@yearly` / `@annually` = `0 0 1 1 *`, `@monthly` = `0 0 1 * *`,
  `@weekly` = `0 0 * * 0`, `@daily` / `@midnight` = `0 0 * * *`, `@hourly` = `0 * * * *`. Any other `@` word
  is an error.
- Out-of-range values, empty items, unknown names, a step of 0, a reversed range or a non-numeric value
  raise `ValueError`.

### The day rule (Vixie cron)

The day-of-month and day-of-week fields combine like this:

- if the text of **either** field starts with `*` (this includes steps such as `*/2`), a day must match
  **both** fields;
- otherwise (both fields restricted) a day matches when **either** field matches.

So `0 0 1 * 1` fires on the 1st of every month **and** on every Monday, while `0 0 */2 * 1` fires only on
Mondays that fall on an odd day of the month.

### Never-firing expressions

Some expressions can never fire, for example `0 0 30 2 *`. `next_fire` must raise `ValueError` for them
instead of looping. Remember that February 29 can be eight years away (2100 is not a leap year), so do not
give up too early: searching up to 28 years ahead is enough. Each call must finish in well under a second;
walking minute by minute through years is too slow.

Only `cronnext.py` may change. Use only the standard library.
