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
