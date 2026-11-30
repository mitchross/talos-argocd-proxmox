#!/usr/bin/env python3
"""CPU-only check that the Inkling image accepts our serve flags and can render a chat from the staged files."""
import sys

from vllm.platforms import current_platform

# No GPU here, so vLLM picks UnspecifiedPlatform (device_type ''), and building the parser raises.
if not current_platform.device_type:
    current_platform.device_type = 'cuda'

from vllm.entrypoints.common.cli_args import make_arg_parser, validate_parsed_serve_args  # noqa: E402
from vllm.reasoning import ReasoningParserManager
from vllm.tool_parsers import ToolParserManager
from vllm.utils.argparse_utils import FlexibleArgumentParser


def check_flags(argv):
    # argparse exits 2 on an unknown flag or a bad value, which fails the Job.
    args = make_arg_parser(FlexibleArgumentParser(prog='vllm serve')).parse_args(argv)
    args.subparser = 'serve'
    validate_parsed_serve_args(args)
    ToolParserManager.get_tool_parser(args.tool_call_parser)
    ReasoningParserManager.get_reasoning_parser(args.reasoning_parser)
    spec = args.speculative_config or {}
    print(f'flags ok: model={args.model_tag} tp={args.tensor_parallel_size} seqs={args.max_num_seqs} '
          f'spec={spec.get("method")} kwargs={args.default_chat_template_kwargs}', flush=True)
    return args


def check_render(args):
    from transformers import AutoTokenizer
    from vllm.renderers.inkling import _HfBackedTmlTokenizer, _resolve_inkling2_reasoning_effort
    from vllm.renderers.inkling_encoding import render_inkling2_messages

    tokenizer = AutoTokenizer.from_pretrained(args.model_tag, local_files_only=True)
    tool = {'type': 'function', 'function': {
        'name': 'get_weather', 'description': 'Current weather for a city',
        'parameters': {'type': 'object', 'properties': {'city': {'type': 'string'}}, 'required': ['city']}}}
    ids = render_inkling2_messages(
        [{'role': 'user', 'content': 'What is the weather in Detroit?'}],
        _HfBackedTmlTokenizer(tokenizer, split_special_tokens=True),
        tools=[tool], tool_choice='auto', parallel_tool_calls=True,
        reasoning_effort=_resolve_inkling2_reasoning_effort(args.default_chat_template_kwargs['reasoning_effort']),
        continue_final_message=False)
    if len(ids) < 16:
        raise SystemExit(f'rendered prompt is only {len(ids)} tokens')
    print(f'render ok: {type(tokenizer).__name__}, vocab {len(tokenizer)}, prompt {len(ids)} tokens', flush=True)


if __name__ == '__main__':
    check_render(check_flags(sys.argv[1:]))
    print('Inkling preflight passed', flush=True)
