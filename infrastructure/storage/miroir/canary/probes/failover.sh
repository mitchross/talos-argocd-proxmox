#!/bin/sh
set -eu
cd /data
sha256sum -c gen13.sha256
sha256sum -c dell.sha256
case "$1" in
    write)
        test ! -e survivor.bin && test ! -e survivor.sha256 || exit 1
        dd if=/dev/urandom of=survivor.bin bs=1M count=16
        sha256sum survivor.bin > survivor.sha256
        sync
        ;;
    read) ;;
    *) exit 2 ;;
esac
sha256sum -c survivor.sha256
cat gen13.sha256 dell.sha256 survivor.sha256
