"""EDIT1-BR-008 工作台：前端结构与 UI 规范静态验收 + 版本发布状态接口。

前端交互行为由 `frontend/tests/Editing.spec.ts`（Vitest）覆盖；本文件校验必须存在的
结构、文案与 UI-001..UI-013 约束，并验证详情弹窗依赖的"当前发布状态"字段。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_publications import EditingPublications
from nail_media.service.editing import executor
from nail_media.service.editing.editing_service import EditingService

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
TESTS = ROOT / "frontend" / "tests"
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


def read(relative: str) -> str:
    return (SRC / relative).read_text(encoding="utf-8")


def template_of(source: str) -> str:
    return source.split("<template>", 1)[-1]


def test_required_frontend_files_exist():
    for name in [
        "views/Editing.vue",
        "api/editing.ts",
        "composables/useEditing.ts",
        "components/editing/RecipeEditor.vue",
        "components/editing/CompareViewer.vue",
        "components/editing/RunTimeline.vue",
        "components/editing/DerivativeReview.vue",
        "components/editing/PublishPreview.vue",
    ]:
        assert (SRC / name).is_file(), name
    spec = TESTS / "Editing.spec.ts"
    assert spec.is_file()
    assert "PublishPreview" in spec.read_text(encoding="utf-8")


def test_app_registers_editing_menu_only_when_enabled():
    app = read("App.vue")
    assert "useEditing" in app and "loadCapabilities" in app
    assert "editingEnabled.value?[...pages,'素材加工']:pages" in app
    assert "素材加工" in app and "Editing" in app
    assert 'page===\'素材加工\'' in app
    assert "editingRefresh" in app


def test_api_client_covers_all_editing_endpoints_and_hides_raw_errors():
    api = read("api/editing.ts")
    for endpoint in [
        "/editing/capabilities", "/editing/recipes", "/editing/tasks", "/cancel", "/retry",
        "/derivatives", "/review", "/publish", "/rollback",
    ]:
        assert endpoint in api, endpoint
    assert "EditingApiError" in api
    assert "detail.message" in api or "d.message" in api
    # 错误映射只用状态码与结构化中文 message；不把原始响应文本（response.text）写入界面
    assert "response.text()" not in api
    assert "await response.text" not in api
    for code in (403, 404, 409, 422, 503):
        assert f"{code}:" in api
    assert "/api/editing/derivatives/" in api and "/image" in api


def test_use_editing_polling_terminal_stop_and_write_guards():
    state = read("composables/useEditing.ts")
    assert "POLL_INTERVAL_MS = 2000" in state
    assert "TERMINAL_TASK_STATES = ['SUCCEEDED', 'FAILED', 'CANCELLED', 'PARTIAL']" in state
    assert "setInterval" in state and "clearInterval" in state
    assert "function startPolling" in state and "function stopPolling" in state
    assert "if (!anyActiveTask.value) stopPolling()" in state
    assert "if (busy.value) return null" in state          # 写操作防重复点击
    assert "拒绝必须填写原因" in state
    assert "pendingSources" in state and "queueSources" in state
    # 枚举转中文文案；界面不允许直接出现英文状态值
    for label in ["排队中", "处理中", "已完成", "部分完成", "失败", "已取消"]:
        assert label in state
    for label in ["待审核", "已批准", "已拒绝", "已发布", "发布待人工核对", "已回滚"]:
        assert label in state
    for label in ["处理超时", "资源被占用", "质量检查未通过", "模型不可用"]:
        assert label in state
    assert "TOOL_LABELS" in state and "质量检查" in state and "超分辨率" in state and "成品导出" in state
    assert "去水印" in state and "背景虚化" in state and "去除文字" in state


def test_editing_view_has_three_panes_and_stops_polling_on_unmount():
    view = read("views/Editing.vue")
    for token in [
        "CompareViewer", "RecipeEditor", "RunTimeline", "DerivativeReview", "PublishPreview",
        "selectAsset", "submitTask", "outputEstimate", "开始加工",
        "选择素材", "原图 / 成品对比", "处理方案", "加工任务",
        "onBeforeUnmount(() => stopPolling())",
    ]:
        assert token in view, token
    assert "每 2 秒自动刷新" in view
    # 输出预估与中文格式标签
    assert "预计输出" in view and "WebP" in view and "PNG 无损" in view
    # 空/加载/错误态
    assert "assetsError" in view and "assetsBusy" in view and "资产" not in view
    assert "当前条件下没有素材" in view and "从左侧选择一张素材开始加工" in view
    # 窄屏布局（响应式断点）
    assert "@media(max-width:1180px)" in view


def test_compare_viewer_uses_two_real_images_in_shared_coordinates():
    source = read("components/editing/CompareViewer.vue")
    template = template_of(source)
    # 默认左右并排两张独立图片 + 可切滑杆分屏，两处都使用真实图片地址
    assert template.count(":src=\"originalUrl\"") == 2
    assert template.count(":src=\"derivativeUrl\"") == 2
    assert "compare-side" in template and "side-panel" in template
    assert "compare-stage" in template and "compare-layer" in template
    assert "clipPath" in source and "inset(0 0 0" in source
    assert "Math.round(zoom.value * 100) + '%'" in source
    assert "zoom = ref(1)" in source                       # 初始不加缩放
    assert "ref<'side' | 'split'>('side')" in source      # 默认并排模式
    assert "左右并排" in template and "滑杆分屏" in template
    assert "两张图同步" in template
    assert "还没有成品" in template
    assert "originalMeta" in source and "derivativeMeta" in source


def test_recipe_editor_structured_params_and_unavailable_tool_blocked():
    source = read("components/editing/RecipeEditor.vue")
    assert "TOOL_LABELS" in source
    assert "toolBlocked" in source and "tool.reason" in source
    assert "去水印" in source or "TOOL_LABELS" in source
    assert "检测方式" in source and "背景虚化强度（1-30）" in source
    assert "手动指定区域" in source and "边距（像素，0-64）" in source
    assert "去除文字" in source or "TOOL_LABELS" in source
    assert "最低置信度" in source and "删除全部文字" in source
    template = template_of(source)
    for label in ["左边起点（像素）", "裁剪宽度（像素）", "长边上限（像素）", "锐化强度", "降噪强度",
                  "放大倍数", "输出格式", "画质（60-100）", "导出长边上限（像素）"]:
        assert label in template, label
    assert "WebP（推荐）" in template and "PNG（无损）" in template
    # 不允许直接把技术 Schema 全部渲染成输入框
    assert "params_schema" not in source
    assert "quality_inspect" in source and "display_export" in source


def test_run_timeline_shows_counts_readable_errors_and_actions():
    source = read("components/editing/RunTimeline.vue")
    template = template_of(source)
    assert "成功 {{ counts(scope.row).succeeded }}" in template
    assert "失败 {{ counts(scope.row).failed }}" in template
    assert "已取消 {{ counts(scope.row).cancelled }}" in template
    assert "取消任务" in template and "重试该运行" in template and "查看步骤" in template
    assert "TASK_STATUS_LABELS" in source and "ERROR_CODE_LABELS" in source
    assert "第 ' + step.attempts + ' 次尝试" in template


def test_derivative_review_requires_reason_and_select_does_not_publish():
    source = read("components/editing/DerivativeReview.vue")
    template = template_of(source)
    assert "拒绝必须填写原因" in source
    assert "拒绝原因（拒绝时必填）" in template
    assert "批准" in template and "拒绝" in template
    assert "emit('select'" in template
    # 组件内没有发布动作；版本切换不会触发发布
    assert "publishPublish" not in source and "commitPublish" not in source
    assert "publicationLabel" in source and "未发布" in source
    assert "REVIEW_LABELS" in source and "PUBLICATION_LABELS" in source


def test_publish_preview_requires_explicit_authorization_and_refreshes_on_409():
    source = read("components/editing/PublishPreview.vue")
    template = template_of(source)
    assert "我已确认授权把该成品发布到线上作品清单" in template
    assert "预演（不写入线上）" in template and "确认发布" in template
    assert "previewPublish" in source and "commitPublish" in source
    assert "dry_run: false, confirm_authorized: true" in read("api/editing.ts")
    assert "e.status === 409" in source
    assert "已自动重新预演" in source
    assert "authorized.value = false" in source
    assert "回滚预演" in template and "确认回滚" in template
    assert "成品对象不会被删除" in template
    assert "rollbackPublication" in source
    # 不展示内部技术字段（本地路径 / 对象 key）
    for forbidden in ["local_path", "object_key", "backup_path", "manifest_key"]:
        assert forbidden not in source, forbidden


def test_asset_dialog_shows_versions_publication_status_and_compare():
    source = read("components/AssetDialog.vue")
    assert "listDerivatives" in source and "editingImageUrl" in source
    assert "加工版本与发布状态" in source
    assert "CompareViewer" in source and "原图 / 成品对比" in source
    assert "REVIEW_LABELS" in source and "PUBLICATION_LABELS" in source
    assert "未发布" in source


def test_cloud_upload_shows_protection_conflict_and_navigates_to_workbench():
    source = read("views/CloudUpload.vue")
    assert "protected" in source and "成品受保护" in source
    assert "前往素材加工工作台" in source and "navigate('素材加工')" in source
    assert "永久删除" in source and "有加工成品或发布记录" in source
    # 错误只显示中文原因，不再拼接原始响应体
    assert "await r.text()" not in source
    assert "detail.message" in source


def test_media_page_provides_single_and_batch_editing_entries():
    source = read("views/Media.vue")
    assert "queueSources" in source and "openEditing" in source
    assert "加工选中素材" in source and ">加工</el-button>" in source
    assert "v-if=\"editingEnabled\"" in source


def test_no_raw_json_payload_or_technical_fields_in_new_templates():
    for name in [
        "views/Editing.vue",
        "components/editing/RecipeEditor.vue",
        "components/editing/CompareViewer.vue",
        "components/editing/RunTimeline.vue",
        "components/editing/DerivativeReview.vue",
        "components/editing/PublishPreview.vue",
    ]:
        template = template_of(read(name))
        assert "<pre" not in template, name
        assert "JSON.stringify" not in template, name
        assert 'prop="payload"' not in template and 'prop="log"' not in template, name
        assert ".local_path" not in template and "traceback" not in template.lower(), name


def test_ui_validate_reports_no_findings_for_repo():
    from sdd.scripts.ui_validate import scan

    assert scan(ROOT) == []


# --- 后端：成品列表/详情附带当前发布状态（详情弹窗依赖）--------------------

def _textured(seed=3) -> bytes:
    rng = np.random.default_rng(seed)
    base = np.linspace(30, 220, 80, dtype="float32")[None, :, None]
    noise = rng.normal(0, 10, size=(80, 80, 1)).astype("float32")
    canvas = np.clip(np.repeat(base, 80, axis=0) + noise, 0, 255).astype("uint8")
    buffer = io.BytesIO()
    Image.fromarray(np.repeat(canvas, 3, axis=2)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_derivative_exposes_current_publication_status(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    data = _textured()
    sha = hashlib.sha256(data).hexdigest()
    (root / "images").mkdir()
    (root / "images" / f"{sha}.png").write_bytes(data)
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(root / "images" / f"{sha}.png")})))
    service = EditingService(root)
    recipe = service.create_recipe("基础", RECIPE)
    task = service.create_task([sha], recipe["id"], "ui-1")
    executor.execute_run(root, task["runs"][0])
    derivative = service.list_derivatives(sha)["items"][0]
    assert derivative["publication_status"] is None and derivative["publication_id"] is None
    assert derivative["published_work_id"] is None

    pubs = EditingPublications(root / "catalog.sqlite3")
    created = pubs.create(
        derivative["id"], "cloud_aaa", 0,
        old_url="https://x.cos.ap-shanghai.myqcloud.com/nails/a.jpg",
        new_url="https://x.cos.ap-shanghai.myqcloud.com/nails/derivatives/a/b.webp",
        object_key=f"nails/derivatives/{sha}/{derivative['output_sha']}.webp",
        expected_manifest_sha="f" * 64, backup_path="backups/works-manifest-1.json")
    listed = service.list_derivatives(sha)["items"][0]
    assert listed["publication_status"] == "PREPARED"
    assert listed["publication_id"] == created["id"]
    assert listed["published_work_id"] == "cloud_aaa"
    assert service.get_derivative(derivative["id"])["publication_status"] == "PREPARED"

    # 不允许把本地路径当界面字段展示：API 里该字段仍保留但前端类型未使用
    editing_api = (SRC / "api" / "editing.ts").read_text(encoding="utf-8")
    assert "local_path" not in editing_api
    assert re.search(r"publication_status\??: string \| null", editing_api)
    # 变更过的任务状态聚合逻辑保持原样（终态集合仍包含 PARTIAL）
    detail = service.get_task(task["id"])
    assert detail["status"] == "SUCCEEDED"


def test_material_list_has_list_card_view_toggle_and_mutually_exclusive_views():
    """EDIT1-BR-014：素材管理列表/卡片互斥渲染，工具栏提供切换按钮。"""
    media = (SRC / "views" / "Media.vue").read_text(encoding="utf-8")
    workspace = (SRC / "composables" / "useWorkspace.ts").read_text(encoding="utf-8")
    # 卡片区不能再使用绑定到加工成品表格上的 v-else（会导致列表与卡片同时显示）
    assert '<div class="gallery" v-else>' not in media
    # 列表与卡片条件都显式绑定 viewMode，二者互斥
    assert "viewMode==='list'" in media and "viewMode==='cards'" in media
    assert "mediaScope==='assets' && viewMode==='list'" in media
    assert "mediaScope==='derivatives' && viewMode==='list'" in media
    assert "mediaScope==='assets' && viewMode==='cards'" in media
    assert "mediaScope==='derivatives' && viewMode==='cards'" in media
    # 切换按钮中英文案
    assert "切换为卡片视图" in media and "切换为列表视图" in media
    # 卡片模式不显示依赖勾选的云端批量操作条
    assert "mediaScope==='assets' && viewMode==='list'" in media
    # 视图状态在 composable 中，带 localStorage 容错记忆，默认列表
    assert "viewMode" in workspace and "localStorage" in workspace and "replace" not in workspace


def test_material_list_cloud_ops_open_in_dialog_from_toolbar():
    """EDIT1-BR-015：云端操作改为工具栏按钮 + 弹框，不再内联铺在列表下方。"""
    media = (SRC / "views" / "Media.vue").read_text(encoding="utf-8")
    # 不再直接把 CloudUpload 面板内联渲染在页面底部
    assert '<CloudUpload v-if="page===\'素材管理\' && mediaScope===\'assets\'"/>' not in media
    # 工具栏提供「云端操作」按钮，弹框承载 CloudUpload
    assert "云端操作" in media
    assert "cloudDialogOpen" in media
    dialog_body = media[media.index("云端操作") :]
    assert "el-dialog" in dialog_body and "<CloudUpload/>" in dialog_body
    # 弹框默认关闭，不随页面加载请求云端状态
    assert re.search(r"cloudDialogOpen\s*=\s*ref\(false\)", media)
    assert 'v-model="cloudDialogOpen"' in media
    # 批量勾选条（列表视图）保持原位
    assert "批量上传选中" in media and "批量删除选中" in media
