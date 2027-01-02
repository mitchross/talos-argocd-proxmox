#!/usr/bin/env bash
# Compare against modinfo -F srcversion from the independently reviewed factory build.
set -euo pipefail
expected=${1:?Pass the approved DRBD srcversion}
[[ $expected =~ ^[[:xdigit:]]{1,24}$ && $expected != 885F5C50621808D5E97A692 ]] || exit 2
failed=0
for host in hp-elite-gen12 hp-elite-gen13 mini-pc-dell-ultra-worker; do
    ip=$(kubectl get node "$host" -o json | jq -er '[.status.addresses[] | select(.type=="InternalIP").address] | select(length==1) | .[0]')
    src=$(talosctl -n "$ip" read /sys/module/drbd/srcversion)
    helper=$(talosctl -n "$ip" read /sys/module/drbd/parameters/usermode_helper)
    signed=$(talosctl -n "$ip" get securitystate -o json | jq -er '.spec.moduleSignatureEnforced')
    extensions=$(talosctl -n "$ip" get extensions -o json | jq -r '.spec.metadata.name')
    required=(drbd i915 intel-ucode iscsi-tools nfs-utils nfsrahead util-linux-tools)
    if [[ $host != hp-elite-gen13 ]]; then required+=(realtek-firmware); fi
    if [[ $host == mini-pc-dell-ultra-worker ]]; then required+=(intel-npu mei); fi
    for extension in "${required[@]}"; do
        if ! grep -Fxq "$extension" <<<"$extensions"; then
            echo "$host missing $extension" >&2
            failed=1
        fi
    done
    echo "$host DRBD=$src helper=$helper signatureEnforced=$signed"
    if [[ $src != "$expected" || $helper != disabled || $signed != true ]]; then failed=1; fi
done
exit "$failed"
