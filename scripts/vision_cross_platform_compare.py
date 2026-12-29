#!/usr/bin/env python3
"""跨平台视觉对照测试（TAG-BR-008 / DEPLOY-BR-007）。

用同一批真实图片对比：
- 宿主机 macOS：Apple Vision（OCR + 人脸）
- Docker Linux 容器：RapidOCR（OCR）+ OpenCV YuNet（人脸）

用法（宿主机，需项目 .venv，含 pyobjc Vision 与 PIL）：
    .venv/bin/python scripts/vision_cross_platform_compare.py \
        --library runtime/media-library --json-out /tmp/vision-compare.json

只读宿主机素材库（不修改任何数据）；把抽样图片复制到 api 容器的 /tmp/vision-compare 临时目录，
在容器内用默认 Linux Provider 推理后回传结果。缺图/缺 provider 时明确失败，不伪造通过。
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen2.5vl:7b"
VERSION = "v2"
MARKER = "<<<VISION-RESULT>>>"

CONTAINER_SNIPPET = r"""
import json
from nail_media.tool.vision import ocr, face
manifest = json.load(open('/tmp/vision-compare/manifest.json', encoding='utf-8'))
out = {"ocr_provider": ocr.provider(), "face_provider": face.provider(), "images": {}}
for item in manifest["images"]:
    path = item["path"]
    out["images"][item["name"]] = {
        "ocr": ocr.recognize(path),
        "face": face.detect(path),
    }
print("%s" + json.dumps(out, ensure_ascii=False))
""" % MARKER


def _key(value: str) -> str:
    return re.sub(r"[\s\u3000·、,，。.!！?？:：;；\-_/\\()（）\[\]【】\"'“”‘’]+", "", str(value or "")).lower()


def _compose(args: list[str], *, input_data: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", "--profile", "demo", *args],
        cwd=ROOT, capture_output=True, text=True, input=input_data, timeout=900,
    )


def _api_container() -> str:
    result = _compose(["ps", "-q", "api"])
    container = result.stdout.strip().splitlines()
    if result.returncode != 0 or not container:
        raise RuntimeError("api 容器未运行：先执行 docker compose --profile demo up -d --build")
    return container[0]


def collect_samples(library: Path, *, max_ocr: int, max_face: int, max_plain: int) -> dict:
    """从素材库挑真实样本：有文字的图、有人脸的图、无人脸的对照图。"""
    db_path = library / "catalog.sqlite3"
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        assets = {}
        for sha, raw in db.execute("SELECT sha256, payload FROM crawler_assets"):
            try:
                assets[sha] = Path(json.loads(raw)["path"]).name
            except (ValueError, TypeError, KeyError):
                continue
        rows = db.execute(
            "SELECT image_sha, payload FROM image_tags WHERE model=? AND version=? "
            "ORDER BY image_sha", (MODEL, VERSION)).fetchall()
    ocr, face, plain = [], [], []
    for sha, raw in rows:
        name = assets.get(sha)
        if not name:
            continue
        image = library / "images" / name
        if not image.is_file():
            continue
        try:
            payload = json.loads(raw or "{}")
        except (ValueError, TypeError):
            continue
        has_text = (payload.get("text_source") == "vision" and str(payload.get("text") or "").strip())
        has_face = payload.get("has_face") is True
        if has_text and len(ocr) < max_ocr:
            ocr.append(str(image))
        elif has_face and len(face) < max_face:
            face.append(str(image))
        elif not has_face and not has_text and len(plain) < max_plain:
            plain.append(str(image))
    return {"ocr": ocr, "face": face, "plain": plain}


def host_results(paths: list[str]) -> dict:
    """宿主机 macOS Apple Vision 结果（强制 provider=vision）。"""
    os.environ["NAIL_MEDIA_OCR_PROVIDER"] = "vision"
    os.environ["NAIL_MEDIA_FACE_PROVIDER"] = "vision"
    from nail_media.tool.vision import face, ocr
    if ocr.provider() != "vision" or face.provider() != "vision":
        raise RuntimeError(f"宿主机 Vision 不可用：ocr={ocr.provider()} face={face.provider()}")
    out = {"ocr_provider": ocr.provider(), "face_provider": face.provider(), "images": {}}
    for path in paths:
        out["images"][path] = {"ocr": ocr.recognize(path), "face": face.detect(path)}
    return out


def container_results(paths: list[str], container: str) -> dict:
    """复制样本到 api 容器并用 Linux Provider（RapidOCR / OpenCV YuNet）推理。"""
    staging = Path(tempfile.mkdtemp(prefix="vision-compare-"))
    try:
        local_dir = staging / "images"
        local_dir.mkdir()
        manifest = {"images": []}
        for index, path in enumerate(paths):
            target = local_dir / f"{index:03d}{Path(path).suffix.lower()}"
            shutil.copy2(path, target)
            manifest["images"].append({
                "name": path,
                "path": f"/tmp/vision-compare/images/{target.name}",
            })
        (staging / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        _compose(["exec", "-T", "api", "rm", "-rf", "/tmp/vision-compare"])
        copied = subprocess.run(["docker", "cp", str(staging), f"{container}:/tmp/vision-compare"],
                                capture_output=True, text=True, timeout=300)
        if copied.returncode != 0:
            raise RuntimeError(f"复制样本到容器失败：{copied.stderr.strip()}")
        # 容器内目录结构：/tmp/vision-compare/{images,manifest.json}
        run = _compose(["exec", "-T", "api", "python", "-c", CONTAINER_SNIPPET])
        if run.returncode != 0:
            raise RuntimeError(f"容器内视觉推理失败：{run.stderr.strip()[-500:]}")
        line = next((l for l in run.stdout.splitlines() if l.startswith(MARKER)), "")
        if not line:
            raise RuntimeError(f"容器未返回结果：{run.stdout[-300:]}\n{run.stderr[-300:]}")
        payload = json.loads(line[len(MARKER):])
        # 映射回宿主机路径
        mapping = {item["path"]: item["name"] for item in manifest["images"]}
        images = {}
        for key, value in payload.get("images", {}).items():
            images[mapping.get(key, key)] = value
        return {"ocr_provider": payload.get("ocr_provider"),
                "face_provider": payload.get("face_provider"), "images": images}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        _compose(["exec", "-T", "api", "rm", "-rf", "/tmp/vision-compare"])


def compare(samples: dict, host: dict, cont: dict) -> dict:
    report = {
        "host": {"ocr": host["ocr_provider"], "face": host["face_provider"]},
        "container": {"ocr": cont["ocr_provider"], "face": cont["face_provider"]},
        "ocr": {"total": 0, "nonempty": 0, "exact": 0, "ratios": [], "samples": []},
        "face": {"total": 0, "detected": 0, "recall": None, "samples": []},
        "plain": {"total": 0, "false_positives": 0, "false_positive_rate": None, "samples": []},
    }
    for path in samples["ocr"]:
        h = host["images"].get(path, {})
        c = cont["images"].get(path, {})
        h_text = str((h.get("ocr") or {}).get("text") or "")
        c_text = str((c.get("ocr") or {}).get("text") or "")
        h_key, c_key = _key(h_text), _key(c_text)
        ratio = round(difflib.SequenceMatcher(None, h_key, c_key).ratio(), 3)
        report["ocr"]["total"] += 1
        if c_text.strip():
            report["ocr"]["nonempty"] += 1
        if h_key and h_key == c_key:
            report["ocr"]["exact"] += 1
        report["ocr"]["ratios"].append(ratio)
        if len(report["ocr"]["samples"]) < 8:
            report["ocr"]["samples"].append({
                "image": Path(path).name[:16],
                "host_text": h_text[:80], "container_text": c_text[:80],
                "container_backend": (c.get("ocr") or {}).get("backend"),
                "ratio": ratio,
            })
    ratios = report["ocr"]["ratios"]
    report["ocr"]["mean_ratio"] = round(sum(ratios) / len(ratios), 3) if ratios else None
    report["ocr"]["nonempty_rate"] = (round(report["ocr"]["nonempty"] / report["ocr"]["total"], 3)
                                      if report["ocr"]["total"] else None)

    for path in samples["face"]:
        c = (cont["images"].get(path, {}).get("face") or {})
        detected = bool(c.get("has_face"))
        report["face"]["total"] += 1
        if detected:
            report["face"]["detected"] += 1
        report["face"]["samples"].append({
            "image": Path(path).name[:16], "container_has_face": detected,
            "faces": c.get("faces"), "backend": c.get("backend"),
        })
    if report["face"]["total"]:
        report["face"]["recall"] = round(report["face"]["detected"] / report["face"]["total"], 3)

    for path in samples["plain"]:
        c = (cont["images"].get(path, {}).get("face") or {})
        detected = bool(c.get("has_face"))
        report["plain"]["total"] += 1
        if detected:
            report["plain"]["false_positives"] += 1
        if detected and len(report["plain"]["samples"]) < 8:
            report["plain"]["samples"].append({
                "image": Path(path).name[:16], "faces": c.get("faces"),
                "backend": c.get("backend"),
            })
    if report["plain"]["total"]:
        report["plain"]["false_positive_rate"] = round(
            report["plain"]["false_positives"] / report["plain"]["total"], 3)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="macOS Vision 与容器 RapidOCR/YuNet 真实图片对照")
    parser.add_argument("--library", type=Path, default=ROOT / "runtime" / "media-library")
    parser.add_argument("--max-ocr", type=int, default=15)
    parser.add_argument("--max-face", type=int, default=20)
    parser.add_argument("--max-plain", type=int, default=20)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--min-ocr-ratio", type=float, default=0.70)
    parser.add_argument("--min-face-recall", type=float, default=0.80)
    args = parser.parse_args(argv)

    samples = collect_samples(args.library.resolve(), max_ocr=args.max_ocr,
                              max_face=args.max_face, max_plain=args.max_plain)
    paths = samples["ocr"] + samples["face"] + samples["plain"]
    if not paths:
        print("没有可对照的真实样本（素材库为空或缺标签）", file=sys.stderr)
        return 2
    host = host_results(paths)
    container = container_results(paths, _api_container())
    report = compare(samples, host, container)

    failures = []
    if container["ocr_provider"] != "rapidocr":
        failures.append(f"容器 OCR Provider 不是 rapidocr：{container['ocr_provider']}")
    if container["face_provider"] != "opencv_yunet":
        failures.append(f"容器人脸 Provider 不是 opencv_yunet：{container['face_provider']}")
    if report["ocr"]["total"] == 0:
        failures.append("缺 OCR 真实样本")
    elif (report["ocr"]["mean_ratio"] or 0) < args.min_ocr_ratio:
        failures.append(f"OCR 平均相似度 {report['ocr']['mean_ratio']} < {args.min_ocr_ratio}")
    if report["face"]["total"] == 0:
        failures.append("缺人脸真实样本")
    elif (report["face"]["recall"] or 0) < args.min_face_recall:
        failures.append(f"人脸召回率 {report['face']['recall']} < {args.min_face_recall}")
    report["failures"] = failures
    report["passed"] = not failures

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json_out:
        args.json_out.write_text(text + "\n", encoding="utf-8")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
