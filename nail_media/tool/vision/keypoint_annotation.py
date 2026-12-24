"""关键点标注：规范载体（read/write JSONL）+ 评测 + 训练集导出。

标注单位：一个指甲的三个点（甲根 cuticle / 微笑线 smile / 前缘 tip），
坐标为**原始图像像素**，保存时同时记录图像尺寸，方便换算与校验。

用途：
1. 训练专用关键点模型（导出裁剪图 + 归一化坐标，见 `export_training`）；
2. 评测当前 `keypoints.py` 的检出精度（`score`），这是"能否减少人工复核"的唯一量化依据。

约束：不读写业务表，不修改标签，纯粹围绕 `evaluation/keypoint-annotations.jsonl`。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from nail_media.tool.vision import geometry

ANNOTATION_VERSION = 1
REQUIRED_POINTS = ("cuticle", "smile", "tip")


class AnnotationError(ValueError):
    """标注内容不合法（点缺失、越界、次序错乱）。"""


@dataclass(frozen=True)
class Annotation:
    image_sha: str
    image_size: tuple
    cuticle: tuple
    smile: tuple
    tip: tuple
    annotator: str = ""
    note: str = ""

    def points(self):
        return {"cuticle": self.cuticle, "smile": self.smile, "tip": self.tip}

    def as_record(self):
        return {"version": ANNOTATION_VERSION, "image_sha": self.image_sha,
                "image_size": list(self.image_size),
                "cuticle": list(self.cuticle), "smile": list(self.smile), "tip": list(self.tip),
                "annotator": self.annotator, "note": self.note}


def _point(value, size, name):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise AnnotationError(f"{name} 必须是 [x, y]")
    x, y = float(value[0]), float(value[1])
    if not (0 <= x <= size[0] and 0 <= y <= size[1]):
        raise AnnotationError(f"{name} 越界：{x},{y} 不在 {size} 内")
    return x, y


def parse(record) -> Annotation:
    """把一条 JSON 记录变成 Annotation，并做几何自检。"""
    sha = str(record.get("image_sha") or "")
    if len(sha) != 64:
        raise AnnotationError("image_sha 必须是 64 位")
    size = record.get("image_size")
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise AnnotationError("缺少 image_size")
    size = (float(size[0]), float(size[1]))
    points = {name: _point(record.get(name), size, name) for name in REQUIRED_POINTS}

    # 三点必须沿甲轴有序：cuticle → smile → tip，且不能塌成一个点
    ratio, status = geometry.free_edge_ratio(points["cuticle"], points["smile"], points["tip"],
                                            image_size=size)
    if ratio is None and status not in ("NAIL_TOO_SMALL",):
        raise AnnotationError(f"关键点几何不成立：{status}")
    along = (points["tip"][0] - points["cuticle"][0]) ** 2 + (points["tip"][1] - points["cuticle"][1]) ** 2
    if along < 4.0:
        raise AnnotationError("甲根与前缘几乎重合")
    return Annotation(image_sha=sha, image_size=size, annotator=str(record.get("annotator") or ""),
                      note=str(record.get("note") or ""), **points)


def load(path):
    """读标注文件；同一素材重复标注时以最后一条为准（便于修正）。"""
    annotations = {}
    path = Path(path)
    if not path.is_file():
        return annotations
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            annotation = parse(json.loads(line))
        except (json.JSONDecodeError, AnnotationError) as exc:
            raise AnnotationError(f"第 {number} 行：{exc}") from exc
        annotations[annotation.image_sha] = annotation
    return annotations


def dump(path, annotations):
    """覆盖写出（按 sha 排序，便于 diff 与复核）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(item.as_record(), ensure_ascii=False)
             for _, item in sorted(annotations.items())]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _distance(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def score(annotations, predict, *, size_key="image_size"):
    """用标注评测预测器；`predict(annotation) -> keypoints|None`。

    返回逐点平均像素误差、比例误差、以及"档位是否一致"，这些都相对于**标注真值**。
    """
    rows, failures = [], []
    for sha, annotation in sorted(annotations.items()):
        predicted = predict(annotation)
        if not predicted or predicted.get("smile") is None:
            failures.append(sha)
            continue
        truth_ratio, _ = geometry.free_edge_ratio(annotation.cuticle, annotation.smile, annotation.tip,
                                                  image_size=annotation.image_size)
        pred_ratio, status = geometry.free_edge_ratio(predicted["cuticle"], predicted["smile"],
                                                      predicted["tip"], image_size=annotation.image_size)
        diagonal = (annotation.image_size[0] ** 2 + annotation.image_size[1] ** 2) ** 0.5
        rows.append({
            "image_sha": sha,
            "errors_px": {name: round(_distance(annotation.points()[name], predicted[name]), 2)
                          for name in REQUIRED_POINTS},
            "error_ratio_diag": round(_distance(annotation.points()["tip"], predicted["tip"]) / diagonal, 4),
            "truth_ratio": truth_ratio, "pred_ratio": pred_ratio,
            "length_match": (geometry.expected_length(truth_ratio) == geometry.expected_length(pred_ratio))
                            if pred_ratio is not None else False,
            "status": status,
        })
    errors = [max(row["errors_px"].values()) for row in rows]
    matched = sum(1 for row in rows if row["length_match"])
    return {
        "annotated": len(annotations),
        "scored": len(rows),
        "failed": len(failures),
        "failed_shas": failures,
        "mean_max_point_error_px": round(sum(errors) / len(errors), 2) if errors else None,
        "p90_max_point_error_px": round(sorted(errors)[int(len(errors) * 0.9)], 2) if errors else None,
        "length_match_rate": round(matched / len(rows), 4) if rows else None,
        "rows": rows,
    }


def export_training(annotations, images_dir, out_path, *, pad=0.15):
    """导出训练用裁剪：`{sha, box, points_normalized}`，点坐标按裁剪框归一化到 0..1。"""
    images_dir = Path(images_dir)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for sha, annotation in sorted(annotations.items()):
        image = images_dir / f"{sha}.jpg"
        if not image.is_file():
            continue
        xs = [annotation.cuticle[0], annotation.smile[0], annotation.tip[0]]
        ys = [annotation.cuticle[1], annotation.smile[1], annotation.tip[1]]
        span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
        # 三点共线时其中一轴跨度为 0，按较大跨度统一留边，避免裁出 0 高度的框
        margin = max(max(span_x, span_y) * pad, 8.0)
        pad_x = pad_y = margin
        box = (max(0.0, min(xs) - pad_x), max(0.0, min(ys) - pad_y),
               min(annotation.image_size[0], max(xs) + pad_x),
               min(annotation.image_size[1], max(ys) + pad_y))
        width, height = box[2] - box[0], box[3] - box[1]
        if width < 8 or height < 8:
            continue
        lines.append(json.dumps({
            "image_sha": sha,
            "image": str(image),
            "box": [round(value, 2) for value in box],
            "points": {name: [round((point[0] - box[0]) / width, 5), round((point[1] - box[1]) / height, 5)]
                       for name, point in annotation.points().items()},
        }, ensure_ascii=False))
    out_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return len(lines)

def _cli(argv=None):
    import argparse

    from nail_media.tool.vision import keypoints

    parser = argparse.ArgumentParser(description="关键点标注评测/导出")
    parser.add_argument("command", choices=("score", "export"))
    parser.add_argument("--annotations", default="evaluation/keypoint-annotations.jsonl")
    parser.add_argument("--images", default="runtime/media-library/images")
    parser.add_argument("--out", default="evaluation/keypoint-training.jsonl")
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)

    annotations = load(args.annotations)
    if not annotations:
        print(json.dumps({"annotated": 0, "hint": "先按 shape-length-standard.md §7 标注后再评测"},
                         ensure_ascii=False))
        return 0
    if args.command == "export":
        count = export_training(annotations, args.images, args.out)
        print(json.dumps({"exported": count, "out": args.out}, ensure_ascii=False))
        return 0

    def predict(annotation):
        path = Path(args.images) / f"{annotation.image_sha}.jpg"
        points, _ = keypoints.detect(path)
        return points

    report = score(annotations, predict)
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {key: value for key, value in report.items() if key not in ("rows", "failed_shas")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
