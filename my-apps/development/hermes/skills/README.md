# Skill recovery inventory

The seed restores missing library copies before importing the native snapshot.
Existing library and registry copies retain local edits. Pinned skills reinstall when their source SHA changes.
The snapshot records identifiers, not immutable content or secrets.
See [the operator guide](../../../../docs/domains/ai-gpu/hermes.md#skill-recovery) for fallback and login recovery.

## Shared desktop + Hermes skills (`home` repo)

Shared skills used across Mac, CachyOS, and K8s Hermes live in `mitchross/home` under `.agents/skills/` (cloned to `/opt/data/workspace/home/.agents/skills` by `seed.sh` and refreshed hourly by `cron/home-pull.py`).
K8s Hermes reads them read-only through `skills.external_dirs` in `config/config.yaml`, and `home-pull.py` symlinks them into `/opt/data/home/.agents/skills` (for pod `codex` and `agy`) and `/opt/data/.claude/skills/` (for pod `claude -p`).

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
- `software-development/hermes-agent-skill-authoring`
- `software-development/radar-local-alerts`
- `web/blocked-page-recovery`
