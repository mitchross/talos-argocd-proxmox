#!/bin/sh
set -eu
cd "${DATA_DIR:-/data}"

write_sample() {
    test ! -e "$1.bin"
    dd if=/dev/urandom of="$1.bin" bs=1M count=8
    sha256sum "$1.bin" > "$1.sha256"
    sync
    cat "$1.sha256"
    sha256sum -c "$1.sha256"
    # Keep the diskless attachment visible for replica inspection.
    sleep 60
}

case "$1" in
    gen13)
        write_sample gen13
        ;;
    dell)
        sha256sum -c gen13.sha256
        write_sample dell
        ;;
    gen12|restore)
        sha256sum -c gen13.sha256
        sha256sum -c dell.sha256
        cat gen13.sha256 dell.sha256
        ;;
    *)
        exit 2
        ;;
esac
