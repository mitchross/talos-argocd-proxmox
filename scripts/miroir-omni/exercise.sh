#!/bin/sh
# Entrypoint of a disposable client container sharing only the RustFS loopback network.
set -eu
cd /tmp
start() {
    etcd --data-dir "$1" --log-level error >/tmp/etcd.log 2>&1 &
    pid=$!
    for _ in $(seq 1 20); do
        if etcdctl --command-timeout=1s endpoint health >/dev/null 2>&1; then return; fi
        sleep 1
    done
    cat /tmp/etcd.log
    exit 1
}
stop() {
    kill "$pid"
    wait "$pid" || test "$?" = 143
}
start original
etcdctl put /lab/version before
for n in $(seq 1 24); do
    dd if=/dev/urandom bs=524288 count=1 2>/dev/null | etcdctl put "/lab/block/$n" >/dev/null
done
etcdctl get /lab/block/ --prefix --print-value-only >expected
etcdctl snapshot save source.db
etcdctl put /lab/version after
stop
check -test.v -test.run '^TestRustFSRoundTrip$' -test.timeout 90s
sha256sum source.db restored.db
etcdutl snapshot status restored.db -w table
etcdutl snapshot restore restored.db --data-dir recovered
start recovered
test "$(etcdctl get /lab/version --print-value-only)" = before
etcdctl get /lab/block/ --prefix --print-value-only >actual
cmp expected actual
stop
echo "PASS isolated etcd restoration"
