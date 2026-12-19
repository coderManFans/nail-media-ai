"""后台作业路由：状态、启动与取消。"""
from fastapi import FastAPI, HTTPException, Request

from nail_media.api.schemas import JobInput


def register(app: FastAPI, ctx) -> None:
    @app.get('/api/jobs')
    def job_status():
        return ctx.jobs.status()

    @app.post('/api/jobs')
    def start_job(body: JobInput, request: Request):
        ctx.check_write(request)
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