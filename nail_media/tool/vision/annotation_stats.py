"""标注一致性与预演抽样工具（N01 收尾）。

用途：
1. `cohen_kappa` / `agreement_report`：两名标注者的一致性，用于决定是否进入全量标注；
2. `select_preview`：从 **dev** 集抽取小样本预演（禁止使用 locked），按内容类型分层。

本模块只处理标注结果，不接触模型输出作为真值来源。
"""
import hashlib
import json
from collections import Counter
from pathlib import Path

FIELDS = ("shape", "length")
MIN_KAPPA = 0.6


def cohen_kappa(left, right):
    """Cohen's Kappa；left/right 为等长标签列表（None 表示未确认，跳过）。"""
    if len(left) != len(right):
        raise ValueError("Label lists must be the same length")
    pairs = [(a, b) for a, b in zip(left, right) if a is not None and b is not None]
    if not pairs:
        raise ValueError("No confirmed label pairs")
    total = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / total
    left_counts = Counter(a for a, _ in pairs)
    right_counts = Counter(b for _, b in pairs)
    expected = sum(left_counts[label] * right_counts[label] for label in set(left_counts)) / (total * total)
    if expected == 1:
        return 1.0
    return (observed - expected) / (1 - expected)


def agreement_report(rows_a, rows_b, *, fields=FIELDS):
    """按 image_sha 对齐两名标注者的结果，返回总体与分类别一致性。"""
    index_a = {row["image_sha"]: row for row in rows_a}
    index_b = {row["image_sha"]: row for row in rows_b}
    shared = sorted(set(index_a) & set(index_b))
    report = {"images": len(shared), "missing_a": len(set(index_b) - set(index_a)),
              "missing_b": len(set(index_a) - set(index_b)), "fields": {}}
    for field in fields:
        left = [index_a[sha].get(field) for sha in shared]
        right = [index_b[sha].get(field) for sha in shared]
        confirmed = [(a, b) for a, b in zip(left, right) if a is not None and b is not None]
        kappa = cohen_kappa(left, right) if confirmed else None
        disagreements = [{"image_sha": sha, "a": a, "b": b}
                         for sha, a, b in zip(shared, left, right)
                         if a is not None and b is not None and a != b]
        per_class = {}
        for a, b in confirmed:
            per_class.setdefault(a, {"total": 0, "agree": 0})
            per_class[a]["total"] += 1
            per_class[a]["agree"] += int(a == b)
        report["fields"][field] = {
            "confirmed_pairs": len(confirmed),
            "kappa": None if kappa is None else round(kappa, 4),
            "raw_agreement": round(sum(1 for a, b in confirmed if a == b) / len(confirmed), 4) if confirmed else None,
            "meets_threshold": bool(kappa is not None and kappa >= MIN_KAPPA),
            "per_class": per_class,
            "disagreements": disagreements,
        }
    return report


def select_preview(dataset, predictions, *, size=40, split="dev", seed="kappa-preview"):
    """抽取预演样本：仅从指定 split（默认 dev），按 V2 内容类型分层并保持组内完整。"""
    if size <= 0:
        raise ValueError("Invalid preview size")
    if split not in ("dev", "locked"):
        raise ValueError("Invalid split")
    predictions = {row["image_sha"]: row for row in predictions}
    rows = [row for row in dataset if row.get("split") == split]
    if not rows:
        raise ValueError("Split has no rows: " + split)
    order = {"finished": 0, "process": 1, "product": 2, "unrelated": 3, None: 4}
    rows.sort(key=lambda row: (order.get(predictions.get(row["image_sha"], {}).get("v2_content_type"), 4),
                               hashlib.sha256((seed + row["group_id"]).encode()).hexdigest()))
    chosen, groups = [], set()
    for row in rows:
        if len(chosen) >= size:
            break
        if row["group_id"] in groups:
            continue
        groups.add(row["group_id"])
        chosen.append({**row, "preview": True, "seed": seed})
    return chosen


def load_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    import argparse
    parser = argparse.ArgumentParser(description="抽取标注预演样本（仅 dev 集）")
    parser.add_argument("--evaluation", type=Path,
                        default=Path("sdd/changes/active/CHG-20261219-005-nail-recognition-v3/evaluation"))
    parser.add_argument("--size", type=int, default=40)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--annotator-a", type=Path, help="标注者 A 的 jsonl")
    parser.add_argument("--annotator-b", type=Path, help="标注者 B 的 jsonl")
    args = parser.parse_args()
    if args.annotator_a and args.annotator_b:
        report = agreement_report(load_jsonl(args.annotator_a), load_jsonl(args.annotator_b))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    dataset = load_jsonl(args.evaluation / "dataset.jsonl")
    predictions = load_jsonl(args.evaluation / "predictions.jsonl")
    chosen = select_preview(dataset, predictions, size=args.size)
    out = args.out or (args.evaluation / f"preview-{args.size}.jsonl")
    out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in chosen), encoding="utf-8")
    print(json.dumps({"out": str(out), "count": len(chosen),
                      "content_type": dict(Counter(predictions and
                           {r['image_sha']: r for r in predictions}[c["image_sha"]]["v2_content_type"] for c in chosen))},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()