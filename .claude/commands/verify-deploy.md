---
description: Confirm read-only that a merged PR is live in the cluster - Argo CD synced it, pods run the new image, the app answers. Use after a merge, or when asked "did it deploy" or "merged".
---

Confirm that PR `$ARGUMENTS` is live. With no argument, use the last merged PR of this branch. Every step is read-only.

1. Get the merge commit and files: `gh pr view <n> --json state,mergeCommit,files`. Stop if the state is not `MERGED`.
2. Find the Argo CD Applications whose source path holds a changed file:
   `kubectl -n argocd get applications -o custom-columns=NAME:.metadata.name,PATH:.spec.source.path,SYNC:.status.sync.status,HEALTH:.status.health.status,REV:.status.sync.revision`
   For a file under `my-apps/common/`, find the apps that use it with `grep -rl <folder> --include=kustomization.yaml my-apps`.
   A PR that changes no deployed path has nothing to roll out: say so and stop.
3. Each one must be `Synced` and `Healthy`, at a revision that contains the merge commit:
   `gh api repos/mitchross/talos-argocd-proxmox/compare/<merge>...<rev> --jq .status` prints `ahead` or `identical`.
   Argo CD polls Git, so wait a few minutes before you call it stuck.
4. If an image changed, compare it with the image each running pod reports. Check that restarts do not climb.
5. Check the behaviour that the PR changed: the route's response, a log line, a metric or a Job result. `Healthy` alone does not prove it.
6. If something is wrong, read events and logs, then report the cause and the fix as a PR. Do not sync, restart, delete or scale without approval.
Report one line per Application: name, revision, state, and the behaviour you checked.
Then name the task's worktree if it still exists, so that its owner can remove it.
