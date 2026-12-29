"""SRCH-BR-001..004 小程序智能检索静态契约 + node 真跑纯函数行为。

小程序 utils/search.js 为纯函数 CommonJS 模块，不依赖 wx/网络，node 可直接 require。
本测试：
- 有 node 时用 node -e 真跑 search.js 的 tokenize/expandSynonyms/smartSearch，验证行为（优先）
- 始终做源码静态检查（首页接入、热门词、纯函数无 wx 依赖）
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

DEFAULT_MINIAPP = Path("/Users/coderman/WorkBuddy/spaces/2026_11_17_14-38-16")


def _miniapp_root() -> Path:
    override = os.environ.get("MINIAPP_ROOT")
    return Path(override) if override else DEFAULT_MINIAPP


def _search_js() -> Path:
    return _miniapp_root() / "utils" / "search.js"


def _node_ok() -> bool:
    return shutil.which("node") is not None and _search_js().is_file()


def _run_js(expr: str) -> dict:
    """在小程序根目录执行 node -e，require search.js，返回 JSON。"""
    script = (
        "const s=require('./utils/search.js');"
        + expr
    )
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(_miniapp_root()), capture_output=True, text=True, timeout=20,
    )
    assert proc.returncode == 0, f"node 执行失败: {proc.stderr[:500]}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _work(wid, title, category, desc, tags):
    return {
        "id": wid, "title": title, "category": category,
        "desc": desc, "tags": tags, "images": [],
    }


# --- SRCH-BR-001 分词/同义词 + 自然语言命中 ---
def test_search_module_has_tokenize_and_synonyms():
    """SRCH-BR-001: 模块须导出 tokenize/expandSynonyms/smartSearch，且无 wx 网络依赖。"""
    src = _search_js().read_text(encoding="utf-8")
    assert "tokenize" in src
    assert "expandSynonyms" in src
    assert "smartSearch" in src
    assert "module.exports" in src
    # 纯函数模块不得依赖 wx 或网络
    assert "wx." not in src
    assert "wx.request" not in src


def test_natural_language_query_hits_tag():
    """SRCH-BR-001: 「最新款猫眼美甲」应命中带「猫眼」标签的作品，通用词不淹没。"""
    if not _node_ok():
        return
    works = [
        _work("a", "黑色纯色美甲", "高级简约", "黑色指甲油", ["黑色", "纯色"]),
        _work("b", "星空猫眼", "温柔显白", "带猫眼效果的美甲", ["猫眼", "蓝色"]),
    ]
    out = _run_js(
        "const works=" + json.dumps(works, ensure_ascii=False) + ";"
        "console.log(JSON.stringify({ids:s.smartSearch(works,'最新款猫眼美甲').map(w=>w.id)}));"
    )
    assert out["ids"][0] == "b", out


# --- SRCH-BR-002 加权排序 ---
def test_weighted_scoring_tag_above_desc():
    """SRCH-BR-002: 标签命中应排在仅描述命中之前。"""
    if not _node_ok():
        return
    works = [
        _work("desc_only", "柔和款式", "日常通勤", "这款显白效果很好", ["粉色"]),
        _work("tag_hit", "奶茶色", "温柔显白", "日常佩戴", ["显白", "奶茶色"]),
    ]
    out = _run_js(
        "const works=" + json.dumps(works, ensure_ascii=False) + ";"
        "console.log(JSON.stringify({ids:s.smartSearch(works,'显白').map(w=>w.id)}));"
    )
    assert out["ids"][0] == "tag_hit", out


# --- SRCH-BR-003 多关键词回退 / 空查询 ---
def test_multi_keyword_and_fallback():
    """SRCH-BR-003: 全命中优先于部分命中。"""
    if not _node_ok():
        return
    works = [
        _work("partial", "粉色美甲", "温柔显白", "粉色系", ["粉色"]),
        _work("full", "粉色猫眼", "温柔显白", "粉色猫眼效果", ["粉色", "猫眼"]),
    ]
    out = _run_js(
        "const works=" + json.dumps(works, ensure_ascii=False) + ";"
        "console.log(JSON.stringify({ids:s.smartSearch(works,'粉色 猫眼').map(w=>w.id)}));"
    )
    assert out["ids"][0] == "full", out


def test_empty_query_returns_all():
    """SRCH-BR-003: 空查询/纯通用词返回全部作品，不返回空。"""
    if not _node_ok():
        return
    works = [
        _work("a", "黑色", "高级简约", "哑光", ["黑色"]),
        _work("b", "粉色", "温柔显白", "亮面", ["粉色"]),
    ]
    out = _run_js(
        "const works=" + json.dumps(works, ensure_ascii=False) + ";"
        "console.log(JSON.stringify({"
        "empty:s.smartSearch(works,'').length,"
        "generic:s.smartSearch(works,'美甲').length,"
        "}));"
    )
    assert out["empty"] == 2, out
    assert out["generic"] == 2, out


# --- SRCH-BR-004 首页接入 ---
def test_search_wired_into_index_page():
    """SRCH-BR-004: 首页 applyFilters 须调用 smartSearch，且页面含热门词入口。"""
    root = _miniapp_root()
    index_js = (root / "pages" / "index" / "index.js").read_text(encoding="utf-8")
    index_wxml = (root / "pages" / "index" / "index.wxml").read_text(encoding="utf-8")
    assert "require('../../utils/search.js')" in index_js or 'require("../../utils/search.js")' in index_js
    assert "smartSearch" in index_js
    assert "applyFilters" in index_js
    assert "hotKeywords" in index_js            # 热门词数据
    assert "hot" in index_wxml.lower() or "热门" in index_wxml
