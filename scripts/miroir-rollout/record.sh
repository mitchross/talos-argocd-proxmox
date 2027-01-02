#!/bin/sh
set -eu
cd /data
case "$1" in
    0)
        test ! -e sample.bin && test ! -e ledger || exit 1
        dd if=/dev/urandom of=sample.bin bs=1M count=8
        sha256sum sample.bin >ledger
        ;;
    *)
        test "$(wc -l <ledger)" -eq "$((1 + $1))"
        sha256sum -c ledger >/dev/null
        ;;
esac
test ! -e "ack-$1"
dd if=/dev/urandom of="ack-$1" bs=4096 count=1
sha256sum "ack-$1" >>ledger
sync
sha256sum -c ledger >/dev/null
sha256sum sample.bin
