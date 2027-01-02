#!/bin/sh
# Run from the management shell after Argo CD syncs the whole application.
set -eu
backup=restore-canary-data-daily-20270102034300
state=$(kubectl -n restore-canary get "snapshot.kopiur.home-operations.com/$backup" \
    restore.kopiur.home-operations.com/miroir-check pvc/miroir-check job/miroir-check \
    pvc/restore-canary-data -o json)
volume=$(printf '%s' "$state" | jq -er --arg backup "$backup" '
    .items | INDEX(.kind + "/" + .metadata.name) as $objects |
    $objects["Snapshot/" + $backup] as $s |
    $objects["Restore/miroir-check"] as $r |
    $r.status.claims["miroir-check"] as $claim |
    $objects["PersistentVolumeClaim/miroir-check"] as $new |
    $objects["PersistentVolumeClaim/restore-canary-data"] as $old |
    $objects["Job/miroir-check"] as $job |
    select($s.status.phase == "Succeeded" and $s.status.stats.sizeBytes == 329 and
        ($s.status.snapshot.kopiaSnapshotID | type == "string" and length > 0) and
        $s.status.snapshot.identity.sourcePath == "/pvc/restore-canary-data" and
        $r.spec.source.snapshotRef.name == $backup and $r.spec.policy.onMissingSnapshot == "Fail" and
        $r.status.phase == "Completed" and $claim.phase == "Populated" and
        $claim.uid == $new.metadata.uid and $claim.resolved.kopiaSnapshotID == $s.status.snapshot.kopiaSnapshotID and
        $claim.resolved.identity.sourcePath == "/pvc/restore-canary-data" and
        $new.status.phase == "Bound" and $new.spec.storageClassName == "miroir-standard" and
        $new.spec.dataSourceRef.name == "miroir-check" and $old.spec.volumeName != $new.spec.volumeName and
        $old.status.phase == "Bound" and $old.spec.storageClassName == "longhorn" and
        $job.status.succeeded == 1 and $job.status.completionTime >= $new.metadata.creationTimestamp) |
    $new.spec.volumeName
') || { echo "Check the source backup, restore pin, PVCs and reader Job" >&2; exit 1; }
kubectl get miroirvolume "$volume" -o json | jq -e '
    .status.phase == "Ready" and .status.readyReplicas == "2/2" and
    ([.status.perNode | to_entries[] | select(.value.connected and .value.diskState == "UpToDate"
        and .value.splitBrain == false) | .key] | sort) == ["hp-elite-gen12", "hp-elite-gen13"]
'
kubectl -n restore-canary logs job/miroir-check
