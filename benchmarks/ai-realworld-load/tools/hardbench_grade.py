#!/usr/bin/env python3
"""hardbench grading: prompt assembly, reply extraction, the temp-dir test runner and the offline selftest. Stdlib only.

Model-written code runs here. A temp dir, a scrubbed env, rlimits, its own process group and a timeout keep honest
mistakes contained; they are not a security boundary. Grade somewhere disposable (`run --no-grade`, then `grade`).
"""
import fnmatch, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent / "workloads" / "hardbench"
TASKS = SUITE / "tasks"
CATEGORIES = {"repo", "race", "logs", "k8s", "code"}
KINDS = {"files", "answer"}
FOOTERS = {
    "files": ("## Reply format\n\n"
              "For every file you change, write a line `### FILE: <path>` (the path relative to the project root) and "
              "then ONE fenced code block holding the complete new contents of that file. No diffs, no ellipses, no "
              "partial files. Files you do not list stay exactly as shown. Only change files the task allows. Hidden "
              "tests run with `python3 -m unittest discover` from the project root.\n"),
    "answer": ("## Reply format\n\n"
               "Explain briefly if you like, then end your reply with exactly one final line of the form\n"
               "`ANSWER: <value>`\nusing the value format the task asks for. Nothing may follow that line.\n"),
}
WHY = ("ok", "format", "path", "tests", "timeout", "answer")
FILE_HEADER = re.compile(r"^#{2,4}\s*FILE:\s*(.+?)\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
ANSWER = re.compile(r"^answer:\s*(.*)$", re.I)
SAFE_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"}


def load_task(task_dir):
    task_dir = Path(task_dir)
    task = json.loads((task_dir / "task.json").read_text())
    task["_dir"] = task_dir
    return task


def all_tasks(ids=None):
    tasks = [load_task(d) for d in sorted(TASKS.iterdir()) if (d / "task.json").exists()]
    if ids:
        known = {t["id"] for t in tasks}
        missing = [i for i in ids if i not in known]
        if missing:
            raise SystemExit(f"unknown task(s): {', '.join(missing)}")
        tasks = [t for t in tasks if t["id"] in ids]
    return tasks


def prompt(task):
    # Same bytes for every arm: prompt.md, then each context file, then the fixed footer for the kind.
    d = task["_dir"]
    parts = [(d / "prompt.md").read_text().rstrip("\n") + "\n"]
    for rel in task["context"]:
        body = (d / "context" / rel).read_text()
        fence = "````" if "```" in body else "```"
        parts.append(f"### FILE: {rel}\n{fence}\n{body.rstrip(chr(10))}\n{fence}\n")
    parts.append(FOOTERS[task["kind"]])
    return "\n".join(parts)


def suite_sha256():
    # Every byte under tasks/ plus the footers; any edit changes the hash.
    h = hashlib.sha256()
    for path in sorted(p for p in TASKS.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(path.relative_to(TASKS).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    h.update(json.dumps(FOOTERS, sort_keys=True).encode())
    return h.hexdigest()


def grader_sha256():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def extract_files(content):
    """{path: text} from `### FILE:` headers each followed by one fenced block; None when there is no such pair."""
    lines, files, i = (content or "").splitlines(), {}, 0
    while i < len(lines):
        m = FILE_HEADER.match(lines[i].strip())
        i += 1
        if not m:
            continue
        path = m.group(1).strip().strip("`*'\"").strip()
        while i < len(lines) and not lines[i].strip():
            i += 1
        f = FENCE.match(lines[i]) if i < len(lines) else None
        if not f:
            continue
        marker, body, i = f.group(1), [], i + 1
        while i < len(lines) and lines[i].strip() != marker:
            body.append(lines[i])
            i += 1
        if i >= len(lines):
            return None  # unclosed fence: a cut-off reply
        i += 1
        files[path] = "\n".join(body) + "\n"
    return files or None


def extract_answer(content):
    # The last non-empty line must be `ANSWER: <value>`; returns the normalised value or None.
    lines = [l for l in (content or "").splitlines() if l.strip()]
    if not lines:
        return None
    m = ANSWER.match(lines[-1].strip().strip("*`").strip())
    return m.group(1).strip().strip("*`").strip().lower() if m else None


def bad_path(path, writable):
    # Why a model path may not be written, or None.
    if not path or path.startswith(("/", "~")) or "\\" in path or ":" in path:
        return f"{path!r} is not a relative posix path"
    parts = PurePosixPath(path).parts
    if any(p in ("..", ".", "") for p in parts) or path != PurePosixPath(path).as_posix():
        return f"{path!r} is not normalised"
    for pattern in writable:
        want = PurePosixPath(pattern).parts
        if len(want) == len(parts) and all(fnmatch.fnmatchcase(p, w) for p, w in zip(parts, want)):
            return None
    return f"{path!r} is outside writable {writable}"


def _limits(cpu):
    def apply():
        import resource
        for name, value in (("RLIMIT_CPU", cpu), ("RLIMIT_AS", 2 << 30), ("RLIMIT_FSIZE", 64 << 20),
                            ("RLIMIT_NOFILE", 256), ("RLIMIT_CORE", 0)):
            try:
                resource.setrlimit(getattr(resource, name), (value, value))
            except (ValueError, OSError, AttributeError):
                pass
    return apply


def run_tests(tree, timeout):
    """(exit code or None on timeout, output) of `python3 -m unittest discover` in tree."""
    env = dict(SAFE_ENV, HOME=str(tree), TMPDIR=str(tree))
    proc = subprocess.Popen([sys.executable, "-m", "unittest", "discover"], cwd=tree, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                            preexec_fn=_limits(int(timeout) + 5))
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        out, _ = proc.communicate()
        return None, out.decode("utf-8", "replace")


def row(ok, why, output=""):
    return {"pass": ok, "why": why, "output": (output or "")[-300:]}


def grade(task, content, timeout=None):
    """Grade one reply's content (never reasoning) -> {pass, why, output}."""
    if task["kind"] == "answer":
        value = extract_answer(content)
        if value is None:
            return row(False, "format", "no final `ANSWER:` line")
        want = [a.strip().lower() for a in task["answer"]]
        return row(value in want, "ok" if value in want else "answer", f"got {value!r}")
    files = extract_files(content)
    if not files:
        return row(False, "format", "no `### FILE:` header followed by a closed code block")
    for path in files:
        why = bad_path(path, task["writable"])
        if why:
            return row(False, "path", why)
    d = task["_dir"]
    with tempfile.TemporaryDirectory(prefix="hardbench-") as tmp:
        tree = Path(tmp) / "work"
        shutil.copytree(d / "context", tree)
        for path, text in files.items():
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_text(text)
        shutil.copytree(d / "hidden", tree, dirs_exist_ok=True)
        code, out = run_tests(tree, timeout or task["timeout_s"])
    if code is None:
        return row(False, "timeout", out)
    ran = RAN.findall(out)
    if code == 0 and ran and int(ran[-1]) == task["tests"]:
        return row(True, "ok", out)
    if code == 0:
        out += f"\nexpected Ran {task['tests']} tests, got {ran[-1] if ran else 'none'}"
    return row(False, "tests", out)


def reply_from_files(files):
    return "\n".join(f"### FILE: {p}\n```python\n{t.rstrip(chr(10))}\n```\n" for p, t in files.items())


def selftest(task):
    """List of problems for one task (empty = ok), using the same extraction path as a model reply."""
    d, problems = task["_dir"], []
    need = {"id", "version", "category", "kind", "context", "tests", "timeout_s"}
    missing = need - set(task)
    if missing:
        return [f"task.json missing {sorted(missing)}"]
    if task["id"] != d.name or task["category"] not in CATEGORIES or task["kind"] not in KINDS:
        problems.append("id must match the folder; category and kind must be known")
    if task["kind"] == "files" and not task.get("writable"):
        problems.append("files task without writable")
    if task["kind"] == "answer" and not task.get("answer"):
        problems.append("answer task without answer")
    for rel in task["context"]:
        if not (d / "context" / rel).is_file():
            problems.append(f"context file {rel} missing")
    wrong = sorted((d / "wrong").glob("*.md"))
    if not (d / "prompt.md").is_file() or not (d / "reference.md").is_file() or not wrong:
        problems.append("prompt.md, reference.md and at least one wrong/*.md are required")
    if problems:
        return problems
    text = prompt(task)
    low = text.lower()
    for h in sorted((d / "hidden").rglob("*")) if (d / "hidden").exists() else []:
        if h.is_file() and h.read_text().strip() and h.read_text().strip() in text:
            problems.append(f"prompt contains hidden/{h.relative_to(d / 'hidden')}")
    for a in task.get("answer", []):
        if f"answer: {a.lower()}" in low:
            problems.append("prompt contains the answer line")
    if task["kind"] == "files" and not (d / "hidden").exists():
        problems.append("files task without hidden/")
    reference = (d / "reference.md").read_text()
    runs = 10 if task["category"] == "race" else 3
    results = [grade(task, reference) for _ in range(runs)]
    if not results[0]["pass"]:
        problems.append(f"reference fails: {results[0]['why']}: {results[0]['output'][-200:]}")
    if len({(r["pass"], r["why"]) for r in results}) != 1:
        problems.append(f"reference is flaky over {runs} runs: {[r['why'] for r in results]}")
    for w in wrong:
        r = grade(task, w.read_text())
        if r["pass"] or r["why"] not in ("tests", "answer"):
            problems.append(f"wrong/{w.name} must fail on tests or answer, got pass={r['pass']} why={r['why']}")
    negatives = {"empty reply": "", "no code block": "I would change the loader so it reads the env first.",
                 "reference cut at 60%": reference[: int(len(reference) * 0.6)]}
    if task["kind"] == "files":
        ref_files = extract_files(reference) or {}
        first = next(iter(ref_files), "x.py")
        unchanged = {p: (d / "context" / p).read_text() for p in task["context"] if not bad_path(p, task["writable"])}
        negatives.update({
            "unchanged context": reply_from_files(unchanged) if unchanged else "### FILE: nothing.py\n```\n```\n",
            "../ path": reply_from_files({"../escape.py": "print(1)\n"}),
            "outside writable": reply_from_files({"test_zz_extra.py": "import unittest\n"}),
            "infinite loop": reply_from_files(dict(ref_files, **{first: "while True:\n    pass\n" + ref_files.get(first, "")})),
        })
    for name, content in negatives.items():
        r = grade(task, content, timeout=min(task["timeout_s"], 5))
        if r["pass"]:
            problems.append(f"negative '{name}' passed")
    return problems
