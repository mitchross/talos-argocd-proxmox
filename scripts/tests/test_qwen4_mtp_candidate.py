"""Small synthetic checkpoints exercise the independent verifier without torch."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "mtp_verify", ROOT / "my-apps/ai/vllm/scripts/verify_qwen4_mtp_candidate.py")
verify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify)


def write_weights(path, tensors):
    header, payload = {}, bytearray()
    for name, data in tensors.items():
        start = len(payload)
        payload.extend(data)
        header[name] = {"dtype": "U8", "shape": [len(data)],
                        "data_offsets": [start, len(payload)]}
    encoded = json.dumps(header).encode()
    encoded += b" " * (-len(encoded) % 8)
    path.write_bytes(struct.pack("<Q", len(encoded)) + encoded + payload)


def entries(directory):
    return [{"name": f.name, "size": f.stat().st_size,
             "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
            for f in sorted(directory.iterdir()) if f.name != verify.REPORT]


class CandidateIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base, self.candidate = self.root / "base", self.root / "candidate"
        self.base.mkdir()
        self.candidate.mkdir()
        self.manifest = self.root / "manifest.json"
        self.weight = "model.safetensors"
        self.original = {"model.weight": b"abc", "mtp.weight": b"def"}
        write_weights(self.base / self.weight, self.original)
        index = {"weight_map": {key: self.weight for key in self.original}}
        (self.base / verify.INDEX).write_text(json.dumps(index))
        (self.base / "config.json").write_text("{}")
        for name in (verify.INDEX, "config.json"):
            (self.candidate / name).write_bytes((self.base / name).read_bytes())
        self.manifest.write_text(json.dumps({"revision": verify.BASE_REV,
                                             "files": entries(self.base)}))
        self.set_candidate({"mtp.weight": b"ghi", "model.weight": b"abc"})

    def set_candidate(self, tensors):
        write_weights(self.candidate / self.weight, tensors)
        report = {"source_repo": "Qwen/Qwen4-35B-A3B",
                  "source_revision": verify.SOURCE_REV,
                  "baseline_revision": verify.BASE_REV,
                  "changed_mtp_tensors": ["mtp.weight"],
                  "rewritten_shards": [self.weight],
                  "files": entries(self.candidate)}
        (self.candidate / verify.REPORT).write_text(json.dumps(report))

    def run_verify(self):
        return verify.verify(self.base, self.candidate, self.manifest)

    def test_accepts_mtp_only_change_even_when_tensor_order_changes(self):
        self.assertEqual(self.run_verify(), {"mtp.weight"})

    def test_rejects_backbone_change_even_with_matching_report_hashes(self):
        self.set_candidate({"mtp.weight": b"ghi", "model.weight": b"xyz"})
        with self.assertRaisesRegex(ValueError, "Non-MTP tensor changed"):
            self.run_verify()

    def test_rejects_no_change(self):
        self.set_candidate(self.original)
        with self.assertRaisesRegex(ValueError, "No MTP tensor changed"):
            self.run_verify()

    def test_rejects_wrong_tensor_length(self):
        self.set_candidate({"mtp.weight": b"longer", "model.weight": b"abc"})
        with self.assertRaisesRegex(ValueError, "shape mismatch"):
            self.run_verify()

    def test_rejects_corrupted_candidate_after_report(self):
        (self.candidate / "config.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "Hash mismatch"):
            self.run_verify()

    def test_rejects_unlisted_weight(self):
        (self.candidate / "extra.safetensors").touch()
        with self.assertRaisesRegex(ValueError, "Unlisted weight"):
            self.run_verify()


if __name__ == "__main__":
    unittest.main()
