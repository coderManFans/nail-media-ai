"""包结构约束：按职责分层，禁止新增反向依赖。

该测试是“分包”这件事的自动化验证：结构一旦退化（新模块散落在根目录、
跨层反向依赖、模块级循环导入），立即失败。
"""
import ast
import pathlib

import pytest

PKG_DIR = pathlib.Path(__file__).resolve().parent.parent / "nail_media"
ROOT = PKG_DIR.parent

# 职责分层：从上到下依赖，禁止向上反向依赖
PACKAGES = {
    "api": "HTTP 契约层（FastAPI 应用与路由）",
    "task": "任务编排与调度运行时",
    "service": "领域用例（按领域分子包）",
    "repository": "SQLite 持久化",
    "tool": "外部适配器与媒体工具",
    "model": "纯领域模型（无 IO）",
    "common": "基础设施与共享",
}

# 允许存在的跨包依赖（现状冻结）。新增反向/跨层依赖必须显式加白名单并说明理由。
ALLOWED_EDGES = {
    # ("api","tool")：CHG-20261221-002 云端上传路由复用 tool/cloud 的 COS 上传器。
    ("api", "task"), ("api", "service"), ("api", "repository"), ("api", "model"), ("api", "common"),
    ("api", "tool"),
    ("task", "service"), ("task", "repository"), ("task", "tool"), ("task", "common"),
    ("service", "task"), ("service", "repository"), ("service", "tool"), ("service", "model"), ("service", "common"),
    ("repository", "model"),
    # ("repository","common")：CHG-20261223-001 编辑域迁移在 repository/editing_migration.py 内
    # 直接复用 common.production_lock，保证迁移与采集/打标共用同一把生产锁（不复制实现）。
    ("repository", "common"),
    ("tool", "service"), ("tool", "repository"), ("tool", "model"), ("tool", "common"),
    ("model", "tool"),
}


def modules():
    return {p for p in PKG_DIR.rglob("*.py") if "__pycache__" not in p.parts}


def dotted(path):
    return "nail_media." + ".".join(path.relative_to(PKG_DIR).with_suffix("").parts)


def dependencies(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level and node.module:
                base = list(path.parent.relative_to(PKG_DIR).parts)
                out.add("nail_media." + ".".join(base + [node.module.split(".")[0]]))
            elif node.module and node.module.startswith("nail_media"):
                out.add(node.module)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names if a.name.startswith("nail_media"))
    return out


def test_top_level_packages_are_exactly_the_layers():
    dirs = {p.name for p in PKG_DIR.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert dirs == set(PACKAGES), f"顶层包不符：{sorted(dirs)}"


def test_no_flat_business_modules_left():
    flat = {p.name for p in modules() if p.parent == PKG_DIR}
    assert flat == {"__init__.py", "__main__.py"}, f"根目录仍有散落模块：{sorted(flat - {'__init__.py', '__main__.py'})}"


def test_package_names_are_documented():
    for name in PACKAGES:
        assert (PKG_DIR / name / "__init__.py").is_file(), f"{name} 缺少 __init__.py"


def test_no_package_module_cycles():
    known = {dotted(p) for p in modules()}
    graph = {m: {d for d in deps if d in known and d != m} for m, deps in
             ((dotted(p), dependencies(p)) for p in modules())}
    stack, done = [], set()

    def visit(node):
        stack.append(node)
        for dep in graph.get(node, ()):
            if dep in stack:
                cycle = " -> ".join(x.replace("nail_media.", "") for x in stack[stack.index(dep):] + [dep])
                pytest.fail(f"模块级循环导入：{cycle}")
            if dep not in done:
                visit(dep)
        stack.pop()
        done.add(node)

    for node in graph:
        if node not in done:
            visit(node)


def test_cross_package_edges_are_whitelisted():
    def package_of(module):
        parts = module.split(".")
        return parts[1] if len(parts) > 2 else None

    violations = set()
    for path in modules():
        src = package_of(dotted(path))
        if not src:
            continue
        for dep in dependencies(path):
            dst = package_of(dep)
            if dst and dst != src and (src, dst) not in ALLOWED_EDGES:
                violations.add((src, dst, path.relative_to(ROOT).as_posix()))
    assert not violations, "未登记的分包依赖：\n" + "\n".join(
        f"  {s} -> {t}  ({f})" for s, t, f in sorted(violations))


def test_key_modules_live_in_expected_packages():
    expected = {
        "api/application.py": "api",
        "api/__init__.py": "api",
        "common/production_lock.py": "common",
        "common/failure_policy.py": "common",
        "model/tag_schema.py": "model",
        "model/video_assets.py": "model",
        "repository/catalog.py": "repository",
        "repository/task_store.py": "repository",
        "task/orchestrator.py": "task",
        "task/collection_scheduler.py": "task",
        "service/tagging/tag_pipeline.py": "service",
        "service/production/production_pipeline.py": "service",
        "service/search/visual_search.py": "service",
        "tool/collectors/base.py": "tool",
        "tool/crawler/icrawler_engine.py": "tool",
        "tool/tiktok/tiktok_batch.py": "tool",
        "tool/media/video_frames.py": "tool",
        "tool/llm/ollama_client.py": "tool",
    }
    for rel, pkg in expected.items():
        assert (PKG_DIR / rel).is_file(), f"缺少 {rel}"
        assert rel.split("/")[0] == pkg

def test_api_routes_are_split_into_router_modules():
    """api 层按域拆分为 routers/*，且 HTTP 契约操作数不变（R01 基线 35 个操作）。"""
    from nail_media.api.application import create_app
    from nail_media.api.routers import assets, cloud, collection, content_type_review, dictionary, editing, jobs, recognition, review, search

    for module in (jobs, review, collection, dictionary, assets, search, recognition, cloud, editing, content_type_review):
        assert callable(getattr(module, "register", None)), f"{module.__name__} 缺少 register"

    operations = [(method.upper(), path)
                  for path, item in create_app().openapi()["paths"].items()
                  for method in item if method in ("get", "post", "put", "patch", "delete")]
    # R01 基线 35 个操作；CHG-20261219-005 新增 V3 识别 3 个操作
    # （skill 状态、复核队列、复核提交），"单张试跑"3 个接口已删除；
    # 采集侧新增平台登录能力：查询状态 + 拉起扫码登录 + 取消登录（共 3 个）。
    # CHG-20261221-002 云端上传新增 2 个操作（status + upload）。
    # CHG-20261221-003 云端删除新增 2 个操作（objects + delete）。
    # CHG-20261222-002 工作台删除标记同步新增 2 个操作（deleted-marks + permanent-delete）。
    # CHG-20261222-003 素材云端操作新增 1 个操作（delete-assets）。
    # CHG-20261222-004 互动数据同步新增 2 个操作（interactions GET + sync POST）。
    # CHG-20261223-001 素材加工（EDIT1-BR-007）再新增 2 个操作：
    #   publish（成品发布预演/提交）+ rollback（发布回滚）。
    # CHG-20261223-001 素材加工（EDIT1-BR-006）新增 11 个操作：
    # capabilities / recipes(POST,GET) / tasks(POST,GET,GET-id,cancel) / runs retry /
    # derivatives(list,image,review)。发布与回滚在 E07 追加。
    # CHG-20261223-006 素材列表筛选已批准成品新增 1 个只读操作（GET /api/editing/derivatives）。
    # CHG-20261224-002 内容类型复核新增 2 个操作（queue GET + review POST）。
    # CHG-20261224-003 拼图切图新增 3 个操作（preview POST + tile GET + commit POST）。
    # 既有基线 70；DEPLOY-BR-003 追加 GET /api/ai/status → 71；
    # CHG-20261223-002（A07）追加 models + plans create/get/confirm → 75；
    # CHG-20261230-001 云端对账追加 inventory GET + cleanup POST → 77
    assert len(operations) == 77, f"HTTP 契约操作数变化：{len(operations)}"
