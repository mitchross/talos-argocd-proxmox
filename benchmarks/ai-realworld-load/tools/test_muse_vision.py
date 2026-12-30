"""Offline fixtures for the loopback Muse vision check."""
import base64
import json
import unittest
import zlib
from unittest.mock import patch

import muse_vision as probe


def answer(left, right):
    fn = {"name": "report_colors", "arguments": json.dumps({"left": left, "right": right})}
    return {"choices": [{"message": {"tool_calls": [{"function": fn}]}, "finish_reason": "tool_calls"}]}


class VisionTest(unittest.TestCase):
    def setUp(self):
        self.models = {"data": [{"id": probe.MUSE, "owned_by": "qengine", "input_modalities": ["text", "image"]}]}
        self.ok = {"status": "ok", "vision": "ok"}
        self.steer = {"default": probe.VECTOR, "vectors": [
            {"name": probe.VECTOR, "mode": "project", "scale": 1.0, "layers": [1, 51]}]}
        self.a = answer("red", "blue")
        self.b = answer("green", "yellow")
        self.pre = [self.models, self.ok, self.steer]

    def run_probe(self, replies):
        with patch.object(probe, "request", side_effect=replies) as send, patch("builtins.print"):
            probe.probe(8267, probe.MUSE, qengine=True)
        return send.call_args_list

    def test_same_prompt_different_pixels_and_repeated_first_image(self):
        calls = self.run_probe(self.pre + [self.a, self.b, self.a, self.ok, self.steer])
        bodies = [c.args[2] for c in calls if len(c.args) == 3]
        self.assertEqual(len(bodies), 3)
        self.assertEqual(bodies[0], bodies[2])
        for body, pair in zip(bodies, ("ff00000000ff", "00ff00ffff00", "ff00000000ff")):
            self.assertNotIn("steering", body)
            self.assertNotIn("ablate", body)
            url = body["messages"][0]["content"][0]["image_url"]["url"]
            png = base64.b64decode(url.split(",")[1])
            pixels = zlib.decompress(png[41:-16])
            self.assertEqual(pixels, (b"\0" + bytes.fromhex(pair[:6]) * 256 + bytes.fromhex(pair[6:]) * 256) * 256)

    def test_dropped_off_or_incompatible_vector_stops_before_inference(self):
        for override in ({"dropped": ["bad"]}, {"default": None}, {"vectors": []},
                         {"vectors": [dict(self.steer["vectors"][0], scale=0)]}):
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, "steering"):
                self.run_probe([self.models, self.ok, dict(self.steer, **override)])

    def test_broken_encoder_before_or_after_inference(self):
        broken = {"status": "degraded", "vision": "broken"}
        for replies in ([self.models, broken], self.pre + [self.a, self.b, self.a, broken]):
            with self.assertRaisesRegex(ValueError, "vision"):
                self.run_probe(replies)

    def test_stale_image_missing_tool_and_truncation_fail(self):
        for bad in (self.a, {"choices": [{"message": {}}]},
                    {"choices": [dict(self.b["choices"][0], finish_reason="length")]}):
            with self.assertRaisesRegex(ValueError, "B:"):
                self.run_probe(self.pre + [self.a, bad])

    def test_local_server_needs_no_qengine_metadata(self):
        responses = [{"data": [{"id": "local"}]}, self.a, self.b, self.a]
        with patch.object(probe, "request", side_effect=responses), patch("builtins.print"):
            probe.probe(1234, "local")

    def test_wrong_alias_stops_before_inference(self):
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.run_probe([{"data": [{"id": "other"}]}])


if __name__ == "__main__":
    unittest.main()
