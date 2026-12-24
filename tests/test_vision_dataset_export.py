"""N01 工具测试：感知哈希、近重复分组、评测集导出（纯本地，不调用模型）。"""
import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from nail_media.tool.vision import dataset_export
from nail_media.tool.vision.perceptual import dhash, group_near_duplicates, hamming, hash_images


def paint(path, pattern="hgrad"):
    """按 pattern 生成可区分结构（纯色图 dHash 全 0，无法用于分组测试）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (32, 32), "white")
    for x in range(32):
        for y in range(32):
            if pattern == "hgrad":
                level = 255 - x * 8
            elif pattern == "vgrad":
                level = 255 - y * 8
            else:  # checker
                level = 255 if (x // 4 + y // 4) % 2 else 20
            image.putpixel((x, y), (level, level, level))
    image.save(path)
    return path


def test_dhash_is_stable_and_detects_near_duplicates(tmp_path):
    a = paint(tmp_path / "a.jpg", "hgrad")
    b = paint(tmp_path / "b.jpg", "hgrad")
    c = paint(tmp_path / "c.jpg", "checker")
    assert dhash(a) == dhash(b)
    assert hamming(dhash(a), dhash(a)) == 0
    assert hamming(dhash(a), dhash(c)) > 0


def test_group_near_duplicates_is_transitive_and_sorted():
    hashes = {"a": "0000000000000000", "b": "0000000000000001", "c": "0000000000000003", "z": "ffffffffffffffff"}
    groups = group_near_duplicates(hashes, threshold=1)
    assert groups[0] == ["a", "b", "c"]
    assert groups[1] == ["z"]


def test_invalid_values_raise():
    with pytest.raises(ValueError):
        hamming("not-hex", "0")
    with pytest.raises(ValueError):
        group_near_duplicates({"a": "00"}, threshold=-1)
    with pytest.raises(ValueError):
        dhash(Path("/nonexistent"), size=1)


def test_hash_images_fails_on_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        hash_images(tmp_path, {"x": "images/missing.jpg"})


def build_library(root, names, *, duplicated=True):
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_clusters(cluster_id TEXT PRIMARY KEY,representative_sha TEXT,version TEXT)")
        db.execute("CREATE TABLE image_cluster_members(cluster_id TEXT,image_sha TEXT)")
        for index, name in enumerate(names):
            path = paint(images / f"{name}.jpg", "hgrad" if (duplicated and index % 2 == 0) else "checker")
            db.execute("INSERT INTO crawler_assets VALUES (?,?)", (name, json.dumps({"path": str(path)})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)", (name, "qwen2.5vl:7b", "v2", "success",
                       json.dumps({"nail_shape": "方圆甲", "nail_length": "中长甲", "content_type": "finished"})))
            db.execute("INSERT INTO image_clusters VALUES (?,?,?)", ("c" + name[:4], name, "v1"))
            db.execute("INSERT INTO image_cluster_members VALUES (?,?)", ("c" + name[:4], name))
        if duplicated:
            db.execute("INSERT INTO manual_tags VALUES (?,?)", (names[0], "{}"))


def test_export_writes_blank_labels_and_separate_predictions(tmp_path):
    library = tmp_path / "lib"
    build_library(library, ["a1", "a2", "b1", "b2", "c1", "c2"])
    out = tmp_path / "out"
    stats = dataset_export.export(library, out, dev_ratio=0.5)
    dataset = [json.loads(line) for line in (out / "dataset.jsonl").read_text().splitlines()]
    predictions = [json.loads(line) for line in (out / "predictions.jsonl").read_text().splitlines()]
    assert len(dataset) == 6 and len(predictions) == 6
    assert all(item["shape"] is None and item["length"] is None for item in dataset)
    assert all(item["shape_confirmed"] is False and item["length_confirmed"] is False for item in dataset)
    assert not any("v2" in key for item in dataset for key in item)  # 标注集不得含 AI 结果
    assert stats["labels_filled"] == 0
    assert stats["v2_covered"] == 6 and stats["manual_tags"] == 1


def test_export_keeps_duplicate_groups_on_one_side(tmp_path):
    library = tmp_path / "lib"
    build_library(library, ["a1", "a2", "b1", "b2", "c1", "c2"])
    out = tmp_path / "out"
    stats = dataset_export.export(library, out, dev_ratio=0.5, threshold=2)
    dataset = [json.loads(line) for line in (out / "dataset.jsonl").read_text().splitlines()]
    by_group = {}
    for item in dataset:
        by_group.setdefault(item["group_id"], set()).add(item["split"])
    assert all(len(splits) == 1 for splits in by_group.values()), "同一近重复组不得跨集"
    assert stats["groups"] < stats["images"]


def test_export_reads_only(tmp_path):
    library = tmp_path / "lib"
    build_library(library, ["a1", "a2"])
    before = (library / "catalog.sqlite3").read_bytes()
    dataset_export.export(library, tmp_path / "out", dev_ratio=0.5, threshold=2)
    assert (library / "catalog.sqlite3").read_bytes() == before


def test_export_requires_catalog(tmp_path):
    with pytest.raises(FileNotFoundError):
        dataset_export.export(tmp_path, tmp_path / "out")
