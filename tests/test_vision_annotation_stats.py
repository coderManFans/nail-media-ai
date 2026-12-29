"""N01 标注一致性工具测试：Kappa、分类别一致性、预演抽样只取 dev。"""
import json

import pytest

from nail_media.tool.vision import annotation_stats as stats


def rows(labels, annotator="a"):
    return [{"image_sha": sha, "shape": shape, "length": length, "annotator": annotator}
            for sha, (shape, length) in labels.items()]


def test_kappa_perfect_and_chance_adjusted():
    assert stats.cohen_kappa(["方甲", "圆甲"], ["方甲", "圆甲"]) == 1.0
    # 2/4 一致但边际分布使 kappa 为 0
    assert stats.cohen_kappa(["方甲", "方甲", "圆甲", "圆甲"], ["方甲", "圆甲", "方甲", "圆甲"]) == 0.0


def test_kappa_skips_unconfirmed_and_guards_input():
    assert stats.cohen_kappa([None, "方甲"], [None, "方甲"]) == 1.0
    with pytest.raises(ValueError):
        stats.cohen_kappa(["方甲"], ["方甲", "圆甲"])
    with pytest.raises(ValueError):
        stats.cohen_kappa([None], [None])


def test_agreement_report_flags_threshold_and_disagreements():
    left = rows({"s1": ("方甲", "短甲"), "s2": ("圆甲", "中长甲"), "s3": ("未知", "未知")})
    right = rows({"s1": ("方甲", "短甲"), "s2": ("方圆甲", "中长甲"), "s3": ("未知", "未知")})
    report = stats.agreement_report(left, right)
    assert report["images"] == 3
    shape = report["fields"]["shape"]
    # 观察一致 2/3，但边际分布使 kappa 降到 0.5714 → 低于 0.6 门槛
    assert shape["confirmed_pairs"] == 3
    assert shape["kappa"] == 0.5714
    assert shape["meets_threshold"] is False
    assert [d["image_sha"] for d in shape["disagreements"]] == ["s2"]
    assert report["fields"]["length"]["disagreements"] == []


def test_agreement_report_meets_threshold_when_consistent():
    labels = {"s1": ("方甲", "短甲"), "s2": ("方甲", "短甲"), "s3": ("圆甲", "长甲"),
              "s4": ("圆甲", "长甲"), "s5": ("尖甲", "中长甲")}
    report = stats.agreement_report(rows(labels), rows(labels, annotator="b"))
    assert report["fields"]["shape"]["kappa"] == 1.0
    assert report["fields"]["shape"]["meets_threshold"] is True


def test_agreement_report_marks_low_kappa():
    left = rows({"a": ("方甲", "短甲"), "b": ("圆甲", "长甲"), "c": ("尖甲", "中长甲")})
    right = rows({"a": ("圆甲", "长甲"), "b": ("尖甲", "中长甲"), "c": ("方甲", "短甲")})
    report = stats.agreement_report(left, right)
    assert report["fields"]["shape"]["meets_threshold"] is False


def test_select_preview_only_uses_dev_and_whole_groups():
    dataset = [
        {"image_sha": "d1", "group_id": "g1", "split": "dev", "shape": None, "length": None},
        {"image_sha": "d2", "group_id": "g2", "split": "dev", "shape": None, "length": None},
        {"image_sha": "d3", "group_id": "g2", "split": "dev", "shape": None, "length": None},
        {"image_sha": "l1", "group_id": "g9", "split": "locked", "shape": None, "length": None},
    ]
    predictions = [
        {"image_sha": "d1", "v2_content_type": "process"},
        {"image_sha": "d2", "v2_content_type": "finished"},
        {"image_sha": "d3", "v2_content_type": "finished"},
        {"image_sha": "l1", "v2_content_type": "finished"},
    ]
    chosen = stats.select_preview(dataset, predictions, size=5)
    assert all(row["split"] == "dev" for row in chosen)
    assert "l1" not in {row["image_sha"] for row in chosen}
    assert chosen[0]["image_sha"] == "d2"  # finished 优先
    groups = [row["group_id"] for row in chosen]
    assert len(groups) == len(set(groups))  # 同组只取一次，避免预演重复


def test_select_preview_rejects_bad_input():
    with pytest.raises(ValueError):
        stats.select_preview([], [], size=0)
    with pytest.raises(ValueError):
        stats.select_preview([], [], size=1, split="test")
    with pytest.raises(ValueError):
        stats.select_preview([], [], size=1)


def test_preview_file_is_blind(tmp_path):
    """预演清单同样不得携带 AI 预测字段。"""
    dataset = [{"image_sha": "d1", "group_id": "g1", "split": "dev", "shape": None, "length": None,
                "shape_confirmed": False, "length_confirmed": False, "annotator": ""}]
    predictions = [{"image_sha": "d1", "v2_content_type": "finished"}]
    chosen = stats.select_preview(dataset, predictions, size=1)
    path = tmp_path / "preview.jsonl"
    path.write_text(json.dumps(chosen[0], ensure_ascii=False) + "\n")
    item = json.loads(path.read_text().splitlines()[0])
    assert item["shape"] is None and item["length"] is None
    assert not any(key.startswith("v2") for key in item)
