#!/usr/bin/env bash
# Produce one cumulative Omni template per worker change without syncing it.
set -euo pipefail
umask 077
out=${1:?Pass a new directory outside the checkout}
mkdir -m 700 -- "$out"
out=$(cd "$out" && pwd)
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -r -- "$tmp"' EXIT
src=omni/cluster-template
template=$src/cluster-template-prod-v2.yaml
mkdir -p "$tmp/$src" "$out/patches"
cp "$template" "$tmp/$template"
cp "$src"/patches/{threadripper-gpu-workers,piraeus,miroir}.yaml "$out/patches/"
cp "$src/patches/docker-hub-auth.yaml.example" "$out/patches/docker-hub-auth.yaml"
steps=(06-1 06-2 06-3 06-6 07-1 07-2 07-3 06-4 06-5 06-7 07-4 07-5 07-6 07-7)
for ((i=${#steps[@]}; i>=0; i--)); do
    cp "$tmp/$template" "$out/$i.yaml"
    omnictl cluster template validate -f "$out/$i.yaml"
    if ((i > 0)); then
        patch=(scripts/miroir-rollout/"${steps[i-1]}"-*.patch)
        test "${#patch[@]}" = 1
        git -C "$tmp" apply --reverse - < "${patch[0]}"
    fi
done
# Withdrawing only the agent leaves the MiroirNode, all replicas and the worker in place.
sed '/^- name: hp-elite-gen12-worker$/,/^-/s|node.vanillax.dev/miroir: enabled|node.vanillax.dev/miroir: maintenance|' \
    "$out/7.yaml" > "$out/7-maintenance.yaml"
test "$(grep -c 'node.vanillax.dev/miroir: maintenance' "$out/7-maintenance.yaml")" = 1
omnictl cluster template validate -f "$out/7-maintenance.yaml"
rm -- "$out/patches/docker-hub-auth.yaml"
echo "Validated phases 0 to 14. Install the protected registry patch before diff or sync."
