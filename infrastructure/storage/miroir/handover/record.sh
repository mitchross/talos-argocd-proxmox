#!/bin/sh
set -eu
cd /data
case "$1" in
    retry)
        test "$(wc -l <ledger)" -eq 122
        sha256sum -c ledger >/dev/null
        if test ! -e retry.sha256; then
            sha256sum ledger >retry.sha256
            sync
            exit 42
        fi
        sha256sum -c retry.sha256
        exit 0
        ;;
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
