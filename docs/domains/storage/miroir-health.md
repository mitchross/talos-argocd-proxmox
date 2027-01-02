# Check Miroir health

Compare the requested placement with every node's current report before maintenance.
The physical group expects three agents on Gen12, Gen13 and Dell. Missing data means the check is incomplete.

## Check the dashboards

Open the Cluster folder in Grafana. These dashboards require the monitoring stack.
The [chart configuration](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/storage/miroir/kustomization.yaml)
and [local panels and rules](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/miroir/metrics)
use the existing Prometheus and Loki sources. Alertmanager uses the null receiver.

| Where to look | What to check |
| --- | --- |
| [Miroir operations](https://grafana.vanillax.me/d/miroir-operations) | Compare expected, Ready and scraped agents. Check replica locations, requested bytes, mounted data, physical space and disk errors. |
| [Miroir overview](https://grafana.vanillax.me/d/miroir-overview) | Check quorum, remote consumers, out-of-sync bytes, resync progress, thin-pool metadata and online verification. |
| Operations, volume time and failures | Compare successful mount and release means over 30 minutes. Check failures separately. Kubelet histogram buckets are filtered. Use the [benchmark](miroir-bench.md) for handover percentiles. |
| Operations, recovery | Check backup age against each schedule. Check the repository failure count and restore phases. These panels cover Kopiur across the cluster. |
| Operations, Ethernet and Talos logs | Correlate interface errors and host I/O errors with a disconnect. The physical SMART targets do not cover the HP Minis. |

## Check the APIs

Run these read-only checks from a workstation with cluster access, `jq` and access to Prometheus.
Compare the agent nodes with the eligible workers in the [storage guide](miroir-pilot.md). A missing node label can reduce the desired count.

```sh
kubectl -n miroir get daemonset,pods -o wide
kubectl -n miroir get events
kubectl -n miroir logs -l app.kubernetes.io/component=agent -c agent --tail=30 --prefix
curl -fsSG https://prometheus.vanillax.me/api/v1/query \
  --data-urlencode 'query=up{namespace="miroir"}' | jq '.data.result'
curl -fsSG https://prometheus.vanillax.me/api/v1/query \
  --data-urlencode 'query=ALERTS{alertname=~"Miroir.*"}' | jq '.data.result'
```

Require one successful scrape per running agent. The coverage warning waits five minutes for a missing target.
Check the following fields before trusting a zero on a dashboard. Keep full volume specifications private.

```sh
kubectl get miroirvolumes -o json | jq '.items[] |
  {volume:.metadata.name, replicas:.spec.replicas, clients:.spec.clients,
   phase:.status.phase, ready:.status.readyReplicas,
   nodes:(.status.perNode // {} | map_values({diskState,connected,diskless,
     lastProbedAt,primarySince,splitBrain,diskFailed,
     writebackFailure:(.writebackError != null),lastVerifyTime,lastVerifyOutOfSyncBytes}))}'
```

1. Require two current HP copies for each initial standard volume. Check the diskless vote separately.
2. Check `lastProbedAt` for every replica. Miroir treats probes older than ten minutes as stale.
3. Confirm the intended writer. Check `miroir_volume_quorum` and `miroir_volume_diskless_primary` by node and volume in Prometheus.
4. Stop maintenance on missing quorum, divergent copies, a lost write, multiple writers or incomplete resync.
5. Check the weekly online verification result on the first data replica. Require zero mismatched bytes.

The connected flag covers links to data replicas. It excludes the diskless vote.
A missing verification timestamp can mean verification never ran.
The local rule checks for eight continuous days with at least two reporting copies and no result.
The chart checks the age of existing results. Neither check proves that a backup can restore the files.

## Check a short disconnection

A USB Ethernet reset can remove the node address without increasing the receive error counter.
A 30-second scrape can miss a shorter loss of quorum. Use the kernel events to reconstruct the order.

1. In Grafana, select the incident window. Check **Ethernet errors and counter resets**.
2. Check node uptime. A reboot can reset network counters. Compare the same interface on the same host.
3. Search the Talos logs for the host and time of the reset. Compare the replica and witness logs by volume name.
4. Confirm which replica kept quorum. Check for an active writer before reporting application impact.
5. Verify both backing disks are current, replication is established and unsynced bytes are zero before the next maintenance step.

Use Prometheus to locate a counter reset.

```promql
resets(node_network_receive_bytes_total{job="node-exporter",device=~"en.*|eth.*"}[15m]) > 0
```

Use Loki to check the USB driver and DRBD decisions.

```logql
{service_name="talos-system"} |~ "(?i)(r8152.*USB disconnect|drbd.*(quorum|tiebreaker|NetworkFailure))"
```

On January 2, Gen13 lost quorum on a disconnected test replica for 10.57 seconds.
Gen12 retained quorum with the Dell witness. Both HP disks were secondary.
No writer was active. This incident does not establish a write recovery time.

## Check space before a backup or replacement

Run these workstation checks against the same cluster. The first reports physical pool use.
The second totals requested replica bytes per node and pool, including temporary clones.

```sh
kubectl get miroirnodes -o json | jq '.items[] |
  {node:.metadata.name, observedAt:.status.observedAt, pools:.status.pools}'
kubectl get miroirvolumes -o json | jq '
  [.items[].spec | .sizeBytes as $bytes | .replicas[] |
    select(.diskless != true) | {node, pool:(.pool // "default"), bytes:$bytes}] |
  group_by(.node,.pool) | map({node:.[0].node,pool:.[0].pool,requestedBytes:(map(.bytes)|add)})'
```

Stop on a pool error or an observation older than five minutes.
A failed sample can leave the prior gauge visible. The controller can admit a request with unknown statistics.
The local warning starts above 70% data allocation for ten minutes. The chart also checks data and metadata above 80%.
Reserve space for simultaneous clones and application growth. One clone counts at its full size even when it shares blocks.

Check recovery independently. Run the following checks from the workstation for the synthetic canary.

```sh
kubectl get clusterrepository cluster-kopia
kubectl -n miroir-canary get snapshotpolicy,snapshotschedule,snapshots.kopiur.home-operations.com,restores.kopiur.home-operations.com
python3 infrastructure/storage/miroir/check.py --rustfs
```

Require a successful upload and matching restored checksums before relying on the repository.
Stop if any result is missing. Keep Longhorn serving the original claims.
Never force a promotion or remove a finalizer to clear an alert.
