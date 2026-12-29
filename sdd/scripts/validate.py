"""Deterministic SDD structural checks; not proof of business correctness."""
import argparse
import json
import re
import subprocess
from pathlib import Path

RULE = re.compile(r"^\s*-\s+([A-Z][A-Z0-9]*-[A-Z]+-\d{3})\b", re.M)
STATES = {"proposed", "approved", "implementing", "verifying", "verified", "archived"}
TRACE = {"gap", "partial", "pending_verification", "verified"}

def _validate(root, collected=None, strict=False):
    root = Path(root).resolve()
    errors, warnings = [], []
    def check_path(value):
        if not isinstance(value, str):
            errors.append("Invalid path type")
            return None
        p = (root / value).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            errors.append("Missing or unsafe path: " + value)
            return None
        return p
    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))
    cfg = load(root / "sdd/config.json")
    index_path = check_path(cfg["index"])
    idx = load(index_path) if index_path else {"domains": {}}
    rules = {}
    for domain, entry in idx["domains"].items():
        p = check_path(entry["spec"])
        for path in entry["source_paths"] + entry["test_paths"]:
            check_path(path)
        ids = RULE.findall(p.read_text(encoding="utf-8")) if p else []
        if not ids:
            warnings.append("Draft domain without rules: " + domain)
        for rule in ids:
            if rule in rules:
                errors.append("Duplicate rule: " + rule)
            rules[rule] = domain
    owners = {}
    for group in ("active", "archive"):
        for folder in sorted((root / "sdd/changes" / group).glob("CHG-*")):
            if not folder.is_dir():
                continue
            meta = folder / "change.json"
            if not meta.is_file():
                errors.append("Missing change.json: " + folder.name)
                continue
            c = load(meta)
            name = folder.name
            if c["id"] != name or not re.fullmatch(r"CHG-\d{8}-\d{3}(?:-[a-z0-9-]+)?", name):
                errors.append("Invalid change ID: " + name)
            if c["status"] not in STATES or (group == "archive") != (c["status"] == "archived"):
                errors.append("Invalid lifecycle: " + name)
            if c["governance_revision"] != cfg["governance_revision"]:
                errors.append("Governance revision mismatch: " + name)
            baseline = check_path("sdd/specs/baselines/" + c["baseline"] + ".json")
            if baseline and load(baseline)["status"] != "verified":
                warnings.append("Unverified baseline: " + name)
            if not re.fullmatch(r"[0-9a-f]{40}", c["base_commit"]) or subprocess.run(
                ["git", "cat-file", "-e", c["base_commit"] + "^{commit}"], cwd=root,
                capture_output=True).returncode:
                errors.append("Invalid base commit: " + name)
            affected = set(c["affected_rules"])
            domains = set(c["affected_domains"])
            if domains - idx["domains"].keys():
                errors.append("Unknown domain: " + name)
            for rule in affected:
                if rule not in rules or rules[rule] not in domains:
                    errors.append("Invalid affected rule: " + rule)
                if group == "active":
                    if rule in owners:
                        errors.append("Overlapping active rule: " + rule)
                    owners[rule] = name
            for filename in ("plan.md", "tasks.md", "acceptance.feature", "traceability.json", "verification.md"):
                check_path(str((folder / filename).relative_to(root)))
            trace = load(folder / "traceability.json")["rules"]
            tags = set(re.findall(r"@([A-Z][A-Z0-9]*-[A-Z]+-\d{3})\b", (folder / "acceptance.feature").read_text()))
            if set(trace) != affected or tags != affected:
                errors.append("Acceptance/trace mismatch: " + name)
            for rule, item in trace.items():
                if item["status"] not in TRACE:
                    errors.append("Invalid trace status: " + rule)
                if not item["tests"] or item["status"] != "verified":
                    warnings.append("Unverified rule: " + rule)
                for node in item["tests"]:
                    path, sep, _ = node.partition("::")
                    check_path(path)
                    if not sep or (collected is not None and not any(n == node or n.startswith(node + "[") for n in collected)):
                        errors.append("Unknown test node: " + node)
            if c["status"] == "verified" and (c["verification"] != "PASS" or any(t["status"] != "verified" or not t["tests"] for t in trace.values())):
                errors.append("Unsupported verified status: " + name)
    if strict:
        errors.extend(warnings)
    return {"errors": errors, "warnings": warnings}

def validate(root, collected=None, strict=False):
    try:
        return _validate(root, collected, strict)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {"errors": [f"Invalid SDD input: {exc}"], "warnings": []}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument("--collected", type=Path)
    p.add_argument("--strict", action="store_true")
    args = p.parse_args()
    try:
        nodes = args.collected.read_text().splitlines() if args.collected else None
        result = validate(args.root, nodes, args.strict)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"errors": [str(exc)], "warnings": []}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["errors"]))

if __name__ == "__main__":
    raise SystemExit(main())
