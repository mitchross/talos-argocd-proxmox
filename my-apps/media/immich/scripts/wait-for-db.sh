#!/bin/sh
# Hold immich-server until Postgres runs this image's glibc and its collation versions match.
# This container uses the Postgres image, so a different glibc means Postgres has not rolled yet.
set -u
want=$(getconf GNU_LIBC_VERSION | awk '{print $2}')
until pg_isready -h immich-postgres -p 5432 -t 5; do sleep 2; done
q="select (select pg_database_collation_actual_version(oid) from pg_database where datname = current_database())
  || '|' || (select count(*) from pg_database where datallowconn
             and datcollversion is distinct from pg_database_collation_actual_version(oid))"
while :; do
  r=$(psql -h immich-postgres -d immich -Atc "$q" 2>&1)
  [ "$r" = "$want|0" ] && exit 0
  echo "waiting: want glibc $want with 0 mismatched databases, got '$r'; see README 'Collation mismatch'"
  sleep 15
done
