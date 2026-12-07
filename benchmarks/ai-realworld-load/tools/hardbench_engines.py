#!/usr/bin/env python3
"""hardbench adapters. Metrics: none | vllm | llamacpp. Power: none | prometheus. Stdlib only.

Adapter data is server-wide and shared with other traffic. A failing adapter returns None and warns once; it never
aborts a run. The llama.cpp adapter is built from documented field names only (UNVERIFIED against a live server).
"""
import json, re, sys, urllib.parse, urllib.request

_warned = set()
PROM_LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+(\S+)")
VLLM = {"prefix_cache_queries": "vllm:prefix_cache_queries_total", "prefix_cache_hits": "vllm:prefix_cache_hits_total",
        "running": "vllm:num_requests_running"}
LLAMACPP = {"prompt_tokens": "llamacpp:prompt_tokens_total", "tokens_predicted": "llamacpp:tokens_predicted_total",
            "running": "llamacpp:requests_processing"}


def warn(key, message):
    if key not in _warned:
        _warned.add(key)
        print(f"warning: {message}", file=sys.stderr)


def server_root(base_url):
    return re.sub(r"/v1/?$", "", base_url.rstrip("/"))


def get_json(url, api_key=None, timeout=10):
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        return json.load(resp)


def get_text(url, api_key=None, timeout=10):
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def prom_text(text, names):
    # Sum each wanted metric over all label sets.
    found = {}
    for line in text.splitlines():
        m = PROM_LINE.match(line)
        if m and m.group(1) in names:
            try:
                found[m.group(1)] = found.get(m.group(1), 0.0) + float(m.group(3))
            except ValueError:
                pass
    return found


def snapshot(kind, base_url, api_key):
    """Counters before or after one request, or None."""
    if kind in (None, "none"):
        return None
    names = VLLM if kind == "vllm" else LLAMACPP
    try:
        found = prom_text(get_text(server_root(base_url) + "/metrics", api_key), set(names.values()))
        snap = {k: found.get(v) for k, v in names.items()}
    except Exception as e:  # noqa: BLE001 — adapter failure is a warning
        warn(f"{kind}-metrics", f"{kind} /metrics unreadable ({type(e).__name__}: {e}); engine fields are null")
        snap = {k: None for k in names}
    if kind == "llamacpp":
        try:
            slots = get_json(server_root(base_url) + "/slots", api_key)
            snap["slots_busy"] = sum(1 for s in slots if s.get("is_processing"))
        except Exception as e:  # noqa: BLE001
            warn("llamacpp-slots", f"llama.cpp /slots unreadable ({type(e).__name__}); slots_busy is null")
            snap["slots_busy"] = None
    return snap


def engine_fields(kind, before, after, timings=None):
    """Per-row engine data: counter deltas plus load at send. Always marked shared."""
    if kind in (None, "none"):
        return None
    before, after = before or {}, after or {}
    out = {"adapter": kind, "shared": True, "running_at_send": before.get("running")}
    for key in ("prefix_cache_queries", "prefix_cache_hits", "prompt_tokens", "tokens_predicted"):
        if key in before or key in after:
            a, b = before.get(key), after.get(key)
            out[key] = round(b - a, 3) if a is not None and b is not None else None
    if kind == "llamacpp":
        out["slots_busy_at_send"] = before.get("slots_busy")
        out["timings"] = timings
    return out


def reported_context(kind, base_url, api_key, model, models):
    """(context, source): /v1/models max_model_len for the model, else llama.cpp /props n_ctx, else (None, None)."""
    for m in models or []:
        if m.get("id") == model and m.get("max_model_len"):
            return m["max_model_len"], "/v1/models max_model_len"
    if kind == "llamacpp":
        try:
            props = get_json(server_root(base_url) + "/props", api_key)
            n_ctx = props.get("n_ctx") or (props.get("default_generation_settings") or {}).get("n_ctx")
            if n_ctx:
                return n_ctx, "/props n_ctx"
        except Exception as e:  # noqa: BLE001
            warn("llamacpp-props", f"llama.cpp /props unreadable ({type(e).__name__}); context is asserted")
    return None, None


def prom_get(url, path, params):
    return get_json(url.rstrip("/") + path + "?" + urllib.parse.urlencode(params), timeout=30)


def power_series(power, start, end):
    """[(unix_s, watts)] for the power query over [start, end], summed across series, or None."""
    if not power or power.get("adapter") in (None, "none"):
        return None
    step = power.get("step_s", 15)
    try:
        res = prom_get(power["url"], "/api/v1/query_range",
                       {"query": power["query"], "start": f"{start - step:.3f}", "end": f"{end + step:.3f}", "step": step})
        total = {}
        for series in res["data"]["result"]:
            for t, v in series["values"]:
                total[float(t)] = total.get(float(t), 0.0) + float(v)
        return sorted(total.items()) or None
    except Exception as e:  # noqa: BLE001
        warn("power", f"Prometheus power query failed ({type(e).__name__}: {e}); energy is null")
        return None


def integrate(points, t0, t1):
    """Trapezoid energy in J over [t0, t1] with linear interpolation at the edges, or None if not covered."""
    if not points or t1 <= t0 or points[0][0] > t0 or points[-1][0] < t1:
        return None

    def at(t):
        for (ta, va), (tb, vb) in zip(points, points[1:]):
            if ta <= t <= tb:
                return va if tb == ta else va + (vb - va) * (t - ta) / (tb - ta)
        return points[-1][1]

    knots = [(t0, at(t0))] + [p for p in points if t0 < p[0] < t1] + [(t1, at(t1))]
    return sum((tb - ta) * (va + vb) / 2 for (ta, va), (tb, vb) in zip(knots, knots[1:]))


def energy_counter(power, start, end):
    """Cross-check: increase of the energy counter query over the run, in J, or None."""
    query = (power or {}).get("energy_query")
    if not query:
        return None
    try:
        # increase() needs two scrapes in the window, so short runs widen it to 4 steps (coarse).
        window = max(int(end - start), 4 * int(power.get("step_s", 15)))
        res = prom_get(power["url"], "/api/v1/query", {"query": query.replace("{range}", f"{window}s"),
                                                      "time": f"{end:.3f}"})
        values = [float(r["value"][1]) for r in res["data"]["result"]]
        return sum(values) * power.get("energy_scale", 1.0) if values else None
    except Exception as e:  # noqa: BLE001
        warn("energy", f"Prometheus energy counter query failed ({type(e).__name__}: {e})")
        return None
