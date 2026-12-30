"""EDIT2-BR-001：本地模型能力（Ollama loopback allowlist、模型 digest、MediaPipe/rembg 探测）。

全部使用注入的 fake transport 与 tmp_path，不访问真实网络/不下载权重。
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

from nail_media.tool.llm import editing_provider
from nail_media.tool.media.vision import hand_detection, segmentation

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "a" * 64


class FakeTransport:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, method, url, payload, timeout):
        self.calls.append({"method": method, "url": url, "payload": payload, "timeout": timeout})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def tags_payload(name="qwen2.5vl:7b", digest=DIGEST):
    return {"models": [{"name": name, "model": name, "digest": digest, "size": 1234}]}


# --- loopback allowlist -----------------------------------------------------

@pytest.mark.parametrize("url", [
    "http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434",
    "https://127.0.0.1:11434",
])
def test_provider_accepts_loopback_urls(url):
    provider = editing_provider.EditingProvider(base_url=url, transport=FakeTransport([]))
    assert provider.base_url.startswith("http")


@pytest.mark.parametrize("url", [
    "http://10.0.0.5:11434", "http://192.168.1.2:11434", "http://example.com:11434",
    "http://127.0.0.1.evil.com:11434", "http://user:pass@127.0.0.1:11434",
    "file:///etc/passwd", "ftp://127.0.0.1:11434", "http://0.0.0.0:11434",
])
def test_provider_rejects_non_loopback_or_unsafe_urls(url, monkeypatch):
    monkeypatch.delenv(editing_provider.ALLOWED_HOSTS_ENV, raising=False)
    with pytest.raises(editing_provider.EditingProviderError) as error:
        editing_provider.EditingProvider(base_url=url, transport=FakeTransport([]))
    assert error.value.code == "MODEL_URL_NOT_ALLOWED"


def test_allowed_hosts_env_permits_explicit_host_only(monkeypatch):
    """容器验收：host.docker.internal 需显式白名单才能用，未配置仍拒绝。"""
    url = "http://host.docker.internal:11434"
    monkeypatch.delenv(editing_provider.ALLOWED_HOSTS_ENV, raising=False)
    with pytest.raises(editing_provider.EditingProviderError):
        editing_provider.EditingProvider(base_url=url, transport=FakeTransport([]))

    monkeypatch.setenv(editing_provider.ALLOWED_HOSTS_ENV, " host.docker.internal , gateway.internal ")
    provider = editing_provider.EditingProvider(base_url=url, transport=FakeTransport([]))
    assert provider.base_url == "http://host.docker.internal:11434"
    # 白名单之外的主机依旧拒绝，且仍拒绝凭据/路径/查询串
    for bad in ("http://evil.internal:11434", "http://host.docker.internal:11434/api",
                "http://user@host.docker.internal:11434", "http://host.docker.internal:11434?x=1"):
        with pytest.raises(editing_provider.EditingProviderError) as error:
            editing_provider.EditingProvider(base_url=bad, transport=FakeTransport([]))
        assert error.value.code == "MODEL_URL_NOT_ALLOWED"
    assert editing_provider.parse_allowed_hosts("a.b, ,*/x;c_d  ") == frozenset({"a.b", "c_d"})


def test_provider_defaults_to_loopback_and_never_returns_credentials():
    caps = editing_provider.EditingProvider(transport=FakeTransport([tags_payload()])).capabilities()
    item = caps["models"][0]
    assert item["id"] == "qwen2.5vl:7b" and item["available"] is True
    assert item["digest"] == DIGEST
    text = json.dumps(caps, ensure_ascii=False)
    assert "11434" not in text or "http://" not in text
    assert "password" not in text and "Authorization" not in text
    assert caps["manual_fallback"] is True and caps["local_only"] is True


# --- digest / probe ---------------------------------------------------------

def test_probe_returns_model_digest_from_local_tags():
    provider = editing_provider.EditingProvider(
        model="qwen2.5vl:7b", transport=FakeTransport([tags_payload()]))
    result = provider.probe()
    assert result["available"] is True
    assert result["id"] == "qwen2.5vl:7b"
    assert result["digest"] == DIGEST
    assert result["code"] is None


def test_probe_missing_model_is_unavailable_with_reason():
    provider = editing_provider.EditingProvider(
        model="qwen2.5vl:7b", transport=FakeTransport([tags_payload(name="other:1b")]))
    result = provider.probe()
    assert result["available"] is False
    assert result["code"] == "MODEL_NOT_FOUND"
    assert "qwen2.5vl:7b" in result["reason"]


def test_probe_rejects_missing_or_invalid_digest():
    for digest in ("", "xyz", "a" * 12):
        provider = editing_provider.EditingProvider(
            model="qwen2.5vl:7b", transport=FakeTransport([tags_payload(digest=digest)]))
        result = provider.probe()
        assert result["available"] is False
        assert result["code"] == "INVALID_MODEL_DIGEST"


def test_probe_unreachable_or_bad_payload_is_fail_closed():
    provider = editing_provider.EditingProvider(
        transport=FakeTransport([editing_provider.EditingProviderError("OLLAMA_UNREACHABLE", "连不上")]))
    result = provider.probe()
    assert result["available"] is False and result["code"] == "OLLAMA_UNREACHABLE"

    bad = editing_provider.EditingProvider(transport=FakeTransport([{"unexpected": []}]))
    result = bad.probe()
    assert result["available"] is False
    assert result["digest"] is None


# --- generation contract ----------------------------------------------------

def test_generate_sends_schema_options_and_drops_hidden_reasoning():
    transport = FakeTransport([{
        "response": json.dumps({"ok": True}),
        "thinking": "隐藏推理不应保留",
        "context": [1, 2, 3],
        "prompt_eval_count": 321,
        "eval_count": 88,
        "done": True,
    }])
    provider = editing_provider.EditingProvider(model="qwen2.5vl:7b", transport=transport)
    result = provider.generate(
        "请输出 JSON", images=[base64.b64encode(b"img").decode()],
        schema={"type": "object", "properties": {"ok": {"type": "boolean"}}})
    call = transport.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "http://127.0.0.1:11434/api/generate"
    assert call["timeout"] == 90
    payload = call["payload"]
    assert payload["stream"] is False
    assert payload["options"]["num_ctx"] == 8192
    assert payload["options"]["num_predict"] == 1200
    assert payload["options"]["temperature"] == 0
    assert payload["format"] == {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    assert payload["images"] == [base64.b64encode(b"img").decode()]
    assert result["text"] == '{"ok": true}'
    assert result["prompt_eval_count"] == 321 and result["eval_count"] == 88
    assert "thinking" not in result and "context" not in result
    assert "隐藏推理" not in json.dumps(result, ensure_ascii=False)


def test_generate_rejects_missing_response_field():
    provider = editing_provider.EditingProvider(transport=FakeTransport([{"done": True}]))
    with pytest.raises(editing_provider.EditingProviderError) as error:
        provider.generate("hi")
    assert error.value.code == "INVALID_RESPONSE"


# --- MediaPipe / rembg probing ---------------------------------------------

def test_mediapipe_probe_reports_missing_dependency(monkeypatch):
    monkeypatch.setattr(hand_detection.importlib.util, "find_spec",
                        lambda name: None if name == "mediapipe" else object())
    ok, reason = hand_detection.available()
    assert ok is False
    assert "mediapipe" in reason and "editing-ai" in reason


def test_mediapipe_probe_available_when_installed(monkeypatch):
    monkeypatch.setattr(hand_detection.importlib.util, "find_spec", lambda name: object())
    assert hand_detection.available() == (True, None)


def test_rembg_probe_requires_dependency_and_explicit_local_weight(monkeypatch, tmp_path):
    monkeypatch.delenv("NAIL_MEDIA_REMBG_MODEL_PATH", raising=False)
    monkeypatch.setattr(segmentation.importlib.util, "find_spec",
                        lambda name: None if name == "rembg" else object())
    ok, reason = segmentation.available()
    assert ok is False and "rembg" in reason

    monkeypatch.setattr(segmentation.importlib.util, "find_spec", lambda name: object())
    missing = tmp_path / "missing.onnx"
    monkeypatch.setenv("NAIL_MEDIA_REMBG_MODEL_PATH", str(missing))
    ok, reason = segmentation.available()
    assert ok is False and "权重" in reason and "自动下载" in reason

    weight = tmp_path / "u2net.onnx"
    weight.write_bytes(b"onnx")
    monkeypatch.setenv("NAIL_MEDIA_REMBG_MODEL_PATH", str(weight))
    assert segmentation.available() == (True, None)


def test_hand_detection_adapter_normalizes_bbox_and_confidence():
    class Adapter:
        name = "fake-hands"

        def detect(self, image):
            return [{
                "bbox": [10, 20, 60, 80], "confidence": 0.91,
                "keypoints": [[15, 25, 0.9], [20, 30, 0.8]],
                "nail_boxes": [[18, 22, 10, 12]],
            }]

    result = hand_detection.detect(Image.new("RGB", (100, 120)), adapter=Adapter())
    assert result["available"] is True and result["adapter"] == "fake-hands"
    hand = result["hands"][0]
    assert hand["bbox"] == {"x": 10, "y": 20, "width": 60, "height": 80}
    assert hand["confidence"] == pytest.approx(0.91)
    assert hand["nail_boxes"] == [{"x": 18, "y": 22, "width": 10, "height": 12}]


def test_segmentation_adapter_confidence_and_mask_shape():
    import numpy as np

    class Adapter:
        name = "fake-rembg"

        def predict(self, image):
            mask = np.zeros((image.height, image.width), dtype=np.float32)
            mask[10:30, 10:30] = 1.0
            return {"mask": mask, "confidence": 0.95}

    image = Image.new("RGB", (40, 40), "white")
    out = segmentation.predict_alpha(image, adapter=Adapter())
    assert out["mask"].shape == (40, 40)
    assert out["confidence"] == pytest.approx(0.95)
    assert out["adapter"] == "fake-rembg"


def test_pyproject_declares_editing_ai_optional_dependencies():
    root = Path(__file__).resolve().parents[1]
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "editing-ai" in text
    assert "mediapipe" in text and "rembg" in text
