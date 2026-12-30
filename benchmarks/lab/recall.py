"""Replay private questions serially. Print timing and overlap without memory content."""

import argparse
import json
import statistics
import sys
import time
from urllib.request import Request, urlopen


def recall(url, query, budget):
    body = dict(
        query=query,
        budget=budget,
        max_tokens=4096,
        types=["observation", "world", "experience"],
    )
    request = Request(
        url, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    start = time.monotonic()
    with urlopen(request, timeout=120) as response:
        rows = json.load(response)["results"]
    return time.monotonic() - start, {row["id"] for row in rows[:10]}


def compare(url, queries, candidate, fetch=recall):
    elapsed = {"reference": [], "trial": []}
    shared = []
    pairs = [("reference", "mid"), ("trial", candidate)]
    for i, question in enumerate(queries):
        ids = []
        for arm, budget in pairs:
            seconds, top = fetch(url, question, budget)
            elapsed[arm].append(seconds)
            ids.append(top)
        pairs.reverse()
        overlap = len(ids[0] & ids[1])
        shared.append(overlap)
        print(
            f"{i + 1} mid={elapsed['reference'][-1]:.2f}s trial={elapsed['trial'][-1]:.2f}s shared={overlap}/10",
            flush=True,
        )
    for arm, times in elapsed.items():
        print(f"{arm} median={statistics.median(times):.2f}s max={max(times):.2f}s")
    return all(n >= 9 for n in shared) and statistics.median(elapsed["trial"]) <= 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Trusted Hindsight recall endpoint for this bank")
    parser.add_argument("--candidate", choices=["low", "mid"], default="low")
    args = parser.parse_args()
    queries = [line.strip() for line in sys.stdin if line.strip()]
    if not queries:
        parser.error("Provide one question per line on stdin")
    if not compare(args.url, queries, args.candidate):
        sys.exit("Missed the two-second median or nine shared results per question.")
