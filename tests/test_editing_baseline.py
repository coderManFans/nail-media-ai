"""EDIT1-BR-001：media-editing 领域与规则注册、变更集治理元数据、既有基线记录。

这些断言全部是"可重复"的：不联网、不读真实凭证、不需要模型。
它们守的是三件事——
1. 领域、规则、变更集、traceability 在 SDD 索引里真的注册好了；
2. 记录下来的既有基线（HTTP 操作、数据库表、作品 ID 规则）没有被改动；
3. 第一期不允许碰的东西（原图身份、V3 默认策略、迁移脚本的加法性）仍然成立。
"""
import json
import re
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGE = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing"
INDEX = ROOT / "sdd/specs/index.json"
SPEC = ROOT / "sdd/specs/domains/media-editing/spec.md"
BASELINE = CHANGE / "E01-baseline.json"
MIGRATION = CHANGE / "migration" / "001.sql"

# 现有 validator 的规则 ID 形状：首段与次段只能是字母
RULE = re.compile(r"^\s*-\s+([A-Z][A-Z0-9]*-[A-Z]+-\d{3})\b", re.M)
PHASE1_RULES = [f"EDIT1-BR-{n:03d}" for n in range(1, 10)]
EXTRA_RULES = ["EDIT1-BR-010", "EDIT1-BR-011", "EDIT1-BR-012",
               "EDIT1-BR-013", "EDIT1-BR-014", "EDIT1-BR-015",
               "EDIT1-BR-016", "EDIT1-BR-017"]   # CHG-20261223-004/005/006/007 + 20261224-001/003/007
PHASE2_RULES = [f"EDIT2-BR-{n:03d}" for n in range(1, 9)]   # CHG-20261223-002（第二期）
TRACE_STATES = {"gap", "partial", "pending_verification", "verified"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def test_domain_and_rules_are_registered_in_index():
    domains = load(INDEX)["domains"]
    assert "media-editing" in domains
    entry = domains["media-editing"]
    assert entry["spec"] == "sdd/specs/domains/media-editing/spec.md"
    for relative in entry["source_paths"] + entry["test_paths"]:
        assert (ROOT / relative).is_file(), relative
    assert "tests/test_editing_baseline.py" in entry["test_paths"]


def test_spec_declares_exactly_the_phase1_rules():
    ids = RULE.findall(SPEC.read_text(encoding="utf-8"))
    assert ids == PHASE1_RULES + EXTRA_RULES + PHASE2_RULES
    # 规则 ID 全库唯一（validator 的 Duplicate rule 检查）
    seen = {}
    for domain, entry in load(INDEX)["domains"].items():
        for rule in RULE.findall((ROOT / entry["spec"]).read_text(encoding="utf-8")):
            assert rule not in seen, (rule, domain, seen.get(rule))
            seen[rule] = domain


def test_change_metadata_binds_real_base_commit_and_governance():
    meta = load(CHANGE / "change.json")
    config = load(ROOT / "sdd" / "config.json")
    assert meta["id"] == CHANGE.name
    assert meta["status"] in {"proposed", "approved", "implementing", "verifying", "verified"}
    assert meta["governance_revision"] == config["governance_revision"] == "1.0.0"
    assert meta["affected_rules"] == PHASE1_RULES
    assert set(meta["affected_domains"]) <= set(load(INDEX)["domains"])
    base = meta["base_commit"]
    assert re.fullmatch(r"[0-9a-f]{40}", base), base
    assert subprocess.run(["git", "cat-file", "-e", base + "^{commit}"], cwd=ROOT,
                          capture_output=True).returncode == 0
    # 基线必须真的在当前 HEAD 的历史里，不能是编出来的提交
    assert subprocess.run(["git", "merge-base", "--is-ancestor", base, "HEAD"], cwd=ROOT,
                          capture_output=True).returncode == 0
    assert (ROOT / "sdd" / "specs" / "baselines" / (meta["baseline"] + ".json")).is_file()


def test_traceability_and_acceptance_cover_every_rule():
    meta = load(CHANGE / "change.json")
    trace = load(CHANGE / "traceability.json")["rules"]
    assert set(trace) == set(meta["affected_rules"]) == set(PHASE1_RULES)
    tags = set(re.findall(r"@([A-Z][A-Z0-9]*-[A-Z]+-\d{3})\b", (CHANGE / "acceptance.feature").read_text()))
    assert tags == set(PHASE1_RULES)
    for rule, item in trace.items():
        assert item["status"] in TRACE_STATES, (rule, item["status"])
        if rule == "EDIT1-BR-001":
            assert item["status"] == "verified" and item["tests"]
        else:
            # 未实施步骤允许 pending_verification 且暂无测试节点（validator 只给 warning）
            assert item["status"] == "pending_verification" or item["tests"]
        for node in item["tests"]:
            path, sep, name = node.partition("::")
            assert sep == "::", node
            source = ROOT / path
            assert source.is_file(), node
            if "[" not in node:
                assert re.search(r"^def " + re.escape(name) + r"\(", source.read_text(), re.M), node


def test_tasks_record_every_phase1_step_and_evidence():
    tasks = (CHANGE / "tasks.md").read_text(encoding="utf-8")
    for step in ("E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09"):
        assert step in tasks, step
    assert (CHANGE / "evidence" / "README.md").is_file()


def test_recorded_baseline_is_present_and_reproducible():
    base = load(BASELINE)
    assert base["rule"] == "EDIT1-BR-001"
    assert re.fullmatch(r"[0-9a-f]{40}", base["git"]["head"])
    assert base["http"]["count"] == 50 == len(base["http"]["operations"])
    assert "GET /api/health" in base["http"]["operations"]
    assert base["database"]["crawler_assets_columns"] == ["sha256", "phash", "payload"]
    assert {"crawler_assets", "manual_tags", "image_tags"} <= set(base["database"]["tables"])
    # 记录值必须与仓库现状自洽：测试基线里的工具链口径不许漂移
    assert base["sdding"]["governance_revision"] == "1.0.0"
    assert base["tools" if "tools" in base else "toolchain"]["python"].startswith("3.12")


def test_existing_http_operations_are_all_still_registered():
    """基线里的 50 个操作一个都不能消失；新增路由只允许加法。"""
    from nail_media.api.application import create_app

    app = create_app(ROOT / "runtime/media-library")
    current = {f"{method} {route.path}"
               for route in app.routes if getattr(route, "methods", None)
               and route.path.startswith("/api")
               for method in route.methods if method not in ("HEAD", "OPTIONS")}
    recorded = set(load(BASELINE)["http"]["operations"])
    assert recorded <= current, sorted(recorded - current)
    assert not any("/api/editing" in item for item in recorded)


def test_work_identity_stays_cloud_prefix_of_source_sha():
    """作品 ID 由原图 sha 前 12 位决定；成品不得改变作品 ID。"""
    works = load(ROOT / "config" / "works-source.json")
    assert works and all(re.fullmatch(r"cloud_[0-9a-f]{12}", item["id"]) for item in works)
    composable = (ROOT / "frontend/src/composables/useWorkspace.ts").read_text(encoding="utf-8")
    assert "workIdOfSha" in composable and "slice(0,12)" in composable


def test_migration_is_additive_and_never_touches_existing_tables():
    sql = MIGRATION.read_text(encoding="utf-8")
    created = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql))
    assert created == {"editing_recipe", "editing_task", "editing_run", "editing_run_step",
                       "asset_derivative", "editing_publication"}
    for statement in ("ALTER TABLE", "DROP TABLE", "DELETE FROM", "UPDATE "):
        assert statement not in sql.upper()
    assert "REFERENCES crawler_assets(sha256)" in sql
    # 迁移只读校验能在带 crawler_assets 的临时库上跑通，且可重复执行
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.executescript(sql)
        db.executescript(sql)                       # 第二次必须无变化
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert created <= tables and "crawler_assets" in tables


def test_v3_default_strategy_stays_v2():
    """第一期不得改变 V3 的默认策略（默认仍是 v2）。"""
    source = (ROOT / "nail_media/service/tagging/tag_pipeline.py").read_text(encoding="utf-8")
    assert 'strategy="v2"' in source
