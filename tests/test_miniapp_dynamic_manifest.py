"""DYN-BR-004 小程序动态清单静态契约。

小程序 wx.request 真机行为无法在 pytest 验证，这里用源码静态检查守住关键分支：
- store.js 含云端拉取函数与 URL 常量
- 拉取成功覆盖 seed 作品、保留 seed=false 用户作品
- 失败回退本地清单
- app.js onLaunch 触发刷新
"""
import os
from pathlib import Path

# 小程序项目在独立工作区；默认路径可用 MINIAPP_ROOT 环境变量覆盖
DEFAULT_MINIAPP = Path("/Users/coderman/WorkBuddy/spaces/2026_11_17_14-38-16")


def _miniapp_root():
    override = os.environ.get("MINIAPP_ROOT")
    return Path(override) if override else DEFAULT_MINIAPP


def test_store_has_cloud_refresh_with_fallback():
    """DYN-BR-004: store.js 须有云端拉取 + 回退 + 保留用户作品的分支。"""
    root = _miniapp_root()
    store = (root / "utils" / "store.js").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")

    assert "refreshWorksFromCloud" in store
    assert "wx.request" in store
    assert "works.json" in store
    # 保留 seed=false 的用户作品
    assert "seed === false" in store or "seed !== true" in store or "!w.seed" in store or "seed===false" in store
    # 失败回退
    assert "catch" in store or "fail" in store
    # onLaunch 触发
    assert "onLaunch" in app and "refreshWorksFromCloud" in app
