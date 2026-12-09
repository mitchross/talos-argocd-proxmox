# Skill recovery inventory

The seed restores missing library copies before importing the native snapshot.
Existing library and registry copies retain local edits. Pinned skills reinstall when their source SHA changes.
The snapshot records identifiers, not immutable content or secrets.
See [the operator guide](../../../../docs/domains/ai-gpu/hermes.md#skill-recovery) for fallback and login recovery.

## Native snapshot

6 active registry entries have no external pin (including `antigravity-cli` for `agy`).

| Category | Snapshot names |
|---|---|
| autonomous-ai-agents | `antigravity-cli`, `opencode` |
| media | `gif-search`, `songsee` |
| research | `llm-wiki` |
| software-development | `inspecting-hermes-desktop-dom` |

## Commit-pinned skills

`external-skills.txt` keeps the 35 active commit-pinned external skills (unused permanently-disabled pins were pruned).
The seed skips snapshot entries whose names are also installed by a pin.

| Source | Pinned entries | Installed names |
|---|---|---|
| DietrichGebert/ponytail | 6 | `ponytail`, `ponytail-audit`, `ponytail-debt`, `ponytail-gain`, `ponytail-help`, `ponytail-review` |
| ayghri/i-have-adhd | 1 | `i-have-adhd` |
| backnotprop/pstack | 7 | `bro`, `interrogate`, `no-comments`, `principle-prove-it-works`, `reflect`, `swarm`, `unslop` |
| cloudflare/security-audit-skill | 1 | `security-audit` |
| expo/skills | 6 | `expo-router`, `expo-native-ui`, `expo-data-fetching`, `expo-dev-client`, `expo-animation`, `expo-module` |
| mattpocock/skills | 8 | `code-review`, `diagnosing-bugs`, `implement`, `pr`, `research`, `tdd`, `to-tickets`, `wayfinder` |
| pbakaus/impeccable | 1 | `impeccable` |
| shadcn-ui/ui | 1 | `shadcn` |
| vercel-labs/agent-skills | 4 | `react-best-practices`, `react-native-skills`, `composition-patterns`, `web-design-guidelines` |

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
