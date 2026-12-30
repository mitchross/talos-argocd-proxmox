---
description: Check a manifest or script change in this repo before a commit - render the changed apps, validate schemas, run the matching tests. Use before each commit and before opening a PR.
---

Check the change before the commit. CI renders every app; this checks only what changed, so it stays fast.

1. List the changed files, staged or not: `git status --short`.
2. For each changed app, find the nearest parent folder with a `kustomization.yaml`. Skip `_archive/`.
   For a file under `my-apps/common/`, render two apps that use it.
3. Render each folder. The output must hold at least one `kind:` line and no `REPLACE_ME`:
   `kustomize build <dir> --enable-helm > <scratch>/<name>.yaml`
4. Validate each render:
   `kubeconform -summary -strict -ignore-missing-schemas -schema-location default -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' <file>`
   Read the "Skipped" count: a skipped resource was not checked.
5. Read the render, not only the exit code. Find the changed field in the output with the value you meant.
6. Run the checks that match the change:

| Changed | Run |
|---|---|
| Any manifest | `bash scripts/validate-argocd-apps.sh` and `bash scripts/validate-no-inline-scripts.sh` |
| A file that a test in `scripts/tests/` covers | that test, with the command `.github/workflows/cluster-ci.yml` uses |
| Interactive MkDocs page | Open the page from the sidebar and by URL. Check the header and controls both ways. Direct loads skip instant navigation. |
| Illustrated guide | Compare diagram labels with body text on desktop and mobile. Site styles can enlarge an SVG beyond its original width. |
| An OpenTelemetry collector | `bash scripts/validate-otel-configs.sh` |
| PVC, VPA, `renovate.json` or a workflow | the matching step in `.github/workflows/cluster-ci.yml` |

7. Report what ran, what failed, and what only CI or the live cluster can check. Do not call the change verified if a step was skipped.

Never `kubectl apply` to test. After the merge, use `verify-deploy`.
