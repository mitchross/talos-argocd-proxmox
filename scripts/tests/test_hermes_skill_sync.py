"""Exercise the real Git and filesystem paths with a local remote and stub GitHub."""
import importlib.util
import json
from pathlib import Path
import tempfile

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "my-apps/ai/hermes/cron/skill-sync.py"
spec = importlib.util.spec_from_file_location("skill_sync", SCRIPT)
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
KEY = Path("devops/example")
ORIGINAL = "one\ntwo\nthree\nfour\nfive\n"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for key, val in dict(HOME=tmp_path, STATE=tmp_path / "state", SCANNER="/bin/true",
                         BUNDLED=tmp_path / "bundled", REMOTE=tmp_path / "remote").items():
        monkeypatch.setattr(s, key, val)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")
    s.STATE.mkdir()
    (tmp_path / "workspace/home/.agents/skills").mkdir(parents=True)
    put(tmp_path / "skills/.hub/lock.json", '{"installed":{"third-party":{}}}')
    put(tmp_path / "skills/.bundled_manifest", "bundled:abc")
    live = tmp_path / "skills" / KEY
    repo = tmp_path / "workspace/talos-argocd-proxmox"
    main = repo / s.LIB / KEY
    put(main / "SKILL.md", ORIGINAL)
    put(repo / s.APP / "skills/snapshot.json", '{"skills":[]}')
    put(repo / s.APP / "scripts/external-skills.txt", "")
    s.run(tmp_path, "git", "init", "--bare", "-b", "main", s.REMOTE)
    s.run(repo, "git", "init", "-b", "main")
    s.run(repo, "git", "remote", "add", "origin", s.REMOTE)

    def commit():
        s.run(repo, "git", "add", ".")
        s.run(repo, "git", "commit", "-m", "fixture")
        s.run(repo, "git", "push", "origin", "main")
        return s.run(repo, "git", "rev-parse", "HEAD")

    commit()
    calls = []
    run = s.run

    def fake(cwd, *args):
        if args[0] == "gh":
            assert args[2] == "create"
            calls.append(args)
            return "PR"
        return run(cwd, *args)

    monkeypatch.setattr(s, "run", fake)

    def sync():
        with tempfile.TemporaryDirectory() as d:
            return s.sync(Path(d))

    return live, main, repo, commit, calls, sync


def test_shared_name_skips_even_tracked_skills(env):
    live, _, _, _, calls, sync = env
    put(s.HOME / "workspace/home/.agents/skills/example/SKILL.md", "shared")
    assert sync() == []
    assert not live.exists()
    put(live / "SKILL.md", "private edits")
    put(live.parent / "homelab-ops/SKILL.md", "operational")
    put(s.HOME / "workspace/home/.agents/skills/homelab-ops/SKILL.md", "duplicate")
    assert sync() == []
    assert (live.parent / "homelab-ops/SKILL.md").read_text() == "operational"
    assert not calls


def test_round_trip(env, monkeypatch):
    live, main, repo, commit, calls, sync = env
    assert sync() == []
    assert (live / "SKILL.md").read_text() == ORIGINAL
    put(main / "scripts/test.py", "pass")
    commit()
    assert sync() == []
    assert (live / "scripts/test.py").read_text() == "pass"
    put(live / "SKILL.md", ORIGINAL.replace("one", "live"))
    put(main / "SKILL.md", ORIGINAL.replace("five", "git"))
    commit()
    put(repo / "unrelated", "dirty checkout")
    assert sync() == []
    assert len(calls) == 1
    branch = calls[0][calls[0].index("--head") + 1]

    def remote(*args):
        return s.run(s.REMOTE, "git", *args)

    assert remote("show", f"{branch}:{s.LIB / KEY}/SKILL.md") == "live\ntwo\nthree\nfour\ngit"
    assert remote("diff", "--name-only", "main", branch) == str(s.LIB / KEY / "SKILL.md")
    tip = remote("rev-parse", branch)
    monkeypatch.setattr(s, "pr", lambda *_: dict(state="OPEN", headRefOid=tip))
    assert sync() == []
    assert remote("rev-parse", branch) == tip
    put(live / "references/note.md", "new")
    assert sync() == []
    assert len(calls) == 1
    assert remote("rev-parse", branch) != tip
    put(main / "SKILL.md", "reviewed")
    put(main / "references/note.md", "new")
    merged = commit()
    monkeypatch.setattr(s, "pr", lambda *_: dict(state="MERGED", mergeCommit=dict(oid=merged)))
    assert sync() == []
    assert (live / "SKILL.md").read_text() == "reviewed"
    assert sync() == []
    assert (repo / "unrelated").read_text() == "dirty checkout"


def test_conflict_and_deletion(env):
    live, main, _, commit, calls, sync = env
    assert not sync()
    put(live / "SKILL.md", "local")
    put(main / "SKILL.md", "remote")
    commit()
    assert "overlapping" in sync()[0]
    assert (live / "SKILL.md").read_text() == "local"
    (main / "SKILL.md").unlink()
    commit()
    assert "deletion" in sync()[0]
    assert not calls


def test_new_skills_and_scanner_failure(env, monkeypatch):
    live, _, _, _, calls, sync = env
    put(live / "SKILL.md", "unknown history")
    assert "baseline" in sync()[0]
    put(live / "SKILL.md", ORIGINAL)
    assert not sync()
    for name in ("bundled", "third-party", "homelab-ops"):
        put(live.parent / name / "SKILL.md", "ignore")
    new = live.parent / "new"
    put(new / "SKILL.md", "example")
    (new / "linked.md").symlink_to(live / "SKILL.md")
    assert "linked" in sync()[0]
    (new / "linked.md").unlink()
    monkeypatch.setattr(s, "SCANNER", "/bin/false")
    assert "Gitleaks" in sync()[0]
    assert not s.run(s.REMOTE, "git", "branch", "--list", "hermes/*")
    monkeypatch.setattr(s, "SCANNER", "/bin/true")
    assert not sync()
    assert len(calls) == 1


def test_later_live_edits_survive_review(env, monkeypatch):
    live, main, _, commit, calls, sync = env
    assert not sync()
    put(live / "SKILL.md", "first edit")
    assert not sync()
    put(live / "SKILL.md", "second edit")
    put(main / "SKILL.md", "first edit")
    merged = commit()
    monkeypatch.setattr(s, "pr", lambda *_: dict(state="MERGED", mergeCommit=dict(oid=merged)))
    assert not sync()
    assert len(calls) == 2
    assert (live / "SKILL.md").read_text() == "second edit"
    monkeypatch.setattr(s, "pr", lambda *_: dict(state="CLOSED"))
    assert "closed" in sync()[0]
    assert len(calls) == 2


def test_existing_untracked_skill_stays_private(env):
    live, _, _, _, calls, sync = env
    put(live.parent / "old/SKILL.md", "private")
    assert "baseline" in sync()[0]
    assert "baseline" in sync()[0]
    assert not calls


def test_initial_sync_requires_both_reviewed_copies(env):
    live, main, repo, commit, calls, sync = env
    put(live / "SKILL.md", "old")
    original = s.snapshot(live)
    pair = {"live": s.fingerprint(original), "main": s.fingerprint(s.snapshot(main))}
    put(repo / s.APP / "skills/initial-sync.json", json.dumps({str(KEY): pair}))
    commit()
    put(live / "SKILL.md", "later edit")
    assert "stale" in sync()[0]
    assert (live / "SKILL.md").read_text() == "later edit"
    put(live / "SKILL.md", "old")
    put(main / "SKILL.md", "changed upstream")
    commit()
    assert "stale" in sync()[0]
    backup = s.STATE / "backups" / f"{KEY}.json"
    assert not backup.exists()
    put(main / "SKILL.md", ORIGINAL)
    commit()
    assert not sync()
    assert json.loads(backup.read_text()) == original
    assert s.snapshot(live) == s.snapshot(main)
    assert not calls
    put(live / "SKILL.md", "old")
    assert not sync()
    assert len(calls) == 1
    assert (live / "SKILL.md").read_text() == "old"


def test_initial_sync_resumes_without_overwriting_new_edits(env):
    live, main, repo, commit, _, sync = env
    for name in ("SKILL.md", "reference.md"):
        put(live / name, "old")
    put(main / "reference.md", "new")
    original = s.snapshot(live)
    pair = {"live": s.fingerprint(original), "main": s.fingerprint(s.snapshot(main))}
    put(repo / s.APP / "skills/initial-sync.json", json.dumps({str(KEY): pair}))
    commit()
    backup = s.STATE / "backups" / f"{KEY}.json"
    put(backup, json.dumps(original))
    put(live / "SKILL.md", ORIGINAL)
    put(live / "reference.md", "later edit")
    assert "changed" in sync()[0]
    assert (live / "reference.md").read_text() == "later edit"
    put(live / "reference.md", "old")
    assert not sync()
    assert s.snapshot(live) == s.snapshot(main)
    assert json.loads(backup.read_text()) == original
