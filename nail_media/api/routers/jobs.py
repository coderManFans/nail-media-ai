"""后台作业路由：状态、启动与取消。"""
from fastapi import FastAPI, HTTPException, Request

from nail_media.api.schemas import JobInput
from nail_media.service.collection import sessions
from nail_media.task import collection_admin


def register(app: FastAPI, ctx) -> None:
    @app.get('/api/jobs')
    def job_status():
        return ctx.jobs.status()

    def check_collection_login(task_id):
        """采集任务必须先登录对应平台；不再是"勾一个授权框"。"""
        tasks = {task['id']: task for task in collection_admin.read().get('tasks', [])}
        task = tasks.get(task_id)
        if task is None:
            raise HTTPException(404, 'Task not found')
        mode = sessions.task_mode(task)
        try:
            sessions.require_login(task.get('platform'), task.get('project'), mode=mode)
        except PermissionError as exc:
            raise HTTPException(409, str(exc))

    @app.post('/api/jobs')
    def start_job(body: JobInput, request: Request):
        ctx.check_write(request)
        if body.kind in ('collection', 'pipeline', 'resume'):
            ctx.block_in_demo('真实采集与生产流水线')
        if body.kind == 'collection':
            if not body.task_id:
                raise HTTPException(422, 'Missing task')
            check_collection_login(body.task_id)
        try:
            return ctx.jobs.start(body.kind, body.limit, body.authorized, body.task_id,
                                  **({k: v for k, v in body.model_dump(exclude_defaults=True).items()
                                      if k in {'retry_failed','scope','force','review_model','image_sha','full'}}))
        except BlockingIOError:
            raise HTTPException(409, 'Another production job is running')
        except (ValueError, PermissionError) as exc:
            raise HTTPException(400, str(exc))

    @app.post('/api/jobs/cancel')
    def cancel_job(request: Request):
        ctx.check_write(request)
        try:
            return ctx.jobs.cancel()
        except (ValueError, ProcessLookupError):
            raise HTTPException(409, 'No locally managed running job')