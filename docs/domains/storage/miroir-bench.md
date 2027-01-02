# Measure storage handovers and recovery

Start with the measured intervals. Use the physical procedure only after the three-host rollout passes.

**Never disrupt production hosts, applications or networking.** Use only dedicated disposable claims for physical validation.

## Compare the same interval

The kubelet releases a volume on the old worker. The replacement worker then prepares the device. The clock stops before the image pull and application startup.

| Interval | Start | End |
| --- | --- | --- |
| Total | Old `operationExecutor.UnmountVolume started` | New `MountVolume.MountDevice succeeded` |
| Release | Same start | Old `UnmountVolume.TearDown succeeded` |
| Mount | New `MountVolume.WaitForAttach entering` | Same end as total |
| Fresh or snapshot clone | Client requests the PVC | Client observes `Bound`, including first consumer scheduling |
| CSI snapshot | Client requests the snapshot | Client observes `readyToUse` |

Release measures pod teardown. Device detach can continue afterward. The total includes scheduling, command overhead, retries and recovery.
Miroir omits the `WaitForAttach` event. Its total and release remain measurable. Leave the mount subinterval empty.
A cached device can skip a mount event. Count missing intervals separately. Never substitute pod readiness or zero seconds.
The [Miroir CSI driver](https://github.com/home-operations/miroir/blob/0.12.17/charts/miroir/templates/csidriver.tpl) skips controller attach. Promotion and device preparation still take time.

The Longhorn V1 sample spans 25 December 2026 through 1 January 2027. The collector reproduced all 176 paired intervals from the saved kubelet logs.
A nearby signal means a cordon, unready node, shutdown, drain or kubelet startup within five minutes.

| Route | Nearby signal | Pairs | Median (s) | P95 (s) | Worst (s) |
| --- | --- | ---: | ---: | ---: | ---: |
| Same | None observed | 30 | 3.80 | 27.94 | 30.36 |
| Cross | None observed | 49 | 20.51 | 30.01 | 32.56 |
| Same | Yes | 14 | 47.43 | 608.83 | 608.83 |
| Cross | Yes | 83 | 27.38 | 355.38 | 389.24 |

Thirteen cross-node moves had complete controller timings. Their median reattachment took 11.28 seconds.
The historical sample required a completed pair within 15 minutes. It cannot establish a failure rate.
Target a median under three seconds on one node and under five across nodes. Target cross-node P95 under ten seconds and planned handover under 30 seconds.

## Physical results

On 2 January 2027 UTC, [#4722](https://github.com/mitchross/talos-argocd-proxmox/pull/4722) ran on the two HP minis and Dell.
Both HPs used Intel S3700 drives, stock Talos 1.15.0 and the signed DRBD 9.3.5 extension.
All [120 handovers](miroir-physical.csv) used one disposable 1 GiB claim. All images were cached.

| Route | Runs | Median (s) | P95 (s) | Worst (s) | Failures |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gen12 to Gen12 | 30 | 1.490 | 1.792 | 1.797 | 0 |
| Gen12 to Gen13 | 30 | 1.582 | 1.802 | 1.943 | 0 |
| Gen13 to diskless Dell | 30 | 1.634 | 2.004 | 2.121 | 0 |
| Dell to Gen12 | 30 | 1.564 | 1.821 | 1.837 | 0 |
| All cross-node moves combined | 90 | 1.588 | 1.932 | 2.121 | 0 |

The same-node and cross-node medians improved from 3.80 and 20.51 seconds. Cross-node P95 improved from 30.01 seconds.
All three timing targets passed. The samples differ in hardware, scheduling, data and load. They cannot isolate the effect of removing Proxmox.
The physical intervals include Argo CD wave delays. Median pod teardown took 3.53 ms. No mount retries or quorum waits appeared in the paired logs.

Kubernetes removed 66 completed pods before collection. The live watch retained all pod UIDs and exit codes.
Job events confirmed each identity and placement. Two log queries using different time windows agreed on every interval.
The final Dell consumer deliberately exited with code 42. Its replacement verified the 8 MiB sample, 121 acknowledged writes and ledger digest.
This separate remount took 8.123 seconds, including Job retry delay. The pod exited and its replacement started about 15 seconds apart.
All three shared workers remained Ready. Storage-node failover, planned drain, loss of quorum and network recovery remain unmeasured on hardware.

### Placement and quorum

All three replicated volumes had one current copy per HP and a diskless vote on Dell.
During a remote write, Dell reported Primary and both HPs reported Secondary. After release all three peers reported Secondary.
Kernel checks found quorum on every peer and zero out-of-sync blocks.
Both HPs reported quorum at all 59 observed 15-second query points. No sampled split brain, suspension or failed disk appeared.
These samples cannot exclude a brief fault between scrapes. The first weekly online verification was still pending.
Controller and agent pods used 13–134 millicores and 293–325 MiB including sidecars. This excludes kernel work.
The [stock DRBD risk](miroir-drbd.md) remains after this healthy run.

### Recovery on hardware

Times below use watch observations from object creation to readiness or binding.
Kopiur times use creation to the reported completion timestamp. Each operation ran once unless specified.

| Operation | Seconds | Evidence |
| --- | ---: | --- |
| Fresh claim | 2.080 | Includes first consumer selection |
| CSI snapshot | 2.008 | Both HPs completed the snapshot |
| CSI restore | 1.277 | New replicated claim. Both original file hashes matched on Gen13. |
| Manual upload | 50.938 | Single-copy stage bound in 1.233 seconds on Gen13 |
| Scheduled upload | 47.749 | Immediate run on schedule creation. Stage bound in 1.183 seconds on Gen13. |
| RustFS recovery | 17.297 | Exact manual backup ID populated a new Longhorn PVC. Binding took 19.780 seconds from PVC creation. |

Both uploads reported four files and 16,777,367 logical bytes. Their Kopia IDs differed. Kopiur removed both temporary clones.
Dell verified both original SHA-256 hashes on the independent restore. Only the manual recovery point underwent this restore.
The populator's temporary claims emitted binding warnings during transfer. Longhorn retried attachment during detach. The final claim UID matched the successful restore.
This proves file recovery. Require a separate recovery check for each application before its cutover.

## Measured Miroir handovers

On 2 January UTC five [Talos VMs](miroir-drbd.md#full-talos-and-kubernetes-result) ran on one KVM host.
The virtual disks used RAM-backed sparse files. The virtual switch carried all replication traffic.
These [120 storage intervals](miroir-handover.csv) exclude image pulls and application startup. Units are seconds.

| Route | Runs | Median | P95 | Worst | Final failures |
| --- | ---: | ---: | ---: | ---: | ---: |
| A to A | 30 | 0.844 | 1.157 | 1.162 | 0 |
| A to B, both diskful | 30 | 1.109 | 1.204 | 1.215 | 0 |
| B to D, remote diskless | 30 | 2.759 | 2.851 | 2.873 | 0 |
| D to A | 30 | 1.140 | 1.230 | 1.241 | 0 |
| Planned probe drain, A to B | 1 | 0.826 | — | 0.826 | 0 |

All 30 remote mounts retried twice. Each recorded a quorum wait. The other routes recorded no mount retries.
Median release took about 2.1 ms. A new 1 GiB claim bound in 1.628 seconds.
One CSI snapshot became ready in 2.038 seconds. Its separate clone bound in 0.742 seconds.
The remote reader verified the 8 MiB sample and all 121 acknowledged writes.
Across 16 worker samples the Miroir pods used a median 0.090 cores and 211.6 MiB. These figures exclude kernel work.

The single planned result measures the storage interval during a drain. It does not measure the full evacuation.
The fault run stopped before recovery. No physical I/O, network or Kopiur recovery result follows from these times.
Do not attribute the difference from Longhorn to a provider or to removing Proxmox. The hosts and storage differ.

## Physical validation

1. Verify the [Gen12, Gen13 and Dell gates](miroir-pilot.md#release-the-two-hp-disks). Reserve both pools before testing.
2. Verify namespace `miroir-handover` is absent. Keep the independent lab runner restricted to lab contexts.
3. Review the generated `handover` resources and check the host selectors. Regenerate only in a new directory.
4. After owner merge, monitor all 125 handover Jobs. Keep the deliberate retry separate from the timing sample.
5. Start collection immediately after the final Job succeeds. Retain both retry pods until the collector checks their exit codes.
6. Save pod identities while the Jobs run. For expired move pods, the collector checks a single successful Job against creation and container start events.
7. Query the same kubelet logs as the baseline. Count missing or ambiguous records as incomplete.

```sh
python3 scripts/miroir-rollout/physical.py --render /tmp/review-handover
diff -ru infrastructure/storage/miroir/handover /tmp/review-handover
# After the reviewed sync
python3 scripts/miroir-rollout/physical.py --collect > physical.jsonl
python3 scripts/miroir-bench.py report --loki "$LOKI" physical.jsonl > physical-summary.jsonl 2> physical-samples.jsonl
```

The final Dell Job records a digest, exits with code 42 and checks the ledger in its replacement pod.
The collector verifies both exit codes. This covers a consumer retry on the same node.

The three warmup Jobs cache the pinned image. The seed Job writes 8 MiB to a new 1 GiB claim.
Each subsequent Job verifies the full ledger, adds 4 KiB and syncs. A failure halts later waves.
The 30 cycles cover Gen12 to itself, Gen12 to Gen13, Gen13 to Dell and Dell to Gen12.
Dell mounts as the voter. Repeat on a separate nonvoting client after wider activation.
These times include Argo CD wave delays. Report them separately from immediate rescheduling and unplanned handovers.
Reconcile incomplete intervals with Pod status, failures, log retention and clock skew. Never score unstarted Jobs as successes.
Retain the results and remove only this overlay by reviewed PR. Check storage cleanup before another run.

For the opt-in fio Jobs, first confirm Longhorn can provision its comparison volume without reducing redundancy.
Use an approved idle window. Stop on application impact. Never point fio at a workload claim.
Test an ordinary application pod restart using only the disposable probe.
For quorum loss, shutdown or a network fault, require hardware isolated from every production dependency.
During normal maintenance, record replica recovery, failed requests, restart order and hashes without causing extra outages.
Require successful [Kopiur recovery](miroir-pilot.md#recover-one-volume) and a separate application restore before migration.

## Archived disposable cluster procedure

The isolated Talos run used the following recorder.
It captures per-node `talosctl logs kubelet` output in `<node>.kubelet.jsonl`.
Use `report --talos-logs <directory> <attempts.jsonl>` to replay those logs offline.
For a comparison with both providers, use the following manual setup.

1. Run `python3 scripts/miroir-bench-test.py` offline. Expect all checks to pass.
2. Use separate VMs, empty disks, isolated networking and a separate backup repository. Verify the DRBD regression gate first.
3. Configure a dedicated kubeconfig with context `miroir-lab`. Prefix every node name with `lab-`, including control planes.
4. Create namespace `miroir-lab` through lab GitOps. Set labels `storage.vanillax.dev/disposable: "true"` and `pod-security.kubernetes.io/enforce: restricted`.
5. Provide two storage workers `lab-a` and `lab-b`, a voter `lab-c` and a diskless worker `lab-d`. Use node names as hostname labels.
6. Adapt the [topology](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/miroir/pilot) to the lab names. Confirm two replicas and one independent vote.
7. Match the V1 replica count, disks, network and placement on separate empty volumes. Exclude Piraeus. Verify both snapshot classes.
8. Synchronize clocks. Send kubelet logs to lab Loki with tenant `1`, label `service_name="talos-system"` and node label `host_name`.
9. Check the context, namespace UID, nodes and free capacity. Reserve space for two 1 GiB claims and a CSI snapshot per run.

Use Bash. Replace the kubeconfig path and Loki address. Stop if any worker or storage pool belongs to another cluster.

```bash
export KUBECONFIG=/path/to/disposable-lab.conf
export LOKI=https://loki.lab.example
kubectl --context miroir-lab get nodes
kubectl --context miroir-lab get namespace miroir-lab --show-labels
kubectl --context miroir-lab get storageclass,volumesnapshotclass
lab_uid=$(kubectl --context miroir-lab get namespace miroir-lab -o jsonpath='{.metadata.uid}')
runner=(python3 scripts/miroir-bench.py run --kubeconfig "$KUBECONFIG" --uid "$lab_uid" --nodes lab-a lab-b lab-d)
```

## Collect handovers

1. Run one provider at a time. Stop on any nonzero exit.
2. Wait for Loki ingestion. Save raw attempts, enriched samples and summaries outside the cluster.
3. Reverse provider order in the next pair of runs. Repeat with backup traffic separately.

```bash
"${runner[@]}" --storage-class longhorn --snapshot-class longhorn-snapclass > longhorn.jsonl
"${runner[@]}" --storage-class miroir-standard --snapshot-class miroir-standard > miroir.jsonl
cat longhorn.jsonl miroir.jsonl > attempts.jsonl
python3 scripts/miroir-bench.py report --loki "$LOKI" attempts.jsonl > summary.jsonl 2> samples.jsonl
```

The runner preloads the pinned image on all three workers. Timed pods use `imagePullPolicy: Never`.
Each of 30 cycles moves A to A, A to B, B to D, then D to A. Keep the two remote directions separate.
Check `copies` and `voters` in the first record. Require C to vote independently of D. Check Longhorn replica locations independently.
The runner writes 8 MiB and a numbered 4 KiB record with a synchronous flush. Every remount verifies all prior SHA-256 digests and adds another record.
The final worker reads a different PVC from the CSI snapshot. Every digest must match.

The report pairs the exact volume handle, host and both pod UIDs. It rejects ambiguous ordering and intervening mounts.
Each group lists attempts, failures, incomplete telemetry, median, nearest-rank P95 and worst case. Times use seconds unless labelled otherwise.
A failed operation stops the run. Preserve its last line. A truncated run cannot satisfy a 30-sample target.

## Measure recovery

Repeat the Miroir command with one extra option and a separate output file for each drill.

- With `--maintenance`, wait for the pod selector. Use a second terminal on the disposable cluster. Check that the selector matches exactly one probe.
- Drain only that probe on `lab-a`. The drain cordons the worker. The runner waits for removal and starts the replacement on B.
- With `--fault`, isolate only B or the voter at the first prompt. Confirm the lost peer independently before typing `DEGRADED`.
- Check that A still has quorum and acknowledges a write. Press Enter immediately before reconnecting the peer.
- Require probes within two minutes before a drill. Check fresh probes, connected peers, both disks `UpToDate` and `Ready` afterward.
- The repair timer includes the probe interval. It expires after one hour.
- Require zero out-of-sync bytes in Prometheus. Check the subsequent B mount and remote CSI snapshot restore against the saved hashes.

For the isolated drain, set `probe` to the exact selector printed by the runner. Use the same dedicated kubeconfig.
The drain needs `--force` because the lab probe has no controller. Never omit the selector. Stop if the match includes another pod.

```bash
[[ $probe =~ ^storage[.]vanillax[.]dev/bench=bench-[0-9a-f]{10}$ ]] || exit 1
kubectl --context miroir-lab get pods -A -l "${probe:?missing probe selector}" -o wide
```

After confirming the probe name and node, run the scoped drain in that lab terminal.

```bash
kubectl --context miroir-lab drain lab-a --pod-selector="${probe:?}" --ignore-daemonsets --force --timeout=10m
```

Run one exercise per disposable environment. Save the VM console, kubelet events and DRBD roles. Keep a separate management link for fencing.

| Lab action | Required evidence |
| --- | --- |
| Restart B, then repeat with only the voter offline | One writer continues with quorum. Verify degraded writes and repair separately. |
| Restart the consumer VM | Fence the old writer before moving the claim. Verify every acknowledged record. |
| Start storage first, then clients. Reverse the order. | No empty volume binds. Mount succeeds after quorum and CSI registration. |
| Disconnect one replica link. Interrupt resync and rejoin the stale peer. | Stale data never wins. Require complete resync after the final reconnect. |
| Isolate the writer from the majority | Require failed writes under `freeze`. Inspect filesystem errors before remounting. Never force promotion. |
| Replace a synthetic backing disk in the VM | Check full synchronization to the replacement and repeat the hash comparison. |
| Request a fresh claim with one eligible storage node offline | Record pending time and events. Two required copies have no spare placement on two hosts. |
| Disconnect only a lab USB Ethernet adapter | Measure link recovery, quorum and successful writes. A virtual link test cannot validate the USB driver. |
| Restart the lab controller during provisioning | Check retries, resource identity and absence of duplicate volumes. |
| Restore a CSI snapshot after each fault | Compare digests on a different worker. Repeat with an independent backup. |

## Measure I/O and overhead

1. Use the opt-in [fio profile](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/miroir/bench). Substitute lab node names in the lab overlay.
2. Save each Job's raw logs separately. Run `python3 scripts/miroir-bench.py report --fio job.log`.
3. Compare sequential throughput, mean read and write latency, 4 KiB random write IOPS and p99 sync latency across three runs.
4. Export CPU and working set from Prometheus for matching 15-minute idle and loaded windows. Add node CPU for kernel work.

Set `PROMETHEUS` to the lab API base URL. Set `end` to each window's end in Unix seconds.
Run this in a separate directory per window. Stop if any series is absent.

```bash
collect_lab_metric() {
    curl --fail --silent --show-error -G "${PROMETHEUS:?}/api/v1/query" \
        --data-urlencode "time=${end:?}" --data-urlencode "query=$2" > "$1.json" &&
        jq -e '.status == "success" and (.data.result | length > 0)' "$1.json"
}
collect_lab_metric cores 'sum by (namespace) (rate(container_cpu_usage_seconds_total{namespace=~"longhorn-system|miroir",container!="",container!="POD"}[15m]))'
collect_lab_metric bytes 'sum by (namespace) (avg_over_time(container_memory_working_set_bytes{namespace=~"longhorn-system|miroir",container!="",container!="POD"}[15m]))'
collect_lab_metric node-cores 'sum by (instance) (rate(node_cpu_seconds_total{mode!~"idle|iowait"}[15m]))'
collect_lab_metric tx 'rate(node_network_transmit_bytes_total{device!="lo"}[15m])'
```

5. Compare the physical replication interfaces only. Virtual interfaces can count the same traffic twice.
6. Run `ping -n -c 30 <lab-peer>` and `iperf3 -c <lab-peer> --json` between lab peers. Reverse direction. Save latency, loss and throughput.
7. Compare providers on identical hosts first. Repeat one provider on matched VM and bare-metal storage to estimate virtualization cost.

## Check backup timing and stop conditions

Use the isolated Kopiur canary namespace. Limit the input to the intended run. Protect raw operator output because it can include logs.

```bash
kubectl --context miroir-lab -n miroir-canary get snapshots.kopiur.home-operations.com,restores.kopiur.home-operations.com,pvc -o json |
  python3 scripts/miroir-bench.py report --backup -
```

Backup time spans object creation to the mover's recorded end. Restore time spans PVC creation to observed population for the same UID.
The report counts failed uploads and unresolved restores. Require a matching Kopia snapshot ID and a separate content check before accepting recovery.

Stop on a missing record, conflicting primary roles, stale status or incomplete telemetry. Preserve the lab for diagnosis.
Restore links and check [maintenance readiness](https://github.com/home-operations/miroir/blob/0.12.17/docs/src/content/docs/maintenance.md) before uncordoning any lab worker.
Discard only the dedicated test environment after evidence review. Never remove finalizers to clear a timeout.
