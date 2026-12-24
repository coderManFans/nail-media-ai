"""EDIT1-BR-004 超分 adapter：能力探测、真实 smoke、资源限制、不可用阻断。

真实权重在 runtime/models/super_resolution（不入库，见 models.lock.json）。
缺权重时真实 smoke 用例会自动 skip；能力探测/阻断/预算/脚本校验用例始终执行。
"""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from PIL import Image

from nail_media.model.editing_schema import ImageArtifact, ToolSpec
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing.common import ToolContext, ToolFailure
from nail_media.tool.media.vision import super_resolution as sr

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "models.lock.json"
SCRIPT = ROOT / "scripts/editing_model_setup.sh"

torch_ok = sr.torch_available()[0]
weights_ok = torch_ok and sr.available()[0]
requires_weights = pytest.mark.skipif(not weights_ok, reason="本机未安装 Real-ESRGAN 权重")


def sha_of(path: Path) -> str:
    return sr.file_sha256(path)


# --- 锁文件与脚本 ---------------------------------------------------------

def test_models_lock_is_the_single_source_for_weights():
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    entries = {int(item["scale"]): item for item in lock["models"]}
    assert set(entries) == set(sr.WEIGHTS) == {2, 4}
    for scale, meta in sr.WEIGHTS.items():
        locked = entries[scale]
        assert locked["filename"] == meta["filename"]
        assert locked["sha256"] == meta["sha256"]
        assert locked["bytes"] == meta["bytes"]
        assert locked["url"] == meta["url"]
        assert locked["license"] == meta["license"] == "BSD-3-Clause"
        assert "github.com/xinntao/Real-ESRGAN/releases" in locked["url"]
        assert locked["upstream"] == "xinntao/Real-ESRGAN"
        assert locked["verified"] is True
        assert len(locked["sha256"]) == 64 and locked["sha256"] == locked["sha256"].lower()
        assert locked["installed"].startswith("runtime/models/super_resolution/")
    # 第二期模型明确标注未安装，避免被误当成已具备能力
    assert lock["not_installed"][0]["id"] == "rembg"


def test_installed_weights_match_the_lock():
    for scale, meta in sr.WEIGHTS.items():
        path = sr.weight_path(scale)
        if not path.is_file():
            continue
        assert path.stat().st_size == meta["bytes"]
        assert sha_of(path) == meta["sha256"]
        assert sr.verify_weight(scale) == (path, None)
    missing_dir = Path("/tmp/definitely-missing-models")
    _, reason = sr.verify_weight(4, missing_dir)
    assert reason and "editing_model_setup.sh" in reason


def test_setup_script_check_mode_is_offline_and_exit_codes_match(tmp_path):
    # --check 对空目录：缺权重 → 退出码 1，且不创建任何文件（不联网）
    env = dict(os.environ, NAIL_MEDIA_MODEL_DIR=str(tmp_path / "models"))
    result = subprocess.run(["bash", str(SCRIPT), "--check"], capture_output=True, text=True, env=env)
    assert result.returncode == 1
    assert "缺失" in result.stdout and "download-super-resolution" in result.stdout
    assert not (tmp_path / "models").exists()

    # 未知参数 → 退出码 2
    bad = subprocess.run(["bash", str(SCRIPT), "--nope"], capture_output=True, text=True, env=env)
    assert bad.returncode == 2 and "未知参数" in bad.stderr

    # 默认就是 --check（不传参数也不会联网）
    default = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env)
    assert default.returncode == 1

    # 权重就绪时退出码 0
    if weights_ok:
        ready = subprocess.run(["bash", str(SCRIPT), "--check"], capture_output=True, text=True)
        assert ready.returncode == 0 and "全部权重就绪" in ready.stdout


def test_checksum_mismatch_and_size_mismatch_are_refused(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    folder.mkdir()
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(folder))
    target = folder / sr.WEIGHTS[4]["filename"]
    target.write_bytes(b"not a checkpoint")
    _, reason = sr.verify_weight(4, folder)
    assert "大小不符" in reason and "editing_model_setup.sh" in reason

    # 大小刚好对但内容错：走 sha256 分支（稀疏文件，不占磁盘）
    with open(target, "wb") as handle:
        handle.truncate(sr.WEIGHTS[4]["bytes"])
    _, reason = sr.verify_weight(4, folder)
    assert "校验失败" in reason
    assert sr.available(4)[0] is False
    assert registry.TOOLS["super_resolution"].status()[0] is False


# --- 能力探测与阻断 -------------------------------------------------------

def test_capability_reports_unavailable_with_install_hint_and_never_downloads(tmp_path, monkeypatch):
    empty = tmp_path / "no-models"
    monkeypatch.setenv("NAIL_MEDIA_MODEL_DIR", str(empty))
    available, reason = sr.available()
    assert available is False
    assert "editing_model_setup.sh" in reason and "缺少" in reason

    capabilities = {item["id"]: item for item in registry.capabilities()}
    assert capabilities["super_resolution"]["available"] is False
    assert "editing_model_setup.sh" in capabilities["super_resolution"]["reason"]

    source = tmp_path / "images"
    source.mkdir()
    image_path = source / "src.png"
    Image.new("RGB", (32, 32), (10, 20, 30)).save(image_path)
    artifact = ImageArtifact(relative_path="images/src.png", sha256=sha_of(image_path),
                             width=32, height=32, mime="image/png")
    ctx = ToolContext(root=tmp_path, work_dir=tmp_path / "derivatives" / "run1")
    result = registry.execute("super_resolution", ctx, artifact, {"scale": 2})
    assert (result.status, result.error_code) == ("FAILED", "MODEL_UNAVAILABLE")
    assert "editing_model_setup.sh" in result.message
    # 运行时绝不自动下载/建目录
    assert not empty.exists()


def test_unsupported_scale_and_output_budget_are_refused_before_model_load(tmp_path):
    image = Image.new("RGB", (1080, 1920), (120, 120, 120))
    with pytest.raises(ToolFailure) as excinfo:
        sr.upscale(image, 3)
    assert excinfo.value.code == "INVALID_PARAMS"

    # 1080x1920 的 4 倍是 4320x7680：超出 4096 边长与 16MP 预算，必须在加载模型前拒绝
    with pytest.raises(ToolFailure) as excinfo:
        sr.upscale(image, 4, directory=tmp_path)          # 没有权重也不会走到加载
    assert excinfo.value.code == "INVALID_PARAMS"
    assert "预算" in excinfo.value.message

    # 2 倍在预算内 → 不会因预算被拒（没有权重时应报 MODEL_UNAVAILABLE）
    with pytest.raises(ToolFailure) as excinfo:
        sr.upscale(image, 2, directory=tmp_path)
    assert excinfo.value.code == "MODEL_UNAVAILABLE"


def test_single_concurrency_returns_resource_busy(tmp_path):
    assert sr._LOCK.acquire(blocking=False)
    try:
        source = tmp_path / "images"
        source.mkdir()
        path = source / "src.png"
        Image.new("RGB", (16, 16), (1, 2, 3)).save(path)
        artifact = ImageArtifact(relative_path="images/src.png", sha256=sha_of(path),
                                 width=16, height=16, mime="image/png")
        ctx = ToolContext(root=tmp_path, work_dir=tmp_path / "derivatives" / "run1")
        with pytest.raises(ToolFailure) as excinfo:
            sr.execute(ctx, artifact, {"scale": 2})
        if weights_ok:
            assert excinfo.value.code == "RESOURCE_BUSY"
        else:
            assert excinfo.value.code == "MODEL_UNAVAILABLE"
    finally:
        sr._LOCK.release()


def test_spec_and_resource_limits():
    spec = sr.SPEC
    assert isinstance(spec, ToolSpec)
    assert (spec.id, spec.resource_class, spec.timeout_seconds) == ("super_resolution", "ai", 180)
    assert spec.params_schema["properties"]["scale"]["enum"] == [2, 4]
    assert sr.DEFAULT_TILE == 256 and sr.DEFAULT_OVERLAP == 16
    assert sr.MAX_OUTPUT_PIXELS == 16_000_000
    assert registry.TOOLS["super_resolution"].spec == spec


# --- 真实权重 smoke（缺权重自动跳过）-------------------------------------

@requires_weights
def test_real_weights_load_strictly_and_shapes_match_architecture():
    checkpoint = sr.torch_available()
    assert checkpoint[0]
    import torch

    for scale, in_channels in ((4, 3), (2, 12)):
        ckpt = torch.load(sr.weight_path(scale), map_location="cpu", weights_only=True)
        state = ckpt["params_ema"]
        assert state["conv_first.weight"].shape[1] == in_channels
        model, device = sr.load_model(scale)
        assert device in ("mps", "cpu")
        assert sum(parameter.numel() for parameter in model.parameters()) > 16_000_000


@requires_weights
def test_real_inference_x4_and_x2_differ_from_bicubic(tmp_path):
    source = Image.effect_noise((64, 64), 40).convert("RGB")
    for scale, expected in ((4, 256), (2, 128)):
        started = time.monotonic()
        result, metrics = sr.upscale(source, scale, tile=256)
        assert result.size == (expected, expected)
        assert metrics["scale"] == scale and metrics["tiles"] == 1
        assert metrics["model"] == sr.WEIGHTS[scale]["id"]
        assert metrics["weights_sha256"] == sr.WEIGHTS[scale]["sha256"]
        assert metrics["device"] in ("mps", "cpu")
        assert time.monotonic() - started < 120

        bicubic = source.resize((expected, expected), Image.BICUBIC)
        import numpy as np

        difference = float(np.mean(np.abs(np.asarray(result, dtype="float32")
                                          - np.asarray(bicubic, dtype="float32"))))
        assert difference > 3.0, f"{scale}x 输出与 bicubic 太接近（{difference:.2f}），疑似被冒充"


@requires_weights
def test_tiled_and_untiled_inference_agree():
    source = Image.effect_noise((64, 64), 30).convert("RGB")
    untiled, _ = sr.upscale(source, 2, tile=256)
    tiled, metrics = sr.upscale(source, 2, tile=32, overlap=8)
    assert tiled.size == untiled.size == (128, 128)
    assert metrics["tiles"] == 4
    import numpy as np

    difference = float(np.mean(np.abs(np.asarray(tiled, dtype="float32")
                                      - np.asarray(untiled, dtype="float32"))))
    assert difference < 4.0, f"分块结果与整图偏差过大：{difference:.2f}"


@requires_weights
def test_execute_writes_png_artifact_with_metrics(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    path = images / "src.png"
    Image.effect_noise((48, 48), 25).convert("RGB").save(path)
    artifact = ImageArtifact(relative_path="images/src.png", sha256=sha_of(path),
                             width=48, height=48, mime="image/png")
    ctx = ToolContext(root=tmp_path, work_dir=tmp_path / "derivatives" / ("a" * 64) / "run1")
    result = registry.execute("super_resolution", ctx, artifact, {"scale": 2})
    assert result.status == "SUCCEEDED", result.message
    assert (result.artifact.width, result.artifact.height) == (96, 96)
    assert result.artifact.mime == "image/png"
    assert result.metrics["model"] == "realesrgan_x2plus"
    assert result.metrics["tiles"] >= 1 and result.metrics["seconds"] >= 0
    assert (tmp_path / result.artifact.relative_path).is_file()
    assert sr._LOCK.locked() is False                     # 执行后释放单并发锁
