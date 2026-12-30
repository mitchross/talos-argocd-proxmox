#!/bin/bash
set -eu

# A signed-in account can decline plan usage. Check both flags without logging account details.
if [[ -s "$HINDSIGHT_API_LLM_CHATGPT_HOME/credentials.json" ]] &&
    status=$(hindsight-admin chatgpt status 2>/dev/null) &&
    grep -qx 'Signed in: yes' <<<"$status" &&
    grep -qx 'Plan usage enabled: yes' <<<"$status"; then
    export HINDSIGHT_API_RETAIN_LLM_PROVIDER=chatgpt
    export HINDSIGHT_API_RETAIN_LLM_MODEL=gpt-6-luna
    export HINDSIGHT_API_RETAIN_LLM_REASONING_EFFORT=none
    # An empty override inherits llama.cpp's chat_template_kwargs. ChatGPT enforces store=false.
    export HINDSIGHT_API_RETAIN_LLM_EXTRA_BODY='{"store":false}'
    echo "Hindsight retain: ChatGPT gpt-6-luna"
else
    echo "Hindsight retain: local (no usable ChatGPT plan login)"
fi
exec "$@"
