"""EDIT2-BR-005：智能构图与背景（smart_crop / background_remove / background_blur 升级）。

全部用 tmp_path + 合成图片 + 注入的假检测/分割；不下载权重、不联网。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from nail_media.model import editing_schema as schema
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing import background_blur
from nail_media.tool.media.vision import hand_detection, segmentation
from nail_media.tool.media.editing.common import ToolContext

ROOT = Path(__file__).resolve().parents[1]


def textured_image(width=240, height=320, seed=7) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = rng.integers(20, 235, size=(height, width, 3), dtype=np.uint8)
    return Image.fromarray(arr, "RGB")


def make_artifact(tmp_path: Path, image: Image.Image, name="src.png"):
    root = tmp_path / "library"
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    path = images / name
    image.save(path, format="PNG")
    data = path.read_bytes()
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    artifact = schema.ImageArtifact(f"images/{name}", sha, image.width, image.height, "image/png")
    work = root / "derivatives" / ("a" * 64) / "run1"
    ctx = ToolContext(root=root, work_dir=work, step_no=1)
    return root, artifact, ctx, work


def load_output(root: Path, artifact: schema.ImageArtifact) -> Image.Image:
    with Image.open(root / artifact.relative_path) as image:
        return image.copy()


def patch_tool(monkeypatch, tool_id, handler, *, availability=None):
    entry = registry.TOOLS[tool_id]
    replacement = registry.ToolEntry(entry.spec, handler, availability or entry.availability)
    monkeypatch.setitem(registry.TOOLS, tool_id, replacement)


# --- registry / contract ----------------------------------------------------

def test_new_smart_tools_registered_with_contract_and_recipe_rules():
    ids = [spec.id for spec in registry.specs()]
    assert "smart_crop" in ids and "background_remove" in ids
    caps = {item["id"]: item for item in registry.capabilities()}
    assert caps["smart_crop"]["resource_class"] == "ai"
    assert caps["background_remove"]["resource_class"] == "ai"
    assert caps["smart_crop"]["timeout_seconds"] == 90
    assert caps["background_remove"]["timeout_seconds"] == 90
    # 依赖缺失时能力必须为 false 且说明原因，不能假装可用
    if not caps["smart_crop"]["available"]:
        assert "mediapipe" in caps["smart_crop"]["reason"]
    if not caps["background_remove"]["available"]:
        assert "rembg" in caps["background_remove"]["reason"]
    for path in [
        ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/contracts/recipe.schema.json",
        ROOT / "sdd/changes/active/CHG-20261223-002-smart-editing/contracts/recipe.schema.json",
    ]:
        if not path.is_file():
            continue
        contract = json.loads(path.read_text(encoding="utf-8"))
        contract.pop("$schema", None)
        assert registry.recipe_schema() == contract, path


def test_smart_recipe_validation_params_duplicates_and_transparency_conflict():
    valid = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "smart_crop", "params": {"ratio": "1:1", "padding": 0.1}},
        {"tool": "background_remove", "params": {}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    assert registry.validate_recipe(valid)["steps"][1]["tool"] == "smart_crop"

    bad_params = [
        {"ratio": "2:1", "padding": 0.1},
        {"ratio": "1:1", "padding": 0.01},
        {"ratio": "1:1", "padding": 0.5},
        {"ratio": "1:1"},
        {"ratio": "1:1", "padding": 0.1, "extra": 1},
    ]
    for params in bad_params:
        recipe = {"recipe_version": "1.0", "steps": [
            {"tool": "quality_inspect", "params": {}},
            {"tool": "smart_crop", "params": params},
            {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
        ]}
        with pytest.raises(schema.RecipeError):
            registry.validate_recipe(recipe)

    duplicate = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "smart_crop", "params": {"ratio": "1:1", "padding": 0.1}},
        {"tool": "smart_crop", "params": {"ratio": "3:4", "padding": 0.1}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError, match="smart_crop"):
        registry.validate_recipe(duplicate)

    conflict = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "background_remove", "params": {}},
        {"tool": "display_export", "params": {"format": "jpeg", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError, match="透明"):
        registry.validate_recipe(conflict)


# --- smart_crop -------------------------------------------------------------

def hand(bbox, *, confidence=0.95, nail_boxes=None, occluded=False, foot=False):
    return {"bbox": {"x": bbox[0], "y": bbox[1], "width": bbox[2], "height": bbox[3]},
            "confidence": confidence, "keypoints": [], "nail_boxes": nail_boxes or [],
            "occluded": occluded, "foot": foot}


def test_smart_crop_includes_all_hands_and_nail_regions_with_padding(tmp_path, monkeypatch):
    image = textured_image(300, 400)
    root, artifact, ctx, work = make_artifact(tmp_path, image)
    detected = {"available": True, "adapter": "fake", "hands": [
        hand((40, 60, 60, 80), nail_boxes=[{"x": 45, "y": 65, "width": 25, "height": 20}]),
        hand((160, 200, 70, 90)),
    ]}
    monkeypatch.setattr(hand_detection, "detect", lambda img: detected)
    patch_tool(monkeypatch, "smart_crop", registry.TOOLS["smart_crop"].handler,
               availability=lambda: (True, None))
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "3:4", "padding": 0.1})
    assert result.status == "SUCCEEDED", result.message
    out = load_output(root, result.artifact)
    assert result.artifact is not None
    # 包含全部手部/甲面候选区域
    crop = result.metrics["crop"]
    assert crop["x"] <= 40 and crop["y"] <= 60
    assert crop["x"] + crop["width"] >= 230 and crop["y"] + crop["height"] >= 290
    assert abs(out.width / out.height - 0.75) < 0.02
    assert result.metrics["hands"] == 2
    assert result.metrics["padding"] == pytest.approx(0.1)
    assert (root / result.artifact.relative_path).is_file()
    # 原图未变
    assert (root / artifact.relative_path).read_bytes() == (root / "images" / "src.png").read_bytes()


@pytest.mark.parametrize("detected,code", [
    ({"available": True, "adapter": "fake", "hands": []}, "no_hands"),
    ({"available": True, "adapter": "fake", "hands": [hand((40, 60, 60, 80), confidence=0.2)]},
     "low_confidence"),
    ({"available": True, "adapter": "fake", "hands": [hand((40, 60, 60, 80), occluded=True)]},
     "occluded"),
    ({"available": True, "adapter": "fake", "hands": [hand((40, 60, 60, 80), foot=True)]},
     "foot"),
])
def test_smart_crop_degrades_to_manual_without_guessing(tmp_path, monkeypatch, detected, code):
    image = textured_image(300, 400)
    root, artifact, ctx, work = make_artifact(tmp_path, image)
    monkeypatch.setattr(hand_detection, "detect", lambda img: detected)
    patch_tool(monkeypatch, "smart_crop", registry.TOOLS["smart_crop"].handler,
               availability=lambda: (True, None))
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "1:1", "padding": 0.1})
    assert result.status == "SKIPPED"
    assert result.metrics["needs_manual_crop"] is True
    assert result.metrics["reason"] == "NEEDS_MANUAL_CROP"
    assert result.metrics["detail_code"] == code
    assert result.artifact is not None and result.artifact.sha256 == artifact.sha256
    assert not work.exists() or not any(work.glob("*"))


def test_smart_crop_returns_manual_when_target_or_padding_out_of_bounds(tmp_path, monkeypatch):
    image = textured_image(200, 200)
    root, artifact, ctx, work = make_artifact(tmp_path, image)
    patch_tool(monkeypatch, "smart_crop", registry.TOOLS["smart_crop"].handler,
               availability=lambda: (True, None))
    # 手部贴边 + padding 越界
    monkeypatch.setattr(hand_detection, "detect", lambda img: {
        "available": True, "adapter": "fake",
        "hands": [hand((0, 0, 80, 80))]})
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "1:1", "padding": 0.2})
    assert result.status == "SKIPPED" and result.metrics["needs_manual_crop"] is True
    assert result.metrics["detail_code"] == "padding_out_of_bounds"

    # 9:16 在 200x200 里无法容纳足够宽度的手部区域
    monkeypatch.setattr(hand_detection, "detect", lambda img: {
        "available": True, "adapter": "fake",
        "hands": [hand((10, 10, 180, 100))]})
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "9:16", "padding": 0.05})
    assert result.status == "SKIPPED" and result.metrics["needs_manual_crop"] is True
    assert result.metrics["detail_code"] == "target_ratio_out_of_bounds"


def test_smart_crop_unavailable_or_adapter_error_is_model_unavailable(tmp_path, monkeypatch):
    image = textured_image(200, 200)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    entry = registry.TOOLS["smart_crop"]
    monkeypatch.setitem(registry.TOOLS, "smart_crop",
                        registry.ToolEntry(entry.spec, entry.handler,
                                           lambda: (False, "缺少依赖 mediapipe")))
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "1:1", "padding": 0.1})
    assert result.status == "FAILED" and result.error_code == "MODEL_UNAVAILABLE"
    assert "mediapipe" in (result.message or "")

    patch_tool(monkeypatch, "smart_crop", entry.handler, availability=lambda: (True, None))

    def broken(img):
        raise hand_detection.HandDetectionUnavailable("detector crashed")

    monkeypatch.setattr(hand_detection, "detect", broken)
    result = registry.execute("smart_crop", ctx, artifact, {"ratio": "1:1", "padding": 0.1})
    assert result.status == "FAILED" and result.error_code == "MODEL_UNAVAILABLE"


# --- background_remove ------------------------------------------------------

def disc_mask(width, height, radius=30):
    yy, xx = np.mgrid[0:height, 0:width]
    cy, cx = height / 2, width / 2
    return (((xx - cx) ** 2 + (yy - cy) ** 2) <= radius ** 2).astype(np.float32)


def test_background_remove_keeps_foreground_pixels_and_adds_alpha(tmp_path, monkeypatch):
    image = textured_image(120, 120, seed=11)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    mask = disc_mask(120, 120, 30)
    monkeypatch.setattr(segmentation, "predict_alpha",
                        lambda img, adapter=None: {"mask": mask, "confidence": 0.95,
                                                   "adapter": "fake-rembg"})
    patch_tool(monkeypatch, "background_remove", registry.TOOLS["background_remove"].handler,
               availability=lambda: (True, None))
    result = registry.execute("background_remove", ctx, artifact, {})
    assert result.status == "SUCCEEDED", result.message
    out = load_output(root, result.artifact)
    assert out.mode == "RGBA" and out.size == image.size
    original = np.asarray(image, dtype=np.uint8)
    output = np.asarray(out, dtype=np.uint8)
    core = mask >= 0.99
    background = mask <= 0.01
    assert np.array_equal(output[..., :3][core], original[..., :3][core])
    assert np.all(output[..., 3][core] == 255)
    assert np.all(output[..., 3][background] == 0)
    assert result.metrics["foreground_ratio"] == pytest.approx(float((mask > 0.5).mean()), abs=1e-3)
    assert result.metrics["confidence"] == pytest.approx(0.95)
    assert result.metrics["mask_ratio"] == pytest.approx(float(mask.mean()), abs=1e-4)


def test_background_remove_rejects_empty_full_or_low_confidence_mask(tmp_path, monkeypatch):
    image = textured_image(100, 100)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    patch_tool(monkeypatch, "background_remove", registry.TOOLS["background_remove"].handler,
               availability=lambda: (True, None))
    cases = [
        (np.zeros((100, 100), dtype=np.float32), 0.95, "mask_empty"),
        (np.ones((100, 100), dtype=np.float32), 0.95, "mask_full"),
        (disc_mask(100, 100, 25), 0.2, "mask_low_confidence"),
    ]
    for mask, confidence, code in cases:
        monkeypatch.setattr(segmentation, "predict_alpha",
                            lambda img, adapter=None, m=mask, c=confidence: {
                                "mask": m, "confidence": c, "adapter": "fake-rembg"})
        result = registry.execute("background_remove", ctx, artifact, {})
        assert result.status == "FAILED"
        assert result.error_code == "QUALITY_FAILED"
        assert code in (result.message or "")
        assert result.metrics.get("detail_code") == code


def test_background_remove_unavailable_is_model_unavailable(tmp_path, monkeypatch):
    image = textured_image(100, 100)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    entry = registry.TOOLS["background_remove"]
    monkeypatch.setitem(registry.TOOLS, "background_remove",
                        registry.ToolEntry(entry.spec, entry.handler,
                                           lambda: (False, "缺少依赖 rembg")))
    result = registry.execute("background_remove", ctx, artifact, {})
    assert result.status == "FAILED" and result.error_code == "MODEL_UNAVAILABLE"
    assert "rembg" in (result.message or "")


# --- background_blur 第二期升级 --------------------------------------------

def test_background_blur_accepts_radius_only_and_checks_foreground_change(tmp_path, monkeypatch):
    image = textured_image(140, 140, seed=21)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    mask = disc_mask(140, 140, 35)

    class FakeForeground:
        @staticmethod
        def available():
            return True, None

        @staticmethod
        def subject_mask(path):
            return mask

    monkeypatch.setattr(background_blur, "foreground", FakeForeground)
    patch_tool(monkeypatch, "background_blur", registry.TOOLS["background_blur"].handler,
               availability=lambda: (True, None))
    result = registry.execute("background_blur", ctx, artifact, {"radius": 8, "feather": 4})
    assert result.status == "SUCCEEDED", result.message
    assert result.metrics["radius"] == 8
    assert result.metrics["foreground_change_ratio"] <= background_blur.MAX_FOREGROUND_CHANGE_RATIO
    out = load_output(root, result.artifact)
    before = np.asarray(image, dtype=np.int16)
    after = np.asarray(out.convert("RGB"), dtype=np.int16)
    # 前景内部（羽化过渡带之外）保持原像素
    assert np.abs(after[60:80, 60:80] - before[60:80, 60:80]).max() == 0
    outside = mask <= 0.01
    assert np.abs(after[outside] - before[outside]).mean() > 0


def test_background_blur_rejects_foreground_change_and_bad_param_combinations(tmp_path, monkeypatch):
    image = textured_image(120, 120, seed=22)
    root, artifact, ctx, _ = make_artifact(tmp_path, image)
    mask = disc_mask(120, 120, 30)
    patch_tool(monkeypatch, "background_blur", registry.TOOLS["background_blur"].handler,
               availability=lambda: (True, None))

    class FakeForeground:
        @staticmethod
        def available():
            return True, None

        @staticmethod
        def subject_mask(path):
            return mask

    monkeypatch.setattr(background_blur, "foreground", FakeForeground)
    for params in ({}, {"strength": 8, "radius": 8}):
        result = registry.execute("background_blur", ctx, artifact, params)
        assert result.status == "FAILED" and result.error_code == "INVALID_PARAMS"

    def bad_blur(rgb, mask_value, sigma, feather):
        arr = np.asarray(rgb, dtype=np.float32).copy()
        arr[50:70, 50:70] = 0
        return arr

    monkeypatch.setattr(background_blur, "blur_composite", bad_blur)
    result = registry.execute("background_blur", ctx, artifact, {"radius": 8, "feather": 0})
    assert result.status == "FAILED" and result.error_code == "QUALITY_FAILED"
    assert "前景" in (result.message or "")
