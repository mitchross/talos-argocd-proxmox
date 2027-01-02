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
    if [[ "${HINDSIGHT_LUNA_SCOPE:-retain}" == all ]]; then
        # Let consolidation, reflection and refresh inherit the signed-in provider.
        unset HINDSIGHT_API_LLM_BASE_URL HINDSIGHT_API_LLM_DEFAULT_HEADERS HINDSIGHT_API_LLM_API_KEY
        unset HINDSIGHT_API_REFLECT_LLM_MODEL HINDSIGHT_API_REFLECT_LLM_EXTRA_BODY
        export HINDSIGHT_API_LLM_PROVIDER="$HINDSIGHT_API_RETAIN_LLM_PROVIDER"
        export HINDSIGHT_API_LLM_MODEL="$HINDSIGHT_API_RETAIN_LLM_MODEL"
        export HINDSIGHT_API_LLM_REASONING_EFFORT="$HINDSIGHT_API_RETAIN_LLM_REASONING_EFFORT"
        export HINDSIGHT_API_LLM_EXTRA_BODY="$HINDSIGHT_API_RETAIN_LLM_EXTRA_BODY"
        echo "Hindsight all LLM operations: ChatGPT gpt-6-luna"
    fi
else
    echo "Hindsight retain: local (no usable ChatGPT plan login)"
fi
exec "$@"
