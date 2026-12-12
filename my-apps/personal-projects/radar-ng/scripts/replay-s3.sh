#!/bin/sh
set -eu
test "$RADAR_TILES_READ_S3" = 1
test -n "$RADAR_S3_ACCESS_KEY_ID" && test -n "$RADAR_S3_SECRET_ACCESS_KEY" || exit 1
api=http://tile-server.radar-ng.svc:8080/api/replays
rev=s3-dec12
work="$TILE_DIR/work"
busybox mkdir -p "$work"
retry() {
  for attempt in 1 2 3; do
    "$@" && return 0
    echo "Attempt $attempt failed for $1"
    sleep 30
  done
  return 1
}
check_case() {
  wget -qO /dev/null "$api/$1/$rev-public/manifest.json" &&
    wget -qO /dev/null "$api/$1/$rev-public/warnings.geojson"
}
restore_case() {
  storm=$1
  shift
  catalogue=$(wget -qO- "$api")
  if echo "$catalogue" | busybox grep -qF "$storm"; then
    echo "$storm already listed, leaving it unchanged"
    return 0
  fi
  retry radar replay import --case "$storm" --revision "$rev" --verify-crop "$@"
  retry radar import-replay-warnings "$storm" "$work/$storm.geojson"
  retry radar replay publish --case "$storm" --revision "$rev" --warnings "$work/$storm.geojson"
  retry check_case "$storm"
}
restore_case greenfield-2024
restore_case rolling-fork-2023 --exclude-object CONUS/MergedBaseReflectivityQC_00.50/20230324/MRMS_MergedBaseReflectivityQC_00.50_20230324-231159.grib2.gz
catalogue=$(wget -qO- "$api")
echo "$catalogue"
for storm in greenfield-2024 rolling-fork-2023; do
  echo "$catalogue" | busybox grep -qF "$storm"
done
