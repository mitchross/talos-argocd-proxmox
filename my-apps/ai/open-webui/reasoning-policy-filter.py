"""Apply Inkling's reasoning effort and Thinking Machines sampling to WebUI requests."""

from typing import Optional

# The Qwen names are LiteLLM aliases for Inkling until every client is renamed.
MODELS = {"inkling-2-mini", "inkling-2-mini-local", "inkling-2-mini-auto",
          "qwen3.8-27b", "qwen3.8-27b-local", "qwen3.8-27b-auto"}
# Inkling cannot switch reasoning off; off/none ask for the least it does.
EFFORTS = {None: "high", "none": "minimal", "off": "minimal", "minimal": "minimal",
           "low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}
SAMPLER = dict(temperature=1.0, top_p=1.0, top_k=0, min_p=0.0,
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
            raise ValueError("Inkling reasoning effort must be off, minimal, low, medium or high")
        # Qwen-only template switches mean nothing to Inkling's template.
        kwargs.pop("enable_thinking", None)
        kwargs.pop("preserve_thinking", None)
        kwargs["reasoning_effort"] = EFFORTS[effort]

        for target in (body, extra_body):
            # Block WebUI's later fill-if-absent from restoring a stale effort.
            target["reasoning_effort"] = kwargs["reasoning_effort"]
            target["chat_template_kwargs"] = dict(kwargs)
            target.update(SAMPLER)

        return body
