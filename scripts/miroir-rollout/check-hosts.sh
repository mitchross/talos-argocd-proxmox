#!/usr/bin/env bash
# Pin the reviewed stock release. Keep the lab installer out of the fleet.
set -euo pipefail
expected=885F5C50621808D5E97A692
failed=0
for host in hp-elite-gen12 hp-elite-gen13 mini-pc-dell-ultra-worker; do
    ip=$(kubectl get node "$host" -o json | jq -er '[.status.addresses[] | select(.type=="InternalIP").address] | select(length==1) | .[0]')
    src=$(talosctl -n "$ip" read /sys/module/drbd/srcversion)
    helper=$(talosctl -n "$ip" read /sys/module/drbd/parameters/usermode_helper)
    signed=$(talosctl -n "$ip" get securitystate -o json | jq -er '.spec.moduleSignatureEnforced')
    installed=$(talosctl -n "$ip" get extensions -o json)
    extensions=$(jq -r '.spec.metadata.name' <<<"$installed")
    version=$(jq -er '.spec.metadata | select(.name=="drbd") | .version' <<<"$installed")
    os=$(kubectl get node "$host" -o json | jq -er '.status.nodeInfo.osImage')
    if [[ $version != 9.3.5-v1.15.0 || $os != 'Talos (v1.15.0)' ]]; then failed=1; fi
    required=(drbd i915 intel-ucode iscsi-tools nfs-utils nfsrahead util-linux-tools)
    if [[ $host != hp-elite-gen13 ]]; then required+=(realtek-firmware); fi
    if [[ $host == mini-pc-dell-ultra-worker ]]; then required+=(intel-npu mei); fi
    for extension in "${required[@]}"; do
        if ! grep -Fxq "$extension" <<<"$extensions"; then
            echo "$host missing $extension" >&2
            failed=1
        fi
    done
    echo "$host OS=$os extension=$version DRBD=$src helper=$helper signatureEnforced=$signed"
    if [[ $src != "$expected" || $helper != disabled || $signed != true ]]; then failed=1; fi
done
exit "$failed"
