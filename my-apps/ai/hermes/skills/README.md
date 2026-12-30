# Skill recovery inventory

The seed restores missing library copies before importing the native snapshot.
Existing library and registry copies retain local edits. Pinned skills reinstall when their source SHA changes.
The snapshot records identifiers, not immutable content or secrets.
See [the operator guide](../../../../docs/domains/ai-gpu/hermes.md#skill-recovery) for fallback and login recovery.

## Hourly library sync

At minute 17, `skill-sync` compares each skill with `origin/main` and its last shared copy in `/opt/data/.skill-sync`.
The job uses a temporary clone. It leaves the working checkout untouched.

- Git-only edits reach the volume on the next run.
- Live edits open or update one public PR per skill. Gitleaks must pass before each push.
- Compatible edits from both sides use a three-way merge. The merged proposal stays off the volume until approval and merge.
- After merge, the job checks for later live edits before it installs the approved files.
- Overlaps, deletions, closed PRs and scanner failures appear in `/opt/data/.skill-sync/alerts` and the daily digest.

On first run, different copies and existing live-only skills have no shared history.
Review them once. For a tracked skill, record both reviewed fingerprints in `skills/initial-sync.json` through a PR.
Use `fingerprint(snapshot(absolute_skill_directory))` from `cron/skill-sync.py` for each copy.
The fingerprint covers paths, contents and executable flags. A change on either side blocks installation.
On a match, the job saves the original under `/opt/data/.skill-sync/backups/` before installing Git files.
Once a baseline exists, the job ignores the entry. Remove used entries during routine cleanup.
For live-only skills, review the files before adding them to the library.
For a closed PR, align both copies before making another edit.

New skills can publish automatically after the first inventory.
Keep private material outside the skill tree. Secret scanning cannot detect all private information.
The job always skips archives and shared Home skills. It skips bundled, Hub and pinned skills unless the library explicitly tracks them.
It rejects links, hidden files, unsupported formats and files over 1 MB. Python bytecode caches stay local.

## Shared desktop + Hermes skills (`home` repo)

Shared skills used across Mac, CachyOS, and K8s Hermes live in `mitchross/home` under `.agents/skills/` (cloned to `/opt/data/workspace/home/.agents/skills` by `seed.sh` and refreshed hourly by `cron/home-pull.py`).
K8s Hermes reads them read-only through `skills.external_dirs` in `config/config.yaml`, and `home-pull.py` symlinks them into `/opt/data/home/.agents/skills` (for pod `codex` and `agy`) and `/opt/data/.claude/skills/` (for pod `claude -p`).

Hermes prefers local copies over external skills outside the Home checkout.
After a successful pull, `home-pull.py` moves matching local folders to `/opt/data/.skill-sync/home-overrides/<id>/<category>/<name>`.
Each backup keeps the whole folder, including local edits. Busy skills wait for the next pull.
The seed and library sync skip shared names. Keep `homelab-ops` and `hermes-change-placement` local.
To restore a saved folder, first retire its shared name. Check for a newer local copy before moving it back.

## Native snapshot

6 active official Hermes Hub entries stay in `skills/snapshot.json` (including `antigravity-cli` for `agy`).

| Category | Snapshot names |
|---|---|
| autonomous-ai-agents | `antigravity-cli`, `opencode` |
| media | `gif-search`, `songsee` |
| research | `llm-wiki` |
| software-development | `inspecting-hermes-desktop-dom` |

## Commit-pinned cluster skills

`external-skills.txt` is reserved for cluster-only GitHub skill pins (currently empty because shared skills moved to `home/.agents/skills/`).
The seed skips snapshot entries whose names are also installed by a pin.

## Library additions

The library contains 31 skill directories, including archived copies.
These 17 additions supplement the existing authored library. The six edited bundled skills include their supporting files.
`notion` is preserved here rather than dropped: its old registry entry cannot import after upstream split it into `notion-apps` and `notion-cli`.
Archived copies stay under `.archive` rather than being reactivated.

- `.archive/homelab-network-access`
- `.archive/node-hardware-triage`
- `.archive/public-traffic-analysis`
- `autonomous-ai-agents/claude-code`
- `autonomous-ai-agents/codex`
- `autonomous-ai-agents/hermes-agent`
- `media/video-transcribe`
- `productivity/airtable`
- `productivity/docx`
- `productivity/notion`
- `productivity/powerpoint`
- `productivity/xlsx`
- `software-development/dogfood`
- `software-development/github`
- `software-ai/hermes-agent-skill-authoring`
- `software-development/radar-local-alerts`
- `web/blocked-page-recovery`
