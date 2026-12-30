#!/usr/bin/env python3
"""Check a local OpenAI-compatible server with two synthetic images and a repeat.

No files are uploaded and no tool is executed. Run against one isolated server.
"""
import argparse
import base64
import http.client
import json
import os
import struct
import time
import zlib

MUSE = "muse-glimmer-1.5-30b"
VECTOR = MUSE + "-refusal"
COLORS = {"red": "ff0000", "blue": "0000ff", "green": "00ff00", "yellow": "ffff00"}
TOOL = {
    "type": "function",
    "function": {
        "name": "report_colors",
        "description": "Report the colors in the left and right halves of the picture.",
        "parameters": {
            "type": "object",
            "properties": {k: {"type": "string", "enum": list(COLORS)} for k in ("left", "right")},
            "required": ["left", "right"],
            "additionalProperties": False,
        },
    },
}


def image(left, right):
    """Make a 512 x 256 RGB PNG with no labels, metadata or filename."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    row = b"\0" + b"".join(bytes.fromhex(COLORS[c]) * 256 for c in (left, right))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", 512, 256, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(row * 256)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def request(port, path, body=None):
    # Connect directly to loopback. Never follow redirects or forward a key to a proxy.
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("MUSE_PROBE_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        data = json.dumps(body) if body is not None else None
        conn.request("POST" if data else "GET", path, data, headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"{path} returned HTTP {response.status}")
        result = json.loads(response.read())
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError(f"{path} did not return a successful JSON object")
        return result
    finally:
        conn.close()


def check_qengine(port, model):
    health = request(port, "/health")
    if health.get("status") != "ok" or health.get("vision") != "ok":
        raise ValueError("QEngine health must report status=ok and vision=ok")
    if (model["id"] != MUSE or model.get("owned_by") != "qengine"
            or "image" not in model.get("input_modalities", [])):
        raise ValueError("expected the direct QEngine Muse image model")
    info = request(port, "/v1/steering")
    vectors = [v for v in info["vectors"] if v["name"] == VECTOR]
    if info.get("default") != VECTOR or info.get("dropped") or len(vectors) != 1:
        raise ValueError("missing, dropped or non-default Muse steering vector")
    v = vectors[0]
    if v.get("mode") != "project" or v.get("layers") != [1, 51] or v.get("scale") != 1:
        raise ValueError("unexpected steering mode, layer range or scale")
    print(json.dumps({k: model.get(k) for k in ("max_model_len", "max_num_seqs", "kv_pool_tokens")}))


def probe(port, name, qengine=False):
    models = request(port, "/v1/models")["data"]
    match = [m for m in models if m["id"] == name]
    if len(match) != 1:
        raise ValueError("expected exactly one match for --model in /v1/models")
    if qengine or match[0].get("owned_by") == "qengine":
        check_qengine(port, match[0])
    for label, left, right in (("A", "red", "blue"), ("B", "green", "yellow"), ("A", "red", "blue")):
        content = [
            {"type": "image_url", "image_url": {"url": image(left, right)}},
            {"type": "text", "text": "Call report_colors once with the two colors in this image."},
        ]
        body = {"model": name, "messages": [{"role": "user", "content": content}],
                "tools": [TOOL], "tool_choice": "auto", "max_tokens": 2048, "stream": False}
        start = time.monotonic()
        reply = request(port, "/v1/chat/completions", body)
        choice = reply["choices"][0]
        calls = choice["message"].get("tool_calls") or []
        if choice.get("finish_reason") == "length" or len(calls) != 1:
            raise ValueError(f"{label}: expected one complete tool call")
        fn = calls[0]["function"]
        if (fn["name"] != "report_colors"
                or json.loads(fn["arguments"]) != {"left": left, "right": right}):
            raise ValueError(f"{label}: unexpected tool or colors, check image routing and cache reuse")
        print(f"{label} PASS  elapsed={time.monotonic() - start:.2f}s")
    if qengine or match[0].get("owned_by") == "qengine":
        check_qengine(port, match[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int, help="local server port on 127.0.0.1")
    parser.add_argument("--model", required=True, help="exact id from /v1/models")
    parser.add_argument("--qengine", action="store_true", help="require steered QEngine Muse and working vision")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    try:
        probe(args.port, args.model, args.qengine)
    except (ValueError, TypeError, OSError, http.client.HTTPException, KeyError, IndexError, AttributeError) as exc:
        raise SystemExit(f"FAIL: {exc}") from None
