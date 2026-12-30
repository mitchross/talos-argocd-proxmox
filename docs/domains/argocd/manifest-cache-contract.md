# Manifest cache contract

Argo CD can reuse the Kubernetes manifests it generated from Git. This saved result is the manifest cache.
Check the input paths if a shared change does not reach an app.

![A change to my-apps/common matches the path hint for both my-apps and infrastructure.](../../assets/figures/cache-input.svg)
![A change confined to docs is outside the my-apps render paths. Argo CD may reuse cached manifests.](../../assets/figures/cache-other.svg)

[Find the path hints](#where-the-values-are-set) · [Verify a change](#verify)

The `argocd.argoproj.io/manifest-generate-paths` annotation lists the directories that affect the render.
Include each shared directory before an Application depends on it.

## Why the value is relative

Argo CD resolves a relative `manifest-generate-paths` entry against the Application's `source.path`.
An entry that repeats the repository path with no leading slash therefore becomes a doubled path that matches nothing.
Use `.` for the Application's own directory. Use a leading slash for a directory elsewhere in the Git repo.

## Where the values are set

The [Kustomize patches](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/controllers/argocd/apps/kustomization.yaml) set the hints for the entrypoints under `apps/`.

| Entrypoint | Hint |
|---|---|
| The `my-apps` and `infrastructure` ApplicationSets | `.;/my-apps/common` |
| Standalone Applications and all other ApplicationSets | `.` |
| The separately seeded root Application, in `root.yaml` | `.` |

The raw entrypoint files still contain other hint values.
The patches overwrite them at render time, so the rendered registry is authoritative.

One central patch keeps all entrypoints consistent.
It does not rename Applications, change their sources, change sync waves, or change prune behavior.

This hint declares a cache dependency. It is not an application discovery filter.

## Add a shared directory

Add the shared directory to the hint of the template that consumes it, and to the tests, before any app uses it.
Both ApplicationSets include `/my-apps/common` because they render components from that directory.
For example, `infrastructure/platform/container-registry` uses `my-apps/common/kopiur-backup`.

## Verify

Run these checks at the repository root. They compare the rendered paths with the directories each app depends on.
Stop on a test failure or a missing dependency. Correct the path in Git before refreshing the cluster.

```sh
python -m unittest discover -s scripts/tests -p test_argocd_cache_paths.py -v
kustomize build infrastructure/controllers/argocd/apps > /tmp/argocd-entrypoints.yaml
python scripts/validate-argocd-cache-paths.py /tmp/argocd-entrypoints.yaml infrastructure/controllers/argocd/root.yaml
```

## Apply a change to the root seed

Argo CD does not manage the manually seeded root Application.
After a change to `root.yaml` merges, apply the root seed again with the normal bootstrap ownership convention.
Make no workload edits in the same step.

```sh
kubectl apply -f infrastructure/controllers/argocd/root.yaml
kubectl -n argocd annotate application root argocd.argoproj.io/refresh=hard --overwrite
```

Then check the live result:

1. Confirm that the rendered child annotations and the live Application annotations agree.
2. Edit the ConfigMap of a disposable app. Confirm that the edit reaches the cluster.
3. Edit a shared Component. Confirm that the desired render of every affected Application changes.
4. Confirm that an edit to an unrelated app does not count as a dependency.

Compare the actual manifest content, not only `status.sync.revision`.

## Limits and rollback

This contract corrects one error, a wrong dependency declaration.
It does not explain every stale-cache case.
The hard-refresh and cache-expiry settings are separate, and this contract does not change them.
For a stale render with correct hints, use the [stale render runbook](argocd.md#app-is-synced-at-head-but-the-cluster-runs-an-older-commit).

To roll back, revert the commit that changed the hints. Do not delete Applications.

Upstream semantics: <https://argo-cd.readthedocs.io/en/stable/operator-manual/high_availability/#manifest-paths-annotation>
