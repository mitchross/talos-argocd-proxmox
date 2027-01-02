# Verify the parked Wyze session

This directory is inactive. No application includes it. Keep the receiver at zero replicas.

## Why check

The original Restore reported `NoSnapshotContinue` on 2026-10-10. Longhorn last recorded a failed pod on October 13.
[PR 2926](https://github.com/mitchross/talos-argocd-proxmox/pull/2926) parked the receiver during initialization.
[PR 3060](https://github.com/mitchross/talos-argocd-proxmox/pull/3060) disabled the seed until enrollment.
On January 2, 2027, 19 retained uploads reported zero files and bytes.
Both [Kopiur totals](https://github.com/home-operations/kopiur/blob/0.11.7/crates/kopia/src/model/snapshot.rs) also default to zero when the summary is missing.

## Before a separate activation PR

1. Confirm no pod uses the original claim. Check that the volume remains detached and the receiver stays disabled.
2. Verify the exact `Snapshot` in `copies.yaml` still reports `Succeeded`, a Kopia ID and source `/pvc/wyze-web-session`.
   If it expired, review a replacement from the same policy. Keep `onMissingSnapshot: Fail`.
3. Confirm the proof names are unused. Check capacity for two 64 MiB Longhorn claims with two replicas each, plus snapshot overhead.
4. Review the rendered addition as a resource of the existing Wyze app. Reject changes to existing objects.
   Longhorn may attach the storage engine to create the CSI snapshot. No pod mounts the original claim.

The CSI snapshot supplies one copy. Kopiur restores the selected backup into the other before binding.
The checker mounts both copies read-only as UID 1000. It opens no regular files.
The checker has no service account token or listening service.
Its [Cilium denies](https://docs.cilium.io/en/stable/security/policy/deny/) take precedence over the cluster-wide allows in `default-deny-lan-egress`.
Verify that Cilium enforces both directions for the checker. The local host remains a trust boundary.

## Reading the result

Require a ready CSI snapshot, a completed restore of the selected Kopia ID and two distinct bound PVs.
Check the restore claim UID against the recovered PVC. Reject a skipped restore or an empty bind without recovery.
Then read only the checker result with `kubectl -n wyze-bridge logs job/wyze-proof-check`.

- Exit 0 means both copies contain zero application entries. The count excludes only a root-owned top-level `lost+found` directory.
- Exit 1 means entries exist. Investigate differences, exclusions and enrollment history. Matching counts cannot prove equal content.
- Exit 2 means the check was incomplete. Check permissions, mount isolation and unexpected entry types.
- Missing results leave the claim unverified. Preserve it and keep migration blocked.

Remove only the proof resources through a reviewed GitOps change. Confirm the two proof PV identities before approving any pruning.
Keep the original claim, its schedule and its backup history. This check does not authorize a cutover or enrollment.
