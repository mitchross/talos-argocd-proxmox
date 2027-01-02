#!/usr/bin/env bash
# Cold restore using synthetic data, no host ports, and no cluster or shared cache.
set -euo pipefail
tmp=$(mktemp -d)
cid=""
cleanup() {
    if [[ -n $cid ]]; then docker stop -t 2 "$cid" >/dev/null; fi
    rm -r -- "${tmp:?}"
}
trap cleanup EXIT
RUSTFS_ACCESS_KEY=synthetic
RUSTFS_SECRET_KEY=$(openssl rand -hex 24)
KOPIA_PASSWORD=$(openssl rand -hex 24)
export RUSTFS_ACCESS_KEY RUSTFS_SECRET_KEY KOPIA_PASSWORD
mkdir "$tmp"/{upload,restore,source,recovered}
cid=$(docker run --rm -d --network none -e RUSTFS_ACCESS_KEY -e RUSTFS_SECRET_KEY \
    --tmpfs /data:uid=10001,gid=10001,mode=0700 rustfs/rustfs:1.1.0)
for _ in {1..30}; do
    if docker exec "$cid" curl -fsS http://127.0.0.1:9000/health >/dev/null 2>&1; then break; fi
    sleep .4
done
docker exec "$cid" sh -ec 'curl --fail-with-body -sS --aws-sigv4 aws:amz:us-east-1:s3 \
    -u "$RUSTFS_ACCESS_KEY:$RUSTFS_SECRET_KEY" -X PUT http://127.0.0.1:9000/miroir-disposable'
repo=(s3 --bucket=miroir-disposable --prefix=kopiur/ --region=us-east-1 --endpoint=127.0.0.1:9000
      --disable-tls --access-key="$RUSTFS_ACCESS_KEY" --secret-access-key="$RUSTFS_SECRET_KEY")
kop() {
    local instance="$1"
    shift
    local mount="$tmp/recovered:/recovered"
    if [[ $instance = upload ]]; then mount="$tmp/source:/source:ro"; fi
    timeout 90s docker run --rm --network "${cid:+container:}${cid:-none}" -u "$(id -u):$(id -g)" \
        -e HOME=/tmp -e USER=synthetic -e KOPIA_PASSWORD -e KOPIA_LOG_DIR=/tmp \
        -e KOPIA_CACHE_DIRECTORY=/tmp/cache -v "$tmp/$instance:/app/config" -v "$mount" \
        kopia/kopia:0.23.1 "$@"
}
for title in gpu dell; do dd if=/dev/urandom of="$tmp/source/$title.bin" bs=1M count=8 status=none; done
(cd "$tmp/source"; sha256sum ./*.bin) > "$tmp/sums"
kop upload repository create "${repo[@]}"
kop upload snapshot create /source --json > "$tmp/backup.json"
jq -e '.rootEntry.summ | .size == 16777216 and .files == 2 and .numFailed == 0' "$tmp/backup.json"
id=$(jq -er .id "$tmp/backup.json")
kop restore repository connect "${repo[@]}"
kop restore snapshot restore "$id" /recovered/full
(cd "$tmp/recovered/full"; sha256sum -c "$tmp/sums")
echo PASS-upload-restore
if kop restore snapshot restore 00000000000000000000000000000000 /recovered/missing >"$tmp/missing.log" 2>&1; then exit 1; fi
grep -q 'object not found' "$tmp/missing.log"
test ! -e "$tmp/recovered/missing"
echo PASS-missing
docker stop -t 2 "$cid" >/dev/null
cid=""
if kop restore snapshot restore "$id" /recovered/unavailable >"$tmp/unavailable.log" 2>&1; then exit 1; fi
grep -q 'connection refused' "$tmp/unavailable.log"
test ! -e "$tmp/recovered/unavailable"
echo PASS-unreachable
