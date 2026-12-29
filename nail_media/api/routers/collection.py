"""采集路由：任务配置 CRUD、运行记录、调度启停、采集来源。"""
import fcntl
import json
from collections import deque
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request

from nail_media.api.schemas import CollectionEdit, CollectionTask, SchedulerStart
from nail_media.common.production_lock import production_lock
from nail_media.repository.collection_provenance import query as provenance_query
from nail_media.repository.processing_runs import ProcessingRuns
from nail_media.repository.task_runs import TaskRuns
from nail_media.repository.task_store import TaskStore
from nail_media.service.collection import login_runner, pacing, sessions
from nail_media.task import collection_admin


def register(app: FastAPI, ctx) -> None:
    root = ctx.root

    @app.get('/api/collection/runs')
    def execution_runs(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), task_id: str | None = None):
        return TaskRuns(root).list(limit, offset, task_id)

    @app.get('/api/collection/runs/{run_id}')
    def execution_detail(run_id: str):
        result = TaskRuns(root).get(run_id)
        if result is None:
            raise HTTPException(404, 'Run not found')
        result['stages'] = ProcessingRuns(root).rows(run_id)
        return result

    @app.post('/api/collection/tasks/{task_id}/reset')
    def reset_collection_task(task_id: str, request: Request):
        ctx.block_in_demo('采集任务配置')
        ctx.check_write(request)
        try:
            with production_lock(root):
                store = TaskStore(root/'collection-tasks.sqlite3')
                if not any(t['id'] == task_id for t in collection_admin.read()['tasks']):
                    raise HTTPException(404, 'Task not found')
                if not store.reset(task_id):
                    raise HTTPException(409, 'Task cannot be reset')
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        return {'reset': True}

    def tasks_config():
        """读取采集任务配置（只读）：用于判断平台与 TikTok 的链接清单模式。"""
        try:
            return collection_admin.read().get('tasks', [])
        except (OSError, ValueError):
            return []

    def crawler_project():
        return next((task.get('project') for task in tasks_config() if task.get('project')), None)

    @app.get('/api/collection/sessions')
    def platform_sessions():
        """各平台登录状态与扫码登录进程；采集前必须先登录（小红书/抖音/TikTok 搜索）。"""
        tasks = tasks_config()
        project = crawler_project()
        items = sessions.all_status(project, tasks)
        for item in items:
            running = login_runner.status(item['platform'])
            item['login_supported'] = running['supported']
            item['login_running'] = running['running']
            item['login_started_at'] = running['started_at'] if running['running'] else None
            # 冷却状态提前告诉界面：让"立即执行"按钮自己变灰，而不是点了才被拒
            item['cooldown_seconds'] = int(pacing.wait_remaining(root, item['platform']))
            item['cooldown_strikes'] = pacing.strikes(root, item['platform'])
        return {'items': items}

    @app.post('/api/collection/sessions/{platform}/login', status_code=202)
    def platform_login(platform: str, request: Request):
        """拉起 MediaCrawler 扫码登录（只登录、不采集）。"""
        ctx.block_in_demo('平台登录与真实采集')
        ctx.check_write(request)
        if platform not in sessions.PLATFORMS:
            raise HTTPException(404, 'Platform not found')
        try:
            result = login_runner.start(platform, crawler_project())
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if not result.get('accepted'):
            raise HTTPException(409, result.get('reason') or '登录未启动')
        return result

    @app.delete('/api/collection/sessions/{platform}/login')
    def platform_login_cancel(platform: str, request: Request):
        ctx.check_write(request)
        if platform not in sessions.PLATFORMS:
            raise HTTPException(404, 'Platform not found')
        return login_runner.cancel(platform, crawler_project())

    @app.get('/api/collection/scheduler')
    def scheduler_status():
        return ctx.scheduler_status()

    @app.post('/api/collection/scheduler/start', status_code=202)
    def scheduler_start(request: Request):
        ctx.block_in_demo('采集调度')
        ctx.check_write(request)
        tasks = [task for task in tasks_config() if task.get('enabled')]
        blocked = []
        for task in tasks:
            try:
                sessions.require_login(task.get('platform'), task.get('project'),
                                       mode=sessions.task_mode(task))
            except PermissionError as exc:
                blocked.append(str(exc))
        if blocked:
            raise HTTPException(409, '；'.join(dict.fromkeys(blocked)))
        try:
            return ctx.scheduler_jobs.start(True)
        except BlockingIOError:
            raise HTTPException(409, 'Scheduler running')
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post('/api/collection/runs/{run_id}/resume', status_code=202)
    def processing_resume(run_id: str, request: Request):
        ctx.block_in_demo('真实采集处理')
        ctx.check_write(request)
        original = TaskRuns(root).get(run_id)
        if original is None:
            raise HTTPException(404, 'Run not found')
        if original['state'] not in ('failed', 'blocked', 'success', 'empty_or_filtered'):
            raise HTTPException(409, 'Run cannot resume processing')
        stages = ProcessingRuns(root).rows(run_id)
        if not stages or all(s['status'] == 'success' for s in stages):
            raise HTTPException(409, 'No unfinished processing stages')
        try:
            return ctx.jobs.start('processing_resume', 1, False, run_id)
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.post('/api/collection/scheduler/stop')
    def scheduler_stop(request: Request):
        from nail_media.repository.scheduler_control import SchedulerControl
        ctx.check_write(request)
        SchedulerControl(root).set_enabled(False)
        return ctx.scheduler_status()

    @app.get('/api/collection/tasks')
    def collection_tasks():
        return ctx.collection_tasks()

    @app.get('/api/collection/history')
    def collection_history():
        path = root/'collection-history.jsonl'
        if not path.exists():
            return []
        with path.open() as fp:
            return [json.loads(line) for line in reversed(deque(fp, maxlen=100))]

    @app.post('/api/collection/tasks')
    @app.put('/api/collection/tasks/{task_id}')
    def save_task(body: CollectionTask, request: Request, task_id: str | None = None):
        ctx.block_in_demo('采集任务配置')
        ctx.check_write(request)
        if body.scheduled and not body.enabled:
            body.scheduled = False
        # 四条采集路径必须能区分：指定内容 / 关键词发现 / 本地导入 / 链接清单
        social = body.platform in ('xiaohongshu', 'douyin')
        discover = social and bool(body.specified_ids)
        keyword_search = social and not discover and bool(body.keyword.strip())
        if social and not (discover or keyword_search or body.input.strip()):
            raise HTTPException(422, '小红书/抖音需要选择采集方式：链接或 ID（实时采集）、'
                                     '关键词（按关键词发现）或本地导入目录')
        if discover and len(body.specified_ids) > body.limit:
            raise HTTPException(422, '指定的内容条数不能超过单次采集数量')
        if keyword_search and body.input.strip():
            raise HTTPException(422, '关键词发现与本地导入目录不能同时填写')
        if not body.name.strip():
            raise HTTPException(422, '缺少任务名称')
        if body.platform == 'baidu' and not body.keyword.strip():
            raise HTTPException(422, '百度图片采集需要关键词')
        # TikTok 两条路径：关键词搜索（真实浏览器，需登录）或视频链接清单（离线）。
        # 两者都不填就会“看起来配好了但采不到”，所以保存时就拒绝。
        if body.platform == 'tiktok' and not body.keyword.strip():
            raise HTTPException(422, 'TikTok 需要关键词：关键词搜索用它去平台搜，链接清单用它筛选条目')
        if body.platform == 'tiktok' and body.keyword.strip() and body.input.strip() \
                and not body.input.strip().endswith('.json'):
            raise HTTPException(422, 'TikTok 链接清单必须是 JSON 文件路径')
        root.mkdir(parents=True, exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                cfg = collection_admin.read()
                old = next((t for t in cfg['tasks'] if t['id'] == task_id), None)
                if task_id and old is None:
                    raise HTTPException(404, 'Task not found')
                data = body.model_dump()
                # 实时采集与本地导入互斥：两条路径同时存在会让执行结果不可预期
                if data.get('specified_ids'):
                    data['mode'] = 'detail'
                    data['input'] = ''
                    data.pop('project', None)      # 路径统一由 sessions.project_dir 解析
                elif data.get('keyword', '').strip() and not data.get('input', '').strip() \
                        and data.get('platform') in ('xiaohongshu', 'douyin', 'tiktok'):
                    data['mode'] = 'search'        # 按关键词实时发现
                    data.pop('project', None)
                else:
                    data.pop('mode', None)
                    # 实时任务不能被悄悄改成导入任务（那会变成"看起来配好了但采不到"）
                    if old and old.get('mode') in ('detail', 'search'):
                        raise HTTPException(422, '实时采集任务必须保留链接或 ID，或保留关键词')
                if old:
                    if old['platform'] != body.platform:
                        raise HTTPException(422, 'Platform cannot change')
                    old.update(data)
                else:
                    cfg['tasks'].append(dict(data, id=uuid4().hex))
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        return ctx.collection_tasks()

    @app.delete('/api/collection/tasks/{task_id}')
    def delete_task(task_id: str, request: Request):
        ctx.block_in_demo('采集任务配置')
        ctx.check_write(request)
        root.mkdir(parents=True, exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                cfg = collection_admin.read()
                if not any(t['id'] == task_id for t in cfg['tasks']):
                    raise HTTPException(404, 'Task not found')
                cfg['tasks'] = [t for t in cfg['tasks'] if t['id'] != task_id]
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        return ctx.collection_tasks()

    @app.get('/api/collection')
    def collection():
        cfg = json.loads(Path('config/collection.json').read_text())
        return [{k: t.get(k) for k in ('id', 'platform', 'keyword', 'limit', 'interval_hours', 'enabled', 'mode')} for t in cfg['tasks']]

    @app.put('/api/collection')
    def update_collection(body: list[CollectionEdit], request: Request):
        ctx.block_in_demo('采集任务配置')
        ctx.check_write(request)
        path = Path('config/collection.json')
        root.mkdir(parents=True, exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                cfg = json.loads(path.read_text())
                edits = {t.id: t for t in body}
                if len(edits) != len(body) or set(edits) != {t['id'] for t in cfg['tasks']}:
                    raise HTTPException(422, 'Task IDs must match existing configuration')
                for task in cfg['tasks']:
                    task.update(edits[task['id']].model_dump(exclude={'id'}))
                temp = path.with_suffix('.tmp')
                temp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
                temp.replace(path)
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        return collection()

    @app.get("/api/collection/assets")
    def collection_assets(task_id: str | None = None, run_id: str | None = None, start: float | None = None, end: float | None = None, limit: int = Query(24, ge=1, le=100), offset: int = Query(0, ge=0)):
        if start is not None and end is not None and start >= end:
            raise HTTPException(422, "Invalid collection time range")
        if run_id and TaskRuns(root).get(run_id) is None:
            raise HTTPException(404, "Run not found")
        with ctx.db() as conn:
            return provenance_query(conn, task_id=task_id, run_id=run_id, start=start, end=end, limit=limit, offset=offset)