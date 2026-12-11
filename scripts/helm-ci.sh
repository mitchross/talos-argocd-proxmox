#!/usr/bin/env bash
set -euo pipefail

# Only Kustomize's HTTP repository pulls need the release asset fallback.
if [[ $# -lt 7 || $1 != pull || $2 != --untar || $3 != --untardir || $5 != --repo ]]; then
  exec helm "$@"
fi

errors=$(mktemp)
trap 'rm -f -- "$errors"' EXIT
if helm "$@" 2>"$errors"; then
  cat "$errors" >&2
  exit 0
else
  status=$?
fi
cat "$errors" >&2

url=$(sed -nE 's@^Error: failed to fetch (https://github\.com/[^/[:space:]]+/[^/[:space:]]+/releases/download/[^[:space:]?#]+\.tgz) : 618 jwt:expired$@\1@p' "$errors")
if [[ -z $url ]]; then
  exit "$status"
fi

# Helm already resolved the pinned chart URL. Refresh only its signed redirect.
echo 'Retrying the GitHub chart download with a fresh redirect' >&2
helm pull --untar --untardir "$4" "${url}?cluster-ci=$(basename "$errors")"
