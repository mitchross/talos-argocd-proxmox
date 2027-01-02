# Reproduce the DRBD failure

**Keep DRBD 9.3.5 away from Miroir production data.** The failure reproduced on disposable kernels. The upstream change passed the same exercise.

On 1 January 2027 the workers ran Talos 1.15.0, kernel 7.3.10-talos and DRBD 9.3.5.
The latest [9.3 tag](https://github.com/LINBIT/drbd/tags) was 9.3.5.
[LINBIT #171](https://github.com/LINBIT/drbd/issues/171) covers 9.3.4 and 9.3.5.
[Miroir #636](https://github.com/home-operations/miroir/issues/636) describes the volume symptom.
[Commit 0c1d6ca4fdd8](https://github.com/LINBIT/drbd/commit/0c1d6ca4fdd8) limits the new data generation to writes.

A read after a promotion can change the generation identifier on vulnerable kernels.
After a quorum transition, the returning witness can make both good disks mark themselves outdated.
The test shows loss of access. It does not establish that the stored bytes were destroyed.

## Repeat the test

Use a disposable Linux build machine with KVM, QEMU, Docker, GNU cpio, zstd, GitHub CLI, kernel headers and a matching readable kernel.
The initial guest kernel was 6.18.69-1-cachyos-lts. Its virtio block driver is built in.
The [lab scripts](https://github.com/mitchross/talos-argocd-proxmox/tree/main/scripts/miroir-drbd) need no Kubernetes credentials.
Never load these modules on the host.

```sh
lab="$PWD/scripts/miroir-drbd"
export KERNEL=6.18.69-1-cachyos-lts
cd "$(mktemp -d)"
bash "$lab/build.sh"
python3 "$lab/run.py" drbd-9.3.5.img
```

Expect a nonzero exit on the stock build. Confirm both diskful kernel reports show the transition from UpToDate to Outdated.
An arbitrary test failure proves nothing. Run the following commands from the same directory.

```sh
python3 "$lab/run.py" fixed.img --reverse
python3 "$lab/run.py" fixed.img --three --reverse
```

Each run starts three kernels with fresh sparse files and a switch bound to loopback.
The initialization shortcut assumes new, identical zero-filled devices. Never use it with an existing volume.
The guests use DRBD utilities 9.36.0, protocol C, majority quorum, automatic promotion and I/O errors on quorum loss.

1. Write and flush 128 KiB of random data on the first disk. Save its SHA-256 outside the guests.
2. Open the witness twice for read-write access. Read only 4 KiB each time. Close and check demotion.
3. Disconnect it from the second disk, then the first. Reconnect and wait for current copies.
4. Read 128 KiB directly from the witness. Compare the hash with independent reads on both disks.
5. Disconnect one disk. Write through the surviving majority. Reconnect and verify the changed data.
6. Restart the third guest and then the second. Replace the second backing file with blank storage. Verify after each step.

| Exercise | Result on the lab kernel |
| --- | --- |
| Stock 9.3.5, two disks and witness | Read failed. Both disks reported Outdated. |
| 9.3.5 plus the one upstream patch | 30 fresh runs passed the read, degraded write and rejoin checks. No failures in this series. |
| Extended runs, witness and three-disk layouts | Both passed guest restart and blank replacement checks. The reverse option reverses launch order only. |

The first restart test read too early. The witness still reported a live connection after a guest restarted.
The restarted disk returned no data. The corrected test waits for local quorum and established replication on both disks.
Check each kernel before declaring recovery.

These are block tests. They omit Miroir, CSI, LVM thin snapshots, authentication, physical NICs and application filesystems.
The three-disk run uses its third disk for the read. Repeat with an additional remote client before approving that layout.

## Qualify a Talos build

Prefer the first official DRBD extension containing the tested fix. Verify the source and loaded module on every worker.
9.3.3 predates the reported path but has separate teardown concerns. It has no qualification here.
Disabling automatic promotion changes the mount path. Removing the vote reduces availability. Neither qualifies the installed driver.

From the repository root, build the experimental amd64 extension outside the checkout with Docker Buildx. Install Crane for the official control image.

```sh
lab="$PWD/scripts/miroir-drbd"
cd "$(mktemp -d)"
bash "$lab/build.sh" talos
bash "$lab/talos-guest.sh"
export VMLINUX="$PWD/kernel/boot/vmlinuz"
python3 "$lab/run.py" talos.img --reverse
python3 "$lab/run.py" talos.img --three --reverse
```

Talos [pins the package revision](https://github.com/siderolabs/talos/blob/v1.15.0/pkg/machinery/gendata/data/pkgs).
The recipe applies the checked patch inside that revision's DRBD package and feeds the modules to the matching extension recipe.
Use the resulting OCI archive only for isolated validation. A local build can have a different signing key.
A package build does not prove that a stock Talos kernel accepts the signature.

### What passed with the Talos kernel

For the stock control, run `python3 "$lab/run.py" talos-stock.img --reverse` in the same shell.
The official amd64 extension `9.3.5-v1.15.0` failed on that kernel.
The witness returned an I/O error and both disks transitioned to Outdated on receipt of a new UUID.
The two guest images use identical userspace and helper settings. Only the DRBD and TCP modules differ.

The patched package built against 7.3.10-talos. The Sidero extension validator accepted the amd64 image.
The guests used that locally built kernel, the package modules and a minimal Alpine userspace.
Both layouts passed the original read sequence. Both initially failed to resync after a degraded write.
Kernel logs showed the missing `/sbin/drbdadm` helper returned 127 and disconnected the link.

Loading DRBD with `usermode_helper=disabled` corrected that failure.
Both layouts then passed the read, degraded write, rejoin, two restarts and blank replacement with matching hashes.
The four active Piraeus hosts already report this parameter. Verify every additional client before activation.

### Full Talos and Kubernetes result

On 2 January 2027 UTC one control plane and four workers booted Talos 1.15.0 with Kubernetes 1.38.0.
All four workers loaded extension `9.3.5-171.0c1d6ca-v1.15.0` under signature enforcement and reported source version `C796CDAF51361D05FEAB083`.
The helper was disabled and TCP registered. Both controllers and all four agents became ready.
Two 11 GiB thin pools supplied current replicas. One diskless worker voted. The other worker mounted remotely.
See the [CSI handovers](miroir-bench.md#measured-miroir-handovers) for the measured results and limitations.

### Release gate for physical workers

**Never deploy the VM installer.** Its kernel and initial filesystem match the archived files.
Its UEFI image is unsigned and its only added extension is DRBD. It lacks the HP and Dell extension sets.
All three hosts reported Secure Boot off and module signature enforcement on. The module signing mismatch applies even with Secure Boot off.
The tested module and the stock kernel use different signing keys. Keeping signature checks enabled is mandatory.

1. Require the fix in the [Talos package](https://github.com/siderolabs/pkgs/tree/main/drbd) and the corresponding extension.
   Prefer an upstream signed release containing the fix. Verify the actual commit or equivalent write guard.
2. For a private build, [build all required kernel modules together](https://docs.siderolabs.com/talos/v1.15/build-and-extend-talos/custom-images-and-development/building-a-system-extension).
   Use a matching kernel, installer base and imager. Preserve the full per-machine extension lists in the Omni template.
   Include the Dell NPU and each worker’s network firmware, GPU support, storage tools and microcode.
3. Verify boot trust for the specific host. Record the factory, supported Talos version, schematic and installer digest.
   Confirm Omni selects that exact image. A local OCI archive or replacing the DRBD extension alone cannot do this.
4. Check the candidate on one host at a time after retiring Piraeus. Keep Miroir disabled until all three checks pass.
   Compare the loaded DRBD source version with `modinfo -F srcversion` on the approved build.
   Confirm `usermode_helper=disabled`, TCP, thin provisioning, both shutdown windows, NICs and storage paths.
   Stop on unexpected modules, failed verification or an unready node. Keep a tested previous installer for rollback.

Before enabling agents, run the read-only check from the repository root against the approved package.

```bash
bash scripts/miroir-rollout/check-hosts.sh "$(modinfo -F srcversion "$APPROVED_DRBD_MODULE")"
```

The January 2 check found `885F5C50621808D5E97A692` on all three machines. The guard rejected that stock build.
A source version alone cannot establish package provenance. Verify the installer digest and patch separately.
