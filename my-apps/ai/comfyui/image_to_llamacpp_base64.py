"""Bridge nodes for LlamaCpp vision integration in ComfyUI."""

import base64
import io
import json
import os
import re
import urllib.request
import urllib.error

import numpy as np
from PIL import Image

_DEFAULT_SERVER = "http://litellm-service.litellm.svc.cluster.local:4000"
# Qwen4-35B-A3B multimodal on vLLM through LiteLLM — one model for both image-to-prompt
# captioning and any tool/text chain that follows.
_DEFAULT_MODEL = "qwen4-35b-a3b"


def _image_to_base64(image_tensor):
    """Convert ComfyUI IMAGE tensor [B,H,W,C] to base64 PNG string."""
    img_array = (image_tensor[0].cpu().numpy() * 255).astype(np.uint8)
    pil_image = Image.fromarray(img_array)
    buffer = io.BytesIO()
    pil_image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def _chat_completion(server_url, model, messages, temperature, max_tokens):
    """Call the chat backend's /v1/chat/completions and return the text response."""
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        # Qwen4 reasons at high effort by default; low keeps captions quick and inside max_tokens.
        "chat_template_kwargs": {"reasoning_effort": "low"},
    }

    # Existing saved workflows may still contain either retired direct service URL.
    legacy = {"http://llama-cpp-service.llama-cpp.svc.cluster.local:8080", "http://vllm-service.vllm.svc.cluster.local:8080"}
    server_url = server_url.rstrip("/")
    if server_url in legacy:
        server_url = _DEFAULT_SERVER
    if server_url != _DEFAULT_SERVER:
        raise ValueError("This node uses the configured LiteLLM gateway; arbitrary endpoints cannot receive its credential")
    key = os.environ["LITELLM_API_KEY"]
    if not key:
        raise ValueError("LITELLM_API_KEY is empty")
    payload["metadata"] = {"tags": ["comfyui"]}
    url = f"{server_url}/v1/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return f"[ERROR {e.code}] {body[:500]}"
    except Exception as e:
        return f"[ERROR] {e}"

    choice = result.get("choices", [{}])[0]
    message = choice.get("message", {})
    text = message.get("content", "").strip()
    if not text:
        text = message.get("reasoning_content", "").strip()
    if not text:
        text = json.dumps(result)
    return _strip_thinking(text)


def _strip_thinking(text):
    """Remove any thinking/reasoning blocks that leak into model output."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    match = re.search(r"===RESULT===(.*?)===END===", text, flags=re.DOTALL)
    if match:
        return match.group(1).strip()
    match = re.search(r"===RESULT===(.*)", text, flags=re.DOTALL)
    if match:
        return match.group(1).strip()
    return text


class ImageToLlamaCppBase64:
    """Converts ComfyUI IMAGE tensor to base64 JSON for LlamaCppClient node."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
            },
            "optional": {
                "prompt": (
                    "STRING",
                    {
                        "default": "Describe this image in rich detail for use as an image generation prompt. "
                        "Focus on subject, composition, lighting, colors, style, and mood. "
                        "Output only the prompt text, no preamble.",
                        "multiline": True,
                    },
                ),
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("image_data", "user_message")
    FUNCTION = "convert"
    CATEGORY = "AI/LlamaCpp"

    def convert(
        self,
        image,
        prompt="Describe this image in rich detail for use as an image generation prompt. "
        "Focus on subject, composition, lighting, colors, style, and mood. "
        "Output only the prompt text, no preamble.",
    ):
        b64_str = _image_to_base64(image)
        image_data = json.dumps([{"data": f"data:image/png;base64,{b64_str}", "id": 1}])
        user_message = f"[img-1] {prompt}"
        return (image_data, user_message)


class LlamaCppVisionCaption:
    """Sends an image to the backend vision model and returns the caption text."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
            },
            "optional": {
                "prompt": (
                    "STRING",
                    {
                        "default": "Describe this image in rich detail for use as an image generation prompt. "
                        "Focus on subject, composition, lighting, colors, style, and mood. "
                        "Output only the prompt text, no preamble.",
                        "multiline": True,
                    },
                ),
                "system_message": (
                    "STRING",
                    {
                        "default": "You are an expert image description assistant. Produce a detailed, vivid "
                        "text-to-image prompt that would recreate the given image. Include subject, setting, "
                        "lighting, colors, composition, artistic style, and mood. Output ONLY the prompt text.",
                        "multiline": True,
                    },
                ),
                "server_url": ("STRING", {"default": _DEFAULT_SERVER}),
                "model": ("STRING", {"default": _DEFAULT_MODEL}),
                "temperature": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 2.0, "step": 0.1}),
                "max_tokens": ("INT", {"default": 4096, "min": 64, "max": 8192, "step": 64}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("caption",)
    FUNCTION = "caption"
    CATEGORY = "AI/LlamaCpp"

    def caption(
        self,
        image,
        prompt="Describe this image in rich detail for use as an image generation prompt. "
        "Focus on subject, composition, lighting, colors, style, and mood. "
        "Output only the prompt text, no preamble.",
        system_message="You are an expert image description assistant. Produce a detailed, vivid "
        "text-to-image prompt that would recreate the given image. Include subject, setting, "
        "lighting, colors, composition, artistic style, and mood. Output ONLY the prompt text.",
        server_url=_DEFAULT_SERVER,
        model=_DEFAULT_MODEL,
        temperature=1.0,
        max_tokens=4096,
    ):
        b64_str = _image_to_base64(image)
        user_content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_str}"}},
        ]
        messages = [
            {"role": "system", "content": system_message},
            {"role": "user", "content": user_content},
        ]
        return (_chat_completion(server_url, model, messages, temperature, max_tokens),)


class LlamaCppTextModify:
    """Takes a text prompt and modification instructions, returns the modified prompt.

    Use this to edit AI-generated captions before image generation:
    VisionCaption -> TextModify -> CLIPTextEncode
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "original_text": ("STRING", {"forceInput": True}),
                "instructions": (
                    "STRING",
                    {
                        "default": "Make it cyberpunk style with neon lighting",
                        "multiline": True,
                    },
                ),
            },
            "optional": {
                "server_url": ("STRING", {"default": _DEFAULT_SERVER}),
                "model": ("STRING", {"default": _DEFAULT_MODEL}),
                "temperature": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 2.0, "step": 0.1}),
                "max_tokens": ("INT", {"default": 4096, "min": 64, "max": 8192, "step": 64}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("modified_text",)
    FUNCTION = "modify"
    CATEGORY = "AI/LlamaCpp"

    def modify(
        self,
        original_text,
        instructions="Make it cyberpunk style with neon lighting",
        server_url=_DEFAULT_SERVER,
        model=_DEFAULT_MODEL,
        temperature=1.0,
        max_tokens=4096,
    ):
        messages = [
            {
                "role": "system",
                "content": "You modify image prompts. Wrap your output between ===RESULT=== and ===END=== markers. "
                "Example: ===RESULT=== a cat sitting on a roof at sunset ===END===",
            },
            {
                "role": "user",
                "content": f"Original: {original_text}\n\nChanges: {instructions}",
            },
        ]
        return (_chat_completion(server_url, model, messages, temperature, max_tokens),)


NODE_CLASS_MAPPINGS = {
    "ImageToLlamaCppBase64": ImageToLlamaCppBase64,
    "LlamaCppVisionCaption": LlamaCppVisionCaption,
    "LlamaCppTextModify": LlamaCppTextModify,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ImageToLlamaCppBase64": "Image to LlamaCpp Base64",
    "LlamaCppVisionCaption": "LlamaCpp Vision Caption",
    "LlamaCppTextModify": "LlamaCpp Text Modify",
}
