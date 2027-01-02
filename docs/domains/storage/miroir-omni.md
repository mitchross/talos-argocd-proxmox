# Restore Kubernetes state from Omni

Protect the Kubernetes database before retiring Piraeus. This procedure adds a separate RustFS bucket and an hourly Omni schedule.
The first manual backup succeeded. Keep the physical rollout on hold until the scheduled backups and a native restore pass.

```mermaid
flowchart LR
    CP["Talos control plane<br/>Kubernetes etcd"] -->|"snapshot"| O["Omni outside Kubernetes"]
    O -->|"encrypted upload"| S["TrueNAS RustFS<br/>omni-etcd"]
    O -->|"protect separately"| B["Omni database and key escrow"]
    S -->|"copy one object"| L["Isolated Omni and Talos"]
    B -->|"restore Omni first"| L
```

The database records Kubernetes objects, including PVCs and storage configuration. Kopiur backs up application files separately.
A restored PV entry cannot reconstruct missing disk contents. Keep production disks disconnected from recovery tests.

## Verified on 2 January 2027 UTC

| Check | Result |
| --- | --- |
| Independent access | The Pi runs Omni 1.15.2 and DNS. Direct DNS and a certificate-checked HTTPS request reached Omni. |
| Storage | The Pi and workstation reached the TrueNAS RustFS 1.0.7 application by IP without Kubernetes DNS. |
| Isolation | The dedicated user could list its bucket. The Kubernetes workload key received AccessDenied on list and read. |
| Recovery credentials | An independent desktop read back the dedicated 1Password item. The writer could not list Kopiur. |
| Manual Omni upload | 734,408,036 bytes. Two downloads and the encrypted local copy had identical SHA-256 digests. |
| Pi recovery | The 25 December cold archive passed SQLite integrity. Its encryption key and Compose file matched the Pi. Only the image tag changed. |
| Restored Omni | The isolated copy started with the existing account and reported the original cluster in its metrics. |
| Separate Talos snapshot | A network-isolated etcd 3.7.5 restored revision 186960692 with 7,896 keys. Three namespace UIDs matched. |

The direct snapshot passed etcd's restore integrity check. The native Omni snapshot still needs a full Talos bootstrap.
Keep the checked copies encrypted outside the NAS. Preserve the decryption identity separately from the workstation.
The direct HTTP route requires a trusted LAN. External login can still require Internet access.
At the first object's size, budget about 608 GiB for 37 days of hourly uploads before ZFS snapshots and cleanup delays.

Review [the schedule PR](https://github.com/mitchross/talos-argocd-proxmox/pull/4715). After merge, run the following commands from the repository root.
Stop if the diff includes anything beyond backup enablement and a 3,600-second interval.

```sh
template=omni/cluster-template/cluster-template-prod-v2.yaml
omnictl cluster template validate -f "$template"
omnictl cluster template diff -f "$template"
omnictl cluster template sync --dry-run -f "$template"
```

After review, run `omnictl cluster template sync -f "$template"`. Verify the live schedule and two successive scheduled objects.
Do not repeat the bucket or user setup on the existing store.

## Prepare access before an outage

- Reach the TrueNAS S3 API directly from the Omni host and a separate recovery workstation.
  Use the verified NAS address or DNS independent of Kubernetes. Keep the address, region and certificate chain with the recovery instructions.
- Use a trusted HTTPS endpoint when available. The existing RustFS API uses HTTP on port `30292`.
  Omni encrypts the snapshot before upload. HTTP still exposes request metadata and supplies no server certificate.
  Restrict that route to the trusted management network. Keep the management endpoint separate.
- Keep credentials and recovery materials in protected storage accessible without the cluster.
  Test access without cluster DNS, ingress, External Secrets, 1Password Connect or a Kubernetes workstation pod.
- TrueNAS hosts RustFS outside Talos. Its loss can still remove both application and etcd backups.
  Keep an independently recoverable copy outside that failure domain. Versioning alone cannot protect against loss of the NAS.

## Configure only a fresh dedicated bucket

Use [the checked-in policies](https://github.com/mitchross/talos-argocd-proxmox/tree/main/scripts/miroir-omni).
Coordinate all RustFS changes with its owner. Stop if the bucket or IAM names exist.
Never replace a shared lifecycle policy. The reference commands use RustFS 1.0.7's bundled `rc` 0.1.38.

1. Create a dedicated IAM user through the RustFS console. Store its credentials in 1Password.
   Use a direct user without inherited access. Give it no administrator role.
2. Configure a temporary, protected administrator alias named `nas` outside the repository.
   Set `OMNI_IAM_USERNAME` to the new direct user's name. Never print or commit its secret.
3. Run these commands from the repository root after authorization.
   The lifecycle import and bucket policy command each replace the entire corresponding configuration.

```bash
set -eu
umask 077
cd scripts/miroir-omni
policy=$(mktemp)
trap 'rm -f -- "$policy"' EXIT
jq -n --arg user "$OMNI_IAM_USERNAME" -f bucket.jq >"$policy"
rc mb nas/omni-etcd
rc version enable nas/omni-etcd
rc anonymous set-json "$policy" nas/omni-etcd
rc ilm rule import nas/omni-etcd lifecycle.json
rc admin policy create nas omni-etcd-backup policy.json
rc admin policy attach nas omni-etcd-backup --user "$OMNI_IAM_USERNAME"
rc version info nas/omni-etcd
rc ilm rule export nas/omni-etcd
rc anonymous get-json nas/omni-etcd
```

The `anonymous` command installs a deny-only bucket policy. The policy permits no anonymous access.
It denies S3 operations when both conditions hold. The principal is outside the account owner type and the username differs from Omni's.
RustFS uses the parent username for service accounts. Exempting the root username would also exempt its service accounts.
Keep IAM administration restricted. A privileged administrator can change access.

Expect versioning enabled, current expiry after 30 days, noncurrent expiry after seven days and abandoned multipart cleanup after one day.
RustFS also removes expired delete markers. These are lifecycle targets. Check actual deletion and storage growth after the first expiry.
Storage planning must cover about 720 hourly objects plus noncurrent versions, manual backups and delayed cleanup.

The dedicated IAM policy allows listing the bucket and reading or writing its objects. It allows multipart operations and excludes deletion.
Omni checks the entire bucket before listing one cluster prefix. A prefix-only list permission can block initialization.
Do not enable public access, use a root credential in Omni or reuse the Kopiur bucket.

## Enable and verify scheduled backups

1. Confirm no other cluster depends on a different S3 store. Omni uses one store for the instance.
2. In Omni's backup settings, enter the direct S3 endpoint including its scheme, `omni-etcd`, `us-east-1` and the dedicated credentials.
3. Confirm a healthy S3 store. Apply the reviewed hourly `features.backupConfiguration.interval: 1h` setting through the Omni template.
   Review only that diff. Stop on unrelated machine changes.
4. Record two consecutive scheduled recovery points for `talos-prod-cluster-v2`.
   Inspect statuses and inventory from a standalone workstation with its own Omni credentials.

```sh
omnictl get etcdbackupoverallstatuses
omnictl get etcdbackupstatuses talos-prod-cluster-v2
omnictl get etcdbackups -l omni.sidero.dev/cluster=talos-prod-cluster-v2
python3 scripts/miroir-omni/verify.py
```

The read-only check requires the hourly schedule, a successful last attempt and a nonempty matching object at most 90 minutes old.
It allows ten minutes between object creation and completion. It exits nonzero on unavailable or inconsistent evidence.
A manual upload can pass the freshness check. Inspect the two scheduled timestamps separately.
Omni exposes `omni_etcdbackup_store_uploads_total` and `omni_etcdbackup_store_downloads_total`.
These counters cover the store. They cannot prove cluster-specific freshness or recovery.

On failure, preserve existing objects and suspend storage changes. Check the endpoint, trusted certificate, IAM policy, clock and Omni status.
Roll back only the reviewed schedule or configuration change. Keep previous credentials available until restore succeeds.

## Protect the Omni state separately

[Omni's backup controller](https://github.com/siderolabs/omni/blob/v1.15.2/internal/backend/runtime/omni/controllers/omni/etcd_backup_encryption.go)
generates a key for each cluster. The [restore controller](https://github.com/siderolabs/omni/blob/v1.15.2/internal/backend/runtime/omni/controllers/omni/cluster/bootstrap_status.go)
requires the original cluster UUID, private backup metadata and matching Kubernetes encryption secrets.
Keep the original Omni cluster records. A new Omni instance with only the bucket credentials cannot recover them.

Protect a consistent copy of Omni's embedded database, SQLite state and configuration outside Kubernetes.
Keep the matching `omni.asc` encryption key separately in protected escrow. Include `omni.env`, account identity, Compose version and authentication dependencies.
Use the [Omni host procedure](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/README.md#backup-and-recovery)
during an approved maintenance window. Stop Omni before copying its database files.
Verify a restore after key or identity changes. Never export private resources through an unsupported API.

## Drill recovery with an actual backup

1. Record a known namespace UID and PVC UID before the recovery point. Record the cluster UUID and snapshot filename.
2. Copy the encrypted object into separate isolated S3 storage. Preserve its exact `<cluster-uuid>/<filename>.snapshot` key.
3. Restore the protected Omni state in an isolated network. Block all paths to production hosts, machine providers, storage and GitOps services.
4. Configure that Omni copy to use only the isolated S3 copy. Check the source UUID and snapshot.
   Alternatively, use [Omni's local backup store](https://github.com/siderolabs/omni/blob/v1.15.2/DEVELOPMENT.md#etcd-backups).
   Set `etcdBackup.s3Enabled` to false and `etcdBackup.localPath` to the parent of the UUID directory on the copy.
5. Use new disposable control-plane machines and a new target cluster.
   Set these fields on its [ControlPlane template](https://github.com/siderolabs/omni/blob/v1.15.2/client/pkg/template/internal/models/controlplane.go).
   Substitute the original UUID and exact filename. Never add this block to the production template.

```yaml
kind: ControlPlane
bootstrapSpec:
  clusterUUID: "<original-cluster-uuid>"
  snapshot: "<snapshot-filename>"
```

6. Require healthy etcd and a working Kubernetes API. Compare the previously recorded UIDs.
   Check encrypted Kubernetes data through an authorized non-sensitive test object. Keep workload reconcilers isolated.
7. Stop on any mismatch. Preserve the source and diagnose the isolated copy. Never bootstrap production to test a backup.

## Reproduce the synthetic test

On a Linux AMD64 workstation, use Docker, Go with toolchain downloads, curl, OpenSSL, jq and GNU tar.
Run `bash scripts/miroir-omni/lab.sh`. It downloads pinned release sources and binaries.
The container uses loopback only. The script creates temporary IAM identities and a fresh RustFS store.
No cluster configuration or production credentials enter the container.

The test used Omni v1.15.2's S3 client, encryption and storage packages, RustFS 1.0.7 and etcd 3.7.4.
It recovered 25 keys at revision 26, compared the full snapshot and checked all 24 random blocks plus a point-in-time marker.
A broad IAM user and a root-owned service account both lost list, read and upload access after the bucket policy took effect.
The account owner retained access. The dedicated user completed the encrypted round trip.
This test did not exercise the production scheduler, production backup, Talos bootstrap or expiry over time.
