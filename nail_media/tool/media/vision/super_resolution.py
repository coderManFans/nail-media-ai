"""超分 adapter（EDIT1-BR-004）：Real-ESRGAN，本地权重 + 显式校验，不联网、不降级冒充。

要点：
- 权重位置与 sha256 写死在 `WEIGHTS`（与仓库根 `models.lock.json` 逐字段一致，由用例断言）；
  运行时**只读**校验，缺文件/校验不符一律 `MODEL_UNAVAILABLE`，绝不自动下载；
- 架构为 Real-ESRGAN 的 RRDBNet（torch 原生实现，不装 basicsr/GFPGAN 这些老包）；
- 单并发（进程内锁 + 可选锁文件），tile 256 起步并带重叠，超预算（16MP）先拒绝；
- 缺 torch / 无权重 / 校验失败 → capability=false 且 reason 说明怎么装；
- 不以 bicubic 等传统缩放冒充超分。
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from nail_media.model import editing_schema as schema
from nail_media.model.editing_schema import ImageArtifact, ToolResult, ToolSpec
from nail_media.tool.media.editing.common import ToolContext, ToolFailure, load_image, write_output

SPEC = ToolSpec(
    id="super_resolution",
    version="1",
    params_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {"scale": {"enum": [2, 4]}},
        "required": ["scale"],
    },
    resource_class="ai",
    timeout_seconds=180,
)

DEFAULT_TILE = 256
DEFAULT_OVERLAP = 16
MAX_OUTPUT_PIXELS = schema.MAX_OUTPUT_PIXELS
SETUP_HINT = "运行 scripts/editing_model_setup.sh --download-super-resolution 安装并在 models.lock.json 校验"

# 与 models.lock.json 同源（tests/test_editing_super_resolution.py 断言一致）
WEIGHTS: dict[int, dict[str, Any]] = {
    4: {
        "id": "realesrgan_x4plus",
        "filename": "RealESRGAN_x4plus.pth",
        "sha256": "4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
        "bytes": 67040989,
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
        "license": "BSD-3-Clause",
    },
    2: {
        "id": "realesrgan_x2plus",
        "filename": "RealESRGAN_x2plus.pth",
        "sha256": "49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb",
        "bytes": 67061725,
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
        "license": "BSD-3-Clause",
    },
}

_LOCK = threading.Lock()


def repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def model_dir() -> Path:
    """权重目录：NAIL_MEDIA_MODEL_DIR 优先，否则仓库内 runtime/models/super_resolution。"""
    override = os.environ.get("NAIL_MEDIA_MODEL_DIR")
    if override:
        return Path(override)
    return repo_root() / "runtime" / "models" / "super_resolution"


def weight_path(scale: int, directory: Path | None = None) -> Path:
    meta = WEIGHTS[int(scale)]
    return (directory or model_dir()) / meta["filename"]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_weight(scale: int, directory: Path | None = None) -> tuple[Path | None, str | None]:
    """返回 (权重路径, 不可用原因)。原因非空即不可用。"""
    if int(scale) not in WEIGHTS:
        return None, f"不支持的放大倍数：{scale}"
    meta = WEIGHTS[int(scale)]
    path = weight_path(scale, directory)
    if not path.is_file():
        return None, f"缺少 {meta['filename']}（scale={scale}）；{SETUP_HINT}"
    size = path.stat().st_size
    if size != meta["bytes"]:
        return None, (
            f"{meta['filename']} 大小不符：{size} ≠ {meta['bytes']}；{SETUP_HINT}"
        )
    actual = file_sha256(path)
    if actual != meta["sha256"]:
        return None, (
            f"{meta['filename']} 校验失败：{actual[:12]}… ≠ {meta['sha256'][:12]}…；{SETUP_HINT}"
        )
    return path, None


def torch_available() -> tuple[bool, str | None]:
    try:
        import torch  # noqa: F401
    except ImportError:
        return False, "缺少 torch（pip install '.[vision]'）"
    return True, None


def available(scale: int | None = None) -> tuple[bool, str | None]:
    """能力探测：torch + 权重（逐个 scale 校验）。"""
    ok, reason = torch_available()
    if not ok:
        return False, reason
    scales = [int(scale)] if scale is not None else sorted(WEIGHTS)
    for item in scales:
        _, reason = verify_weight(item)
        if reason:
            return False, reason
    return True, None


def device(preference: str | None = None) -> str:
    """执行设备：NAIL_MEDIA_SR_DEVICE=cpu|mps|auto（默认 auto，Apple Silicon 用 mps）。"""
    choice = (preference or os.environ.get("NAIL_MEDIA_SR_DEVICE") or "auto").lower()
    if choice == "cpu":
        return "cpu"
    import torch

    mps_ok = getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available()
    if choice == "mps":
        if not mps_ok:
            raise ToolFailure("MODEL_UNAVAILABLE", "请求 mps 但当前机器不可用")
        return "mps"
    return "mps" if mps_ok else "cpu"


# --- Real-ESRGAN 网络（torch 原生实现，不依赖 basicsr） -------------------------

def _build_rrdbnet(scale: int):
    import torch
    from torch import nn
    import torch.nn.functional as F

    class ResidualDenseBlock(nn.Module):
        def __init__(self, num_feat: int = 64, num_grow_ch: int = 32):
            super().__init__()
            self.conv1 = nn.Conv2d(num_feat, num_grow_ch, 3, 1, 1)
            self.conv2 = nn.Conv2d(num_feat + num_grow_ch, num_grow_ch, 3, 1, 1)
            self.conv3 = nn.Conv2d(num_feat + 2 * num_grow_ch, num_grow_ch, 3, 1, 1)
            self.conv4 = nn.Conv2d(num_feat + 3 * num_grow_ch, num_grow_ch, 3, 1, 1)
            self.conv5 = nn.Conv2d(num_feat + 4 * num_grow_ch, num_feat, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
            return x5 * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, num_feat: int, num_grow_ch: int = 32):
            super().__init__()
            self.rdb1 = ResidualDenseBlock(num_feat, num_grow_ch)
            self.rdb2 = ResidualDenseBlock(num_feat, num_grow_ch)
            self.rdb3 = ResidualDenseBlock(num_feat, num_grow_ch)

        def forward(self, x):
            out = self.rdb3(self.rdb2(self.rdb1(x)))
            return out * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(self, num_in_ch: int, num_out_ch: int, scale: int,
                     num_feat: int = 64, num_block: int = 23, num_grow_ch: int = 32):
            super().__init__()
            self.scale = scale
            if scale == 2:
                num_in_ch = num_in_ch * 4                     # pixel_unshuffle 后 3→12 通道
            self.conv_first = nn.Conv2d(num_in_ch, num_feat, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(num_feat, num_grow_ch) for _ in range(num_block)])
            self.conv_body = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_hr = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_last = nn.Conv2d(num_feat, num_out_ch, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            feat = F.pixel_unshuffle(x, 2) if self.scale == 2 else x
            feat = self.conv_first(feat)
            body = self.conv_body(self.body(feat))
            feat = feat + body
            feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
            return self.conv_last(self.lrelu(self.conv_hr(feat)))

    return RRDBNet(num_in_ch=3, num_out_ch=3, scale=scale)


@lru_cache(maxsize=2)
def _load_model(scale: int, path_str: str, device_name: str):
    import torch

    path, reason = verify_weight(scale, Path(path_str).parent)
    if reason:
        raise ToolFailure("MODEL_UNAVAILABLE", reason)
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    state = checkpoint.get("params_ema") or checkpoint.get("params")
    if not isinstance(state, Mapping):
        raise ToolFailure("MODEL_UNAVAILABLE", "权重文件缺少 params_ema/params")
    model = _build_rrdbnet(scale)
    model.load_state_dict(state, strict=True)
    model.eval()
    model.to(device_name)
    return model


def load_model(scale: int, directory: Path | None = None, device_name: str | None = None):
    path, reason = verify_weight(scale, directory)
    if reason:
        raise ToolFailure("MODEL_UNAVAILABLE", reason)
    target = device_name or device()
    try:
        return _load_model(int(scale), str(path), target), target
    except ToolFailure:
        raise
    except Exception as error:                             # noqa: BLE001 - 权重与架构不符等
        raise ToolFailure("MODEL_UNAVAILABLE", f"权重加载失败：{type(error).__name__}: {error}") from error


def _upscale_tensor(model, tensor, scale: int, tile: int, overlap: int):
    import torch

    _, _, height, width = tensor.shape
    if max(height, width) <= tile:
        return model(tensor), 1
    out = torch.zeros((1, 3, height * scale, width * scale),
                      dtype=tensor.dtype, device=tensor.device)
    tiles = 0
    step = max(1, tile)
    for y0 in range(0, height, step):
        for x0 in range(0, width, step):
            y1, x1 = min(y0 + step, height), min(x0 + step, width)
            sy0, sx0 = max(0, y0 - overlap), max(0, x0 - overlap)
            sy1, sx1 = min(height, y1 + overlap), min(width, x1 + overlap)
            patch = tensor[:, :, sy0:sy1, sx0:sx1]
            result = model(patch)
            oy, ox = (y0 - sy0) * scale, (x0 - sx0) * scale
            out[:, :, y0 * scale:y1 * scale, x0 * scale:x1 * scale] = result[
                :, :, oy:oy + (y1 - y0) * scale, ox:ox + (x1 - x0) * scale]
            tiles += 1
    return out, tiles


def upscale(image, scale: int, *, tile: int = DEFAULT_TILE, overlap: int = DEFAULT_OVERLAP,
            directory: Path | None = None, device_name: str | None = None):
    """把 PIL 图像放大 `scale` 倍；返回 (PIL 图像, 度量 dict)。"""
    import numpy as np
    import torch

    if int(scale) not in WEIGHTS:
        raise ToolFailure("INVALID_PARAMS", f"不支持的放大倍数：{scale}")
    scale = int(scale)
    width, height = image.size
    out_width, out_height = width * scale, height * scale
    if out_width > schema.MAX_OUTPUT_SIDE or out_height > schema.MAX_OUTPUT_SIDE \
            or out_width * out_height > MAX_OUTPUT_PIXELS:
        raise ToolFailure(
            "INVALID_PARAMS",
            f"输出 {out_width}x{out_height} 超出 {schema.MAX_OUTPUT_SIDE} 边长 / "
            f"{MAX_OUTPUT_PIXELS} 像素预算",
        )
    model, target = load_model(scale, directory, device_name)
    source = image.convert("RGB")
    array = np.asarray(source, dtype="float32") / 255.0
    tensor = torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0).to(target)
    started = time.monotonic()
    try:
        with torch.no_grad():
            output, tiles = _upscale_tensor(model, tensor, scale, tile, overlap)
        data = output.clamp(0, 1).squeeze(0).permute(1, 2, 0).cpu().numpy()
    except (MemoryError, RuntimeError) as error:
        if "out of memory" in str(error).lower() or isinstance(error, MemoryError):
            raise ToolFailure("RESOURCE_BUSY", f"推理内存不足，已中止：{error}") from error
        raise ToolFailure("IO_ERROR", f"推理失败：{type(error).__name__}: {error}") from error
    finally:
        if target == "mps" and hasattr(torch, "mps"):
            torch.mps.empty_cache()
    from PIL import Image

    result = Image.fromarray((data * 255.0).round().astype("uint8"))
    metrics = {
        "scale": scale,
        "device": target,
        "tile": tile,
        "overlap": overlap,
        "tiles": tiles,
        "seconds": round(time.monotonic() - started, 2),
        "model": WEIGHTS[scale]["id"],
        "weights_sha256": WEIGHTS[scale]["sha256"],
        "input": [width, height],
        "output": [out_width, out_height],
    }
    return result, metrics


def execute(ctx: ToolContext, artifact: ImageArtifact, params: Mapping[str, Any]) -> ToolResult:
    """注册表 handler：校验权重 → 单并发推理 → 无损 PNG 中间产物。"""
    scale = int(params["scale"])
    ok, reason = available(scale)
    if not ok:
        raise ToolFailure("MODEL_UNAVAILABLE", reason or "超分不可用")
    if not _LOCK.acquire(blocking=False):
        raise ToolFailure("RESOURCE_BUSY", "已有超分任务在执行（单并发）")
    try:
        ctx.check()
        image, icc = load_image(ctx.resolve(artifact.relative_path))
        result, metrics = upscale(image, scale)
        ctx.check()
        out = write_output(ctx, result, fmt="png", icc_profile=icc)
        return ToolResult(status="SUCCEEDED", artifact=out, metrics=metrics)
    finally:
        _LOCK.release()
