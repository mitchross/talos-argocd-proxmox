# NemoChonk LiberShift on one RTX 3090

**Off by default.** This test takes Muse offline for the entire trial. The two models share one NVIDIA card.
The [component](kustomization.yaml) disconnects the shared Service and binds llama-server to pod loopback.
Only a port-forward reaches the test API. Leave Pi's normal profile, Bifrost and the RX 6800 workload alone.

The [manifest](manifest-patch.yaml) pins the [LiberShift IQ3_XXS checkpoint and its F16 projector](https://huggingface.co/akumaburn/NemoChonk-Nano-95B-A7B-Preview-LiberShift-MACaQ-GGUF/tree/1f56a96c4caba38002c86ded0f91630c2a6a3110).
LiberShift edits refusal behavior. Measure task quality separately. Use Muse's upstream llama.cpp CUDA build
with no extra adapter or speculative decoding. The CPU runs the experts and projector. The GPU handles the remaining
layers and Q8_0 KV. The 2,048 MiB host prompt cache is separate from KV. All memory settings are trial budgets.

## Before switching

1. Record a direct Muse baseline with the same checkout, images, prompts, low reasoning effort and power cap.
   Save the exact starting picker revision. Schedule downtime and drain clients.
2. Check `kubectl describe node -l gpu-worker=true` and `kubectl top pods -A --containers`. After releasing Muse,
   allow 4 requested CPUs and 40 GiB of schedulable RAM with headroom for the 48 GiB limit and other workloads.
   Skip the trial if the worker is tight. The non-preempting priority class lets the pod wait for capacity.
3. Confirm at least 44,322,240,288 **additional** bytes plus working space on **each** of the NAS and local NVMe.
   Keep the Muse files for rollback. Check the pinned file sizes and SHA-256 values against the
   [revision metadata](https://huggingface.co/api/models/akumaburn/NemoChonk-Nano-95B-A7B-Preview-LiberShift-MACaQ-GGUF/revision/1f56a96c4caba38002c86ded0f91630c2a6a3110?blobs=true).
4. In a separate PR, select only `models/nemochonk-libershift-llamacpp` in the [picker](../../kustomization.yaml).
   Render with `kustomize build my-apps/ai/vllm --enable-helm`. Let Argo CD run the download and cache-sync jobs.
   Check both jobs, pod events and startup logs for the projector, CPU experts, CUDA placement, one slot and 65,536 tokens.

## Check the model directly

```sh
kubectl -n vllm port-forward deployment/llamacpp-server 18080:8000
```

From another terminal, check `curl -fsS http://127.0.0.1:18080/v1/models`. Point a temporary Pi profile at
`http://127.0.0.1:18080/v1` with model `nemochonk-nano-95b-libershift-iq3-xxs` and image input enabled.
Use a disposable checkout. Keep the request body and server logs for each failure so the direct API and Pi can be compared.

- Send a real screenshot as a tool result with a unique code visible only in its pixels. Require a typed tool call
  with that code, a file path and an integer line number. Validate the arguments, apply the edit and run the project test.
- Resume the same conversation, switch to a different screenshot in another session, then return to the first.
  Check both codes and log reused versus reprocessed tokens. Measure cold and resumed first-token latency,
  time to a passing patch, peak host RAM and VRAM, and pod restarts. Reject leaks, repeated full prefill or a wrong edit.
- Count template, tool, image and output tokens together. Leave room for up to 16,384 output tokens.
  Test retrieval near the beginning, middle and end of a long input. Record actual usage and check for truncation.
  Try 131,072 then 262,144 only in later PRs after the previous size passes with memory headroom.
  Repeat the same checks at each step. Report the largest successful request separately from the configured limit.

## Restore Muse

Stop on scheduling, memory, load, vision, tool or cache failure. At failure or completion, revert the activation PR
through Git and let Argo CD restore the original picker and Service selector. Check ready endpoints on `vllm-service`,
the Muse ID at `/v1/models` and a screenshot tool turn before resuming traffic.
