#!/usr/bin/env python3
"""Rerun a target with a cooldown: before each fio run, wait until every watched disk is under COOL_C."""
import os, time, run
COOL_C = int(os.environ.get("COOL_C", "45"))
_safety = run.safety
def cooled_safety(lane, temps_from=None):
    for _ in range(60):  # up to 15 min
        try:
            temps = _safety(lane, temps_from)
        except RuntimeError as e:
            if "60 C" not in str(e): raise
            temps = {"hot": 99}
        if all(t is None or t < COOL_C for t in temps.values()):
            return temps
        time.sleep(15)
    raise RuntimeError(f"disk did not cool under {COOL_C} C: {temps}")
run.safety = cooled_safety
if __name__ == "__main__":
    exec(open(run.__file__).read().split('if __name__ == "__main__":', 1)[1].replace("\n    ", "\n"), vars(run))
