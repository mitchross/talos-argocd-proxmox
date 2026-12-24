# Local reasoning quality

Use this when you change reasoning defaults, token limits or the local model.

## Trace the request

1. For each entry point (Hermes route, helper task, picker, Pi profile, app), record the model name, the effort it sends and its output limit.
2. Check what happens when the caller sends no effort. It gets the server default, so a new default silently changes every such caller.
3. Read the deployed vLLM flags. `my-apps/ai/vllm/README.md` documents the effort map, the context limit and the default sampling.

## Change budgets without losing quality

1. Treat lower effort as a quality decision, not a way to gain throughput. Ask Mitch first.
2. Leave output room beyond thinking. Thinking and the answer share `max_tokens`, so a limit equal to the thinking budget leaves no answer.
3. Check the client, compaction and server limits together. The smallest one wins.
4. Keep explicit `low` on classifiers, titles and other short helpers. Use `off` only when the active model accepts it; Muse 1.5 returns HTTP 500.

## Prove a new model's contract

1. Test three requests: no effort, top-level `reasoning_effort`, and `chat_template_kwargs.reasoning_effort`. Send every effort value your clients use, including `off`, `none` and `minimal`.
2. Read the rendered prompt through vLLM `/tokenize`. Token counts and latency do not prove that a setting reached the model.
3. Check the finish reason and the visible answer. HTTP 200 with only reasoning text is a failed helper test.
4. Take sampling from the new model's card or `generation_config.json`.

## Measure quality and load separately

1. Run coding, tool-use and grounded-answer tasks through each changed mode. Look for tool failures, unsupported claims and cut-off answers.
2. Measure throughput, latency and completed answers per simultaneous request. One app can send several requests, so pod count is not concurrency.
3. After the deployment, call the real model names and read back the live defaults.
