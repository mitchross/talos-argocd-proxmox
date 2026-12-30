# Read-only lab checks

Run from the repository root with Python 3. Keep prompt files and responses outside Git.
None of these tools changes routing, deploys workloads or writes to the memory bank.

## Compare Hermes recall budgets

Use the trusted internal Hindsight endpoint. Each question sends two requests containing the question to that server.
Use one representative question per line. Do not use raw conversations.

```sh
python3 benchmarks/lab/recall.py "$HINDSIGHT_URL/v1/default/banks/hermes/memories/recall" < "$QUESTIONS"
```

The reference uses the Hermes mid budget, three memory types and 4096 tokens.
The trial uses low. Pass `--candidate mid` to measure variation between identical requests.
Order alternates. The script prints only timings and counts.
It exits unsuccessfully if the trial median exceeds two seconds or any question shares fewer than nine of its first ten IDs.
Sparse responses need manual review. Overlap measures stability. Check usefulness separately against known answers.

For each run, compare the server's `[phases]` timing lines with client latency.
Look for time spent in retrieval, ranking and waiting for a free slot.
Other clients share the bank. Avoid attributing all bank traffic to Hermes.

## Replay Helm edits

Use a full Git checkout. Generate a single batch of 50 tasks from a pinned point on main.

```sh
python3 benchmarks/lab/helm_replay.py > "$PROMPT"
python3 benchmarks/lab/helm_replay.py --grade "$REPLY"
```

Give each model the same prompt in a fresh session with tools and memory disabled.
Save only its JSON object as the reply. Never run generated commands.
The prompt includes the old version line, chart and requested target. The grader compares the line with the merged result.
Missing answers count as misses. Use matching `--ref` and `--limit` options for a different sample.

This tests a mechanical edit a script can also do. It cannot establish coding ability, safe upgrades or deployment readiness.
Use separate held-out tasks with behavior tests before changing agent routing.

## Preview Rustpit gate isolation

The gate forwards to Rustpit on TCP 8080. Check that dependency and cluster DNS against recent Hubble observations.
Use the Cilium pods on all nodes to cover replicas and rescheduling.

```bash
(
set -eo pipefail
for pod in $(kubectl -n kube-system get pods -l k8s-app=cilium -o name); do
  kubectl -n kube-system exec "$pod" -c cilium-agent -- hubble observe --from-namespace rustpit --from-label app.kubernetes.io/name=rustpit-gate --last 1000 -o json
done | python3 benchmarks/lab/gate_flows.py
)
```

Discard the output if the command fails. Counts are observed events. Multiple events may belong to one connection.
Inspect every review row, including unknown identities and drops. An empty sample fails.
The node buffers cover a limited window. Repeat during ordinary traffic, startup and maintenance.
This comparison cannot prove other connections are impossible. The [shared policy](../../docs/domains/networking/policy.md) still permits cluster traffic.
Keep enforcement separate until a representative sample and service tests support the change.

## Tests

```sh
python3 -m unittest discover -s benchmarks/lab
```
