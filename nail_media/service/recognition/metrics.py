"""V3 评测指标（可复算、可审计；不产生"通过"结论除非样本充分）。

口径（见 spec REC-BR-007 与 decisions D-NR-06）：
- `未知` 是合法类别；预测为 `未知` 时对 `accuracy_all` 计错，但被排除在 `accuracy_covered` 之外；
- 未标注（truth is None）不计入分母，单独计数；
- 每类样本数 < `min_samples` 时该类不出结论，整体 verdict 为 `insufficient`；
- 没有任何标注时返回 `NO_TRUTH`，不返回准确率字段；
- 同一输入两次计算结果必须完全一致（排序 + 固定舍入）。
"""
from nail_media.model.recognition_schema import LENGTHS, SHAPES

FIELDS = {"shape": SHAPES, "length": LENGTHS}
TRUTH_KEY = {"shape": "truth_shape", "length": "truth_length"}
PRED_KEY = {"shape": "pred_shape", "length": "pred_length"}
DEFAULT_MIN_SAMPLES = 15


def _percentile(values, ratio):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(ratio * (len(ordered) - 1)))))
    return ordered[index]


def _field_report(field, classes, rows, min_samples):
    truth_key, pred_key = TRUTH_KEY[field], PRED_KEY[field]
    annotated = [row for row in rows if row.get(truth_key) is not None]
    support = len(annotated)
    report = {"support": support, "unannotated": len(rows) - support,
              "coverage": None, "accuracy_all": None, "accuracy_covered": None,
              "per_class": {}, "confusion": {}, "unmeasured": [], "verdict": "insufficient"}
    if support == 0:
        report["verdict"] = "NO_TRUTH"
        return report

    correct = 0
    covered = covered_correct = 0
    confusion = {}
    per_class = {label: {"support": 0, "correct": 0, "predicted": 0, "recall": None, "precision": None}
                 for label in classes}
    for row in annotated:
        truth, pred = row[truth_key], row.get(pred_key)
        if truth not in classes:
            raise ValueError(f"非法真值：{truth!r}")
        if pred is None:
            prediction = "未知"
        elif pred in classes:
            prediction = pred
        else:
            raise ValueError(f"未知预测值：{pred!r}")
        confusion.setdefault(truth, {})
        confusion[truth][prediction] = confusion[truth].get(prediction, 0) + 1
        per_class[truth]["support"] += 1
        per_class[prediction]["predicted"] += 1
        if prediction != "未知":
            covered += 1
        if prediction == truth:
            correct += 1
            per_class[truth]["correct"] += 1
            if prediction != "未知":
                covered_correct += 1

    for label, stats in per_class.items():
        if stats["support"]:
            stats["recall"] = round(stats["correct"] / stats["support"], 4)
        if stats["predicted"]:
            stats["precision"] = round(stats["correct"] / stats["predicted"], 4)
    unmeasured = sorted(label for label, stats in per_class.items() if stats["support"] == 0)

    report.update({
        "coverage": round(covered / support, 4),
        "accuracy_all": round(correct / support, 4),
        "accuracy_covered": round(covered_correct / covered, 4) if covered else None,
        "per_class": per_class,
        "confusion": {truth: dict(sorted(preds.items())) for truth, preds in sorted(confusion.items())},
        "unmeasured": unmeasured,
        "verdict": "evaluated" if not unmeasured and min(
            stats["support"] for stats in per_class.values()) >= min_samples else "insufficient",
    })
    return report


def evaluate(rows, *, min_samples=DEFAULT_MIN_SAMPLES, classes=None, durations=None):
    """rows: 每行含 image_sha、truth_/pred_ 形状与甲长、可选 status。"""
    classes = classes or FIELDS
    rows = list(rows)
    report = {"rows": len(rows), "fields": {}}
    for field, labels in classes.items():
        report["fields"][field] = _field_report(field, labels, rows, min_samples)

    reviews = sum(1 for row in rows if row.get("status") == "review")
    report["review_rate"] = round(reviews / len(rows), 4) if rows else None
    values = [float(value) for value in (durations or []) if value is not None]
    report["latency"] = {"count": len(values), "p50": _percentile(values, 0.5),
                         "p95": _percentile(values, 0.95),
                         "mean": round(sum(values) / len(values), 2) if values else None}
    report["notes"] = [f"{field}: 未标注 {report['fields'][field]['unannotated']} 条不计入分母"
                       for field in classes
                       if report["fields"][field]["unannotated"]]
    return report


def to_markdown(report):
    """生成可粘贴到证据文件的报告；不足样本类别显式标注，不给"通过"字样。"""
    lines = ["# 识别指标报告", "",
             f"- 样本总数：{report['rows']}",
             f"- 审核率：{report['review_rate'] if report['review_rate'] is not None else '—'}",
             f"- 耗时 p50/p95：{report['latency']['p50']} / {report['latency']['p95']} 秒", ""]
    title = {"shape": "甲型", "length": "甲长"}
    for field, data in report["fields"].items():
        lines.append(f"## {title.get(field, field)}")
        if data["verdict"] == "NO_TRUTH":
            lines += ["- 无人工标注，**无法计算准确率**", ""]
            continue
        lines += [f"- 有标注样本：{data['support']}（未标注 {data['unannotated']} 条已排除）",
                  f"- 覆盖率：{data['coverage']}",
                  f"- 全量准确率（未知计错）：{data['accuracy_all']}",
                  f"- 可判定准确率（仅非未知）：{data['accuracy_covered']}",
                  f"- 结论：{'样本充分' if data['verdict'] == 'evaluated' else '样本不足，不出结论'}"]
        if data["unmeasured"]:
            lines.append("- 未评测类别：" + "、".join(data["unmeasured"]))
        lines += ["", "| 真实\\预测 | " + " | ".join(sorted({p for preds in data["confusion"].values() for p in preds})) + " |",
                  "|---" * (len({p for preds in data["confusion"].values() for p in preds}) + 1) + "|"]
        preds = sorted({p for preds in data["confusion"].values() for p in preds})
        for truth in sorted(data["confusion"]):
            cells = [str(data["confusion"][truth].get(pred, 0)) for pred in preds]
            lines.append(f"| {truth} | " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)