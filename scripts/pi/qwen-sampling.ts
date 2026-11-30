import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

function newestImageOnly(payload: Record<string, unknown>): Record<string, unknown> {
  if (!Array.isArray(payload.messages)) return payload;
  const originalMessages = payload.messages;
  let remaining = 1;
  // Work on the serialized request only; never remove images from Pi's saved session.
  const messages = originalMessages.slice();
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (!Array.isArray(message.content)) continue;
    const content = message.content.slice();
    let changed = false;
    for (let j = content.length - 1; j >= 0; j--) {
      if (content[j]?.type !== "image_url") continue;
      if (remaining > 0) {
        remaining--;
        continue;
      }
      content[j] = {
        type: "text",
        text: "[Earlier image omitted from this request: the local/pi-auto route sends one image. Only the newest image is visible; use prior text observations or re-read the needed image.]",
      };
      changed = true;
    }
    if (changed) messages[i] = { ...message, content };
  }
  return messages.some((message, i) => message !== originalMessages[i])
    ? { ...payload, messages } : payload;
}

// The Qwen ids are temporary LiteLLM aliases served by Inkling.
const LOCAL_MODELS = new Set(["inkling-2-mini", "inkling-2-mini-local", "qwen3.8-27b", "qwen3.8-27b-local"]);
// Inkling always reasons and reads minimal/low/medium/high; off asks for the least it does.
const EFFORTS: Record<string, string> = {
  off: "minimal", none: "minimal", minimal: "minimal", low: "low",
  medium: "medium", high: "high", xhigh: "high", max: "high",
};

function inklingKwargs(payload: Record<string, unknown>): Record<string, unknown> | undefined {
  const kwargs = payload.chat_template_kwargs as Record<string, unknown> | undefined;
  const { enable_thinking, preserve_thinking: _, ...rest } = kwargs ?? {};
  const level = enable_thinking === false ? "off" : (rest.reasoning_effort ?? payload.reasoning_effort);
  const effort = typeof level === "string" ? EFFORTS[level] : undefined;
  // No usable level leaves the server default (high); Qwen-only switches are dropped either way.
  delete rest.reasoning_effort;
  if (effort !== undefined) return { ...rest, reasoning_effort: effort };
  return kwargs === undefined ? undefined : rest;
}

export default function (pi: ExtensionAPI) {
  pi.on("before_provider_request", (event, ctx) => {
    const local = ctx.model?.provider === "vanillax-vllm" && LOCAL_MODELS.has(ctx.model.id);
    const auto = ctx.model?.provider === "vanillax-auto" && ctx.model.id === "pi-auto";
    const original = event.payload as Record<string, unknown>;
    const payload = local || auto ? newestImageOnly(original) : original;
    if (ctx.model?.provider === "vanillax-direct-openrouter") return payload;
    // Keep direct and auto-routed requests in the same Langfuse session.
    const traced = {
      ...payload,
      metadata: {
        session_id: ctx.sessionManager.getSessionId(),
        trace_name: "pi-agent",
        tags: ["pi"],
        ...(payload.metadata as Record<string, unknown> | undefined),
      },
    };
    if (!local) return traced;
    const { chat_template_kwargs: _kwargs, reasoning_effort: _effort, ...rest } = traced;
    const kwargs = inklingKwargs(payload);
    // Thinking Machines sampler; zero penalties reset any stale Qwen value.
    return {
      ...rest,
      ...(kwargs !== undefined && { chat_template_kwargs: kwargs }),
      temperature: 1.0,
      top_p: 1.0,
      top_k: 0,
      min_p: 0.0,
      presence_penalty: 0.0,
      repetition_penalty: 1.0,
    };
  });
}
