"""拼图切分：把多图拼接素材切成独立图片，经人工核对后入库为新素材。

设计约束：
- 只读原图，永不覆盖或移动原图；
- 预览产物写在 `root/splits/<plan_id>/`，不进入 `images/`、不改 `crawler_assets`；
- 只有显式 `confirm_reviewed=true` 的提交才会把选中的切图复制到 `images/` 并登记 `crawler_assets`；
- 新素材使用自身文件 sha256 作为素材身份，保留切图来源（原图 sha / 切图框 / plan 编号）；
- 相同 sha 的图片已存在时直接复用，不重复入库；提交受生产锁保护，避免与采集/打标/发布并发写入。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from nail_media.common.production_lock import production_lock
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    canonical_json,
    connect,
    require_sha,
    utc_now,
    write_tx,
)
from nail_media.service.editing.executor import resolve_source_asset
from nail_media.tool.media.image_processing import inspect_image

MAX_GRID_SIDE = 6
MAX_TILES = 25
MIN_TILE_SIDE = 64
MAX_TILE_PIXELS = 16_000_000
PLAN_TTL_SECONDS = 24 * 3600
PLAN_RE = re.compile(r"^[0-9a-f]{32}$")
GAP_STD_THRESHOLD = 2.5
TRIM_DIFF_THRESHOLD = 18


def _analysis_array(image: Image.Image) -> tuple[np.ndarray, float, float]:
    """返回用于检测的 RGB 数组与 x/y 缩放比例（大图先缩小以控制耗时）。"""
    rgb = ImageOps.exif_transpose(image).convert("RGB")
    width, height = rgb.size
    scale_x = scale_y = 1.0
    if max(width, height) > 1200:
        ratio = 1200 / max(width, height)
        small = rgb.resize((max(1, round(width * ratio)), max(1, round(height * ratio))), Image.BILINEAR)
        scale_x = width / small.width
        scale_y = height / small.height
        rgb = small
    return np.asarray(rgb, dtype=np.float32), scale_x, scale_y


def _gap_mask(lines: np.ndarray, *, axis: int) -> np.ndarray:
    """逐行/逐列判断是否为浅色白边/间隔（axis=0 横线，axis=1 竖线）。

    真实照片里也会出现整行纯色背景（桌面/墙面/黑色字幕条），仅凭低方差会误切单张照片；
    因此自动模式只把“接近白色且整行均匀”的线当作拼图分隔带，其它情况交给手动行列。
    """
    data = lines if axis == 0 else np.transpose(lines, (1, 0, 2))
    # data: N x M x 3；整条线在 M 方向近似同色 => 低标准差
    spread = data.std(axis=1).mean(axis=1)
    median = np.median(data, axis=1)                 # N x 3
    near_white = (median.min(axis=1) >= 225) & ((median.max(axis=1) - median.min(axis=1)) <= 20)
    return (spread < GAP_STD_THRESHOLD) & near_white


def _content_runs(flags: np.ndarray, *, min_gap: int, min_size: int) -> list[tuple[int, int]]:
    """把布尔数组里连续 True 的段合并/过滤成内容区间 [start, end)。"""
    values = list(bool(v) for v in flags)
    n = len(values)
    # 先抹掉比 min_gap 短的空隙（噪声），避免把一张图切成碎片
    i = 0
    while i < n:
        if not values[i]:
            j = i
            while j < n and not values[j]:
                j += 1
            if j - i < min_gap and i > 0 and j < n:
                for k in range(i, j):
                    values[k] = True
            i = j
        else:
            i += 1
    runs: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if values[i]:
            j = i
            while j < n and values[j]:
                j += 1
            if j - i >= min_size:
                runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def detect_grid_boxes(image: Image.Image) -> tuple[int, int, list[tuple[int, int, int, int]]] | None:
    """检测拼接分隔带并返回 (rows, cols, boxes)；检测不到有效网格返回 None。"""
    data, scale_x, scale_y = _analysis_array(image)
    height, width = data.shape[:2]
    min_gap_y = max(2, int(round(height * 0.004)))
    min_gap_x = max(2, int(round(width * 0.004)))
    min_size_y = max(16, int(round(height * 0.12)))
    min_size_x = max(16, int(round(width * 0.12)))
    row_gaps = _gap_mask(data, axis=0)          # length height
    col_gaps = _gap_mask(data, axis=1)          # length width
    rows = _content_runs(~row_gaps, min_gap=min_gap_y, min_size=min_size_y)
    cols = _content_runs(~col_gaps, min_gap=min_gap_x, min_size=min_size_x)
    if not rows and not cols:
        return None
    if not rows:
        rows = [(0, height)]
    if not cols:
        cols = [(0, width)]
    if len(rows) < 2 and len(cols) < 2:
        return None
    if len(rows) > MAX_GRID_SIDE or len(cols) > MAX_GRID_SIDE:
        raise EditingInvalid("自动识别到的网格过大，请改用手动指定行列")
    if len(rows) * len(cols) > MAX_TILES:
        raise EditingInvalid(f"切图数量超过上限 {MAX_TILES} 张，请减少行列数")
    boxes: list[tuple[int, int, int, int]] = []
    for y0, y1 in rows:
        for x0, x1 in cols:
            left, top = round(x0 * scale_x), round(y0 * scale_y)
            right, bottom = round(x1 * scale_x), round(y1 * scale_y)
            boxes.append((left, top, max(1, right - left), max(1, bottom - top)))
    return len(rows), len(cols), boxes


def trim_background(image: Image.Image) -> Image.Image:
    """裁掉切图边缘近纯色背景（白边/分隔残留）；不会裁掉主体，也不放大。"""
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    height, width = rgb.shape[:2]
    corners = np.array([rgb[0, 0], rgb[0, width - 1], rgb[height - 1, 0], rgb[height - 1, width - 1]])
    background = np.median(corners, axis=0)
    close = np.max(np.abs(rgb - background), axis=2) <= TRIM_DIFF_THRESHOLD
    row_bg = close.mean(axis=1) >= 0.98
    col_bg = close.mean(axis=0) >= 0.98
    max_trim_y = max(0, int(height * 0.2))
    max_trim_x = max(0, int(width * 0.2))

    def run_from_edge(flags) -> int:
        count = 0
        for flag in flags:
            if not flag:
                break
            count += 1
        return count

    top = min(run_from_edge(row_bg), max_trim_y)
    bottom = min(run_from_edge(row_bg[::-1]), max_trim_y)
    left = min(run_from_edge(col_bg), max_trim_x)
    right = min(run_from_edge(col_bg[::-1]), max_trim_x)
    if top + bottom >= height - MIN_TILE_SIDE or left + right >= width - MIN_TILE_SIDE:
        return image
    if top == 0 and bottom == 0 and left == 0 and right == 0:
        return image
    return image.crop((left, top, width - right, height - bottom))


def _grid_boxes(width: int, height: int, rows: int, cols: int) -> list[tuple[int, int, int, int]]:
    if not (isinstance(rows, int) and not isinstance(rows, bool) and 1 <= rows <= MAX_GRID_SIDE):
        raise EditingInvalid(f"rows 必须在 1..{MAX_GRID_SIDE}")
    if not (isinstance(cols, int) and not isinstance(cols, bool) and 1 <= cols <= MAX_GRID_SIDE):
        raise EditingInvalid(f"cols 必须在 1..{MAX_GRID_SIDE}")
    if rows * cols > MAX_TILES:
        raise EditingInvalid(f"切图数量超过上限 {MAX_TILES} 张，请减少行列数")
    if rows * cols < 2:
        raise EditingInvalid("至少需要切成 2 张图片")
    ys = [round(index * height / rows) for index in range(rows + 1)]
    xs = [round(index * width / cols) for index in range(cols + 1)]
    boxes = []
    for r in range(rows):
        for c in range(cols):
            x0, x1 = xs[c], xs[c + 1]
            y0, y1 = ys[r], ys[r + 1]
            boxes.append((x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
    return boxes


class CollageSplitService:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.splits_dir = self.root / "splits"
        self.images_dir = self.root / "images"
        self.db_path = self.root / "catalog.sqlite3"

    # --- 预览 ---------------------------------------------------------------
    def _cleanup_old_plans(self) -> None:
        if not self.splits_dir.is_dir():
            return
        cutoff = time.time() - PLAN_TTL_SECONDS
        for child in self.splits_dir.iterdir():
            if not child.is_dir() or not PLAN_RE.fullmatch(child.name):
                continue
            try:
                if child.stat().st_mtime < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
            except OSError:
                continue

    def _plan_dir(self, plan_id: str) -> Path:
        if not isinstance(plan_id, str) or not PLAN_RE.fullmatch(plan_id):
            raise EditingInvalid("plan_id 不合法")
        directory = self.splits_dir / plan_id
        if directory.is_symlink() or not directory.is_dir():
            raise EditingNotFound("切图预览不存在或已过期")
        resolved = directory.resolve()
        if not resolved.is_relative_to(self.splits_dir.resolve()):
            raise EditingInvalid("切图预览路径不合法")
        return resolved

    def _read_plan(self, plan_id: str) -> dict[str, Any]:
        directory = self._plan_dir(plan_id)
        path = directory / "plan.json"
        if not path.is_file():
            raise EditingNotFound("切图预览不存在或已过期")
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise EditingConflict("切图预览记录损坏，请重新生成") from error
        if not isinstance(plan, dict):
            raise EditingConflict("切图预览记录损坏，请重新生成")
        return plan

    def _load_source(self, source_sha: str) -> tuple[Path, Image.Image]:
        require_sha(source_sha, "source_sha")
        try:
            relative, path = resolve_source_asset(self.root, source_sha)
        except EditingNotFound:
            raise
        if not path.is_file() or path.is_symlink():
            raise EditingNotFound("原图文件缺失")
        try:
            with Image.open(path) as raw:
                raw.load()
                image = ImageOps.exif_transpose(raw).copy()
        except Exception as error:  # noqa: BLE001 - 解码失败是可理解的素材错误
            raise EditingInvalid(f"原图无法解码：{type(error).__name__}") from error
        from nail_media.tool.media.editing.common import image_sha

        if image_sha(path) != source_sha:
            raise EditingConflict("原图文件与登记 SHA 不一致，无法切图")
        return path, image

    def preview(self, source_sha: str, *, mode: str = "auto",
                rows: int | None = None, cols: int | None = None,
                trim: bool = True) -> dict[str, Any]:
        self._cleanup_old_plans()
        source_path, image = self._load_source(source_sha)
        if mode not in ("auto", "grid"):
            raise EditingInvalid("mode 只能是 auto 或 grid")
        if mode == "auto":
            detected = detect_grid_boxes(image)
            if detected is None:
                raise EditingInvalid("未自动检测到拼图分隔间隙，请改用手动指定行列")
            grid_rows, grid_cols, boxes = detected
        else:
            if rows is None or cols is None:
                raise EditingInvalid("手动切图必须提供 rows 与 cols")
            grid_rows, grid_cols = int(rows), int(cols)
            boxes = _grid_boxes(image.width, image.height, grid_rows, grid_cols)
        if len(boxes) > MAX_TILES:
            raise EditingInvalid(f"切图数量超过上限 {MAX_TILES} 张")

        plan_id = uuid.uuid4().hex
        directory = self.splits_dir / plan_id
        directory.mkdir(parents=True, exist_ok=False)
        icc = image.info.get("icc_profile") or None
        tiles: list[dict[str, Any]] = []
        warnings: list[str] = []
        for index, (x, y, width, height) in enumerate(boxes):
            crop = image.crop((x, y, x + width, y + height))
            if trim:
                crop = trim_background(crop)
            if crop.width < MIN_TILE_SIDE or crop.height < MIN_TILE_SIDE:
                shutil.rmtree(directory, ignore_errors=True)
                raise EditingInvalid(
                    f"第 {index + 1} 张切图尺寸 {crop.width}×{crop.height} 过小（单边至少 {MIN_TILE_SIDE} 像素）")
            if crop.width * crop.height > MAX_TILE_PIXELS:
                shutil.rmtree(directory, ignore_errors=True)
                raise EditingInvalid(f"第 {index + 1} 张切图超出像素上限")
            target = directory / f"tile-{index}.png"
            save_kwargs: dict[str, Any] = {}
            if icc:
                save_kwargs["icc_profile"] = icc
            crop.save(target, format="PNG", **save_kwargs)
            from nail_media.tool.media.editing.common import image_sha

            digest = image_sha(target)
            tiles.append({
                "index": index,
                "box": [x, y, width, height],
                "width": crop.width,
                "height": crop.height,
                "sha256": digest,
                "file": target.name,
            })
        plan = {
            "plan_id": plan_id,
            "source_sha": source_sha,
            "mode": mode,
            "rows": grid_rows,
            "cols": grid_cols,
            "trim": bool(trim),
            "created_at": utc_now(),
            "tiles": tiles,
        }
        tmp = directory / "plan.json.tmp"
        tmp.write_text(canonical_json(plan), encoding="utf-8")
        os.replace(tmp, directory / "plan.json")
        return {
            "plan_id": plan_id,
            "source_sha": source_sha,
            "mode": mode,
            "rows": grid_rows,
            "cols": grid_cols,
            "tile_count": len(tiles),
            "trim": bool(trim),
            "warnings": warnings,
            "tiles": [{
                "index": tile["index"],
                "width": tile["width"],
                "height": tile["height"],
                "image_url": f"/api/editing/splits/{plan_id}/tiles/{tile['index']}/image",
            } for tile in tiles],
        }

    # --- 读取预览图 ---------------------------------------------------------
    def tile_path(self, plan_id: str, index: int) -> Path:
        plan = self._read_plan(plan_id)
        tiles = plan.get("tiles") or []
        if not isinstance(index, int) or index < 0 or index >= len(tiles):
            raise EditingNotFound("切图不存在")
        directory = self._plan_dir(plan_id)
        name = str(tiles[index].get("file") or "")
        if not re.fullmatch(r"tile-\d+\.png", name):
            raise EditingConflict("切图预览记录损坏，请重新生成")
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise EditingNotFound("切图预览文件缺失，请重新生成")
        resolved = path.resolve()
        if not resolved.is_relative_to(directory):
            raise EditingInvalid("切图预览路径不合法")
        return resolved

    # --- 核对确认后入库 -----------------------------------------------------
    def commit(self, plan_id: str, *, source_sha: str, tile_indexes: list[int],
               confirm_reviewed: bool) -> dict[str, Any]:
        if confirm_reviewed is not True:
            raise EditingInvalid("请先核对切图并勾选确认后再入库")
        plan = self._read_plan(plan_id)
        if plan.get("source_sha") != source_sha:
            raise EditingInvalid("plan_id 不属于该原图")
        require_sha(source_sha, "source_sha")
        tiles = plan.get("tiles") or []
        if not isinstance(tile_indexes, list) or not tile_indexes:
            raise EditingInvalid("请至少选择一张切图")
        if any(not isinstance(i, int) or isinstance(i, bool) for i in tile_indexes):
            raise EditingInvalid("切图序号必须是整数")
        indexes = sorted(set(tile_indexes))
        if len(indexes) != len(tile_indexes):
            raise EditingInvalid("切图序号不能重复")
        if any(i < 0 or i >= len(tiles) for i in indexes):
            raise EditingInvalid("切图序号越界")
        if len(indexes) > MAX_TILES:
            raise EditingInvalid(f"最多一次入库 {MAX_TILES} 张切图")

        source_path, _ = self._load_source(source_sha)
        from nail_media.tool.media.editing.common import image_sha

        if image_sha(source_path) != source_sha:
            raise EditingConflict("原图已变化，请重新生成切图预览")

        results: list[dict[str, Any]] = []
        created_files: list[Path] = []
        try:
            with production_lock(self.root):
                with connect(self.db_path) as db:
                    with write_tx(db):
                        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='crawler_assets'").fetchone() is None:
                            raise EditingNotFound("素材库尚未初始化")
                        for index in indexes:
                            tile = tiles[index]
                            directory = self._plan_dir(plan_id)
                            tile_file = directory / str(tile.get("file") or "")
                            if tile_file.is_symlink() or not tile_file.is_file():
                                raise EditingConflict("切图预览已失效，请重新生成")
                            if image_sha(tile_file) != tile.get("sha256"):
                                raise EditingConflict("切图预览文件已变化，请重新生成")
                            info = inspect_image(tile_file, min_side=MIN_TILE_SIDE)
                            digest = info["sha256"]
                            existing = db.execute(
                                "SELECT 1 FROM crawler_assets WHERE sha256=?", (digest,)).fetchone()
                            if existing is not None:
                                results.append({
                                    "tile_index": index,
                                    "image_sha": digest,
                                    "width": info["width"],
                                    "height": info["height"],
                                    "created": False,
                                    "already_exists": True,
                                    "image_url": f"/api/images/{digest}",
                                })
                                continue
                            self.images_dir.mkdir(parents=True, exist_ok=True)
                            target = self.images_dir / f"{digest}.png"
                            if not target.exists():
                                temp = target.with_name(f".tmp-{uuid.uuid4().hex}.png")
                                try:
                                    shutil.copyfile(tile_file, temp)
                                    if image_sha(temp) != digest:
                                        raise EditingConflict("切图写出校验失败")
                                    os.replace(temp, target)
                                finally:
                                    temp.unlink(missing_ok=True)
                                created_files.append(target)
                            payload = {
                                "sha256": digest,
                                "phash": info["phash"],
                                "width": info["width"],
                                "height": info["height"],
                                "path": str(target),
                                "source": "collage_split",
                                "split_source_sha": source_sha,
                                "split_plan_id": plan_id,
                                "split_tile_index": index,
                                "split_box": tile.get("box"),
                            }
                            db.execute(
                                "INSERT INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                                (digest, info["phash"], json.dumps(payload, ensure_ascii=False)))
                            results.append({
                                "tile_index": index,
                                "image_sha": digest,
                                "width": info["width"],
                                "height": info["height"],
                                "created": True,
                                "already_exists": False,
                                "image_url": f"/api/images/{digest}",
                            })
        except BlockingIOError as error:
            for path in created_files:
                path.unlink(missing_ok=True)
            raise EditingConflict("生产任务正在运行，请稍后重试切图入库") from error
        except BaseException:
            for path in created_files:
                path.unlink(missing_ok=True)
            raise
        created = sum(1 for item in results if item["created"])
        return {
            "plan_id": plan_id,
            "source_sha": source_sha,
            "created_count": created,
            "existing_count": len(results) - created,
            "assets": results,
        }
