#!/bin/bash
# Run inside a fresh hosted job. Only copy the finished kernel package.
set -euo pipefail
base=$PWD
signer=$(modinfo -F sig_key "$(find kernel/usr/lib/modules -name dm-thin-pool.ko -print -quit)")
test -n "$signer"
check_modules() {
    local module count=0
    while IFS= read -r -d '' module; do
        test "$(modinfo -F sig_key "$module")" = "$signer"
        count=$((count + 1))
    done < <(find "$1" -type f -name '*.ko' -print0)
    test "$count" -gt 0
    echo "$1 verified $count signed modules"
}
check_modules talos-modules
mkdir -p candidates
cp drbd-lab.oci candidates/drbd.oci
for recipe in drm/i915 drm/intel-npu drivers/mei drm/amdgpu; do
    name=${recipe##*/}
    pkg="extension/$recipe/pkg.yaml"
    grep -q '^  - image: .*/kernel:' "$pkg"
    cp -R kernel/usr/lib/modules "extension/$recipe/modules"
    sed -i '/^  - image: .*\/kernel:/d; s@find /usr/lib/modules @find /pkg/modules @; s@install -D /usr/lib/modules/@install -D /pkg/modules/@' "$pkg"
    grep -q 'install -D /pkg/modules/' "$pkg"
    make -C extension "target-$name" TAG=v1.15.0 ABBREV_TAG=v1.15.0 PLATFORM=linux/amd64 \
        TARGET_ARGS="--output=type=local,dest=$base/inspect-$name"
    check_modules "inspect-$name/rootfs"
    make -C extension "target-$name" TAG=v1.15.0 ABBREV_TAG=v1.15.0 PLATFORM=linux/amd64 \
        TARGET_ARGS="--output=type=oci,dest=$base/candidates/$name.oci"
done
git init -q talos
git -C talos fetch --depth=1 https://github.com/siderolabs/talos.git refs/tags/v1.15.0:refs/tags/v1.15.0
git -C talos checkout -q v1.15.0
test "$(git -C talos rev-parse HEAD)" = b56a020b643a687ead2080f28d8eceaf88e34185
for target in installer-base imager; do
    make -C talos "target-$target" PLATFORM=linux/amd64 INSTALLER_ARCH=targetarch TAG=v1.15.0 ABBREV_TAG=v1.15.0 \
        PKG_KERNEL=matched-kernel \
        TARGET_ARGS="--build-context matched-kernel=$base/kernel --output=type=oci,dest=$base/candidates/$target.oci"
done
cp kernel/boot/vmlinuz source-version.txt candidates/
cd candidates
sha256sum *.oci vmlinuz source-version.txt > SHA256SUMS
