#!/bin/bash
# Rehearse every Git diff on a private copy with example registry settings.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp"/{infrastructure/storage,omni/cluster-template/patches,my-apps/common}
cp -R infrastructure/storage/{miroir,piraeus-datastore} "$tmp/infrastructure/storage/"
cp -R my-apps/common/kopiur-backup "$tmp/my-apps/common/"
cp omni/cluster-template/cluster-template-prod-v2.yaml "$tmp/omni/cluster-template/"
cp omni/cluster-template/patches/{threadripper-gpu-workers,piraeus,miroir}.yaml "$tmp/omni/cluster-template/patches/"
cp omni/cluster-template/patches/docker-hub-auth.yaml.example "$tmp/omni/cluster-template/patches/docker-hub-auth.yaml"
for patch in scripts/miroir-rollout/*.patch; do
    echo "$patch"
    if [[ "$patch" == */01-backup.patch ]] && git -C "$tmp" apply --check --reverse - < "$PWD/$patch" 2>/dev/null; then
        omnictl cluster template validate -f "$tmp/omni/cluster-template/cluster-template-prod-v2.yaml"
        continue
    fi
    case "$patch" in
        */06-*) if grep -q '^+ .*miroir: enabled' "$patch"; then exit 1; fi ;;
        */07-*) test "$(grep -c '^+ .*miroir: enabled' "$patch")" = 1 ;;
    esac
    (cd "$tmp" && git apply - < "$OLDPWD/$patch")
    case "$patch" in
        *backup*|*/06-*|*/07-*) omnictl cluster template validate -f "$tmp/omni/cluster-template/cluster-template-prod-v2.yaml" ;;
        *) kustomize build "$tmp/infrastructure/storage/piraeus-datastore" --enable-helm > "$tmp/old.yaml"
           if grep -q '^kind: PersistentVolumeClaim' "$tmp/old.yaml"; then exit 1; fi ;;
    esac
done
cd "$tmp/infrastructure/storage/miroir"
kustomize build . --enable-helm > "$tmp/stage.yaml"
if grep -Eq '^kind: (MiroirNode(Group)?|StorageClass|PersistentVolumeClaim|Job|VolumeSnapshotClass)$' "$tmp/stage.yaml"; then exit 1; fi
sed -i 's/^  # - /  - /' kustomization.yaml canary/kustomization.yaml
kustomize build . --enable-helm > "$tmp/full.yaml"
grep -q 'preventPodSchedulingIfMissing: true' "$tmp/full.yaml"
grep -q 'onMissingSnapshot: Fail' "$tmp/full.yaml"
grep -q 'storageClassName: miroir-staging' "$tmp/full.yaml"
test "$(grep -c '^kind: StorageClass$' "$tmp/full.yaml")" = 3
test "$(grep -c '^kind: MiroirNodeGroup$' "$tmp/full.yaml")" = 3
test "$(grep -c 'device: /dev/disk/by-id/wwn-' "$tmp/full.yaml")" = 2
if grep -Eq 'is-default-class|miroir-pilot|REPLACE_ME' "$tmp/full.yaml"; then exit 1; fi
grep -q 'kubernetes.io/hostname: hp-elite-gen13' "$tmp/full.yaml"
if grep -q 'gpu-worker:' "$tmp/full.yaml"; then exit 1; fi
echo 'Rollout renders passed'
