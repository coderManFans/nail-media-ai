"""N07 指标框架在真实评测集上的运行（无人工真值 → 应输出 NO_TRUTH）。

用途：证明报告格式与"不出结论"的守卫有效，而不是产生准确率。
"""
import json
from pathlib import Path

from nail_media.service.recognition import metrics

EVAL = Path("sdd/changes/active/CHG-20261219-005-nail-recognition-v3/evaluation")


def load(name):
    return [json.loads(line) for line in (EVAL / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    dataset = load("dataset.jsonl")
    predictions = {row["image_sha"]: row for row in load("predictions.jsonl")}
    rows = []
    for item in dataset:
        pred = predictions.get(item["image_sha"], {})
        rows.append({"image_sha": item["image_sha"],
                     "truth_shape": item.get("shape"), "truth_length": item.get("length"),
                     "pred_shape": pred.get("v2_nail_shape"), "pred_length": pred.get("v2_nail_length"),
                     "status": "review"})
    report = metrics.evaluate(rows)
    out = Path(__file__).with_name("n07-metrics-report.md")
    out.write_text(metrics.to_markdown(report) + "\n\n---\n\n原始 JSON：\n\n```json\n"
                   + json.dumps(report, ensure_ascii=False, indent=2) + "\n```\n", encoding="utf-8")
    print(json.dumps({"out": str(out), "verdicts": {k: v["verdict"] for k, v in report["fields"].items()},
                      "rows": report["rows"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
