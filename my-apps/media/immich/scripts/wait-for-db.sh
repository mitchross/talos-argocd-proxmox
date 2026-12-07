#!/bin/sh
# Hold immich-server until Postgres answers and its collation version matches the image's libc.
# A mismatch means text indexes may be misordered; run the reindex in my-apps/media/immich/README.md.
set -u
until pg_isready -h immich-postgres -p 5432 -t 5; do sleep 2; done
q="select count(*) from pg_database where datallowconn and datcollversion is distinct from pg_database_collation_actual_version(oid)"
while :; do
  n=$(psql -h immich-postgres -d immich -Atc "$q" 2>&1)
  [ "$n" = "0" ] && exit 0
  echo "waiting on collation check (mismatched databases: $n); see README 'Collation mismatch'"
  sleep 30
done
