#!/usr/bin/env python3
"""CPU-only check that the Qwen4 image accepts our serve flags and can render a chat from the staged files."""
import sys

from vllm.platforms import current_platform

# No GPU here, so vLLM picks UnspecifiedPlatform (device_type ''), and building the parser raises.
if not current_platform.device_type:
    current_platform.device_type = 'cuda'

from vllm.entrypoints.common.cli_args import make_arg_parser, validate_parsed_serve_args  # noqa: E402
from vllm.reasoning import ReasoningParserManager  # noqa: E402
from vllm.tool_parsers import ToolParserManager  # noqa: E402
from vllm.utils.argparse_utils import FlexibleArgumentParser  # noqa: E402

# Every effort the OpenAI API (and so LiteLLM and our clients) can send top-level.
OPENAI_EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')


def check_flags(argv):
    # argparse exits 2 on an unknown flag or a bad value, which fails the Job.
    args = make_arg_parser(FlexibleArgumentParser(prog='vllm serve')).parse_args(argv)
    args.subparser = 'serve'
    validate_parsed_serve_args(args)
    ToolParserManager.get_tool_parser(args.tool_call_parser)
    ReasoningParserManager.get_reasoning_parser(args.reasoning_parser)
    spec = args.speculative_config or {}
    print(f'flags ok: model={args.model_tag} tp={args.tensor_parallel_size} seqs={args.max_num_seqs} '
          f'spec={spec.get("method")} engram={args.engram_config} efforts={args.reasoning_effort_map}', flush=True)
    return args


def effective_effort(requested, effort_map):
    # As vLLM does: map the effort, enable_thinking = effort != 'none', and the qwen4 renderer turns 'none' into 'off'.
    effort = (effort_map or {}).get(requested, requested)
    return effort != 'none', 'off' if effort == 'none' else effort


def check_render(args):
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(args.model_tag, trust_remote_code=True, local_files_only=True)
    tool = {'type': 'function', 'function': {
        'name': 'get_weather', 'description': 'Current weather for a city',
        'parameters': {'type': 'object', 'properties': {'city': {'type': 'string'}}, 'required': ['city']}}}
    messages = [{'role': 'user', 'content': 'What is the weather in Detroit?'}]
    for requested in OPENAI_EFFORTS:
        thinking, effort = effective_effort(requested, args.reasoning_effort_map)
        ids = tokenizer.apply_chat_template(messages, tools=[tool], tokenize=True, add_generation_prompt=True,
                                            enable_thinking=thinking, reasoning_effort=effort)
        ids = ids['input_ids'] if hasattr(ids, 'keys') else ids
        if len(ids) < 16:
            raise SystemExit(f'effort {requested}: rendered prompt is only {len(ids)} tokens')
        print(f'render ok: effort {requested} -> {effort}, prompt {len(ids)} tokens', flush=True)
    print(f'tokenizer {type(tokenizer).__name__}, vocab {len(tokenizer)}', flush=True)


if __name__ == '__main__':
    check_render(check_flags(sys.argv[1:]))
    print('Qwen4 preflight passed', flush=True)
