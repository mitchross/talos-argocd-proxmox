#!/usr/bin/env bash
# Run the pinned Omni S3 and encryption code against disposable loopback-only services.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
tmp=$(mktemp -d)
cid=""
cleanup() {
    if [[ -n "$cid" ]]; then docker stop -t 2 "$cid" >/dev/null; fi
    rm -r -- "${tmp:?}"
}
trap cleanup EXIT
cd "$tmp"
fetch() {
    curl -fsSL "$1" -o "$2"
    echo "$3  $2" | sha256sum -c -
}
fetch https://github.com/siderolabs/omni/archive/f807f1c0867fa4736bafd0425a61c17858aec9dc.tar.gz omni.tgz \
    bee4659e37f283b3c49a27dbfe32b6e150ce2379a0caaf01e5dd28f3d206fc2f
fetch https://github.com/etcd-io/etcd/releases/download/v3.7.4/etcd-v3.7.4-linux-amd64.tar.gz etcd.tgz \
    a0d47d07d081c12611fe69dc81a16ae8dd758401c0fe3a83d508823a1dac558e
mkdir omni
tar xf omni.tgz -C omni --strip-components=1
tar xf etcd.tgz
jq -n --arg user omni-lab -f "$here/bucket.jq" >deny.json
pkg=internal/backend/runtime/omni/controllers/omni/etcdbackup/store
cp "$here/roundtrip_test.go" "omni/$pkg/"
(cd omni && CGO_ENABLED=0 go test -mod=readonly -c -o ../check "./$pkg")

RUSTFS_ACCESS_KEY=synthetic
RUSTFS_SECRET_KEY=$(openssl rand -hex 24)
LAB_KEY=$(openssl rand -hex 20)
export RUSTFS_ACCESS_KEY RUSTFS_SECRET_KEY LAB_KEY
cid=$(docker run --rm -d --network none -e RUSTFS_ACCESS_KEY -e RUSTFS_SECRET_KEY -e LAB_KEY \
    --tmpfs /data:uid=10001,gid=10001,mode=0700 -e HOME=/tmp \
    rustfs/rustfs:1.0.7@sha256:69bd3c4d8d79b74723bfd68c9fbd9085155d4d4b44a5a136d87502f3075cc68c)
for f in deny.json check etcd-v3.7.4-linux-amd64/{etcd,etcdutl,etcdctl} "$here"/{policy.json,lifecycle.json,exercise.sh}; do
    docker cp "$f" "$cid:/tmp/"
done
for _ in {1..30}; do
    if docker exec "$cid" curl -fsS http://127.0.0.1:9000/health >/dev/null 2>&1; then break; fi
    sleep .4
done
docker exec "$cid" sh -ec '
    cd /tmp
    export PATH=/tmp:$PATH
    rc alias set lab http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY"
    rc mb lab/omni-etcd
    rc version enable lab/omni-etcd
    rc version info lab/omni-etcd | grep "Versioning: Enabled"
    rc admin user add lab omni-lab "$LAB_KEY"
    rc admin policy create lab omni-backup policy.json
    rc admin policy attach lab omni-backup --user omni-lab
    rc ilm rule import lab/omni-etcd lifecycle.json
    rc ilm rule export lab/omni-etcd >readback.json
    cmp lifecycle.json readback.json
    rc admin service-account create lab broad-service "$LAB_KEY" >/dev/null
    rc alias set service http://127.0.0.1:9000 broad-service "$LAB_KEY"
    rc admin user add lab unrelated "$LAB_KEY"
    rc admin policy attach lab readwrite --user unrelated
    rc alias set shared http://127.0.0.1:9000 unrelated "$LAB_KEY"
    rc alias set controller http://127.0.0.1:9000 omni-lab "$LAB_KEY"
    echo sample | rc pipe controller/omni-etcd/check
    test "$(rc cat shared/omni-etcd/check)" = sample
    test "$(rc cat service/omni-etcd/check)" = sample
    rc anonymous set-json deny.json lab/omni-etcd
    test "$(rc cat controller/omni-etcd/check)" = sample
    test "$(rc cat lab/omni-etcd/check)" = sample
    denied() {
        if "$@" >response 2>&1; then exit 1; fi
        grep -q "403.*AccessDenied" response
    }
    for id in shared service; do
        denied rc cat "$id/omni-etcd/check"
        denied rc ls "$id/omni-etcd"
        echo other | denied rc pipe "$id/omni-etcd/other"
    done
    rc anonymous get-json lab/omni-etcd >/dev/null
    echo "PASS broad S3 user and root service account denied list, read and upload"
    sh exercise.sh
'
