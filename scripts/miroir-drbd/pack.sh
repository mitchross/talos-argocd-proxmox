#!/bin/bash
set -euo pipefail
here=$(dirname "$(realpath "$0")")
version=${KERNEL:?Set KERNEL to the guest kernel release}
mkdir -p root/{dev,proc,sys,tmp,run,var}
tar xf root.tar -C root
cp "$here/init" root/init
chmod +x root/init
cp "$here/lab.conf" root/etc/drbd.conf
for m in failover net_failover virtio_net lru_cache; do
    zstd -dc "$(modinfo -k "$version" -n "$m")" > "root/$m.ko"
done
for variant in drbd-9.3.5 fixed; do
    cp "$variant/drbd/build-$version"/{drbd,drbd_transport_tcp}.ko root
    (cd root && find . | cpio --quiet --owner=0:0 -o -H newc) > "$variant.img"
done
