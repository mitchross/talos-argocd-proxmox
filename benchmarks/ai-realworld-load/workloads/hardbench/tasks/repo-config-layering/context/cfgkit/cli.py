"""`python -m cfgkit.cli [--config FILE] [--set key=value ...] [--explain KEY]`"""
import argparse
import json
import sys

from .loader import load
from .schema import ConfigError


def build_parser():
    p = argparse.ArgumentParser(prog="cfgkit")
    p.add_argument("--config", help="JSON config file")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override one key (repeatable)")
    p.add_argument("--explain", metavar="KEY", help="print one key, its value and where it came from")
    return p


def main(argv=None, out=None):
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        cfg = load(args.config, args.set)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    if args.explain:
        key = args.explain
        entry = cfg.dump().get(key)
        if entry is None:
            print(f"config error: unknown key {key!r}", file=sys.stderr)
            return 2
        print(f"{key} = {json.dumps(entry['value'])} ({entry['source']})", file=out)
        return 0
    json.dump(cfg.dump(), out, indent=2, sort_keys=True)
    out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
