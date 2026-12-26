"""Verify the bridge calls Bifrost directly without loading ComfyUI's GPU/image dependencies."""
import ast
import io
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

BIFROST = "http://bifrost.bifrost.svc.cluster.local:8080"
BRIDGE = Path(__file__).resolve().parents[1] / "image_to_llamacpp_base64.py"


def load_bridge(path):
    tree = ast.parse(path.read_text())
    parts = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in {"_chat_completion", "_strip_thinking"}]
    namespace = {"json": json, "os": os, "re": re, "urllib": urllib, "_DEFAULT_SERVER": BIFROST}
    exec(compile(ast.Module(body=parts, type_ignores=[]), str(path), "exec"), namespace)
    return namespace["_chat_completion"]


class GatewayTests(unittest.TestCase):
    def test_default_server_is_bifrost(self):
        self.assertIn(f'_DEFAULT_SERVER = "{BIFROST}"', BRIDGE.read_text())

    def test_bridge_calls_bifrost_without_credentials_and_normalizes_saved_urls(self):
        complete = load_bridge(BRIDGE)
        for endpoint in [
            "http://llama-cpp-service.llama-cpp.svc.cluster.local:8080",
            "http://vllm-service.vllm.svc.cluster.local:8080",
            "http://litellm-service.litellm.svc.cluster.local:4000",
            BIFROST,
        ]:
            captured = []
            def respond(request, **kwargs):
                captured.append(request)
                return io.BytesIO(b'{"choices":[{"message":{"content":"caption"}}]}')
            with patch.dict(os.environ, {}, clear=True), patch.object(urllib.request, "urlopen", respond):
                self.assertEqual(complete(endpoint, "muse-glimmer-1.5-30b-uncensored", [], 0.6, 1024), "caption")
            self.assertEqual(captured[0].full_url, BIFROST + "/v1/chat/completions")
            self.assertIsNone(captured[0].get_header("Authorization"))
            self.assertEqual(captured[0].get_header("X-bf-passthrough-extra-params"), "true")
            self.assertNotIn("metadata", json.loads(captured[0].data))

    def test_arbitrary_endpoint_is_refused(self):
        complete = load_bridge(BRIDGE)
        with patch.object(urllib.request, "urlopen") as request:
            with self.assertRaises(ValueError):
                complete("https://untrusted.example", "muse-glimmer-1.5-30b-uncensored", [], 0.6, 1024)
            request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
