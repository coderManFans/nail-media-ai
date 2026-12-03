"""Local SDD operations. Never approves, merges or marks tests passed."""
import argparse
import json
import re
import subprocess
from pathlib import Path
from scripts.validate import validate, RULE
from scripts.evidence import verify

ROOT = Path(__file__).resolve().parent.parent

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def changes(root):
    return [read(p) for p in sorted((root / "sdd/changes").glob("*/*/change.json"))]

def new_change(root, identifier, title, domains, rules):
    if not re.fullmatch(r"CHG-\d{8}-\d{3}(?:-[a-z0-9-]+)?", identifier):
        raise ValueError("Invalid change ID")
    if not title.strip() or not domains:
        raise ValueError("Title and domains required")
    cfg = read(root / "sdd/config.json")
    index = read(root / cfg["index"])["domains"]
    if set(domains) - index.keys():
        raise ValueError("Unknown domain")
    known = {rule for d in domains for rule in RULE.findall((root / index[d]["spec"]).read_text())}
    if set(rules) - known:
        raise ValueError("Unknown rule in selected domains")
    for change in changes(root):
        if change["id"] == identifier:
            raise ValueError("Change already exists")
        if change["status"] != "archived" and set(rules) & set(change["affected_rules"]):
            raise ValueError("Overlapping active rule")
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    folder = root / "sdd/changes/active" / identifier
    folder.mkdir(parents=True, exist_ok=False)
    meta = dict(id=identifier, title=title, status="proposed", base_commit=base,
                baseline=cfg["baseline"], governance_revision=cfg["governance_revision"],
                affected_domains=sorted(set(domains)), affected_rules=sorted(set(rules)), verification="NOT_RUN")
    content = {
        "change.json": json.dumps(meta, ensure_ascii=False, indent=2),
        "plan.md": "# 技术方案\n目标、非目标、影响、迁移及回滚：待澄清\n",
        "tasks.md": "# 任务\n- [ ] 明确验收条件\n- [ ] 规格审核\n- [ ] 实施与测试\n",
        "acceptance.feature": "Feature: Proposed change\n" + "".join(
            f"  @{rule}\n  Scenario: {rule} pending clarification\n    Given acceptance criteria are not yet defined\n" for rule in meta["affected_rules"]),
        "traceability.json": json.dumps({"rules": {r: {"tests": [], "status": "gap"} for r in meta["affected_rules"]}}, indent=2),
        "verification.md": "# 验证记录\nNOT_RUN\n",
    }
    for name, value in content.items():
        (folder / name).write_text(value + "\n", encoding="utf-8")
    return meta

def archive_readiness(root, identifier):
    """Read-only gate. Actual archival requires reviewed PR and human approval."""
    record = next((c for c in changes(root) if c["id"] == identifier), None)
    if not record:
        raise ValueError("Unknown change")
    errors = []
    if record["status"] != "verified" or record["verification"] != "PASS":
        errors.append("Change is not verified")
    if record["status"] == "verified":
        errors.append("Independent evidence and human approval must be reviewed before archival")
    return {"id": identifier, "ready": False, "errors": errors, "action": "No files moved; archive through reviewed PR"}

def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=ROOT)
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--strict", action="store_true")
    v.add_argument("--collected", type=Path)
    sub.add_parser("status")
    sub.add_parser("analyze")
    sub.add_parser("report")
    ev = sub.add_parser("verify")
    ev.add_argument("--output", type=Path, required=True)
    ar = sub.add_parser("archive")
    ar.add_argument("--id", required=True)
    n = sub.add_parser("new-change")
    n.add_argument("--id", required=True)
    n.add_argument("--title", required=True)
    n.add_argument("--domain", action="append", required=True)
    n.add_argument("--rule", action="append", default=[])
    args = p.parse_args(argv)
    root = args.root.resolve()
    try:
        if args.command == "new-change":
            result = new_change(root, args.id, args.title, args.domain, args.rule)
        elif args.command == "verify":
            result = verify(root, args.output)
            if result["status"] != "PASS":
                result["errors"] = ["Verification failed"]
        elif args.command == "archive":
            result = archive_readiness(root, args.id)
        elif args.command == "report":
            result = validate(root)
            records = changes(root)
            result["summary"] = {"total": len(records), "by_status": {s: sum(c["status"] == s for c in records) for s in sorted({c["status"] for c in records})}}
        elif args.command == "status":
            result = {"changes": changes(root)}
        elif args.command == "analyze":
            result = validate(root)
            result["changes"] = changes(root)
        else:
            nodes = args.collected.read_text().splitlines() if args.collected else None
            result = validate(root, nodes, args.strict)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        result = {"errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result.get("errors")))

if __name__ == "__main__":
    raise SystemExit(main())
