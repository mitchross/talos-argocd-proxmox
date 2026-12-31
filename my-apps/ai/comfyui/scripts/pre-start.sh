#!/bin/bash
set -eu

# ── Extra custom nodes ─────────────────────────────────────
# The image bundles ComfyUI and about 65 nodes. These are the ones it lacks.
# They live in the container, so every start clones them again.
install_node() {
  local repo="$1"
  local name
  name="$(basename "$repo" .git)"
  local dest="/root/ComfyUI/custom_nodes/$name"

  if [ -d "$dest" ]; then
    echo "[SKIP] $name is in the image"
    return 0
  fi
  echo "[INFO] Installing $name..."
  # The entrypoint sources this script under set -e, so a failed clone must not stop ComfyUI.
  if ! git clone --depth 1 "$repo" "$dest"; then
    echo "[WARN] $name: clone failed, starting without it"
    rm -rf "$dest"
    return 0
  fi
  if [ -f "$dest/requirements.txt" ]; then
    # The constraints keep a node from replacing the image's torch build.
    local log
    if log="$(pip install --no-cache-dir -c /tmp/torch-constraints.txt -r "$dest/requirements.txt" 2>&1)"; then
      echo "$log" | tail -1
    else
      echo "$log" | tail -5
      echo "[WARN] $name: requirements failed, the node may not load"
    fi
  fi
}

# grep exits 1 on no match; without the guard that would stop the entrypoint.
pip freeze | grep -iE '^(torch|torchvision|torchaudio|xformers|numpy)==' > /tmp/torch-constraints.txt || true

install_node "https://github.com/FranckyB/ComfyUI-Prompt-Manager.git"
install_node "https://github.com/kijai/ComfyUI-WanVideoWrapper.git"
install_node "https://github.com/PanicTitan/ComfyUI-Gallery.git"
install_node "https://github.com/fidecastro/comfyui-llamacpp-client.git"
install_node "https://github.com/Zlata-Salyukova/Comfy-Canvas.git"
# Provides NunchakuQwenImageLoraStackV3 used by QuantFunc's Qwen SVDQ workflows.
install_node "https://github.com/ussoewwin/ComfyUI-QwenImageLoraLoader.git"
# Provides EsesImageCompare used by the Flux2 Klein 9B Ultimate v2.1 workflow.
install_node "https://github.com/quasiblob/ComfyUI-EsesImageCompare.git"

# ── Opinionated UI defaults (GitOps-reproducible) ──────────
# Merges specific keys into /root/ComfyUI/user/default/comfy.settings.json
# without touching any other keys you've set via the UI. Runs every boot,
# so changes here take effect on pod restart. Remove a key from the merge
# block to let the UI fully own it again.
SETTINGS=/root/ComfyUI/user/default/comfy.settings.json
mkdir -p "$(dirname $SETTINGS)"
[ -f "$SETTINGS" ] || echo "{}" > "$SETTINGS"
python3.13 <<'PYSETTINGS'
import json, pathlib
p = pathlib.Path("/root/ComfyUI/user/default/comfy.settings.json")
data = json.loads(p.read_text() or "{}")
overrides = {
    # Hide API pricing badges on cloud nodes — this cluster runs fully local.
    "Comfy.NodeBadge.ShowApiPricing": False,
    # Live sampler preview using tiny autoencoder — keeps generation interactive.
    "Comfy.Execution.PreviewMethod": "taesd",
}
changed = False
for k, v in overrides.items():
    if data.get(k) != v:
        data[k] = v
        changed = True
        print(f"[settings] {k} = {v}")
if changed:
    p.write_text(json.dumps(data, indent=4))
else:
    print("[settings] already up-to-date")
PYSETTINGS

# ── System Setup ───────────────────────────────────────────
mkdir -p /usr/share/fonts/truetype

# ── Bridge Nodes (from ConfigMap) ─────────────────────────
echo "[INFO] Installing bridge nodes..."
cp /opt/custom-nodes/image_to_llamacpp_base64.py \
   /root/ComfyUI/custom_nodes/image_to_llamacpp_base64.py

# ── Example Workflows ──────────────────────────────────────
DEST="/root/ComfyUI/user/default/workflows"
mkdir -p "$DEST"
SRC="/root/ComfyUI/custom_nodes/ComfyUI-WanVideoWrapper/example_workflows"
if [ -d "$SRC" ]; then
  cp -f "$SRC"/*.json "$DEST/" 2>/dev/null && \
    echo "[INFO] Copied Wan 2.2 example workflows" || true
fi

echo "[INFO] Pre-start setup complete."
