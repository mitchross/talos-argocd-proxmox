#!/bin/bash
set -euo pipefail
git init -q extension
git -C extension fetch --depth=1 https://github.com/siderolabs/extensions.git 809d6472bb31cc8e1aea7750ba3bdab932c44f36
git -C extension checkout -q FETCH_HEAD
test -n "$(find talos-modules/usr/lib/modules -name drbd.ko -print -quit)"
cp -R talos-modules/usr/lib/modules extension/storage/drbd/
# Use the local package and keep the stock extension validator.
sed -i '/^ - image: .*drbd-pkg:/d; s@cp -R /usr/lib/modules/@cp -R /pkg/modules/@' extension/storage/drbd/pkg.yaml
sed -i 's/DRBD_DRIVER_VERSION: 9.3.5 /DRBD_DRIVER_VERSION: 9.3.5-171.0c1d6ca /' extension/Pkgfile
make -C extension target-drbd TAG=v1.15.0 ABBREV_TAG=v1.15.0 PLATFORM=linux/amd64 \
    TARGET_ARGS="--output=type=oci,dest=$PWD/drbd-lab.oci"
sha256sum drbd-lab.oci
