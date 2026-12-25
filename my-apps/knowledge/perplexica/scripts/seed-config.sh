#!/bin/sh
set -eu
umask 077
apk add --no-cache jq >/dev/null
SEED=/seed/config.json
DEST=/data/config.json
mkdir -p /data
trap 'rm -f "$DEST.tmp"' EXIT
if [ ! -s "$DEST" ]; then
  cp "$SEED" "$DEST.tmp"
else
  jq --slurpfile seed "$SEED" \
     '.modelProviders = (
        ($seed[0].modelProviders | map(.id)) as $owned
        | [(.modelProviders // [])[] | select(.id as $id | $owned | index($id) | not)]
          + $seed[0].modelProviders
        | map(if ((.config.baseURL // "") | rtrimstr("/")
                   | IN("http://llama-cpp-service.llama-cpp.svc.cluster.local:8080/v1",
                        "http://litellm-service.litellm.svc.cluster.local:4000/v1",
                        "http://vllm-service.vllm.svc.cluster.local:8080/v1"))
              then .config.baseURL = "http://bifrost.bifrost.svc.cluster.local:8080/v1"
                   | .config.apiKey = "no-key"
              else . end))
      | .search = ((.search // {}) + $seed[0].search)' \
     "$DEST" > "$DEST.tmp"
fi
chmod 600 "$DEST.tmp"
mv "$DEST.tmp" "$DEST"
echo "[seed] Bifrost provider reconciled; UI preferences preserved"
