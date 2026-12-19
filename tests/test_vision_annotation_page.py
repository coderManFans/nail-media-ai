"""标注页生成：只读取材、单文件、可直接导出与 keypoint_annotation 兼容的 JSONL。"""
import json
import sqlite3

from nail_media.tool.vision import annotation_page as page


def build_db(tmp_path, shas):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY,phash TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        for index, sha in enumerate(shas):
            db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                       (sha, "p", json.dumps({"width": 1000, "height": 1500, "path": f"/tmp/{sha}.jpg"})))
            content = "finished" if index % 2 == 0 else "process"
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", "success", json.dumps({"content_type": content})))
    return root


def test_page_lists_images_with_sizes(tmp_path):
    shas = [("%064x" % index) for index in range(4)]
    root = build_db(tmp_path, shas)
    items, sizes = page.build(root, limit=10)
    assert items == sorted(shas) and sizes[shas[0]] == [1000, 1500]


def test_finished_only_filter(tmp_path):
    shas = [("%064x" % index) for index in range(4)]
    root = build_db(tmp_path, shas)
    items, _ = page.build(root, limit=10, only_review=True)
    assert len(items) == 2  # 偶数下标被标为 finished


def test_page_is_self_contained_and_exportable(tmp_path):
    shas = [("a" * 64)]
    root = build_db(tmp_path, shas)
    items, sizes = page.build(root, limit=5)
    out = page.write_page(items, sizes, tmp_path / "page.html")
    html = out.read_text(encoding="utf-8")
    # 只允许指向本地后端的绝对地址，不得引用任何外网资源
    assert html.count("http") == html.count("http://127.0.0.1:8000")
    assert json.dumps(shas[0]) in html
    assert "导出 JSONL" in html and "keypoint" in html
    assert "{{" not in html and "}}" not in html  # 模板占位符已全部替换


def test_empty_library_still_renders(tmp_path):
    out = page.write_page([], {}, tmp_path / "empty.html")
    assert out.is_file() and "ITEMS = []" in out.read_text(encoding="utf-8")
