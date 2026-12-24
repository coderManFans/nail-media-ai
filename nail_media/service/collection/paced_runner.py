"""带节奏控制的采集执行器：复用 MediaCrawler 的 CLI，但自己决定请求间隔。

为什么要多一层脚本：MediaCrawler 的 `CRAWLER_MAX_SLEEP_SEC`（翻页间隔）只能改它的
`config/base_config.py` 或环境，没有命令行参数。为了"尽量避开风控"又不去改别人的仓库，
这里生成一个临时入口脚本放进 MediaCrawler 工程：

1. 用它自己的 `cmd_arg.parse_cmd()` 解析同样的命令行参数（行为一致）；
2. 解析完再把 `config.CRAWLER_MAX_SLEEP_SEC` 改成本次任务要的间隔（默认 6 秒）；
3. 用它的 `CrawlerFactory` 起同一个 crawler。

脚本写在我们的运行目录里（不动 MediaCrawler 仓库），通过 `PYTHONPATH` 指向它的工程目录
来解析 `config` / `main` 等导入；工作目录仍然是 MediaCrawler，`uv run` 用的也是它的环境。
"""
from __future__ import annotations

import os
from pathlib import Path

SCRIPT_NAME = "_nail_media_crawl.py"
SLEEP_ENV = "NAIL_MEDIA_CRAWL_SLEEP"
START_ENV = "NAIL_MEDIA_CRAWL_START"
JITTER_ENV = "NAIL_MEDIA_CRAWL_JITTER"
DEFAULT_SLEEP = 6.0
# 起步随机等待上限（秒）：不固定在同一秒开始
DEFAULT_START_DELAY = 12.0
# 翻页抖动区间（相对间隔的倍数）
DEFAULT_JITTER = (0.8, 1.8)

SCRIPT = '''"""由 nail-media-ai 生成的采集入口：只改节奏，其余行为与 main.py 一致。

反风控三件事都在这里做，不动 MediaCrawler 仓库：
1. 起步随机延迟：每次运行不在同一秒开始；
2. 翻页间隔抖动：固定 8 秒的机器节奏同样是特征，改成 8 秒的 0.8~1.8 倍之间随机；
3. 并发钳到 1，且强制开真浏览器（CDP）反检测。
"""
import asyncio
import io
import os
import random
import sys

if sys.stdout and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import config
from cmd_arg.arg import parse_cmd
from main import CrawlerFactory

_start_env = "{start_env}"
_jitter_env = "{jitter_env}"
_original_sleep = asyncio.sleep


async def _jittered_sleep(delay, *args, **kwargs):
    """只抖动"翻页间隔"这一次调用，其它 sleep（例如登录等待）保持原值。"""
    try:
        page_delay = float(config.CRAWLER_MAX_SLEEP_SEC)
    except (TypeError, ValueError):
        page_delay = None
    if page_delay and abs(float(delay) - page_delay) < 1e-6:
        low, high = 0.8, 1.8
        raw = os.environ.get(_jitter_env) or "0.8,1.8"
        try:
            low, high = (float(part) for part in raw.split(","))
        except ValueError:
            pass
        delay = float(delay) * random.uniform(low, high)
        print(f"[nail-media] 本次翻页等待 {{delay:.1f}} 秒", flush=True)
    return await _original_sleep(delay, *args, **kwargs)


async def run() -> None:
    await parse_cmd()
    # 起步前随机等待，避免"每次都在同一时刻开始"
    try:
        start_delay = float(os.environ.get(_start_env) or 0)
    except ValueError:
        start_delay = 0.0
    if start_delay > 0:
        pause = random.uniform(0, start_delay)
        print(f"[nail-media] 起步随机等待 {{pause:.1f}} 秒", flush=True)
        await _original_sleep(pause)
    asyncio.sleep = _jittered_sleep
    config.CRAWLER_MAX_SLEEP_SEC = float(os.environ.get("{sleep_env}", "{default}"))
    config.MAX_CONCURRENCY_NUM = 1
    crawler = CrawlerFactory.create_crawler(platform=config.PLATFORM)
    await crawler.start()


if __name__ == "__main__":
    asyncio.run(run())
'''


def write_script(root, *, name: str = SCRIPT_NAME) -> Path:
    """写到我们的运行目录（幂等）；返回脚本路径。"""
    directory = Path(root) / "collection-logs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    content = SCRIPT.format(sleep_env=SLEEP_ENV, default=DEFAULT_SLEEP,
                            start_env=START_ENV, jitter_env=JITTER_ENV)
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
    return path


def command(root, project, flags, *, sleep: float | None = None,
            start_delay: float | None = None):
    """构造 `uv run python <脚本> <flags...>`，并把节奏参数通过环境变量传进去。"""
    path = write_script(root)
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    env["PYTHONPATH"] = str(Path(project).resolve())
    env[SLEEP_ENV] = str(sleep if sleep is not None else DEFAULT_SLEEP)
    env[START_ENV] = str(DEFAULT_START_DELAY if start_delay is None else start_delay)
    env[JITTER_ENV] = ",".join(str(x) for x in DEFAULT_JITTER)
    return ["uv", "run", "python", str(path), *flags], env