"""Apply the local model's reasoning effort and sampler to WebUI requests (single-3090 Muse 1.5, muse-glimmer-1.5-30b-uncensored)."""

from typing import Optional

MODELS = {"inkling-2-mini", "inkling-2-mini-local", "inkling-2-mini-auto",
          "qwen3.8-27b", "qwen3.8-27b-local", "qwen3.8-27b-auto", "qwen4-35b-a3b", "muse-glimmer-1.5-30b-uncensored"}
# Muse 1.5 Jinja accepts only low/medium/high/xhigh (off/none HTTP 500); Qwen4 accepts low/high/xhigh.
EFFORTS = {None: "high", "none": "low", "off": "low", "minimal": "low",
           "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh"}
# Qwen4's generation_config.json sampler; zero penalties reset stale client values.
SAMPLER = dict(temperature=1.0, top_p=0.95, top_k=20, min_p=0.0,
               presence_penalty=0.0, repetition_penalty=1.0)


class Filter:
    async def inlet(
        self,
        body: dict,
        __user__: Optional[dict] = None,
    ) -> dict:
        model_id = (body.get("model") or "").rsplit("/", 1)[-1]
        if model_id not in MODELS:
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
