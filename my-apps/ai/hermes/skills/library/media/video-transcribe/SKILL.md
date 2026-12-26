---
name: video-transcribe
description: Use when asked to transcribe a video link or file.
---

# Video transcribe (manual, in chat)

Mitch wants transcription only on demand in a Hermes chat. Never set up watchers, cron jobs or background auto-transcription for it.

Flow: MeTube downloads the link (yt-dlp lives there, not in Hermes) -> Hermes pulls the audio file over HTTP -> ffmpeg -> Whisper (OpenVINO Model Server on the gen12 iGPU), called directly -> Hermes writes the transcript and summarizes.

| Piece | Address (in-cluster) |
|---|---|
| MeTube API | `http://metube.metube.svc.cluster.local:8081` (LAN UI `https://metube.vanillax.me`) |
| Downloaded files | `$M/download/<filename>` (also on the NAS at `\\192.168.10.133\k8s\media-inbox\metube`) |
| Whisper | `http://whisper.whisper.svc.cluster.local:8000/v3`, model `whisper-large-v3-turbo`, no key |

Apps: `my-apps/media/metube`, `my-apps/ai/whisper` in talos-argocd-proxmox. If one isn't running (`kubectl get pods -n metube`, `-n whisper`), or a chunk comes back with an error, stop and reply: "Sorry, Whisper is down" (or MeTube), with the pod status. No fallback: never use YouTube captions or any other transcript source.

**Several videos:** queue them all in MeTube at once (one `/add` per id). Then hand each long transcript to a `codex` or `local` subagent with Mitch's setup in the context, asking for timestamped points plus an "idea | already have it? | worth adopting?" table. This keeps 100k+ characters of transcript out of the Opus main chat.

## 1. Get an audio file
**Link:** queue audio only, poll, then download it into the scratch dir.
```bash
M=http://metube.metube.svc.cluster.local:8081
curl -s $M/add -H 'Content-Type: application/json' \
  -d '{"url":"<URL>","download_type":"audio","format":"mp3","quality":"best"}'   # expect {"status": "ok"}
# poll every ~10 s: entry in .done whose url matches; status finished -> .filename, error -> .msg
curl -s $M/history
W=/opt/data/cache/scratch/yt-<video-id>; mkdir -p $W; curl -sf -o "$W/in.mp3" "$M/download/$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$FILENAME")"
```
**File** Mitch attached or a path in the pod: use it directly as the input.

## 2. Transcribe
```bash
ffmpeg -nostdin -loglevel error -i "<input>" -vn -ac 1 -ar 16000 -c:a libmp3lame -b:a 48k \
  -f segment -segment_time 600 -reset_timestamps 1 "$W/chunk%04d.mp3"
for c in "$W"/chunk*.mp3; do
  curl --fail-with-body --silent --show-error --max-time 600 \
    http://whisper.whisper.svc.cluster.local:8000/v3/audio/transcriptions \
    -F model=whisper-large-v3-turbo -F file=@"$c" \
    -F response_format=verbose_json -F 'timestamp_granularities[]=segment' \
    -o "$c.json" || exit 1
done
```
Load every chunk's JSON before you build the transcript. If any chunk has an `error` key, empty `text` or no `segments`, stop and say Whisper is down (see above).

Chunk N's segment times start at N×600 s; build `[hh:mm:ss] text` lines in Python. Speed: about 5x realtime. Run long jobs with `background=true, notify=true`.

## 3. Deliver
- **Mitch's own recordings** (meetings, voice notes, files he attached): write the transcript to `/opt/data/workspace/transcripts/<title>.md` and hand it over with `MEDIA:`. Lead with a short summary that cites timestamps.
- **Someone else's published video** (YouTube creators, talks): keep the raw transcript in the scratch dir as working material. Hand over a detailed timestamped summary instead of the creator's full word-for-word text, and say that in one line.
- **"Transcribe this, then do what it shows"** (a how-to video): the transcript is the input to the real task. Read it fully, then check the claims against the live system and the official docs, because videos lag releases and show the presenter's models, not Mitch's. Build the setup with Mitch's own providers and models (see the `hermes-agent` skill's `references/model-routing.md` for Hermes setups).
- **"Transcribe this, then research / price / compare it"** (a build or product video): 
  1. Pull the video's own numbers out first (prices, per-unit vs total, benchmarks, with timestamps). Brief subagents with them.
  2. In the answer, show a reconciliation row: video figure -> scaled to Mitch's ask (e.g. 2 cards -> 4 cards) -> today's price. Only then add the extras the video skipped (PSU, host, boards). Say plainly where the video still holds. Why: bare ranges that don't line up with the video's headline number read as "you didn't watch it".
  3. Answer Mitch's stated goal (e.g. "bigger models and more KV cache"), framed as "what each option unlocks". If he says forks, drivers or hackiness don't matter, list them as setup notes, never as reasons not to buy.
  4. Lead with a one-line verdict, then one cost table and a numbered pick. Keep the agents' raw evidence out of the reply.
  5. For hardware builds, follow the `homelab-hardware-planning` skill for live host facts, deal-scout prices and simulation.
  6. Copy the video's key figures, with timestamps, into the thread's running notes file. The scratch transcript is pruned after 24 h idle, and later turns will need the figures again.

- **"Watch this, you'll get an idea" in the middle of a task** (the video illustrates what he wants from in-flight work): treat it as a requirements source for that task, not a summary request. Map each idea to Mitch's actual hardware or app with a vendor spec check (does his box have that slot/port/feature?) and a live occupancy check (`talosctl get pcidevices` on bare-metal nodes: a WLAN slot the spec lists as present already holds a Wi-Fi card, so a slot-based idea means swapping it out), answer with one table: idea (timestamp) | fits his setup? | payoff, plus a short skip list with reasons (things that failed in the video). Then feed the ideas that fit into the running child as a follow-up (see `claude-code` "Steer a running `-p` child") instead of only describing them.

- **"Transcribe this, then tell me what I can use across my repos"** (a tooling or workflow video):
  1. Inventory before you recommend. List what Hermes already has (`ls /opt/data/skills/*/`) and each repo's agent files (`AGENTS.md`, `.agents/skills`, `.claude/commands`). Repos live on GitHub `mitchross` and on Gitea `gitea.vanillax.me/vanillax` (mobichan-ng and news-reader), so check both before you say a repo doesn't exist.
  2. Clone the projects the video names into scratch, and read the real skill files, not only the video's description of them.
  3. Answer with one table: idea | repo | payoff. Then list what to skip and why, and end with one next step.
  4. When Mitch asks to install them, follow the `hermes-agent` skill's `references/skill-packs.md`.

## Model-fit question from a video
When Mitch asks "can it fit / run on my X" after a model video, answer from live state, not the video's headline numbers:
1. Check free memory, not capacity: `kubectl top node <gpu-node>`, `nvidia-smi --query-gpu=memory.used,memory.free`, and `/sys/class/drm/card*/device/mem_info_vram_used|total` for AMD. Subtract the running model's footprint.
2. Check who already holds the GPU: a pod requesting `amd.com/gpu: 1` / `nvidia.com/gpu: 1` claims it exclusively in Kubernetes, so a second model needs sharing or a swap, not just free VRAM.
3. Check engine support state before recommending: `gh pr view <n> --repo ggml-org/llama.cpp` (draft/open = not in stock llama.cpp), and vendor docs for AMD/ROCm/Vulkan support. Treat "unvalidated" cards as unproven, and a model's absence from the video's build steps as AMD-unproven until a repo issue shows it running.
4. Use the quant table from the primary source (model card / engine README), not the video's summary, and separate benchmark scores on full-size weights from untested community quants.

## Pitfalls
- Never trust the attached `@url:` extract for a video: it can be truncated, show "Video unavailable", or be an auto-dubbed transcript with wrong names (QEN, Dori). Whisper the audio and cite timestamps from that.
- Reuse a working Whisper run script for a follow-up video in the same session instead of rewriting it: copy it and substitute only the video ID.
- An `@url:` reference with a "no content extracted" warning still holds a valid link. Run the MeTube flow on it anyway.

- YouTube `HTTP 429` / "Sign in to confirm you're not a bot" in MeTube's `msg` means the home IP is rate-limited (TubeSync shares it and was paused for this). PO tokens alone don't fix it; it needs cookies.txt or a wait. Say so; other sites work. Mitch's VPN shares the home exit IP; once he turned the VPN off, the block cleared right away (2026-11-01). Ask him to try that first.
- OVMS (the Whisper server) accepts only mp3 and wav. Always convert with ffmpeg first.
- Call Whisper directly at its own Service, with no key. The LiteLLM route is gone, and Hermes strips LiteLLM's key from its terminal (that caused the 401s on 2026-11-17).
- Whisper only runs on gen12 (iGPU), which is about 90% reserved. If the pod is Pending (FailedScheduling, Insufficient memory), requests return `{"error":...}` instead of text. Report it with the pod events; don't retry in a loop.
- Leave files on the NAS alone; they are Mitch's.
- Open WebUI voice still uses its own CPU Whisper (browser webm mic input).