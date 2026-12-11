#!/usr/bin/env python3
"""Independently verify a scratch Qwen4 MTP candidate without torch or GPUs."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

INDEX = "model.safetensors.index.json"
REPORT = "mtp-candidate-report.json"
BASE_REV = "ee8dacf40c7a45f43a4ede1843499e99cbfb09b1"
SOURCE_REV = "e45bb9529f2e6c3f4c2c91984926a3e1619f296d"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest_files(document):
    files = {}
    for entry in document["files"]:
        name = entry["name"]
        require(Path(name).name == name and name not in ("", ".", ".."),
                f"Invalid manifest filename: {name}")
        require(name not in files, f"Duplicate file: {name}")
        files[name] = entry
    return files


def verify_files(directory, entries):
    for name, entry in entries.items():
        path = directory / name
        require(path.is_file(), f"Missing file: {path}")
        require(path.stat().st_size == entry["size"], f"Size mismatch: {path}")
        require(digest(path) == entry["sha256"], f"Hash mismatch: {path}")


def tensor_ranges(path):
    with path.open("rb") as stream:
        prefix = stream.read(8)
        require(len(prefix) == 8, f"Short safetensors prefix: {path}")
        size = struct.unpack("<Q", prefix)[0]
        require(0 < size <= 100_000_000, f"Invalid header size: {path}")
        raw = stream.read(size)
        require(len(raw) == size, f"Short header: {path}")
    header = json.loads(raw)
    header.pop("__metadata__", None)
    start = 8 + size
    cursor = 0
    for name, item in sorted(header.items(), key=lambda pair: pair[1]["data_offsets"]):
        lo, hi = item["data_offsets"]
        require(lo == cursor and hi >= lo, f"Invalid tensor range: {path}:{name}")
        cursor = hi
    require(start + cursor == path.stat().st_size, f"Invalid data length: {path}")
    return start, header


def range_digest(stream, start, offsets):
    lo, hi = offsets
    stream.seek(start + lo)
    remaining = hi - lo
    hasher = hashlib.sha256()
    while remaining:
        block = stream.read(min(remaining, 8 * 1024 * 1024))
        require(block, "Truncated tensor data")
        hasher.update(block)
        remaining -= len(block)
    return hasher.digest()


def verify(base, candidate, manifest_path):
    manifest = read_json(manifest_path)
    report = read_json(candidate / REPORT)
    require(manifest["revision"] == BASE_REV, "Unexpected baseline revision")
    require(report["baseline_revision"] == BASE_REV, "Report baseline mismatch")
    require(report["source_repo"] == "Qwen/Qwen4-35B-A3B", "Unexpected source repo")
    require(report["source_revision"] == SOURCE_REV, "Unexpected source revision")
    old_files = manifest_files(manifest)
    new_files = manifest_files(report)
    require(set(old_files) == set(new_files), "Candidate file list differs")
    verify_files(base, old_files)
    verify_files(candidate, new_files)
    extra_weights = {p.name for p in candidate.glob("*.safetensors")} - set(new_files)
    require(not extra_weights, f"Unlisted weight files: {sorted(extra_weights)}")

    old_index = read_json(base / INDEX)
    new_index = read_json(candidate / INDEX)
    weight_map = old_index["weight_map"]
    require(weight_map == new_index["weight_map"], "Weight map changed")
    expected = {}
    for key, filename in weight_map.items():
        require(filename in old_files and filename.endswith(".safetensors"),
                f"Unknown shard: {filename}")
        expected.setdefault(filename, set()).add(key)

    changed = set()
    rewritten = set()
    for name in old_files:
        if old_files[name]["sha256"] == new_files[name]["sha256"]:
            continue
        if name == INDEX:
            old_copy = dict(old_index)
            new_copy = dict(new_index)
            for obj in (old_copy, new_copy):
                obj["metadata"] = dict(obj.get("metadata", {}))
                obj["metadata"].pop("total_size", None)
            require(old_copy == new_copy, "Index changed beyond total_size")
            continue
        require(name in expected, f"Non-weight file changed: {name}")
        rewritten.add(name)
        a_start, a = tensor_ranges(base / name)
        b_start, b = tensor_ranges(candidate / name)
        require(set(a) == set(b) == expected[name], f"Tensor key mismatch: {name}")
        with (base / name).open("rb") as old, (candidate / name).open("rb") as new:
            for key in a:
                for field in ("dtype", "shape"):
                    require(a[key][field] == b[key][field], f"{field} mismatch: {key}")
                a_lo, a_hi = a[key]["data_offsets"]
                b_lo, b_hi = b[key]["data_offsets"]
                require(a_hi - a_lo == b_hi - b_lo, f"Tensor byte count mismatch: {key}")
                da = range_digest(old, a_start, a[key]["data_offsets"])
                db = range_digest(new, b_start, b[key]["data_offsets"])
                if da != db:
                    require(key.startswith("mtp."), f"Non-MTP tensor changed: {key}")
                    changed.add(key)
    require(changed, "No MTP tensor changed")
    require(changed == set(report["changed_mtp_tensors"]), "Changed tensor report mismatch")
    mtp_shards = {filename for key, filename in weight_map.items() if key.startswith("mtp.")}
    require(rewritten <= mtp_shards == set(report["rewritten_shards"]), "Rewritten shard report mismatch")
    print(f"PASS: {len(changed)} changed MTP tensors; all other weights and files preserved.")
    print("Integrity only: source provenance, quantization fidelity and GPU behavior require separate validation.")
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    verify(args.base, args.candidate, args.manifest)


if __name__ == "__main__":
    main()
