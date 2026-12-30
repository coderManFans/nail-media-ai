"""前景分割 adapter（EDIT2-BR-005）：本地 rembg 探测、alpha mask 输出。

- 必须显式安装 rembg 且显式准备本地权重（NAIL_MEDIA_REMBG_MODEL_PATH 或 ~/.u2net/u2net.onnx）；
- 禁止运行时自动下载权重；缺失时 available() 返回 False 与原因；
- 测试可注入 adapter（name 与 predict(image) -> {"mask","confidence"}）。
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any

DEFAULT_MODEL_FILENAME = "u2net.onnx"


class SegmentationUnavailable(RuntimeError):
    pass


def model_path() -> Path | None:
    configured = os.environ.get("NAIL_MEDIA_REMBG_MODEL_PATH")
    if configured:
        return Path(configured)
    home = Path(os.environ.get("U2NET_HOME", str(Path.home() / ".u2net")))
    return home / DEFAULT_MODEL_FILENAME


def available() -> tuple[bool, str | None]:
    try:
        spec = importlib.util.find_spec("rembg")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return False, "缺少依赖 rembg（pip install '.[editing-ai]'）"
    path = model_path()
    if path is None or not path.is_file():
        return False, ("缺少本地 rembg 权重（请显式预下载并在 NAIL_MEDIA_REMBG_MODEL_PATH 或 "
                       "~/.u2net/u2net.onnx 指定，禁止运行时自动下载）")
    return True, None


class RembgAdapter:
    name = "rembg"

    def __init__(self) -> None:
        ok, reason = available()
        if not ok:
            raise SegmentationUnavailable(reason or "rembg 不可用")
        path = model_path()
        assert path is not None
        # rembg 只从 U2NET_HOME 查找权重；显式指向已校验的本地权重目录，避免运行期下载。
        os.environ["U2NET_HOME"] = str(path.parent)
        self._model_name = path.name[:-len(".onnx")] if path.name.endswith(".onnx") else "u2net"
        self._session = None

    def predict(self, image) -> dict[str, Any]:
        import numpy as np
        from rembg import new_session, remove

        if self._session is None:
            self._session = new_session(self._model_name)
        mask = remove(image, session=self._session, only_mask=True)
        array = np.asarray(mask.convert("L"), dtype=np.float32) / 255.0
        # 置信度：接近 0/1 的二值像素占比越高越可信。
        confidence = float(np.mean((array < 0.05) | (array > 0.95)))
        return {"mask": array, "confidence": confidence}


def predict_alpha(image, *, adapter: Any = None) -> dict[str, Any]:
    if adapter is None:
        ok, reason = available()
        if not ok:
            raise SegmentationUnavailable(reason or "rembg 不可用")
        adapter = RembgAdapter()
    try:
        raw = adapter.predict(image)
    except SegmentationUnavailable:
        raise
    except Exception as error:  # noqa: BLE001 - fail-closed
        raise SegmentationUnavailable(f"前景分割失败：{type(error).__name__}: {error}") from error
    if not isinstance(raw, dict) or raw.get("mask") is None:
        raise SegmentationUnavailable("前景分割未返回 mask")
    return {"mask": raw["mask"], "confidence": float(raw.get("confidence", 0.0)),
            "adapter": str(getattr(adapter, "name", "custom"))}
