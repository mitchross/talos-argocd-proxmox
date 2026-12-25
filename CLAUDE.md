# CLAUDE.md

@AGENTS.md

Cross-cutting rules for this repo. Nested `CLAUDE.md` files hold directory-specific rules.

## Project Overview

GitOps Kubernetes cluster on **Talos OS**. ArgoCD manages its own configuration and discovers applications from the directory structure.

**AI/LLM Backend**: **vLLM** is the default GPU inference architecture; never Ollama.
**Active model:** `models/muse-int4-dflash-llamacpp` (`llama-server` CUDA `b13681`) serves Muse Glimmer 1.5 30B INT4 with AtomicChat LoRA, DFlash 2 and CPU vision on **one RTX 3090** (`--ctx-size 262144 --parallel 3 --kv-unified`, 200 W cap), the only NVIDIA card in the cluster.
The uncommented `models/` line in `my-apps/ai/vllm/kustomization.yaml` is the model that runs now; `models/muse-glimmer-15-unbound` and `models/tech2wild-qwen4-35b-a3b-w4a16` need two 3090s, so they cannot run on this hardware; the one-card rollback is `models/muse-atomic-q4-llamacpp`. Strata is parked at 0. Nothing falls back to the cloud: when the server is busy or down, requests wait or fail.

- API model: `muse-glimmer-1.5-30b-uncensored`. Apps call `http://vllm-service.vllm.svc.cluster.local:8080/v1` with no key.
  `--alias muse-glimmer-1.5-30b-uncensored` keeps `/v1/models` reporting `id: "muse-glimmer-1.5-30b-uncensored"`; single-model `llama-server` still accepts legacy names (`qwen4-35b-a3b*`, `inkling-2-mini*`, `qwen3.8-27b*`) on `/v1/chat/completions`.
  LiteLLM is archived (`my-apps/ai/_archive/litellm`). `scripts/validate-llm-direct.py` rejects a gateway URL in app config.
  Bifrost (`my-apps/ai/bifrost/`) runs alongside `vllm-service` at `https://bifrost.vanillax.me` and `http://bifrost.bifrost.svc.cluster.local:8080/v1` as an AI and MCP gateway trial before clients repoint.
  Both `llama.vanillax.me` and `vllm.vanillax.me` route to the service.

GPU workloads use whole-card allocations (`Recreate`, time-slicing disabled),
with the existing 200 W per-card limit. The GPU node has one RTX 3090
and one RX 6800; the active model takes the 3090, and NVIDIA workloads cannot use the RX 6800. Runtime, flags, staging and rollback:
`my-apps/ai/vllm/README.md`; app wiring: `docs/domains/ai-gpu/model-catalog.md`.

## Core Architecture Pattern: GitOps Self-Management

```
Manual Bootstrap → ArgoCD → Root App → ApplicationSets → Auto-discovered Apps
```

1. **Bootstrap once**: Apply ArgoCD manifests manually via `scripts/bootstrap-argocd.sh`
2. **Root app triggers**: Points ArgoCD to scan `infrastructure/controllers/argocd/apps/`
3. **ApplicationSets discover**: Four ApplicationSets scan for directories and auto-create Applications
4. **Everything else is automatic**: Add directory + `kustomization.yaml` = deployed app

**Critical Understanding**: Directory = Application
```
my-apps/ai/comfyui/                  → ArgoCD Application "my-apps-comfyui"
infrastructure/storage/longhorn/     → ArgoCD Application "longhorn"
monitoring/metrics/prometheus-stack/ → ArgoCD Application "monitoring-prometheus-stack"
```

Directories named `_archive/` are excluded from discovery — retired apps, kopiur backups kept.

## Sync Wave Architecture

Root sync waves order entrypoints; ApplicationSet children reconcile independently.
See `docs/domains/argocd/argocd.md` for the dependency boundary:

| Wave | Component | Purpose |
|------|-----------|---------|
| **0** | Foundation | Cilium (CNI), ArgoCD, 1Password Connect, External Secrets, AppProjects |
| **1** | Core controllers | cert-manager, Longhorn, VolumeSnapshot Controller |
| **2** | kopiur operator | Kopia-native backup operator (8 CRDs + controller + webhook), rendered from the OCI chart `oci://ghcr.io/home-operations/charts/kopiur`. Serves the volume populator for restore-before-bind. |
| **3** | kopiur config | kopiur `ClusterRepository cluster-kopia` + `ClusterExternalSecret` cred fanout + `VolumeSnapshotClass longhorn-snapclass` |
| **4** | Infrastructure AppSet + custom entrypoints | Explicit path list plus KEDA and Temporal Worker Controller standalone Apps |
| **4** | Database AppSet | Auto-syncs `infrastructure/database/*/*` (Redis + shared DB support); fully automated since the CNPG retirement (2026-08-13) |
| **5** | Monitoring AppSet | Discovers `monitoring/*/*` (`metrics/`, `logs/`, `tracing/`); generated apps reconcile independently |
| **6** | OTEL + observability overlays + My-Apps AppSet | Optional telemetry alongside `my-apps/*/*`; no telemetry health gate before workload discovery |

**Backend-down safety** (kopiur, replacing the retired `wait-for-rustfs` MAP): a backup against an unreachable repo errors — the Snapshot Job fails and retries, nothing garbage is written. A **restore against an unreachable repo leaves the PVC `Pending`**: kopiur raises the backend error *before* the `onMissingSnapshot` decision, so an outage can never bind an empty volume. This preserves the exact guarantee the MAP gave VolSync, with no admission policy. (Source-verified: `crates/controller/src/restore/mod.rs` `resolve_snapshot`; a brand-new PVC with a *reachable* repo but no snapshot still binds empty and backs up forward — `onMissingSnapshot: Continue` = deploy-or-restore.)

**Databases** are plain Postgres Deployments inside the owning app's directory
(reference: `my-apps/development/gitea/postgres-19/`), backed up by kopiur on the
daily tier (6h for data you can't re-create) with restore-before-bind — no operator or manual sync gates.
CNPG is retired (see "Removed on purpose"); the Database AppSet row above covers `infrastructure/database/*/*`.

**AppProjects** are intentionally permissive for this single-operator homelab.
They provide UI grouping and policy intent, not multi-tenant security. Tighten
`destinations` and `clusterResourceWhitelist` before allowing untrusted authors
or external automation to write application manifests.

## Secret Management Flow

```
1Password Vault (homelab-prod) → 1Password Connect API → ClusterSecretStore → ExternalSecret → K8s Secret → Pod
```

**Never commit secrets to Git**. Always use ExternalSecret resources pointing to 1Password.

## Comment Style

Write a comment only for a mechanism the YAML does not show, or a gotcha that caused an incident or would silently break things.
Keep it to one line, two at most. Release notes, forensics and rationale go in the commit or PR; procedures go in `docs/`.
Older files carry a heavier comment density; do not match it. Examples: `.claude/rules/comments.md`.

## Critical Rules

### DO:
- Use directory structure for application discovery (no manual Application resources)
- Name Service ports for HTTPRoute compatibility (`name: http`) — **fails silently without this**
- Use Gateway API (not Ingress) — this cluster uses Gateway API exclusively
- On **external** HTTPRoutes: add `labels: external-dns: "true"`, annotation `external-dns.alpha.kubernetes.io/target: vanillax.me`, and `sectionName: https` on the parentRef — **all three are required or DNS/routing silently fails**
- Keep repo-owned multi-line shell, SQL, Python, and JavaScript programs out of Kubernetes YAML and Helm values. Store them under the owning Application's `scripts/`, package them with a hash-suffixed Kustomize `configMapGenerator`, mount the ConfigMap read-only, and execute the file by path so a fresh clone has every deployment step.
- Direct argv commands, probes, and single-purpose one-line checks may stay inline. Migrations, reconciliation logic, loops, heredocs, and other maintainable programs may not.
- Store secrets in 1Password, reference via ExternalSecret
- Add backups to a normal application PVC with **kopiur**: label the namespace `kopiur.home-operations.com/repo: cluster-kopia`, add a per-PVC stub (`SnapshotPolicy`+`SnapshotSchedule`+`Restore` in `kopiur/<pvc>.yaml`) with the **mover `securityContext` set to the data owner uid:gid**, pull in the `../../common/kopiur-backup` component, and point the PVC `dataSourceRef` at `<pvc>-restore`. See `.claude/commands/add-backup.md` and `docs/domains/storage/kopiur-backup-architecture.md`.
- When marking a PVC `backup-exempt: "true"`, pair it with the fully-qualified reason annotation `storage.vanillax.dev/backup-exempt-reason`. There is **no runtime admission gate anymore** (pvc-plumber is gone) — the kopiur backup-coverage CI check hard-fails on unbacked PVCs, missing/unqualified exemption reasons, and missing mover `securityContext`
- Use a supported `longhorn*` StorageClass for CSI snapshot backups; bulk read-mostly data goes on `truenas-nfs` with a kopiur `copyMethod: Direct` policy instead. Which disk holds what: `docs/domains/storage/disk-map.md`
- Size PVCs to actual use plus headroom — Longhorn books the full request, and oversized volumes filled the backup-clone disk and hung backups
- Use NFS CSI driver (`csi: driver: nfs.csi.k8s.io`) for static NFS PVs — **legacy `nfs:` silently ignores mountOptions**
- Add new infrastructure component paths to `infrastructure/controllers/argocd/apps/appsets/infrastructure-appset.yaml` explicitly (not glob-discovered)
- Move app folders and change the ApplicationSet paths that match them in **separate PRs** (add new paths → move → drop old paths). One commit doing both let the monitoring AppSet delete its apps with their PVCs (2026-09-28). See `docs/domains/argocd/entrypoints.md`
- List ALL YAML files in each directory's `kustomization.yaml` under `resources:` — **unlisted files are never deployed**
- Add ArgoCD hook annotations to all Kubernetes Jobs — `argocd.argoproj.io/hook: Sync` + `argocd.argoproj.io/hook-delete-policy: BeforeHookCreation`. K8s Jobs are immutable after creation; without these, image tag bumps from Renovate cause "field is immutable" sync failures. For standalone Jobs, add annotations directly. For Helm-rendered Jobs, use Kustomize patches targeting `kind: Job`. Never use `Replace=true,Force=true` sync-options on Jobs (duplicate Job execution, [#24005](https://github.com/argoproj/argo-cd/issues/24005)).
- Check `helm show values <chart> | grep -A20 certManager` when adding any Helm chart with webhooks — if a `certManager.enabled` option exists, **set it to `true`**. Helm hook Jobs for webhook certs break under ArgoCD (SA deleted before Job runs = stuck forever = API server death)
- After adding a backed-up PVC, verify the in-namespace `kopiur-rustfs` Secret (fanned in by the ClusterExternalSecret) and the kopiur CRs: `kubectl -n <ns> get secret kopiur-rustfs; kubectl -n <ns> get snapshotpolicy,snapshotschedule,restore,snapshot` (the `Snapshot` should reach `Succeeded` with non-zero files)
- The kopiur mover runs as the PVC's data owner uid:gid (baseline PSS gives the mover no read capabilities). See `docs/domains/storage/kopiur-mover-permissions.md`. Never run the mover as plain `root` to fix a permission error; only root-owned data gets `runAsUser: 0` + the `privileged-movers` namespace annotation.
- Keep the FULL bucket lifecycle policy in `infrastructure/backup/rustfs-lifecycle/lifecycle.json` when editing it — PUT replaces the whole RustFS lifecycle config. (One bucket-wide 60-day rule expires the retired CNPG Barman data.) `loki-lifecycle.json` expires orphaned Loki chunks; keep its 14 days above the longest Loki retention.
- Use `strategy: type: Recreate` on Deployments with RWO PVCs — **RollingUpdate causes Multi-Attach deadlock**
- Add an app-owned `vpa.yaml` for new long-running workloads, using
  `InPlaceOrRecreate`, `minReplicas: 1`, and `RequestsOnly`; record intentional
  exclusions in `scripts/vpa-exemptions.yaml`. See
  `docs/domains/scheduling/vpa-and-topology.md`.
- Treat VPA `maxAllowed` as a per-container ceiling. Name containers explicitly
  for multi-container pods and set fixed-size sidecars to `mode: Off`.

### DON'T:
- Let a VPA control CPU on a workload whose HPA or KEDA ScaledObject scales on
  CPU utilization; use a memory-only VPA so the autoscalers do not move each
  other's denominator.
- Add a `minAvailable: 1` PDB to a single-replica controller; it blocks Talos
  drains. Increase replicas first or leave the PDB disabled.
- Use `kubectl edit` on Talos nodes (changes are ephemeral)
- Hide deployment or migration behavior in an inline YAML block or an undocumented CLI command
- Add backup CRs to system namespace PVCs (kube-system, argocd, longhorn-system, kopiur-system)
- Manually create or delete kopiur `SnapshotPolicy`/`SnapshotSchedule`/`Restore` (or `ReplicationSource`/`ReplicationDestination` — those CRDs are gone) out of band. Manage backups through the per-PVC stub + the `kopiur-backup` component in git.
- Make observability a core dependency or install Prometheus Operator CRDs early just to satisfy bootstrap apps. `kube-prometheus-stack` is the sole owner of `monitoring.coreos.com` CRDs.
- Back up Redis PVCs — backup-exempt disposable data.
- Auto-merge major Helm chart version bumps for critical infrastructure (kube-prometheus-stack, longhorn, cilium) — **a kube-prometheus-stack v82→v83 auto-merge caused a full cluster outage on 2026-04-08 via Kyverno webhook deadlock**. Pin Renovate to minor/patch only for these charts.

## Custom Commands

Project procedures live in `.claude/commands/` (also listed as skills); Codex uses the same ones through `.agents/skills/` (see `AGENTS.md`).

## Reference Examples

| Pattern | Reference Location |
|---------|-------------------|
| **Minimal app** | template in `my-apps/CLAUDE.md` § "Minimal Application" (no live example is truly minimal) |
| **Backup with root-uid mover** | `my-apps/demo/nginx/` (root-owned data: `runAsUser: 0` stub + `privileged-movers` namespace annotation) |
| **GPU workload** | `my-apps/ai/comfyui/` |
| **Complex app with storage** | `my-apps/media/immich/` |
| **PVC with automatic backup (kopiur)** | `my-apps/ai/open-webui/` (component + `kopiur/storage.yaml` stub + PVC `dataSourceRef`) |
| **kopiur backup component (shared)** | `my-apps/common/kopiur-backup/` |
| **kopiur repo + cred fanout + snapclass** | `infrastructure/backup/kopiur/` |
| **Multi-PVC + backup-exempt mix** | `my-apps/home-automation/frigate/` (backs up `frigate-config`, exempts `frigate-media`) |
| **Archive a retired app** | `my-apps/<category>/_archive/<app>/` — see `docs/domains/argocd/entrypoints.md` § Archived apps |
| **Restore canary (DR drill)** | `my-apps/system/restore-canary/` + `docs/disaster-recovery.md` |
| **RustFS lifecycle policy** | `infrastructure/backup/rustfs-lifecycle/` |
| **Helm + Kustomize** | `infrastructure/secrets/1passwordconnect/` |
| **Plain Postgres + kopiur (new-DB default)** | `my-apps/development/gitea/postgres-19/` (pinned image, env-declared DB, daily kopiur tier; runbook `docs/domains/postgres/run-postgres-plain-english.md`) |
| **Two-database Postgres (initdb script + schema-hook sync waves)** | `my-apps/development-infra/temporal/postgres-19/` |
| **Database AppSet** | `infrastructure/controllers/argocd/apps/appsets/database-appset.yaml` |
| **Gateway API routing** | `infrastructure/networking/gateway/` |
| **OTEL Operator + Collectors** | `infrastructure/controllers/opentelemetry-operator/` |
| **Jobs with ArgoCD hooks** | `my-apps/ai/comfyui/download/job.yaml` |
| **Helm Job Kustomize patch** | `my-apps/development-infra/temporal/kustomization.yaml` |

## Additional Documentation

Read the doc for the area you change. Full map: [docs/index.md](docs/index.md).

- **[docs/domains/storage/kopiur-backup-architecture.md](docs/domains/storage/kopiur-backup-architecture.md)** - backups and restores: the component pattern, flows and checklist
- **[docs/domains/storage/kopiur-mover-permissions.md](docs/domains/storage/kopiur-mover-permissions.md)** - why the mover runs as the data owner (the most common backup failure)
- **[docs/storage-architecture.md](docs/storage-architecture.md)** - Longhorn and NFS source of truth
- **[docs/disaster-recovery.md](docs/disaster-recovery.md)** - destroy and rebuild runbook, restore canary; DR source of truth
- **[docs/easy-guide.md](docs/easy-guide.md)** - explainer of the whole stack for people new to it
- **[docs/documentation-standard.md](docs/documentation-standard.md)** - read before you write or substantially revise a doc

### Removed on purpose: do not bring back

- **Kyverno**: removed from the backup path; a webhook deadlock took the cluster down on 2026-04-08.
- **pvc-plumber and VolSync** (labels, `ReplicationSource`/`ReplicationDestination`, the `wait-for-rustfs` MAP, `/audit` calls): replaced by kopiur on 2026-06-27.
- **CNPG**: retired 2026-08-13. All Postgres is plain + kopiur.
- **Longhorn V2 engine**: interrupted rebuilds corrupt replica metadata (Longhorn bugs #13315/#13314).
- **Coroot, Trivy Operator, Keep**: duplicate telemetry and disk churn. Prometheus + Loki + Tempo + Grafana is the one observability stack.
- **Longhorn `dataLocality: best-effort` on general StorageClasses**: every pod move then copies the whole volume (a reboot re-copied 77 of 123 replicas). Disk-write rules: `docs/domains/storage/disk-writes.md`.

Historical campaign and incident docs were pruned on 2026-06-13; look in git history, not for `docs/archive/` or `docs/plans/`.

- **[docs/domains/networking/topology.md](docs/domains/networking/topology.md)** - Network architecture details
- **[docs/domains/networking/policy.md](docs/domains/networking/policy.md)** - Cilium network policies
- **[docs/domains/argocd/argocd.md](docs/domains/argocd/argocd.md)** - ArgoCD documentation
- **[docs/domains/argocd/entrypoints.md](docs/domains/argocd/entrypoints.md)** - ArgoCD root entrypoints, waves, and AppSet/custom-entrypoint decisions

