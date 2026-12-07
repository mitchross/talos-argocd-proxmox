"""Apply the local model's reasoning effort and sampler to WebUI requests (Qwen4-35B-A3B and its aliases)."""

from typing import Optional

# The inkling and qwen3.8 names are LiteLLM aliases for Qwen4 until every client is renamed.
MODELS = {"qwen4-35b-a3b", "qwen4-35b-a3b-local", "qwen4-35b-a3b-auto",
          "inkling-2-mini", "inkling-2-mini-local", "inkling-2-mini-auto",
          "qwen3.8-27b", "qwen3.8-27b-local", "qwen3.8-27b-auto"}
# Qwen4 knows xhigh/high/low/off; vLLM turns "none" into off, so it is safe top-level and in kwargs.
EFFORTS = {None: "high", "none": "none", "off": "none", "minimal": "none",
           "low": "low", "medium": "high", "high": "high", "xhigh": "xhigh", "max": "xhigh"}
# Qwen4's generation_config.json sampler; zero penalties reset stale client values.
SAMPLER = dict(temperature=1.0, top_p=0.95, top_k=20, min_p=0.0,
               presence_penalty=0.0, repetition_penalty=1.0)


class Filter:
    async def inlet(
        self,
        body: dict,
        __user__: Optional[dict] = None,
    ) -> dict:
        if body.get("model") not in MODELS:
            return body

        extra_body = body.setdefault("extra_body", {})
        # Canonical kwargs win conflicts; normalize both possible forwarding paths.
        kwargs = {**extra_body.get("chat_template_kwargs", {}),
                  **body.get("chat_template_kwargs", {})}
        effort = kwargs.get("reasoning_effort",
                            body.get("reasoning_effort", extra_body.get("reasoning_effort")))
        if kwargs.get("enable_thinking") is False:
            effort = "off"
        if effort not in EFFORTS:
            raise ValueError("Reasoning effort must be off, none, minimal, low, medium, high, xhigh or max")
        # The effort decides thinking; a stale enable_thinking would conflict with it.
        kwargs.pop("enable_thinking", None)
        kwargs.pop("preserve_thinking", None)
        kwargs["reasoning_effort"] = EFFORTS[effort]

        for target in (body, extra_body):
            # Block WebUI's later fill-if-absent from restoring a stale effort.
            target["reasoning_effort"] = kwargs["reasoning_effort"]
            target["chat_template_kwargs"] = dict(kwargs)
            target.update(SAMPLER)

        return body
