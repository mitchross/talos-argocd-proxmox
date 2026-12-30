# Move a PVC to another StorageClass

Move one protected PVC to a different StorageClass, for example from `longhorn` to `longhorn-wired-ha`.
The move recreates the PVC and its `Restore`. Verify the backup before deleting either object.

![For protected Longhorn data, the mover reads the CSI snapshot through a temporary volume. The backup reaches the Kopia repository on RustFS.](../../assets/figures/backup.svg)
![A mover copies the backup into the waiting volume before it binds.](../../assets/figures/restore.svg)

[Check prerequisites](#before-you-start) · [Test the target class](#prove-the-target-class) · [Check the rollback](#if-a-step-fails-or-to-roll-back)

Kubernetes does not let you change `spec.storageClassName` on an existing PVC. This procedure uses
restore-before-bind, the same flow that the cluster uses for disaster recovery.
You take a backup, delete the PVC and its `Restore`, and let Argo CD recreate both. kopiur
then fills the volume on the target class from that backup before the PVC binds.

## Before you start

Inspect the current resources with read-only access. Replace `<ns>` with the app namespace.
Compare the live names with the app manifests. Record the claim, volume, deployment, selector and `Restore`.

```sh
kubectl -n <ns> get deploy,pod,pvc,restore
kubectl -n <ns> get snapshot --sort-by=.metadata.creationTimestamp
kubectl get storageclass
```

Check each item. Do not start the cutover until all are true.

- The target class creates volumes and places replicas as you expect. Prove it with a
  disposable PVC first (see [Prove the target class](#prove-the-target-class)).
- The PVC uses the `kopiur-backup` component. It has a `SnapshotPolicy`, a
  `SnapshotSchedule`, a `Restore`, and a `dataSourceRef` that points at the `Restore`.
- The last scheduled `Snapshot` is `Succeeded` and the Longhorn volume is `healthy`.
- The workload has a single writer that you can pause. A Postgres Deployment qualifies.
- A Git change that sets the target `storageClassName` on the PVC is merged. Until you
  recreate the PVC, Argo CD reports that the PVC fails to sync ("field is immutable").
  That is expected. Run the cutover right after the merge.

## Prove the target class

!!! warning "Use an isolated test namespace"
    Get approval for the test. Confirm `sc-canary` does not exist before creating it.
    Stop on any failed command. Replace `<new-class>` in the example first.

Create a throwaway PVC on the target class, write a file with a checksum, and list where
Longhorn put the replicas:

```sh
kubectl create ns sc-canary
kubectl -n sc-canary apply -f - <<'YAML'
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: canary }
spec: { accessModes: [ReadWriteOnce], storageClassName: <new-class>, resources: { requests: { storage: 2Gi } } }
YAML
kubectl -n sc-canary run writer --image=busybox:1.37 --restart=Never --overrides='{"spec":{"containers":[{"name":"w","image":"busybox:1.37","command":["sh","-c","head -c 64M /dev/urandom >/data/blob; cd /data && sha256sum blob >blob.sha; sync; sleep 3600"],"volumeMounts":[{"name":"d","mountPath":"/data"}]}],"volumes":[{"name":"d","persistentVolumeClaim":{"claimName":"canary"}}]}}'
```

Wait for the writer to run and finish writing the checksum. Verify the file before testing the replica placement.

```sh
kubectl -n sc-canary exec writer -- sh -c 'cd /data && sha256sum -c blob.sha'
PV=$(kubectl -n sc-canary get pvc canary -o jsonpath='{.spec.volumeName}')
kubectl -n longhorn-system get replicas.longhorn.io -l longhornvolume=$PV -o custom-columns='NAME:.metadata.name,NODE:.spec.nodeID,STATE:.status.currentState'
```

Expect `blob: OK`. Confirm that the replica count, nodes and disks match the target class.
If the volume has only one replica, there is no spare copy. Do not delete replicas to test placement.

!!! warning "Remove only the disposable test"
    Confirm that `sc-canary` contains only the test resources you created. Deleting it also removes its claim.

```sh
kubectl delete ns sc-canary
```

## Cutover for a Postgres volume { #cutover-worked-example-temporaltemporal-postgres-data }

The [Temporal claim](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/development-infra/temporal/postgres-19/pvc.yaml)
is `temporal-postgres-19-data`. Its `Restore` is `temporal-postgres-19-data-restore`.
Replace `<deployment>` with the database Deployment name, `temporal-postgres-19` in this example.
The option `-c postgres` selects the database container. The claim already uses `longhorn-wired-ha`.

Use these names to understand the example. Substitute the reviewed namespace, claim, restore, Argo CD Application and deployment names.
Replace `<app-label>` with the database pod's `app` label. The SQL example assumes the Temporal database and role.

!!! danger "The cutover disconnects clients and deletes the old volume"
    Get approval for the outage and data recovery point. Confirm that only the intended database matches the selector.
    Do not use these steps for an app with other writers. Keep clients blocked until you verify the recovered data.

1. Leave the reclaim policy of the old PV alone. Your fallback is the pinned cutover
    backup from step 3, not the old volume. Do not patch the old PV to `Retain`. With the
    class's `Delete` reclaim policy, Kubernetes and Longhorn remove the old volume as soon
    as the PVC is gone, so you clean up nothing by hand. The pinned backup holds the exact
    pre-cutover bytes outside the cluster.

2. Stop the writers without touching the pod. Apply a Cilium `ingressDeny` policy, then
    end the open database sessions. A plain Kubernetes NetworkPolicy with no ingress rules
    does **not** block traffic here, because the cluster's Cilium allow rules still admit
    it and clients reconnect within seconds. A Cilium deny rule overrides every allow rule.
    Each client that you disconnect tries to reconnect and meets the deny rule. Argo CD
    does not manage this policy, so Argo CD will not remove it for you.

    ```sh
    kubectl -n <ns> apply -f - <<'YAML'
    apiVersion: cilium.io/v2
    kind: CiliumNetworkPolicy
    metadata: { name: cutover-quiesce }
    spec:
      endpointSelector: { matchLabels: { app: <app-label> } }
      ingressDeny:
        - fromEntities: [all]
    YAML
    kubectl -n <ns> exec deploy/<deployment> -c postgres -- psql -U temporal -d temporal -c \
      "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid() AND client_addr IS NOT NULL AND client_addr NOT IN ('127.0.0.1'::inet, '::1'::inet);"
    kubectl -n <ns> exec deploy/<deployment> -c postgres -- psql -U temporal -d temporal -c \
      "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid() AND client_addr IS NOT NULL AND client_addr NOT IN ('127.0.0.1'::inet, '::1'::inet);"
    ```

    Expect `0` remote clients. Run the count again ten seconds later and expect `0` again.
    Both queries skip Unix sockets and the two loopback addresses used by local clients.
    Temporal's `postgres-exporter` connects to `localhost:5432`. Check the remaining sessions.

    ```sh
    kubectl -n <ns> exec deploy/<deployment> -c postgres -- psql -U temporal -d temporal -c \
      "SELECT usename, application_name, client_addr, state FROM pg_stat_activity WHERE backend_type='client backend';"
    ```

    Confirm that only the exporter and your checks remain. Stop if you cannot identify a session or any writer reconnects.

3. Take the cutover backup. A hand-made `Snapshot` object reuses the `SnapshotPolicy`
    (hooks, identity, mover uid). `deletionPolicy: Retain` keeps the Kopia snapshot if
    someone later deletes the object. `pin: true` exempts it from retention.

    ```sh
    kubectl -n <ns> apply -f - <<'YAML'
    apiVersion: kopiur.home-operations.com/v1alpha1
    kind: Snapshot
    metadata: { name: <pvc>-cutover }
    spec:
      policyRef: { name: <pvc> }
      deletionPolicy: Retain
      pin: true
    YAML
    kubectl -n <ns> get snapshot <pvc>-cutover -o jsonpath='{.status.phase} {.status.snapshot.kopiaSnapshotID}{"\n"}'
    ```

    Wait for `Succeeded` and record the Kopia ID. If the ID is missing, stop.
    Retention pinning preserves the backup. It does not force the next `Restore` to select that backup.

4. Make Argo CD read the target class, then delete the `Restore`, the PVC and the pod.
    Argo CD can keep an old render for minutes after a merge. From that render it
    recreates the PVC on the **old** class. Hard-refresh the Application. Wait until the
    PVC shows `OutOfSync`, which means the desired state differs from the live PVC. Delete
    nothing before that. Delete the `Restore` first. A `Restore` chooses its backup once,
    when it is created, and never chooses again, so a leftover `Restore` fills the volume
    from an old backup. Delete the pod too, because PVC protection keeps the PVC while a
    pod uses it.

    ```sh
    kubectl -n argocd annotate application <app> argocd.argoproj.io/refresh=hard --overwrite
    kubectl -n argocd get application <app> -o json | jq -r '.status.resources[] | select(.kind=="PersistentVolumeClaim") | "\(.name) \(.status)"'   # <pvc> OutOfSync
    OLD_PV=$(kubectl -n <ns> get pvc <pvc> -o jsonpath='{.spec.volumeName}')
    ```

    Confirm the desired class in the Argo CD diff. Verify the backup ID again and get approval to delete this claim.
    Run one deletion at a time. Stop on any error.

    ```sh
    kubectl -n <ns> delete restore <restore>
    kubectl -n <ns> delete pvc <pvc> --wait=false
    kubectl -n <ns> delete pod -l app=<app-label>
    kubectl get pv $OLD_PV                 # NotFound once the claim is gone (reclaim Delete)
    kubectl -n argocd annotate application <app> argocd.argoproj.io/refresh=normal --overwrite
    ```

5. Check which backup the recreated `Restore` chose before you check the data.

    ```sh
    kubectl -n <ns> get restore <restore> -o jsonpath='{.status.resolved.pinnedAt} {.status.resolved.kopiaSnapshotID}{"\n"}'
    kubectl -n <ns> get pvc <pvc> -o jsonpath='{.status.phase} {.spec.storageClassName}{"\n"}'
    ```

    Expect the Kopia ID from step 3 and a `pinnedAt` time later than that backup. Expect
    the PVC to go from `Pending` to `Bound` on the target class. A fast bind alone cannot tell you whether the mover copied data.
    Stop if the ID differs or the result is `NoSnapshot`.

6. Verify the volume and the database.

    ```sh
    NEW_PV=$(kubectl -n <ns> get pvc <pvc> -o jsonpath='{.spec.volumeName}')
    kubectl -n longhorn-system get replicas.longhorn.io -l longhornvolume=$NEW_PV -o custom-columns='NODE:.spec.nodeID,STATE:.status.currentState'
    kubectl -n <ns> logs deploy/<deployment> -c postgres | grep -E "redo done|ready to accept"
    kubectl -n <ns> exec deploy/<deployment> -c postgres -- psql -U temporal -d temporal -tc "SELECT pg_is_in_recovery();"
    ```

    Check replica placement, database readiness and the query result `f`. Confirm a known record from before the backup.

7. Release the writers and check Temporal.

    ```sh
    kubectl -n <ns> delete ciliumnetworkpolicy cutover-quiesce
    kubectl -n <ns> exec deploy/temporal-admintools -- temporal operator cluster health   # SERVING
    kubectl -n <ns> exec deploy/temporal-admintools -- temporal schedule list --namespace default
    kubectl -n <ns> exec deploy/temporal-admintools -- tdbg dlq list                     # count unchanged
    ```

    A past `NextRunTime` alone cannot prove that a timer is lost.
    Check workflow history, service health and the schedule's pause state first.
    Only with approval, pause and resume an affected active schedule if the timer is missing.
    Never resume an intentionally paused schedule.

    ```sh
    kubectl -n <ns> exec deploy/temporal-admintools -- temporal schedule toggle --schedule-id <id> --namespace default --pause --reason "re-arm timer"
    kubectl -n <ns> exec deploy/temporal-admintools -- temporal schedule toggle --schedule-id <id> --namespace default --unpause --reason "re-arm timer"
    kubectl -n <ns> exec deploy/temporal-admintools -- temporal schedule describe --schedule-id <id> --namespace default -o json | jq '.info.futureActionTimes[0]'   # in the future
    ```

8. Confirm that the volume on the target class backs up. There is no old volume to remove, because step 4 deleted it.

    ```sh
    kubectl -n <ns> get snapshot --sort-by=.metadata.creationTimestamp
    ```

    Check for a `Succeeded` run of this claim's policy after the cutover.

## If a step fails, or to roll back

| Situation | What to do |
|---|---|
| You stop before deletion | Check the original database and undo the class change through Git. Remove the temporary deny rule once the original data is safe. |
| The claim stays `Pending` | Inspect events and `Restore` conditions. Check repository access and [mover permissions](kopiur-mover-permissions.md). |
| The wrong ID was selected | Keep clients blocked. Preserve both backups. Plan recovery from the recorded ID before recreating any object. |
| You need the old class | Revert the class change through a PR. Check the desired class and chosen backup before a second approved cutover. |
| Writes have resumed | Stop and reconcile later writes before rolling back. An older backup omits them. |

## Related

- [Pick a StorageClass](storage-tiers.md) describes each class.
- [How kopiur backup and restore work](kopiur-backup-architecture.md) and
  [disaster recovery](../../disaster-recovery.md) explain restore-before-bind and how a
  `Restore` chooses its backup.
- The worked example manifests are `my-apps/development-infra/temporal/postgres-19/pvc.yaml`
  and [the backup rules](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/development-infra/temporal/kopiur/temporal-postgres-19-data.yaml).
