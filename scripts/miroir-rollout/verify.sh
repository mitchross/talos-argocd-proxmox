#!/usr/bin/env bash
# Validate desired state and dormant checks without real registry credentials.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
bash scripts/miroir-rollout/prepare.sh "$tmp/phases"
for i in {0..14}; do
    count=$(grep -c 'node.vanillax.dev/miroir: enabled' "$tmp/phases/$i.yaml" || true)
    test "$count" = "$((i < 5 ? 0 : i <= 7 ? i - 4 : i <= 10 ? 3 : i - 7))"
done
mkdir -p "$tmp"/{infrastructure/storage,my-apps/common}
cp -R infrastructure/storage/miroir "$tmp/infrastructure/storage/"
cp -R my-apps/common/kopiur-backup "$tmp/my-apps/common/"
cd "$tmp/infrastructure/storage/miroir"
kubectl kustomize . --enable-helm > "$tmp/stage.yaml"
test "$(grep -c '^kind: PersistentVolumeClaim$' "$tmp/stage.yaml")" = 7
test "$(grep -c '^kind: Job$' "$tmp/stage.yaml")" = 140
grep -q 'name: verify-upload' "$tmp/stage.yaml"
grep -q 'runOnCreate: true' "$tmp/stage.yaml"
grep -q 'preventPodSchedulingIfMissing: true' "$tmp/stage.yaml"
grep -q 'node.vanillax.dev/miroir: enabled' "$tmp/stage.yaml"
test "$(grep -c '^kind: StorageClass$' "$tmp/stage.yaml")" = 5
test "$(grep -c '^volumeBindingMode: WaitForFirstConsumer' "$tmp/stage.yaml")" = 5
test "$(grep -c '^kind: VolumeSnapshotClass$' "$tmp/stage.yaml")" = 1
test "$(grep -c '^kind: MiroirNodeGroup$' "$tmp/stage.yaml")" = 3
test "$(grep -c 'device: /dev/disk/by-id/wwn-' "$tmp/stage.yaml")" = 2
sed -i 's/^  # - /  - /' kustomization.yaml canary/kustomization.yaml
kubectl kustomize . --enable-helm > "$tmp/full.yaml"
test "$(grep -c 'onMissingSnapshot: Fail' "$tmp/full.yaml")" = 2
grep -q 'storageClassName: miroir-staging' "$tmp/full.yaml"
if grep -Eq 'is-default-class|miroir-pilot|REPLACE_ME|piraeus-canary|gpu-worker:' "$tmp/full.yaml"; then exit 1; fi
grep -q 'kubernetes.io/hostname: hp-elite-gen13' "$tmp/full.yaml"
test "$(grep -Ec 'name: miroir-probe-[a-z0-9]+$' "$tmp/full.yaml")" = 9
test "$(grep -Eo 'name: miroir-probe-[a-z0-9]+$' "$tmp/full.yaml" | sort -u | wc -l)" = 1
echo 'Rollout renders passed'
