"""N07 指标测试：口径固定、可复算、样本不足不出结论。"""
import pytest

from nail_media.service.recognition import metrics

SHAPES_ONLY = {"shape": ("方甲", "圆甲", "未知")}


def row(sha, truth_shape, pred_shape, truth_length="未知", pred_length="未知", status="review"):
    return {"image_sha": sha, "truth_shape": truth_shape, "pred_shape": pred_shape,
            "truth_length": truth_length, "pred_length": pred_length, "status": status}


def test_perfect_predictions():
    rows = [row("a", "方甲", "方甲"), row("b", "圆甲", "圆甲"), row("c", "未知", "未知")]
    report = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)
    shape = report["fields"]["shape"]
    assert shape["accuracy_all"] == 1.0
    assert shape["accuracy_covered"] == 1.0
    assert shape["coverage"] == 0.6667  # 未知 不计入覆盖，但计入准确率分母
    assert shape["verdict"] == "evaluated"
    assert shape["unmeasured"] == []


def test_unknown_prediction_counts_against_full_accuracy_only():
    rows = [row("a", "方甲", "未知"), row("b", "圆甲", "圆甲")]
    shape = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)["fields"]["shape"]
    assert shape["accuracy_all"] == 0.5
    assert shape["coverage"] == 0.5
    assert shape["accuracy_covered"] == 1.0


def test_unannotated_rows_are_excluded_and_counted():
    rows = [row("a", "方甲", "方甲"), row("b", None, "方甲"), row("c", None, None)]
    shape = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)["fields"]["shape"]
    assert shape["support"] == 1 and shape["unannotated"] == 2
    assert shape["accuracy_all"] == 1.0


def test_confusion_matrix_sums_to_support():
    rows = [row("a", "方甲", "圆甲"), row("b", "方甲", "方甲"), row("c", "圆甲", "未知")]
    shape = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)["fields"]["shape"]
    assert sum(sum(preds.values()) for preds in shape["confusion"].values()) == 3
    assert shape["confusion"]["方甲"] == {"圆甲": 1, "方甲": 1}
    assert shape["per_class"]["方甲"]["recall"] == 0.5


def test_zero_sample_class_is_reported_not_omitted():
    rows = [row("a", "方甲", "方甲")]
    shape = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)["fields"]["shape"]
    assert "圆甲" in shape["unmeasured"] and "未知" in shape["unmeasured"]
    assert shape["verdict"] == "insufficient"


def test_min_samples_threshold_is_enforced():
    rows = [row(f"s{index}", "方甲", "方甲") for index in range(14)]
    minimal = {"shape": ("方甲",)}
    assert metrics.evaluate(rows, min_samples=14, classes=minimal)["fields"]["shape"]["verdict"] == "evaluated"
    assert metrics.evaluate(rows, min_samples=15, classes=minimal)["fields"]["shape"]["verdict"] == "insufficient"


def test_precision_is_none_when_class_never_predicted():
    rows = [row("a", "方甲", "方甲")]
    shape = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)["fields"]["shape"]
    assert shape["per_class"]["圆甲"]["precision"] is None
    assert shape["per_class"]["方甲"]["precision"] == 1.0


def test_no_truth_returns_no_accuracy_keys():
    rows = [row("a", None, "方甲"), row("b", None, None)]
    report = metrics.evaluate(rows, classes=SHAPES_ONLY)
    shape = report["fields"]["shape"]
    assert shape["verdict"] == "NO_TRUTH"
    assert shape["accuracy_all"] is None and shape["coverage"] is None


def test_review_rate_and_latency():
    rows = [row("a", "方甲", "方甲", status="success"), row("b", "方甲", "方甲", status="review")]
    report = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY, durations=[1.0, 2.0, 3.0, 10.0])
    assert report["review_rate"] == 0.5
    assert report["latency"] == {"count": 4, "p50": 3.0, "p95": 10.0, "mean": 4.0}


def test_result_is_deterministic():
    rows = [row("a", "方甲", "圆甲"), row("b", "圆甲", "圆甲")]
    first = metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY)
    second = metrics.evaluate(list(reversed(rows)), min_samples=1, classes=SHAPES_ONLY)
    assert metrics.to_markdown(first) == metrics.to_markdown(second)


def test_invalid_prediction_value_is_rejected():
    with pytest.raises(ValueError):
        metrics.evaluate([row("a", "方甲", "梯形甲")], classes=SHAPES_ONLY)


def test_markdown_reports_missing_classes_without_pass_claim():
    rows = [row("a", "方甲", "方甲")]
    text = metrics.to_markdown(metrics.evaluate(rows, min_samples=1, classes=SHAPES_ONLY))
    assert "样本不足，不出结论" in text
    assert "未评测类别" in text
    assert "通过" not in text


def test_markdown_without_truth_says_unevaluable():
    text = metrics.to_markdown(metrics.evaluate([row("a", None, None)], classes=SHAPES_ONLY))
    assert "无法计算准确率" in text
