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
DEFAULT_SLEEP = 6.0

SCRIPT = '''"""由 nail-media-ai 生成的采集入口：只改翻页间隔，其余行为与 main.py 一致。"""
import asyncio
import io
import os
import sys

if sys.stdout and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import config
from cmd_arg.arg import parse_cmd
from main import CrawlerFactory


async def run() -> None:
    await parse_cmd()
    # 解析完参数再放慢节奏：夹在两次翻页之间，降低被风控的概率
    config.CRAWLER_MAX_SLEEP_SEC = float(os.environ.get("{sleep_env}", "{default}"))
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
    content = SCRIPT.format(sleep_env=SLEEP_ENV, default=DEFAULT_SLEEP)
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        path.write_text(content, encoding="utf-8")
    return path


def command(root, project, flags, *, sleep: float | None = None):
    """构造 `uv run python <脚本> <flags...>`，并把间隔通过环境变量传进去。"""
    path = write_script(root)
    env = os.environ.copy()
    env.pop("VIRTUAL_ENV", None)
    env["PYTHONPATH"] = str(Path(project).resolve())
    env[SLEEP_ENV] = str(sleep if sleep is not None else DEFAULT_SLEEP)
    return ["uv", "run", "python", str(path), *flags], env