#!/usr/bin/env python3
"""Build an offline MTP-only candidate, never modify or deploy the serving model."""
import argparse
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

SOURCE_REPO = "Qwen/Qwen4-35B-A3B"
SOURCE_REV = "e45bb9529f2e6c3f4c2c91984926a3e1619f296d"
BASE_REV = "ee8dacf40c7a45f43a4ede1843499e99cbfb09b1"
QUANTIZER_BLOB = "2b3d02e5c82510a838b45e3c3aec958ae1f5fa11"
INDEX = "model.safetensors.index.json"
CHANGED_SHARDS = {f"model-{i:05d}-of-00033.safetensors" for i in (31, 32, 33)}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_map(directory):
    return json.loads((directory / INDEX).read_text())["weight_map"]


def tensor_digest(tensor):
    import torch
    return hashlib.sha256(tensor.contiguous().reshape(-1).view(torch.uint8).numpy()).hexdigest()


def load_quantizer(path):
    data = path.read_bytes()
    blob = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    check(blob == QUANTIZER_BLOB, "Unexpected upstream quantizer git blob")
    spec = importlib.util.spec_from_file_location("tech2wild_quantizer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check(module.GROUP == 32, "Unexpected quantization group")
    return module


def build(args):
    import torch
    from huggingface_hub import hf_hub_download
    from safetensors import safe_open
    from safetensors.torch import save_file

    manifest = json.loads(args.manifest.read_text())
    check(manifest["revision"] == BASE_REV, "Unexpected baseline revision")
    check(manifest["repo"] == "Tech2wild/Qwen4-35B-A3B-W4A16-FP8PLE", "Unexpected baseline repo")
    base = args.base.resolve()
    out = args.out.resolve()
    check(not out.exists() and base not in out.parents and out not in base.parents,
          "Output must be a new directory outside the baseline")
    for entry in manifest["files"]:
        name = entry["name"]
        check(Path(name).name == name, "Expected flat manifest")
        file = base / name
        check(file.is_file() and file.stat().st_size == entry["size"]
              and digest(file) == entry["sha256"], f"Baseline verification failed: {name}")

    quant = load_quantizer(args.quantizer)
    dev = torch.device(args.device)
    quant.self_test(dev)
    check(not (base / 'mtp-candidate-report.json').exists(), 'Expected original baseline, not a candidate')
    source_index = Path(hf_hub_download(SOURCE_REPO, INDEX, revision=SOURCE_REV))
    source_map = json.loads(source_index.read_text())["weight_map"]
    mtp = {k: v for k, v in source_map.items() if k.startswith("mtp.")}
    check(mtp and set(mtp.values()) <= CHANGED_SHARDS, "Unexpected MTP shard layout")
    base_map = read_map(base)
    old_keys = {k for k in base_map if k.startswith("mtp.")}
    check(old_keys, "No MTP tensors in baseline")
    # Pin the actual files used in a provenance report, alongside the HF revision.
    sources = {INDEX: digest(source_index)}
    replacements = {}
    for filename in sorted(set(mtp.values())):
        shard = Path(hf_hub_download(SOURCE_REPO, filename, revision=SOURCE_REV))
        sources[filename] = digest(shard)
        with safe_open(shard, framework="pt", device="cpu") as sf:
            for key in sorted(k for k, v in mtp.items() if v == filename):
                match = quant.EXPERT_RE.match(key)
                if not match:
                    replacements[key] = sf.get_tensor(key).contiguous()
                    continue
                weight = sf.get_tensor(key)
                parts = (("gate_proj", weight[:, :weight.shape[1] // 2]),
                         ("up_proj", weight[:, weight.shape[1] // 2:])) if match.group(2) == "gate_up_proj" else (("down_proj", weight),)
                # One expert at a time avoids a full-layer temporary on a 24 GB GPU.
                for proj, values in parts:
                    for expert, value in enumerate(values):
                        q, scale, _ = quant.quantize(value.contiguous().to(dev))
                        prefix = f"{match.group(1)}.{expert}.{proj}"
                        replacements[prefix + ".weight_packed"] = quant.pack_int4(q).cpu()
                        replacements[prefix + ".weight_scale"] = scale.cpu()
                        replacements[prefix + ".weight_shape"] = torch.tensor(list(value.shape), dtype=torch.int64)
    check(set(replacements) == old_keys, "MTP tensor schema differs; stop, do not graft")
    changed = []
    touched = sorted({base_map[k] for k in old_keys})
    # Validate shapes and dtypes before writing any candidate.
    for filename in touched:
        with safe_open(base / filename, framework="pt", device="cpu") as sf:
            for key in sorted(k for k in old_keys if base_map[k] == filename):
                old = sf.get_tensor(key)
                new = replacements[key]
                check(old.shape == new.shape and old.dtype == new.dtype,
                      f"Shape/dtype mismatch: {key}")
                if tensor_digest(old) != tensor_digest(new):
                    changed.append(key)
    check(changed, "No changed MTP tensor; source or baseline is wrong")

    out.mkdir()
    # No hard links: candidate bytes cannot mutate the live baseline.
    for entry in manifest["files"]:
        name = entry["name"]
        if name not in touched:
            shutil.copy2(base / name, out / name)
            check(digest(out / name) == entry["sha256"], f"Copy mismatch: {name}")
            continue
        with safe_open(base / name, framework="pt", device="cpu") as sf:
            keys = list(sf.keys())
            original = {k: tensor_digest(sf.get_tensor(k)) for k in keys if k not in old_keys}
            tensors = {k: replacements[k] if k in old_keys else sf.get_tensor(k).contiguous() for k in keys}
            save_file(tensors, out / name, metadata=sf.metadata())
        with safe_open(out / name, framework="pt", device="cpu") as sf:
            check(set(sf.keys()) == set(keys), f"Shard keys changed: {name}")
            for key, expected in original.items():
                check(tensor_digest(sf.get_tensor(key)) == expected, f"Non-MTP tensor changed: {key}")
            for key in set(keys) & old_keys:
                check(tensor_digest(sf.get_tensor(key)) == tensor_digest(replacements[key]),
                      f"MTP write mismatch: {key}")
        del tensors

    # Preserve the weight map exactly, adjust the size metadata if needed.
    index = json.loads((out / INDEX).read_text())
    check(index["weight_map"] == base_map, "Weight map changed")
    # The baseline quantizer uses file sizes (not tensor sizes) here.
    total = sum((out / f).stat().st_size for f in set(base_map.values()))
    if index.get("metadata", {}).get("total_size") != total:
        index.setdefault("metadata", {})["total_size"] = total
        (out / INDEX).write_text(json.dumps(index, indent=2) + "\n")
    report = {
        "source_repo": SOURCE_REPO, "source_revision": SOURCE_REV,
        "source_sha256": sources, "baseline_revision": BASE_REV,
        "quantizer_git_blob": QUANTIZER_BLOB,
        "changed_mtp_tensors": changed, "rewritten_shards": touched,
        "files": [{"name": e["name"], "size": (out / e["name"]).stat().st_size,
                   "sha256": digest(out / e["name"])} for e in manifest["files"]],
    }
    (out / "mtp-candidate-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Candidate verified: {len(changed)} changed MTP tensors; no non-MTP tensor changes.")
    print("Not deployed. Publish and pin a new immutable checkpoint only after review.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--quantizer", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    build(parser.parse_args())


if __name__ == "__main__":
    main()
