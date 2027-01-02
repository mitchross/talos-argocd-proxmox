#!/bin/bash
# Export the matching kernel from the cached package build without exporting its signing key.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
make -C pkgs target-kernel PLATFORM=linux/amd64 TARGET_ARGS="--output=type=local,dest=$PWD/kernel"
mkdir -p guest/{dev,proc,sys,tmp,run,var}
docker run --rm alpine:3.25.1 sh -ec 'apk add drbd-utils=9.36.0-r0 >/dev/null; tar cf - bin sbin usr lib etc' | tar xf - -C guest
cp "$here/init" guest/init
chmod +x guest/init
cp "$here/lab.conf" guest/etc/drbd.conf
for m in virtio_pci_modern_dev virtio_pci_legacy_dev virtio_pci virtio_blk virtio_net; do
    cp "$(find kernel/usr/lib/modules -name "$m.ko")" guest/
done
cp talos-modules/usr/lib/modules/7.3.10-talos/extras/{drbd,drbd_transport_tcp}.ko guest/
(cd guest && find . | cpio --quiet --owner=0:0 -o -H newc) > talos.img
# The stock control differs only in the two DRBD modules.
crane export ghcr.io/siderolabs/drbd@sha256:367f9e1df51be8eab2325ef393eee29d1fb1763b15d2d827ca9b0034c7e5aa2b stock.tar
mkdir -p control
cp -R guest/. control/
for module in drbd drbd_transport_tcp; do
    tar -xOf stock.tar "rootfs/usr/lib/modules/7.3.10-talos/extras/$module.ko" >"control/$module.ko"
done
(cd control && find . | cpio --quiet --owner=0:0 -o -H newc) > talos-stock.img
