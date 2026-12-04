#!/usr/bin/env python3
"""Daily health check of Inkling 2 Mini on vLLM, plus an hourly upstream watch (script-only).

Prints only what changed and comments the same text on the tracking issue. Empty output = nothing new.
The first run saves a baseline and prints nothing. --dry-run (or INKLING_WATCH_DRY_RUN=1) never comments
but still saves state, so run it with a scratch HERMES_HOME.
Remove this job when Inkling runs on a stock vLLM release here; until then the upstream half tracks that release.
"""
import fcntl, json, os, re, subprocess, sys, time, urllib.error, urllib.request

HOME = os.environ.get("HERMES_HOME", "/opt/data")
STATE = os.path.join(HOME, "state", "inkling-watch.json")
ISSUE_REPO, ISSUE = "mitchross/talos-argocd-proxmox", 4099
VLLM = os.environ.get("INKLING_WATCH_VLLM", "http://vllm-service.vllm.svc.cluster.local:8080")
FIX_SHA = "8c102bebd5bc6c19640be3931721be7c49a8d4b5"  # vllm-project/vllm#69165, Inkling support
MIN_TAG = (0, 34, 0)  # older tags predate the fix, so never compare them
ISSUE_69156 = 69156
CLUB = "noonghunna/club-3090"
CLUB_COMPOSE = "models/inkling-2-mini/vllm-inkling/compose/dual/nvfp4-mxfp8/dspark.yml"
CLUB_ENGINE = "scripts/lib/profiles/engines/vllm-inkling.yml"
CLUB_MODEL = "scripts/lib/profiles/models/inkling-2-mini.yml"
RECIPE = "https://recipes.vllm.ai/thinkingmachines/Inkling-2-Mini.json"
HF = "https://huggingface.co/api/models/thinkingmachines/Inkling-2-Mini"
AMPERE = re.compile(r"ampere|a100|a10g?\b|a30\b|a40\b|a6000|rtx.?30[5-9]0|3090|sm_?8[06]\b", re.I)
EXPECT_CTX = 262144
NEEDLE = "VIOLET-4817"
RETEST_S = 23 * 3600  # daily, with slack for the 60-minute schedule drifting
MAX_DEFER = 6
SPEED_DELTA = 0.15
FAILS_BEFORE_REPORT = 3
RETRY_S = 30


def sh(*cmd, timeout=90):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True).stdout


def gh_api(path, jq=None):
    out = sh("gh", "api", path, *(["--jq", jq] if jq else []))
    return out.strip() if jq else json.loads(out)


def gh_raw(repo, path):
    return sh("gh", "api", f"repos/{repo}/contents/{path}", "-H", "Accept: application/vnd.github.raw")


def http(url, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def image_published(tag):
    """True on 200, False on 404; anything else raises so a Docker Hub blip keeps the old answer."""
    try:
        with urllib.request.urlopen(f"https://hub.docker.com/v2/repositories/vllm/vllm-openai/tags/{tag}", timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def version(tag):
    m = re.match(r"v(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(int(x) for x in m.groups()) if m else None


# ---------- upstream ----------

def vllm_tags(old):
    """Tags are immutable: compare each new tag once, then keep the first pre-release and release that have the fix."""
    checked = dict(old.get("checked", {}))
    tags = json.loads(gh_api("repos/vllm-project/vllm/tags?per_page=50", "[.[].name]"))
    for tag in tags:
        v = version(tag)
        if not v or v < MIN_TAG or tag in checked:
            continue
        status = gh_api(f"repos/vllm-project/vllm/compare/{tag}...{FIX_SHA}", ".status")
        checked[tag] = status in ("behind", "identical")
    first = {}
    for kind, pre in (("pre", True), ("release", False)):
        hits = [t for t, has in checked.items() if has and bool(re.search(r"rc|dev", t)) == pre]
        first[kind] = min(hits, key=lambda t: (version(t), t)) if hits else None
    images = dict(old.get("images", {}))
    rel = first["release"]
    if rel and not images.get(rel):
        images[rel] = image_published(rel)
    return {"checked": checked, "first": first, "images": images}


def issue_69156():
    i = gh_api(f"repos/vllm-project/vllm/issues/{ISSUE_69156}")
    return {"state": i["state"], "reason": i.get("state_reason"), "labels": sorted(l["name"] for l in i["labels"]),
            "url": i["html_url"]}


def club():
    compose, engine, model = gh_raw(CLUB, CLUB_COMPOSE), gh_raw(CLUB, CLUB_ENGINE), gh_raw(CLUB, CLUB_MODEL)

    def grab(pat, text):
        m = re.search(pat, text, re.M)
        return m.group(1).strip() if m else "missing"
    return {"image": grab(r"^\s*image:.*?(sha256:[0-9a-f]{64})", compose),
            "status": grab(r"^#\s*Status:\s*(.+)$", compose),
            "stability": grab(r"^stability:\s*(.+)$", engine),
            "spec": grab(r"^\s*spec:\s*(.+)$", engine),
            "upstream_merged_in_version": grab(r"^\s*upstream_merged_in_version:\s*(.+)$", engine),
            "hf_revision": grab(r"^\s*revision:\s*([0-9a-f]{40})", model)}


def recipe():
    r = json.loads(http(RECIPE))
    paras = [" ".join(p.split()) for p in re.split(r"\n\s*\n", r.get("guide", ""))]
    return {"min_vllm": (r.get("model") or {}).get("min_vllm_version"),
            "install_note": (((r.get("model") or {}).get("install") or {}).get("pip") or {}).get("note"),
            "nightly": next((p for p in paras if "nightly" in p.lower()), None),
            "ampere": next((p for p in paras if "ampere" in p.lower()), None),
            "hardware": dict(sorted((r.get("meta") or {}).get("hardware", {}).items()))}


def hf_sha():
    return json.loads(http(HF))["sha"]


SOURCES = {"vllm": vllm_tags, "issue": issue_69156, "club": club, "recipe": recipe, "hf": hf_sha}


def collect(old):
    """One failing source keeps its old value, so a blip is not reported as a change."""
    now, errors = {}, {}
    for name, fn in SOURCES.items():
        try:
            now[name] = fn(old.get(name) or {}) if name == "vllm" else fn()
        except Exception as e:
            now[name] = old.get(name)
            errors[name] = f"{type(e).__name__}: {getattr(e, 'stderr', '') or e}"[:200]
    return now, errors


def upstream_lines(old, now):
    lines = []
    ov, nv = old.get("vllm") or {}, now.get("vllm") or {}
    of, nf = ov.get("first") or {}, nv.get("first") or {}
    if nf.get("pre") and not of.get("pre") and not nf.get("release"):
        lines.append(f"- vLLM pre-release **{nf['pre']}** contains the Inkling commit `{FIX_SHA[:8]}`.")
    rel = nf.get("release")
    img = (nv.get("images") or {}).get(rel)
    if rel and not of.get("release"):
        lines.append(f"- vLLM release **{rel}** contains the Inkling commit `{FIX_SHA[:8]}`. "
                     f"Image `vllm/vllm-openai:{rel}`: {'published' if img else 'not published yet'}.")
    elif rel and img and not (ov.get("images") or {}).get(rel):
        lines.append(f"- Image `vllm/vllm-openai:{rel}` (first release with the Inkling commit) is now published.")
    oi, ni = old.get("issue"), now.get("issue")
    if ni and oi and ni != oi:
        lines.append(f"- vllm#{ISSUE_69156} (Inkling on Ampere/Ada): {oi['state']} -> **{ni['state']}**"
                     f"{' (' + ni['reason'] + ')' if ni.get('reason') else ''}, labels {', '.join(ni['labels'])}. {ni['url']}")
    oc, nc = old.get("club") or {}, now.get("club") or {}
    for k, v in nc.items():
        if oc and oc.get(k) != v:
            lines.append(f"- club-3090 Inkling `{k}`: `{oc.get(k)}` -> `{v}`")
    orc, nrc = old.get("recipe") or {}, now.get("recipe") or {}
    if orc and nrc:
        for k in ("min_vllm", "install_note", "nightly", "ampere"):
            if orc.get(k) != nrc.get(k):
                lines.append(f"- vLLM recipe `{k}` now: {nrc.get(k)!r}")
        added = sorted(set(nrc["hardware"]) - set(orc.get("hardware", {})))
        amp = [h for h in added if AMPERE.search(h)]
        if amp:
            lines.append(f"- **vLLM recipe lists Ampere hardware: {', '.join(amp)}.** {RECIPE}")
        if nrc["hardware"] != orc.get("hardware"):
            lines.append(f"- vLLM recipe hardware: {', '.join(f'{k}={v}' for k, v in nrc['hardware'].items())}")
    if old.get("hf") and now.get("hf") and old["hf"] != now["hf"]:
        lines.append(f"- Hugging Face Inkling-2-Mini revision: `{old['hf'][:12]}` -> `{now['hf'][:12]}`")
    return lines


def error_lines(old, errors):
    """Report a source only after FAILS_BEFORE_REPORT runs in a row fail, and only once per streak."""
    counts, lines = {}, []
    for name in SOURCES:
        if name in errors:
            counts[name] = (old.get("fails") or {}).get(name, 0) + 1
            if counts[name] == FAILS_BEFORE_REPORT:
                lines.append(f"- Watch source `{name}` failed {FAILS_BEFORE_REPORT} runs in a row: {errors[name]}")
    return counts, lines


# ---------- live smoke test ----------

def chat(model, messages, timeout=180, **extra):
    body = {"model": model, "messages": messages, "max_tokens": 2048, **extra}
    return json.loads(http(f"{VLLM}/v1/chat/completions", body, timeout))


def stream_chat(model, messages, timeout=300, **extra):
    """Streamed chat: returns content, reasoning, finish, usage, ttft and decode seconds."""
    body = {"model": model, "messages": messages, "max_tokens": 2048, "stream": True,
            "stream_options": {"include_usage": True}, **extra}
    req = urllib.request.Request(f"{VLLM}/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    out = {"content": "", "reasoning": "", "finish": None, "usage": {}, "chunks": 0}
    t0 = time.monotonic()
    first = last = None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            ev = json.loads(line[5:])
            out["usage"] = ev.get("usage") or out["usage"]
            for c in ev.get("choices") or []:
                d = c.get("delta") or {}
                piece = (d.get("content") or "") + (d.get("reasoning") or d.get("reasoning_content") or "")
                out["content"] += d.get("content") or ""
                out["reasoning"] += d.get("reasoning") or d.get("reasoning_content") or ""
                if piece:
                    out["chunks"] += 1
                    last = time.monotonic()
                    first = first or last
                out["finish"] = c.get("finish_reason") or out["finish"]
    out["ttft"] = (first or time.monotonic()) - t0
    out["decode_s"] = (last - first) if first and last else 0.0
    return out


def loop_note(finish):
    return " (hit max_tokens: possible reasoning loop)" if finish == "length" else ""


def is_inkling(entry):
    # Qwen4 is also served as inkling-2-mini, so trust the checkpoint path (root) when vLLM reports it.
    return "inkling" in (entry.get("root") or entry["id"]).lower()


def t_identity(entry, ver):
    ok = is_inkling(entry) and entry.get("max_model_len") == EXPECT_CTX
    return {"ok": ok, "detail": f"`{entry['id']}`, max_model_len {entry.get('max_model_len')}, vLLM {ver}"}


def t_chat(model):
    r = chat(model, [{"role": "user", "content": "What is 19 + 23? Answer with just the number."}])
    c = r["choices"][0]
    msg, fin = c["message"], c.get("finish_reason")
    content, reasoning = msg.get("content") or "", msg.get("reasoning") or msg.get("reasoning_content") or ""
    ok = bool(re.fullmatch(r"\D*\b42\b\D*", content.strip()))  # the only number is 42, so 142 fails
    ok = ok and bool(reasoning) and "<think" not in content and fin == "stop"
    return {"ok": ok, "detail": f"content {content.strip()[:40]!r}, reasoning {len(reasoning)} chars, "
                                f"finish {fin}{loop_note(fin)}"}


def t_tool(model):
    tool = {"type": "function", "function": {
        "name": "get_weather", "description": "Get the current weather for a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
    r = chat(model, [{"role": "user", "content": "What is the weather in Paris right now? Use the tool."}],
             tools=[tool], tool_choice="auto")
    c = r["choices"][0]
    calls, fin = c["message"].get("tool_calls") or [], c.get("finish_reason")
    try:
        args = json.loads(calls[0]["function"]["arguments"])
        ok = calls[0]["function"]["name"] == "get_weather" and "paris" in str(args.get("city", "")).lower()
        ok = ok and fin != "length"
        detail = f"{calls[0]['function']['name']}({json.dumps(args)})"
    except Exception as e:
        ok, detail = False, f"no valid tool call ({type(e).__name__})"
    return {"ok": ok, "detail": f"{detail}, finish {fin}{loop_note(fin)}"}


def t_speed(model):
    s = stream_chat(model, [{"role": "user", "content": "Write about 300 words on the history of the bicycle."}],
                    timeout=180, chat_template_kwargs={"reasoning_effort": "low"})
    toks = (s["usage"] or {}).get("completion_tokens") or s["chunks"]
    tps = round(toks / s["decode_s"], 1) if s["decode_s"] > 0 else 0.0
    ok = toks > 0 and tps > 0  # decode speed is valid even if it hit max_tokens; the loop note flags that
    return {"ok": ok, "tps": tps, "detail": f"{tps} tok/s over {toks} tokens, TTFT {s['ttft']:.2f} s, "
                                            f"finish {s['finish']}{loop_note(s['finish'])}"}


def needle_prompt(lines=1050):
    """About 27K tokens of filler (measured on Inkling's tokenizer) with the code in the middle."""
    body = [f"Ledger line {i}: aisle {i % 41} holds {i * 7 % 97} crates of part {i * 13 % 1009}, checked by shift {i % 3}."
            for i in range(lines)]
    body.insert(lines // 2, f"Important: the secret access code is {NEEDLE}. Remember it.")
    return "\n".join(body) + "\n\nWhat is the secret access code in the text above? Reply with the code only."


def t_needle(model):
    s = stream_chat(model, [{"role": "user", "content": needle_prompt()}], timeout=300)
    pt = (s["usage"] or {}).get("prompt_tokens")
    ok = NEEDLE in s["content"] and s["finish"] == "stop"
    return {"ok": ok, "detail": f"{pt} prompt tokens, prefill {s['ttft']:.1f} s, found {NEEDLE in s['content']}, "
                                f"finish {s['finish']}{loop_note(s['finish'])}"}


def run_smoke(entry, ver):
    results = {"identity": t_identity(entry, ver)}
    for name, fn in (("chat", t_chat), ("tool call", t_tool), ("decode speed", t_speed), ("needle 32K", t_needle)):
        for attempt in (1, 2):  # one retry, so a single 503 or timeout is not reported as a failure
            try:
                results[name] = fn(entry["id"])
                break
            except Exception as e:
                results[name] = {"ok": False, "detail": f"error {type(e).__name__}: {str(e)[:150]}"}
                if attempt == 1:
                    time.sleep(RETRY_S)
    return results


def pod_identity():
    try:
        pods = json.loads(sh("kubectl", "-n", "vllm", "get", "pods", "-l", "app=vllm-server", "-o", "json",
                             timeout=30))["items"]
        pod = next(p for p in pods if p["status"].get("phase") == "Running")
        return pod["status"]["containerStatuses"][0]["imageID"].split("@")[-1], pod["status"].get("startTime")
    except Exception:
        return "unknown", None


def busy():
    """Running plus waiting requests from /metrics, 0 when metrics are unreadable."""
    try:
        text = http(f"{VLLM}/metrics", timeout=15)
    except Exception:
        return 0
    return sum(float(m) for m in re.findall(r"^vllm:num_requests_(?:running|waiting)\{[^}]*\}\s+([0-9.e+]+)", text, re.M))


def failed(k, v):
    return v == "unknown" or (v is None and k in ("version", "image"))  # older state saved a missing version as None


def fill(key, known):
    """Replace a key's failed lookups with values from known that did not fail."""
    def pick(k, v):
        if not failed(k, v):
            return v
        return known[k] if not failed(k, known.get(k, "unknown")) else "unknown"
    return {k: pick(k, v) for k, v in key.items()}


def same_identity(a, b):
    """Same deployment unless a field both sides looked up successfully differs."""
    return bool(a and b) and all(a.get(k) == b.get(k) or failed(k, a.get(k)) or failed(k, b.get(k))
                                 for k in ("id", "root", "version", "image"))


def live(old, now_ts):
    """Returns (new live state, lines to post)."""
    st = dict(old)
    try:
        data = json.loads(http(f"{VLLM}/v1/models", timeout=15))["data"]
    except Exception:
        return st, []  # vLLM down or restarting: keep state, say nothing
    entry = next((m for m in data if is_inkling(m)), None)
    if not entry:
        lines = []
        if st.get("served"):
            lines.append(f"- Inkling is no longer served by vLLM (now: {', '.join(m['id'] for m in data) or 'nothing'}).")
        st["served"] = None
        return st, lines
    st["served"] = entry["id"]
    try:
        ver = json.loads(http(f"{VLLM}/version", timeout=15)).get("version") or "unknown"
    except Exception:
        ver = "unknown"
    image, started = pod_identity()
    prev = st.get("tested_key") or {}
    lookup_failed = "unknown" in (ver, image)
    raw = {"id": entry["id"], "root": entry.get("root"), "version": ver, "image": image}
    key = fill(raw, prev) if same_identity(raw, prev) else raw  # never borrow a field across a real change
    ver, image = key["version"], key["image"]
    due = now_ts - st.get("tested_at", 0) >= RETEST_S
    if not due and same_identity(key, prev):
        st.update(tested_key=fill(prev, key))  # a recovered lookup fills the gap silently
        if st.get("posted_key"):
            st["posted_key"] = fill(st["posted_key"], key)
        return st, []
    if (lookup_failed or busy() > 0) and st.get("defers", 0) < MAX_DEFER:
        st["defers"] = st.get("defers", 0) + 1
        return st, []
    results = run_smoke(entry, ver)
    flips = [n for n, r in results.items() if n in (st.get("results") or {}) and st["results"][n]["ok"] != r["ok"]]
    old_tps = st.get("posted_tps")
    tps = results["decode speed"].get("tps")
    speed_moved = bool(old_tps and tps and abs(tps - old_tps) / old_tps > SPEED_DELTA)
    st.update(served=entry["id"], tested_key=key, tested_at=now_ts, defers=0, results=results)
    new_identity = not same_identity(key, st.get("posted_key"))
    if not new_identity:
        st["posted_key"] = fill(st["posted_key"], key)
    why = (["new model or revision"] if new_identity else []) + \
          ([f"pass/fail changed: {', '.join(flips)}"] if flips else []) + \
          ([f"decode speed {old_tps} -> {tps} tok/s"] if speed_moved else [])
    if not why:
        return st, []
    st.update(posted_key=key if new_identity else st["posted_key"], posted_tps=tps)
    rows = "\n".join(f"| {n} | {'pass' if r['ok'] else '**FAIL**'} | {r['detail']} |" for n, r in results.items())
    missing = [k for k in ("version", "image") if key[k] == "unknown"]
    head = (f"**Inkling live smoke** ({'; '.join(why)}): `{entry['id']}` from `{entry.get('root')}`, vLLM {ver}, "
            f"image `{image[:19]}…`, pod started {started}"
            + (f" (lookup failed: {', '.join(missing)}; filled in silently when it recovers)" if missing else ""))
    return st, [head, "", "| Check | Result | Detail |", "|---|---|---|", rows]


# ---------- main ----------

def save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE)


def main():
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    lock = open(STATE + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return  # the previous run is still testing; the next hour picks up
    try:
        with open(STATE) as f:
            old = json.load(f)
    except Exception:
        old = None
    first = old is None
    old = old or {}
    now, errors = collect(old)
    counts, err = error_lines(old, errors)
    now["fails"] = counts
    lines = [] if first else upstream_lines(old, now) + err
    now["live"], live_lines = live(old.get("live") or {}, time.time())
    if first:  # the baseline run stays quiet and counts its smoke result as already posted
        live_lines = []
        if now["live"].get("tested_key"):
            now["live"].update(posted_key=now["live"]["tested_key"],
                               posted_tps=now["live"]["results"]["decode speed"].get("tps"))
    new = "\n".join(lines + ([""] if lines and live_lines else []) + live_lines)
    body = "\n\n".join(p for p in (old.get("pending"), new) if p)
    if not body:
        save(now)
        return
    body = body if body.startswith("**Inkling watch**") else "**Inkling watch**\n" + body
    if new:  # a pending retry alone stays quiet; stdout only carries new observations
        print("**Inkling watch**\n" + new)
    if "--dry-run" in sys.argv or os.environ.get("INKLING_WATCH_DRY_RUN") == "1":
        now["pending"] = old.get("pending")  # a test run never drops unsent text
    else:
        try:
            r = subprocess.run(["gh", "issue", "comment", str(ISSUE), "-R", ISSUE_REPO, "--body", body],
                               capture_output=True, text=True, timeout=60)
            gh_err = (r.stderr.strip() or f"exit {r.returncode}") if r.returncode else None
        except Exception as e:
            gh_err = f"{type(e).__name__}: {e}"
        if gh_err:  # observations are saved; the unsent text goes out with the next run
            now["pending"] = body[-20000:]
            if new:
                print(f"\n(comment on #{ISSUE} failed, will retry next run: {gh_err[:200]})")
    save(now)


if __name__ == "__main__":
    main()
