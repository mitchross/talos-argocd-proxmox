#!/bin/bash
# Run from an empty scratch directory. Never load the resulting modules on the host.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
[[ -z $(ls -A) ]] || { echo "Use an empty directory" >&2; exit 1; }
curl -fsSL https://pkg.linbit.com/downloads/drbd/9/drbd-9.3.5.tar.gz -o drbd.tgz
gh api repos/LINBIT/drbd/commits/0c1d6ca4fdd8e0c9a5e9939dd7b7b2bba4a46e41 \
    -H 'Accept: application/vnd.github.patch' > fix.patch
sha256sum -c <<'SUMS'
9153b96feb3c9e47ad3de31c2eb0f8b5f6ae0486ff6fcad55a3738cb75831ea1  drbd.tgz
40a7246e617feeb4e40d25fe0cd9436c6ea3b512606b3bed3bed2d23befc76ec  fix.patch
SUMS
if [[ ${1:-} == talos ]]; then
    git init -q pkgs
    git -C pkgs fetch --depth=1 https://github.com/siderolabs/pkgs.git 5d965caf48f547123b3fa4932cd29be6f9aae35b
    git -C pkgs checkout -q FETCH_HEAD
    # Linux 7.3 objtool can request a signal stack below the hosted CPU minimum.
    gh api repos/torvalds/linux/commits/244c6190fc44547c5bd8e5a9d927aa354bbf8737 \
        -H 'Accept: application/vnd.github.patch' > objtool.patch
    test "$(grep '^diff --git ' objtool.patch)" = 'diff --git a/tools/objtool/signal.c b/tools/objtool/signal.c'
    cp objtool.patch pkgs/kernel/build/patches/0023-objtool-signal-stack.patch
    cp fix.patch pkgs/drbd/171.patch
    sed -i '/tar -xzf drbd.tar.gz --strip-components=1/a\        patch -p1 < /pkg/171.patch' pkgs/drbd/pkg.yaml
    grep -Fq 'patch -p1 < /pkg/171.patch' pkgs/drbd/pkg.yaml
    make -C pkgs target-drbd-pkg PLATFORM=linux/amd64 TARGET_ARGS="--output=type=local,dest=$PWD/talos-modules"
    bash "$here/extension.sh"
    exit
fi
tar xf drbd.tgz
tar xf drbd.tgz --transform=s/drbd-9.3.5/fixed/
patch -d fixed -p1 <fix.patch
for variant in drbd-9.3.5 fixed; do
    (cd "$variant" && make -j6 KDIR="/lib/modules/${KERNEL:?}/build" module)
done
docker run --rm alpine:3.25.1 sh -ec 'apk add drbd-utils=9.36.0-r0 >/dev/null; tar cf - bin sbin usr lib etc' >root.tar
bash "$here/pack.sh"
