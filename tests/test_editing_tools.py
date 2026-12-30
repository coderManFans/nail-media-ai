"""EDIT1-BR-003 工具协议：注册表/schema 同源、参数与边界、EXIF、ICC、超时与清理。

全部本地：临时目录 + 现造的小图（个别 4096² 纯色图）。不联网、不调模型。
"""
import hashlib
import json
import re
import time
from pathlib import Path

import pytest
from PIL import Image

from nail_media.model import editing_schema as schema
from nail_media.model.editing_schema import ImageArtifact, RecipeError, ToolResult
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing import denoise
from nail_media.tool.media.editing.common import ToolContext

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/contracts"


def artifact_for(root: Path, relative_path: str, *, width: int, height: int, mime="image/png") -> ImageArtifact:
    path = root / relative_path
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return ImageArtifact(relative_path=relative_path, sha256=digest,
                         width=width, height=height, mime=mime)


def noisy_image(size, *, seed=7, mode="RGB") -> Image.Image:
    """带纹理与轻微噪声的图：纯色图做锐化/降噪会得到逐字节相同的结果，无法验证像素变化。"""
    import numpy as np

    rng = np.random.default_rng(seed)
    width, height = size
    gradient = np.linspace(40, 200, width, dtype="float32")[None, :, None]
    base = np.repeat(gradient, height, axis=0)
    noise = rng.normal(0, 8, size=(height, width, 1)).astype("float32")
    canvas = np.clip(base + noise, 0, 255).astype("uint8")
    rgb = np.repeat(canvas, 3, axis=2)
    image = Image.fromarray(rgb, mode="RGB")
    if mode == "RGBA":
        image = image.convert("RGBA")
        image.putalpha(128)
    return image


def make_image(root: Path, name: str, size=(64, 48), *, mode="RGB", color=(200, 120, 90),
               fmt=None, textured=False, **save_kwargs) -> ImageArtifact:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if textured:
        image = noisy_image(size, mode=mode)
    else:
        image = Image.new(mode, size, color)
        if mode == "RGBA":
            image.putalpha(128)
    if fmt:
        image.save(path, format=fmt, **save_kwargs)
    elif save_kwargs:
        image.save(path, **save_kwargs)
    else:
        image.save(path)
    mime = {"jpg": "image/jpeg"}.get(path.suffix.lstrip("."), "image/png")
    return artifact_for(root, name, width=size[0], height=size[1], mime=mime)


def ctx_for(tmp_path: Path, **kwargs) -> ToolContext:
    work = tmp_path / "derivatives" / ("a" * 64) / "run1"
    return ToolContext(root=tmp_path, work_dir=work, **kwargs)


def run(tool_id, ctx, artifact, params=None):
    return registry.execute(tool_id, ctx, artifact, params or {})


# --- 注册表与 schema ------------------------------------------------------

def test_recipe_schema_is_generated_from_the_registry_and_matches_the_contract():
    contract = json.loads((CONTRACTS / "recipe.schema.json").read_text(encoding="utf-8"))
    contract.pop("$schema", None)
    generated = registry.recipe_schema()
    assert generated == contract
    assert [step["properties"]["tool"]["const"]
            for step in generated["properties"]["steps"]["items"]["oneOf"]] == [
        "quality_inspect", "crop", "resize", "sharpen", "denoise", "super_resolution",
        "watermark_removal", "text_removal", "smart_crop", "background_blur",
        "background_remove", "display_export"]


def test_capabilities_report_availability_and_versions():
    capabilities = {item["id"]: item for item in registry.capabilities()}
    assert set(capabilities) == set(registry.tool_versions())
    assert capabilities["denoise"]["available"] is True          # 本期已装 opencv-python-headless
    assert capabilities["denoise"]["resource_class"] == "cpu"
    assert capabilities["denoise"]["timeout_seconds"] == 30
    super_res = capabilities["super_resolution"]
    # 是否可用取决于本机是否装了 Real-ESRGAN 权重；不可用时必须说明怎么装
    assert isinstance(super_res["available"], bool)
    if not super_res["available"]:
        assert "editing_model_setup.sh" in super_res["reason"]
    assert super_res["resource_class"] == "ai" and super_res["timeout_seconds"] == 180
    for tool_id in ("quality_inspect", "crop", "resize", "sharpen", "display_export"):
        assert capabilities[tool_id]["available"] is True
    assert registry.tool_versions()["crop"] == "1"


def test_pyproject_declares_editing_extras():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'editing = ["opencv-python-headless>=4.9,<5"]' in text
    assert re.search(r'^editing-ai = \[', text, re.M)


# --- 方案校验 -------------------------------------------------------------

def test_contract_example_recipe_is_accepted():
    example = json.loads((CONTRACTS / "example.json").read_text(encoding="utf-8"))
    validated = registry.validate_recipe(example)
    assert validated == example


@pytest.mark.parametrize("recipe, reason", [
    ({"recipe_version": "1.0", "steps": [{"tool": "display_export",
                                          "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "首步必须是 quality_inspect"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}}]},
     "最后一步必须是 display_export"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}},
                                          {"tool": "sharpen", "params": {"amount": 1}}]},
     "最后一步必须是 display_export"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}},
                                          {"tool": "display_export",
                                           "params": {"format": "png", "quality": 60, "max_side": 512}}]},
     "只允许出现一次"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "只允许作为首步"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "super_resolution", "params": {"scale": 2}},
                                          {"tool": "super_resolution", "params": {"scale": 4}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "最多一次"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "no_such_tool", "params": {}}]},
     "恰好匹配一种"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {"x": 1}}]},
     "不允许的字段"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "gif", "quality": 88, "max_side": 1024}}]},
     "取值必须是"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "sharpen", "params": {"amount": True}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "类型应为 number"),
    ({"recipe_version": "2.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "必须为 '1.0'"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "resize", "params": {"max_side": 64}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "不得小于 128"),
    ({"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}},
                                          {"tool": "quality_inspect", "params": {}},
                                          {"tool": "display_export",
                                           "params": {"format": "webp", "quality": 88, "max_side": 1024}}]},
     "只允许作为首步"),
])
def test_invalid_recipes_are_rejected(recipe, reason):
    with pytest.raises(RecipeError) as excinfo:
        registry.validate_recipe(recipe)
    assert reason in str(excinfo.value)


def test_recipe_must_not_exceed_twelve_steps():
    steps = [{"tool": "quality_inspect", "params": {}}]
    steps += [{"tool": "sharpen", "params": {"amount": 0.1}}] * 11
    steps += [{"tool": "display_export", "params": {"format": "webp", "quality": 80, "max_side": 512}}]
    with pytest.raises(RecipeError, match="最多 12 项"):
        registry.validate_recipe({"recipe_version": "1.0", "steps": steps})


# --- 各工具行为 -----------------------------------------------------------

def test_inspect_reports_metrics_and_returns_the_same_artifact(tmp_path):
    artifact = make_image(tmp_path, "images/src.png", (80, 60))
    result = run("quality_inspect", ctx_for(tmp_path), artifact)
    assert result.status == "SUCCEEDED" and result.artifact == artifact
    metrics = result.metrics
    assert (metrics["width"], metrics["height"], metrics["pixels"]) == (80, 60, 4800)
    assert metrics["decodable"] is True and 0 < metrics["brightness"] < 1
    assert "blur" in metrics and metrics["has_icc"] is False
    assert not (tmp_path / "derivatives").exists()               # 只读，不产生文件


def test_crop_requires_the_rectangle_inside_the_image(tmp_path):
    artifact = make_image(tmp_path, "images/src.png", (80, 60))
    ctx = ctx_for(tmp_path)
    ok = run("crop", ctx, artifact, {"x": 10, "y": 5, "width": 30, "height": 20})
    assert ok.status == "SUCCEEDED"
    assert (ok.artifact.width, ok.artifact.height) == (30, 20)
    assert ok.artifact.relative_path.startswith("derivatives/")
    with Image.open(tmp_path / ok.artifact.relative_path) as written:
        assert written.size == (30, 20)

    out = run("crop", ctx, artifact, {"x": 60, "y": 5, "width": 30, "height": 20})
    assert (out.status, out.error_code) == ("FAILED", "INVALID_PARAMS")
    assert "超出图像范围" in out.message
    zero = run("crop", ctx, artifact, {"x": 0, "y": 0, "width": 0, "height": 20})
    assert (zero.status, zero.error_code) == ("FAILED", "INVALID_PARAMS")


def test_resize_keeps_ratio_and_never_upscales(tmp_path):
    big = make_image(tmp_path, "images/big.png", (1600, 800))
    ctx = ctx_for(tmp_path)
    small = run("resize", ctx, big, {"max_side": 800})
    assert small.status == "SUCCEEDED" and (small.artifact.width, small.artifact.height) == (800, 400)

    noop = run("resize", ctx, big, {"max_side": 4096})
    assert noop.status == "SKIPPED" and noop.artifact == big and noop.metrics["noop"] is True


def test_sharpen_zero_is_noop_and_positive_changes_pixels(tmp_path):
    artifact = make_image(tmp_path, "images/src.png", (96, 72), textured=True)
    ctx = ctx_for(tmp_path)
    noop = run("sharpen", ctx, artifact, {"amount": 0})
    assert noop.status == "SKIPPED" and noop.artifact == artifact and noop.metrics["noop"] is True

    sharpened = run("sharpen", ctx, artifact, {"amount": 1.0})
    assert sharpened.status == "SUCCEEDED"
    assert sharpened.artifact.sha256 != artifact.sha256
    assert (sharpened.artifact.width, sharpened.artifact.height) == (96, 72)
    assert sharpened.metrics["percent"] == 120


def test_denoise_runs_opencv_and_refuses_without_the_dependency(tmp_path, monkeypatch):
    artifact = make_image(tmp_path, "images/noisy.png", (48, 48), textured=True)
    ctx = ctx_for(tmp_path)
    ok = run("denoise", ctx, artifact, {"strength": 5})
    assert ok.status == "SUCCEEDED" and ok.metrics["h"] == 10.0
    assert ok.artifact.sha256 != artifact.sha256

    assert run("denoise", ctx, artifact, {"strength": 11}).error_code == "INVALID_PARAMS"

    monkeypatch.setattr(denoise, "HAS_CV2", False)
    capabilities = {item["id"]: item for item in registry.capabilities()}
    assert capabilities["denoise"]["available"] is False
    assert "opencv-python-headless" in capabilities["denoise"]["reason"]
    refused = run("denoise", ctx, artifact, {"strength": 5})
    assert (refused.status, refused.error_code) == ("FAILED", "MODEL_UNAVAILABLE")


def test_export_formats_alpha_and_max_side(tmp_path):
    ctx = ctx_for(tmp_path)
    rgb = make_image(tmp_path, "images/rgb.png", (1200, 600))
    for fmt, mime, ext in (("webp", "image/webp", ".webp"), ("png", "image/png", ".png"),
                           ("jpeg", "image/jpeg", ".jpg")):
        result = run("display_export", ctx, rgb,
                     {"format": fmt, "quality": 88, "max_side": 600})
        assert result.status == "SUCCEEDED", result.message
        assert result.artifact.mime == mime
        assert result.artifact.relative_path.endswith(ext)
        assert (result.artifact.width, result.artifact.height) == (600, 300)
        assert result.metrics["bytes"] > 0
        with Image.open(tmp_path / result.artifact.relative_path) as written:
            assert written.format.lower() == ("jpeg" if fmt == "jpeg" else fmt)
            assert written.size == (600, 300)

    transparent = make_image(tmp_path, "images/alpha.png", (64, 64), mode="RGBA")
    refused = run("display_export", ctx, transparent,
                  {"format": "jpeg", "quality": 88, "max_side": 128})
    assert (refused.status, refused.error_code) == ("FAILED", "INVALID_PARAMS")
    assert "透明图" in refused.message
    kept = run("display_export", ctx, transparent, {"format": "png", "quality": 90, "max_side": 128})
    assert kept.status == "SUCCEEDED"
    with Image.open(tmp_path / kept.artifact.relative_path) as written:
        assert written.mode == "RGBA"


def test_export_preserves_icc_profile(tmp_path):
    profile = b"\x00\x01\x02fake-icc-profile-bytes"
    artifact = make_image(tmp_path, "images/icc.png", (64, 64), icc_profile=profile)
    result = run("display_export", ctx_for(tmp_path), artifact,
                 {"format": "webp", "quality": 85, "max_side": 128})
    assert result.status == "SUCCEEDED"
    with Image.open(tmp_path / result.artifact.relative_path) as written:
        assert written.info.get("icc_profile") == profile


def test_exif_orientation_is_applied_before_processing(tmp_path):
    path = tmp_path / "images/oriented.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[0x0112] = 6                                    # 顺时针 90°
    Image.new("RGB", (80, 40), (10, 200, 10)).save(path, format="JPEG", exif=exif)
    artifact = artifact_for(tmp_path, "images/oriented.jpg", width=80, height=40, mime="image/jpeg")
    ctx = ctx_for(tmp_path)

    inspected = run("quality_inspect", ctx, artifact)
    assert (inspected.metrics["width"], inspected.metrics["height"]) == (40, 80)
    assert inspected.warnings == ("EXIF 方向已规范化，尺寸与登记值不同",)

    exported = run("display_export", ctx, artifact,
                   {"format": "jpeg", "quality": 85, "max_side": 256})
    assert (exported.artifact.width, exported.artifact.height) == (40, 80)
    with Image.open(tmp_path / exported.artifact.relative_path) as written:
        assert written.size == (40, 80)
        assert written.getexif().get(0x0112) in (None, 1)


def test_input_checks_missing_changed_escape_and_oversized(tmp_path):
    ctx = ctx_for(tmp_path)
    missing = ImageArtifact(relative_path="images/none.png", sha256="a" * 64,
                            width=10, height=10, mime="image/png")
    assert run("quality_inspect", ctx, missing).error_code == "INPUT_MISSING"

    artifact = make_image(tmp_path, "images/src.png", (32, 32))
    changed = ImageArtifact(relative_path=artifact.relative_path, sha256="b" * 64,
                            width=32, height=32, mime="image/png")
    assert run("quality_inspect", ctx, changed).error_code == "INPUT_CHANGED"

    escape = ImageArtifact(relative_path="../outside.png", sha256="c" * 64,
                           width=32, height=32, mime="image/png")
    assert run("quality_inspect", ctx, escape).error_code == "INVALID_PARAMS"
    absolute = ImageArtifact(relative_path="/etc/passwd", sha256="c" * 64,
                             width=32, height=32, mime="image/png")
    assert run("quality_inspect", ctx, absolute).error_code == "INVALID_PARAMS"

    big = tmp_path / "images/huge.png"
    with open(big, "wb") as handle:
        handle.truncate(21 * 1024 * 1024)
    oversized = ImageArtifact(relative_path="images/huge.png", sha256="d" * 64,
                              width=10, height=10, mime="image/png")
    assert run("quality_inspect", ctx, oversized).error_code == "INVALID_PARAMS"


def test_output_over_sixteen_megapixels_is_refused(tmp_path):
    artifact = make_image(tmp_path, "images/square.png", (4096, 4096), color=(240, 240, 240))
    result = run("display_export", ctx_for(tmp_path), artifact,
                 {"format": "png", "quality": 90, "max_side": 4096})
    assert (result.status, result.error_code) == ("FAILED", "INVALID_PARAMS")
    assert "像素上限" in result.message


def test_unregistered_tool_and_bad_params(tmp_path):
    artifact = make_image(tmp_path, "images/src.png", (32, 32))
    ctx = ctx_for(tmp_path)
    assert run("sharpen_ultra", ctx, artifact, {}).error_code == "INVALID_PARAMS"
    assert run("crop", ctx, artifact, {"x": 0}).error_code == "INVALID_PARAMS"
    assert run("crop", ctx, artifact, {"x": 0, "y": 0, "width": 10, "height": 10,
                                       "opacity": 1}).error_code == "INVALID_PARAMS"
    assert run("display_export", ctx, artifact,
               {"format": "webp", "quality": "high", "max_side": 128}).error_code == "INVALID_PARAMS"


def test_super_resolution_refuses_when_weights_are_missing(tmp_path, monkeypatch):
    artifact = make_image(tmp_path, "images/src.png", (32, 32))
    ctx = ctx_for(tmp_path)
    assert run("super_resolution", ctx, artifact, {"scale": 3}).error_code == "INVALID_PARAMS"
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(tmp_path / "no-models"))
    refused = run("super_resolution", ctx, artifact, {"scale": 2})
    assert (refused.status, refused.error_code) == ("FAILED", "MODEL_UNAVAILABLE")
    assert "editing_model_setup.sh" in refused.message


def test_deadline_and_cancel_token_stop_the_step_and_leave_no_files(tmp_path):
    artifact = make_image(tmp_path, "images/src.png", (64, 64))
    work = tmp_path / "derivatives" / ("a" * 64) / "run1"

    expired = ToolContext(root=tmp_path, work_dir=work, deadline=time.monotonic() - 1)
    assert run("display_export", expired, artifact,
               {"format": "png", "quality": 80, "max_side": 128}).error_code == "TIMEOUT"

    cancelled = ToolContext(root=tmp_path, work_dir=work, cancel=lambda: True)
    assert run("display_export", cancelled, artifact,
               {"format": "png", "quality": 80, "max_side": 128}).error_code == "CANCELLED"
    assert not list(work.glob("*")) if work.is_dir() else True


def test_failure_after_write_removes_the_new_file_and_tmp_leftovers(tmp_path, monkeypatch):
    artifact = make_image(tmp_path, "images/src.png", (64, 64))
    ctx = ctx_for(tmp_path)
    from nail_media.tool.media.editing.common import write_output

    def failing_handler(ctx, artifact, params):
        from nail_media.tool.media.editing.common import load_image

        image, icc = load_image(ctx.resolve(artifact.relative_path))
        write_output(ctx, image, fmt="png", icc_profile=icc)
        (ctx.work_dir / ".tmp-leftover.png").write_bytes(b"x")
        from nail_media.tool.media.editing.common import ToolFailure

        raise ToolFailure("TIMEOUT", "模拟写完后超时")

    broken = registry.ToolEntry(registry.TOOLS["display_export"].spec, failing_handler, lambda: (True, None))
    monkeypatch.setitem(registry.TOOLS, "display_export", broken)      # type: ignore[index]
    result = run("display_export", ctx, artifact,
                 {"format": "png", "quality": 80, "max_side": 128})
    assert (result.status, result.error_code) == ("FAILED", "TIMEOUT")
    assert list(ctx.work_dir.glob("*")) == []


def test_result_and_artifact_contract_guards():
    artifact = ImageArtifact(relative_path="a.png", sha256="a" * 64,
                             width=10, height=4, mime="image/png")
    assert artifact.pixels == 40
    with pytest.raises(ValueError):
        ToolResult(status="FAILED")
    with pytest.raises(ValueError):
        ToolResult(status="SUCCEEDED", error_code="TIMEOUT")
    with pytest.raises(ValueError):
        ToolResult(status="FAILED", error_code="NOPE")
    with pytest.raises(ValueError):
        ToolResult(status="WEIRD")
    assert ToolResult(status="SUCCEEDED").ok is True
    assert schema.TOOL_STATUSES == ("SUCCEEDED", "SKIPPED", "FAILED")
    assert schema.MIME_BY_FORMAT["webp"] == "image/webp"
