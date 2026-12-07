# transcriber (retired)

The background auto-transcriber was removed. Transcribe on demand in a Hermes chat instead: send a link or a file, and Hermes downloads it through MeTube and sends the audio straight to Whisper at `http://whisper.whisper.svc.cluster.local:8000/v3/audio/transcriptions`, model `whisper-large-v3-turbo` (`my-apps/ai/whisper`).

This folder only keeps the namespace so Argo CD prunes the old resources. Delete it in a follow-up PR.
