"""N02 一致性：分类标准文档、输出枚举与字典不得漂移。"""
import pathlib
import sqlite3

import pytest

from nail_media.model.tag_schema import TagsV2

STANDARD = pathlib.Path("sdd/specs/domains/nail-recognition/shape-length-standard.md")
SHAPES = {"短圆甲", "圆甲", "杏仁甲", "方甲", "方圆甲", "尖甲", "棺材甲", "未知"}
LENGTHS = {"短甲", "中长甲", "长甲", "未知"}


def doc_rows():
    text = STANDARD.read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip().startswith("|")]


def test_standard_lists_exactly_the_supported_shapes():
    rows = doc_rows()
    listed = {cell.strip() for row in rows for cell in row.strip("|").split("|")} & SHAPES
    assert listed == SHAPES, f"标准缺失或多余的甲型：{SHAPES ^ listed}"


def test_standard_and_schema_share_shape_enum():
    annotation = TagsV2.model_fields["nail_shape"].annotation
    enums = set(__import__("typing").get_args(annotation))
    assert enums == SHAPES


def test_standard_and_schema_share_length_enum():
    annotation = TagsV2.model_fields["nail_length"].annotation
    enums = set(__import__("typing").get_args(annotation))
    assert enums == LENGTHS


def test_every_non_unknown_shape_has_a_confusion_pair():
    text = STANDARD.read_text(encoding="utf-8")
    section = text.split("### 2.1")[1].split("## 3.")[0]
    for shape in SHAPES - {"未知"}:
        assert shape in section, f"{shape} 未出现在易混淆对中"


def test_length_thresholds_documented_as_candidates():
    text = STANDARD.read_text(encoding="utf-8")
    assert "0.2" in text and "0.5" in text
    assert "工作值" in text or "候选" in text, "阈值必须标注为待校准的工作值"


def test_standard_declares_confirmation_state():
    head = STANDARD.read_text(encoding="utf-8").split("\n\n")[1]
    assert "已确认" in head and "v0.2" in head


def test_dictionary_matches_shape_enum_when_database_present():
    db_path = pathlib.Path("runtime/media-library/catalog.sqlite3")
    if not db_path.is_file():
        pytest.skip("本地业务库不存在，字典校验跳过")
    with sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        codes = {row[0] for row in db.execute("SELECT code FROM tag_dictionary WHERE category='nail_shape'")}
        lengths = {row[0] for row in db.execute("SELECT code FROM tag_dictionary WHERE category='nail_length'")}
    assert codes == SHAPES
    # 甲长在字典中尚无记录：V3 不得静默新增枚举，需走字典变更
    assert lengths == set()
