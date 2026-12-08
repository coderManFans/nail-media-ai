"""Local read-only media API. Bind to loopback unless protected by authentication."""
import os
import io
import json
import sqlite3
from pathlib import Path
from threading import Lock
from fastapi import FastAPI, HTTPException, Query, UploadFile, File
from fastapi.responses import FileResponse
from PIL import Image
from .visual_search import Encoder, search, DEFAULT_MODEL, DEFAULT_WEIGHTS
from .production_pipeline import status
from .local_jobs import Jobs
from fastapi import Request
from pydantic import BaseModel, Field
from typing import Literal
from .tag_schema import TagsV2
from pydantic import ValidationError
import fcntl
from . import tag_dictionary, collection_admin
from uuid import uuid4
from .task_store import TaskStore
from .task_runs import TaskRuns
from .processing_runs import ProcessingRuns
from .production_lock import production_lock
from .scheduler_control import SchedulerControl
from .scheduler_jobs import SchedulerJobs

class DictionaryEdit(BaseModel):
    category: Literal['colors','styles','nail_shape']
    code: str = Field(min_length=1,max_length=80)
    label: str = Field(default='',max_length=80)
    enabled: bool = True
    operation: Literal['create','update','delete'] = 'update'

class JobInput(BaseModel):
    kind: Literal['index','tags','review','recommend','pipeline','resume','collection','nail_part_review']
    limit: int = Field(default=10,ge=1,le=100)
    authorized: bool = False
    task_id: str | None = None
    retry_failed: bool = False
    scope: Literal['anomaly','foot','all','selected'] = 'anomaly'
    force: bool = False
    full: bool = False
    review_model: Literal['qwen2.5vl:7b','qwen3.5:9b'] | None = None
    image_sha: str | None = Field(default=None,pattern=r'^[a-f0-9]{64}class SchedulerStart(BaseModel):
    authorized: bool = False

class CollectionEdit(BaseModel):
    id: str
    keyword: str = Field(max_length=200)
    limit: int = Field(ge=1,le=20)
    interval_hours: int = Field(ge=1,le=8760)
    enabled: bool

class CollectionTask(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    platform: Literal['baidu','xiaohongshu','douyin','tiktok']
    keyword: str = Field(default='',max_length=200)
    input: str = Field(default='',max_length=1000)
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(default_factory=list, max_length=5)

def create_app(root=None):
    root=Path(root or os.environ.get("NAIL_MEDIA_ROOT","runtime/media-library")).resolve()
    app=FastAPI(title="Nail Media AI")
    lock=Lock()
    jobs=Jobs(root)
    scheduler_jobs=SchedulerJobs(root)
    @app.get('/api/jobs')
    def job_status():
        return jobs.status()
    @app.post('/api/jobs')
    def start_job(body:JobInput, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        try:
            return jobs.start(body.kind,body.limit,body.authorized,body.task_id,**({k:v for k,v in body.model_dump(exclude_defaults=True).items() if k in {'retry_failed','scope','force','review_model','image_sha','full'}}))
        except BlockingIOError:
            raise HTTPException(409,'Another production job is running')
        except (ValueError,PermissionError) as exc:
            raise HTTPException(400,str(exc))
    @app.put('/api/assets/{sha}/review')
    def manual_review(sha:str, body:TagsV2, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        result=body.result()
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    if not conn.execute('SELECT 1 FROM crawler_assets WHERE sha256=?',(sha,)).fetchone():
                        raise HTTPException(404,'Asset not found')
                    conn.execute('CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)')
                    conn.execute('INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)',(sha,json.dumps(result,ensure_ascii=False)))
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return result
    def check_write(request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
    @app.get('/api/nail-part-candidates')
    def nail_part_candidates(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'nail_part_candidates' not in tables:
                return {"total":0,"items":[]}
            total=conn.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
            rows=conn.execute("SELECT image_sha,source_model,review_model,state,payload,updated_at FROM nail_part_candidates ORDER BY updated_at DESC,image_sha LIMIT ? OFFSET ?",(limit,offset))
            return {"total":total,"items":[{"image_sha":sha,"source_model":source,"review_model":model,"state":state,"candidate":json.loads(payload),"updated_at":updated} for sha,source,model,state,payload,updated in rows]}
    @app.post('/api/nail-part-candidates/{sha}/confirm')
    def confirm_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    row=conn.execute("SELECT source_payload,payload,state FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model)).fetchone()
                    if not row or row[2]!='review':
                        raise HTTPException(409,'Candidate unavailable')
                    conn.execute("CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    if conn.execute("SELECT 1 FROM manual_tags WHERE image_sha=?",(sha,)).fetchone():
                        raise HTTPException(409,'Manual tags already exist')
                    current=conn.execute("SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version='v2'",(sha,source_model)).fetchone()
                    if not current or current[0]!=row[0]:
                        raise HTTPException(409,'Source tags changed')
                    from .nail_part_review import PartResult
                    candidate=json.loads(row[1])
                    part=PartResult.model_validate({k:v for k,v in candidate.items() if k not in ('original_part','full_tags')})
                    if part.nail_part=='unknown':
                        raise HTTPException(409,'Unknown part cannot be confirmed')
                    original=json.loads(row[0])
                    if 'full_tags' in candidate:
                        original=candidate['full_tags']
                    original['nail_part']=part.nail_part
                    result=TagsV2.model_validate({k:v for k,v in original.items() if k in TagsV2.model_fields}).result()
                    conn.execute("INSERT INTO manual_tags(image_sha,payload) VALUES (?,?)",(sha,json.dumps(result,ensure_ascii=False)))
                    conn.execute("UPDATE nail_part_candidates SET state='confirmed' WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model))
                    return result
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.post('/api/nail-part-candidates/{sha}/reject')
    def reject_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    changed=conn.execute("UPDATE nail_part_candidates SET state='rejected' WHERE image_sha=? AND source_model=? AND review_model=? AND state='review'",(sha,source_model,review_model)).rowcount
                    if not changed:
                        raise HTTPException(409,'Candidate unavailable')
                    return {"rejected":True}
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.get('/api/nail-part-candidates/{sha}/history')
    def nail_part_history(sha:str):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='nail_part_history'").fetchone():
                return {"items":[]}
            rows=conn.execute("SELECT source_model,review_model,state,payload,updated_at FROM nail_part_history WHERE image_sha=? ORDER BY id DESC LIMIT 100",(sha,))
            return {"items":[{"source_model":s,"review_model":m,"state":st,"candidate":json.loads(p),"updated_at":t} for s,m,st,p,t in rows]}
    @app.post('/api/jobs/cancel')
    def cancel_job(request:Request):
        check_write(request)
        try:
            return jobs.cancel()
        except (ValueError,ProcessLookupError):
            raise HTTPException(409,'No locally managed running job')
    @app.get('/api/collection/runs')
    def execution_runs(limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0),task_id:str|None=None):
        return TaskRuns(root).list(limit,offset,task_id)
    @app.get('/api/collection/runs/{run_id}')
    def execution_detail(run_id:str):
        result=TaskRuns(root).get(run_id)
        if result is None:
            raise HTTPException(404,'Run not found')
        result['stages']=ProcessingRuns(root).rows(run_id)
        return result
    @app.post('/api/collection/tasks/{task_id}/reset')
    def reset_collection_task(task_id:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                store=TaskStore(root/'collection-tasks.sqlite3')
                if not any(t['id']==task_id for t in collection_admin.read()['tasks']):
                    raise HTTPException(404,'Task not found')
                if not store.reset(task_id):
                    raise HTTPException(409,'Task cannot be reset')
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return {'reset':True}
    @app.get('/api/collection/scheduler')
    def scheduler_status():
        control=SchedulerControl(root)
        with (root/'scheduler-worker.lock').open('a') as worker:
            try:
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                active=False
            except BlockingIOError:
                active=True
        return {'enabled':control.enabled(),'worker_active':active}
    @app.post('/api/collection/scheduler/start',status_code=202)
    def scheduler_start(body:SchedulerStart,request:Request):
        check_write(request)
        try:
            return scheduler_jobs.start(body.authorized)
        except BlockingIOError:
            raise HTTPException(409,'Scheduler running')
        except PermissionError:
            raise HTTPException(403,'Confirm collection authorization')
        except ValueError as exc:
            raise HTTPException(400,str(exc))
    @app.post('/api/collection/runs/{run_id}/resume',status_code=202)
    def processing_resume(run_id:str,request:Request):
        check_write(request)
        original=TaskRuns(root).get(run_id)
        if original is None:
            raise HTTPException(404,'Run not found')
        if original['state'] not in ('failed','blocked','success','empty_or_filtered'):
            raise HTTPException(409,'Run cannot resume processing')
        stages=ProcessingRuns(root).rows(run_id)
        if not stages or all(s['status']=='success' for s in stages):
            raise HTTPException(409,'No unfinished processing stages')
        try:
            return jobs.start('processing_resume',1,False,run_id)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        except ValueError as exc:
            raise HTTPException(409,str(exc))
    @app.post('/api/collection/scheduler/stop')
    def scheduler_stop(request:Request):
        check_write(request)
        SchedulerControl(root).set_enabled(False)
        return scheduler_status()
    @app.get('/api/collection/tasks')
    def collection_tasks():
        tasks=collection_admin.read()['tasks']
        path=root/'collection-tasks.sqlite3'
        states={t['id']:t for t in TaskStore(path).rows()} if path.exists() else {}
        return [{**t,"execution":states.get(t['id'],{})} for t in tasks]
    @app.get('/api/collection/history')
    def collection_history():
        from collections import deque
        path=root/'collection-history.jsonl'
        if not path.exists(): return []
        with path.open() as fp:
            return [json.loads(line) for line in reversed(deque(fp,maxlen=100))]
    @app.post('/api/collection/tasks')
    @app.put('/api/collection/tasks/{task_id}')
    def save_task(body:CollectionTask,request:Request,task_id:str|None=None):
        check_write(request)
        if body.scheduled and not body.enabled:
            body.scheduled=False
        if not body.name.strip() or (body.platform in ('baidu','tiktok') and not body.keyword.strip()) or (body.platform!='baidu' and not body.input.strip()):
            raise HTTPException(422,'Missing task configuration')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                old=next((t for t in cfg['tasks'] if t['id']==task_id),None)
                if task_id and old is None: raise HTTPException(404,'Task not found')
                if old and old.get('mode')=='detail': raise HTTPException(422,'Existing detail tasks require original configuration')
                data=body.model_dump()
                if old:
                    if old['platform']!=body.platform: raise HTTPException(422,'Platform cannot change')
                    old.update(data)
                else:
                    cfg['tasks'].append(dict(data,id=uuid4().hex))
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.delete('/api/collection/tasks/{task_id}')
    def delete_task(task_id:str,request:Request):
        check_write(request)
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                if not any(t['id']==task_id for t in cfg['tasks']): raise HTTPException(404,'Task not found')
                cfg['tasks']=[t for t in cfg['tasks'] if t['id']!=task_id]
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.get('/api/collection')
    def collection():
        cfg=json.loads(Path('config/collection.json').read_text())
        return [{k:t.get(k) for k in ('id','platform','keyword','limit','interval_hours','enabled','mode')} for t in cfg['tasks']]
    @app.put('/api/collection')
    def update_collection(body:list[CollectionEdit],request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        path=Path('config/collection.json')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=json.loads(path.read_text())
                edits={t.id:t for t in body}
                if len(edits)!=len(body) or set(edits)!={t['id'] for t in cfg['tasks']}:
                    raise HTTPException(422,'Task IDs must match existing configuration')
                for task in cfg['tasks']:
                    task.update(edits[task['id']].model_dump(exclude={'id'}))
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
                temp.replace(path)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection()
    @app.get('/api/tag-dictionary')
    def dictionary():
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        return tag_dictionary.list_tags(root/'catalog.sqlite3')
    @app.post('/api/tag-dictionary')
    def edit_dictionary(body:DictionaryEdit,request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        try:
            return tag_dictionary.change(root/'catalog.sqlite3',**body.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Duplicate tag code or label')
        except KeyError:
            raise HTTPException(404,'Tag not found')
        except ValueError as exc:
            raise HTTPException(422,str(exc))
    @app.get('/api/tag-schema')
    def tag_schema():
        return TagsV2.model_json_schema()
    encoder=None
    identity=DEFAULT_MODEL+":"+DEFAULT_WEIGHTS+":v1"
    def get_encoder():
        nonlocal encoder
        if encoder is None:
            encoder=Encoder()
        return encoder
    def db():
        path=root/"catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503,"Catalog not initialized")
        return sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    @app.get("/api/health")
    def health():
        return {"ready":(root/"catalog.sqlite3").is_file()}
    @app.get("/api/statistics")
    def statistics():
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {t:conn.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] if t in tables else 0 for t in ("crawler_assets","video_assets","image_clusters","image_tags","image_vectors","tag_review_queue")}
    @app.get("/api/collection/assets")
    def collection_assets(task_id:str|None=None,run_id:str|None=None,start:float|None=None,end:float|None=None,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        if start is not None and end is not None and start>=end:
            raise HTTPException(422,"Invalid collection time range")
        if run_id and TaskRuns(root).get(run_id) is None:
            raise HTTPException(404,"Run not found")
        with db() as conn:
            return query(conn,task_id=task_id,run_id=run_id,start=start,end=end,limit=limit,offset=offset)
    @app.get("/api/assets/{sha}/provenance")
    def asset_provenance(sha:str,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        with db() as conn:
            return query(conn,asset_sha=sha,limit=limit,offset=offset)
    @app.get("/api/assets")
    def assets(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0),state:str="",platform:str="",keyword:str="",task_id:str="",run_id:str="",start:float|None=None,end:float|None=None):
        import math
        if any(v is not None and not math.isfinite(v) for v in (start,end)) or (start is not None and end is not None and start>=end):
            raise HTTPException(422,"Invalid collection time range")
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total":0,"items":[]}
            join=" LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            clauses=[]
            args=[]
            if state:
                status_expr="COALESCE(t.status,'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr="CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE "+status_expr+" END"
                clauses.append("("+status_expr+")=?")
                args.append(state)
            filters=[]
            for col,op,val in (("platform","=",platform),("keyword","=",keyword),("task_id","=",task_id),("run_id","=",run_id),("collected_at",">=",start),("collected_at","<",end)):
                if val is not None and val!="":
                    filters.append("e."+col+op+"?")
                    args.append(val)
            if filters:
                if "collection_asset_events" not in tables:
                    return {"total":0,"items":[]}
                clauses.append("EXISTS (SELECT 1 FROM collection_asset_events e WHERE e.asset_sha=a.sha256 AND "+" AND ".join(filters)+")")
            latest="(SELECT MAX(e.collected_at) FROM collection_asset_events e WHERE e.asset_sha=a.sha256)" if "collection_asset_events" in tables else "NULL"
            where=" WHERE "+" AND ".join(clauses) if clauses else ""
            base=" FROM crawler_assets a"+join+where
            total=conn.execute("SELECT COUNT(*)"+base,args).fetchone()[0]
            rows=conn.execute("SELECT a.sha256,a.payload,"+("t.status,t.payload" if join else "NULL,NULL")+","+latest+" AS latest_collection"+base+" ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?",(*args,limit,offset))
            items=[]
            for sha,raw,status_value,tags,collected_at in rows:
                asset=json.loads(raw)
                manual=conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?",(sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags=manual[0]
                items.append({"image_sha":sha,"collected_at":collected_at,"width":asset.get("width"),"height":asset.get("height"),"status":"manual" if manual else (status_value or "pending"),"tags":json.loads(tags) if tags else {}})
            return {"total":total,"items":items}
    @app.get("/api/reviews")
    def reviews(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_review_queue'").fetchone():
                return []
            return [{"image_sha":sha,"primary_model":primary,"backup_model":backup,"state":state,"detail":json.loads(raw)} for sha,primary,backup,state,raw in conn.execute("SELECT image_sha,primary_model,backup_model,state,payload FROM tag_review_queue ORDER BY image_sha LIMIT ? OFFSET ?",(limit,offset))]
    @app.get("/api/pipeline")
    def pipeline():
        return status(root)
    @app.get("/api/images/{sha}")
    def image(sha:str):
        with db() as conn:
            row=conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?",(sha,)).fetchone()
        if not row:
            raise HTTPException(404,"Image not found")
        path=root/"images"/Path(json.loads(row[0])["path"]).name
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404,"Image not found")
        return FileResponse(path)
    def retrieve(query,limit,color,style,shape,include_unreviewed):
        try:
            return search(root,identity,query,limit=limit,color=color,style=style,shape=shape,eligible_only=not include_unreviewed)
        except sqlite3.OperationalError:
            raise HTTPException(503,"Search index not initialized")
    @app.get("/api/search")
    def text_search(q:str=Query("",max_length=300),limit:int=Query(20,ge=1,le=100),color:str|None=None,style:str|None=None,shape:str|None=None,include_unreviewed:bool=False):
        query=None
        if q.strip():
            with lock:
                query=get_encoder().text(q)
        return retrieve(query,limit,color,style,shape,include_unreviewed)
    @app.post("/api/search/image")
    def image_search(file:UploadFile=File(...),limit:int=Query(20,ge=1,le=100)):
        raw=file.file.read(10*1024*1024+1)
        if len(raw)>10*1024*1024:
            raise HTTPException(413,"Image too large")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.width*img.height>25_000_000 or img.format not in ("JPEG","PNG","WEBP"):
                    raise ValueError("Invalid image")
                img.load()
                with lock:
                    query=get_encoder().image(img)
        except (ValueError,OSError,Image.DecompressionBombError):
            raise HTTPException(400,"Invalid image")
        return retrieve(query,limit,None,None,None,False)
    return app

app=create_app()
)

class SchedulerStart(BaseModel):
    authorized: bool = False

class CollectionEdit(BaseModel):
    id: str
    keyword: str = Field(max_length=200)
    limit: int = Field(ge=1,le=20)
    interval_hours: int = Field(ge=1,le=8760)
    enabled: bool

class CollectionTask(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    platform: Literal['baidu','xiaohongshu','douyin','tiktok']
    keyword: str = Field(default='',max_length=200)
    input: str = Field(default='',max_length=1000)
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(default_factory=list, max_length=5)

def create_app(root=None):
    root=Path(root or os.environ.get("NAIL_MEDIA_ROOT","runtime/media-library")).resolve()
    app=FastAPI(title="Nail Media AI")
    lock=Lock()
    jobs=Jobs(root)
    scheduler_jobs=SchedulerJobs(root)
    @app.get('/api/jobs')
    def job_status():
        return jobs.status()
    @app.post('/api/jobs')
    def start_job(body:JobInput, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        try:
            return jobs.start(body.kind,body.limit,body.authorized,body.task_id,**({k:v for k,v in body.model_dump(exclude_defaults=True).items() if k in {'retry_failed','scope','force','review_model','image_sha','full'}}))
        except BlockingIOError:
            raise HTTPException(409,'Another production job is running')
        except (ValueError,PermissionError) as exc:
            raise HTTPException(400,str(exc))
    @app.put('/api/assets/{sha}/review')
    def manual_review(sha:str, body:TagsV2, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        result=body.result()
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    if not conn.execute('SELECT 1 FROM crawler_assets WHERE sha256=?',(sha,)).fetchone():
                        raise HTTPException(404,'Asset not found')
                    conn.execute('CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)')
                    conn.execute('INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)',(sha,json.dumps(result,ensure_ascii=False)))
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return result
    def check_write(request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
    @app.get('/api/nail-part-candidates')
    def nail_part_candidates(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'nail_part_candidates' not in tables:
                return {"total":0,"items":[]}
            total=conn.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
            rows=conn.execute("SELECT image_sha,source_model,review_model,state,payload,updated_at FROM nail_part_candidates ORDER BY updated_at DESC,image_sha LIMIT ? OFFSET ?",(limit,offset))
            return {"total":total,"items":[{"image_sha":sha,"source_model":source,"review_model":model,"state":state,"candidate":json.loads(payload),"updated_at":updated} for sha,source,model,state,payload,updated in rows]}
    @app.post('/api/nail-part-candidates/{sha}/confirm')
    def confirm_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    row=conn.execute("SELECT source_payload,payload,state FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model)).fetchone()
                    if not row or row[2]!='review':
                        raise HTTPException(409,'Candidate unavailable')
                    conn.execute("CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    if conn.execute("SELECT 1 FROM manual_tags WHERE image_sha=?",(sha,)).fetchone():
                        raise HTTPException(409,'Manual tags already exist')
                    current=conn.execute("SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version='v2'",(sha,source_model)).fetchone()
                    if not current or current[0]!=row[0]:
                        raise HTTPException(409,'Source tags changed')
                    from .nail_part_review import PartResult
                    candidate=json.loads(row[1])
                    part=PartResult.model_validate({k:v for k,v in candidate.items() if k!='original_part'})
                    if part.nail_part=='unknown':
                        raise HTTPException(409,'Unknown part cannot be confirmed')
                    original=json.loads(row[0])
                    original['nail_part']=part.nail_part
                    result=TagsV2.model_validate({k:v for k,v in original.items() if k in TagsV2.model_fields}).result()
                    conn.execute("INSERT INTO manual_tags(image_sha,payload) VALUES (?,?)",(sha,json.dumps(result,ensure_ascii=False)))
                    conn.execute("UPDATE nail_part_candidates SET state='confirmed' WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model))
                    return result
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.post('/api/jobs/cancel')
    def cancel_job(request:Request):
        check_write(request)
        try:
            return jobs.cancel()
        except (ValueError,ProcessLookupError):
            raise HTTPException(409,'No locally managed running job')
    @app.get('/api/collection/runs')
    def execution_runs(limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0),task_id:str|None=None):
        return TaskRuns(root).list(limit,offset,task_id)
    @app.get('/api/collection/runs/{run_id}')
    def execution_detail(run_id:str):
        result=TaskRuns(root).get(run_id)
        if result is None:
            raise HTTPException(404,'Run not found')
        result['stages']=ProcessingRuns(root).rows(run_id)
        return result
    @app.post('/api/collection/tasks/{task_id}/reset')
    def reset_collection_task(task_id:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                store=TaskStore(root/'collection-tasks.sqlite3')
                if not any(t['id']==task_id for t in collection_admin.read()['tasks']):
                    raise HTTPException(404,'Task not found')
                if not store.reset(task_id):
                    raise HTTPException(409,'Task cannot be reset')
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return {'reset':True}
    @app.get('/api/collection/scheduler')
    def scheduler_status():
        control=SchedulerControl(root)
        with (root/'scheduler-worker.lock').open('a') as worker:
            try:
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                active=False
            except BlockingIOError:
                active=True
        return {'enabled':control.enabled(),'worker_active':active}
    @app.post('/api/collection/scheduler/start',status_code=202)
    def scheduler_start(body:SchedulerStart,request:Request):
        check_write(request)
        try:
            return scheduler_jobs.start(body.authorized)
        except BlockingIOError:
            raise HTTPException(409,'Scheduler running')
        except PermissionError:
            raise HTTPException(403,'Confirm collection authorization')
        except ValueError as exc:
            raise HTTPException(400,str(exc))
    @app.post('/api/collection/runs/{run_id}/resume',status_code=202)
    def processing_resume(run_id:str,request:Request):
        check_write(request)
        original=TaskRuns(root).get(run_id)
        if original is None:
            raise HTTPException(404,'Run not found')
        if original['state'] not in ('failed','blocked','success','empty_or_filtered'):
            raise HTTPException(409,'Run cannot resume processing')
        stages=ProcessingRuns(root).rows(run_id)
        if not stages or all(s['status']=='success' for s in stages):
            raise HTTPException(409,'No unfinished processing stages')
        try:
            return jobs.start('processing_resume',1,False,run_id)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        except ValueError as exc:
            raise HTTPException(409,str(exc))
    @app.post('/api/collection/scheduler/stop')
    def scheduler_stop(request:Request):
        check_write(request)
        SchedulerControl(root).set_enabled(False)
        return scheduler_status()
    @app.get('/api/collection/tasks')
    def collection_tasks():
        tasks=collection_admin.read()['tasks']
        path=root/'collection-tasks.sqlite3'
        states={t['id']:t for t in TaskStore(path).rows()} if path.exists() else {}
        return [{**t,"execution":states.get(t['id'],{})} for t in tasks]
    @app.get('/api/collection/history')
    def collection_history():
        from collections import deque
        path=root/'collection-history.jsonl'
        if not path.exists(): return []
        with path.open() as fp:
            return [json.loads(line) for line in reversed(deque(fp,maxlen=100))]
    @app.post('/api/collection/tasks')
    @app.put('/api/collection/tasks/{task_id}')
    def save_task(body:CollectionTask,request:Request,task_id:str|None=None):
        check_write(request)
        if body.scheduled and not body.enabled:
            body.scheduled=False
        if not body.name.strip() or (body.platform in ('baidu','tiktok') and not body.keyword.strip()) or (body.platform!='baidu' and not body.input.strip()):
            raise HTTPException(422,'Missing task configuration')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                old=next((t for t in cfg['tasks'] if t['id']==task_id),None)
                if task_id and old is None: raise HTTPException(404,'Task not found')
                if old and old.get('mode')=='detail': raise HTTPException(422,'Existing detail tasks require original configuration')
                data=body.model_dump()
                if old:
                    if old['platform']!=body.platform: raise HTTPException(422,'Platform cannot change')
                    old.update(data)
                else:
                    cfg['tasks'].append(dict(data,id=uuid4().hex))
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.delete('/api/collection/tasks/{task_id}')
    def delete_task(task_id:str,request:Request):
        check_write(request)
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                if not any(t['id']==task_id for t in cfg['tasks']): raise HTTPException(404,'Task not found')
                cfg['tasks']=[t for t in cfg['tasks'] if t['id']!=task_id]
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.get('/api/collection')
    def collection():
        cfg=json.loads(Path('config/collection.json').read_text())
        return [{k:t.get(k) for k in ('id','platform','keyword','limit','interval_hours','enabled','mode')} for t in cfg['tasks']]
    @app.put('/api/collection')
    def update_collection(body:list[CollectionEdit],request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        path=Path('config/collection.json')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=json.loads(path.read_text())
                edits={t.id:t for t in body}
                if len(edits)!=len(body) or set(edits)!={t['id'] for t in cfg['tasks']}:
                    raise HTTPException(422,'Task IDs must match existing configuration')
                for task in cfg['tasks']:
                    task.update(edits[task['id']].model_dump(exclude={'id'}))
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
                temp.replace(path)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection()
    @app.get('/api/tag-dictionary')
    def dictionary():
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        return tag_dictionary.list_tags(root/'catalog.sqlite3')
    @app.post('/api/tag-dictionary')
    def edit_dictionary(body:DictionaryEdit,request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        try:
            return tag_dictionary.change(root/'catalog.sqlite3',**body.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Duplicate tag code or label')
        except KeyError:
            raise HTTPException(404,'Tag not found')
        except ValueError as exc:
            raise HTTPException(422,str(exc))
    @app.get('/api/tag-schema')
    def tag_schema():
        return TagsV2.model_json_schema()
    encoder=None
    identity=DEFAULT_MODEL+":"+DEFAULT_WEIGHTS+":v1"
    def get_encoder():
        nonlocal encoder
        if encoder is None:
            encoder=Encoder()
        return encoder
    def db():
        path=root/"catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503,"Catalog not initialized")
        return sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    @app.get("/api/health")
    def health():
        return {"ready":(root/"catalog.sqlite3").is_file()}
    @app.get("/api/statistics")
    def statistics():
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {t:conn.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] if t in tables else 0 for t in ("crawler_assets","video_assets","image_clusters","image_tags","image_vectors","tag_review_queue")}
    @app.get("/api/collection/assets")
    def collection_assets(task_id:str|None=None,run_id:str|None=None,start:float|None=None,end:float|None=None,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        if start is not None and end is not None and start>=end:
            raise HTTPException(422,"Invalid collection time range")
        if run_id and TaskRuns(root).get(run_id) is None:
            raise HTTPException(404,"Run not found")
        with db() as conn:
            return query(conn,task_id=task_id,run_id=run_id,start=start,end=end,limit=limit,offset=offset)
    @app.get("/api/assets/{sha}/provenance")
    def asset_provenance(sha:str,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        with db() as conn:
            return query(conn,asset_sha=sha,limit=limit,offset=offset)
    @app.get("/api/assets")
    def assets(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0),state:str="",platform:str="",keyword:str="",task_id:str="",run_id:str="",start:float|None=None,end:float|None=None):
        import math
        if any(v is not None and not math.isfinite(v) for v in (start,end)) or (start is not None and end is not None and start>=end):
            raise HTTPException(422,"Invalid collection time range")
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total":0,"items":[]}
            join=" LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            clauses=[]
            args=[]
            if state:
                status_expr="COALESCE(t.status,'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr="CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE "+status_expr+" END"
                clauses.append("("+status_expr+")=?")
                args.append(state)
            filters=[]
            for col,op,val in (("platform","=",platform),("keyword","=",keyword),("task_id","=",task_id),("run_id","=",run_id),("collected_at",">=",start),("collected_at","<",end)):
                if val is not None and val!="":
                    filters.append("e."+col+op+"?")
                    args.append(val)
            if filters:
                if "collection_asset_events" not in tables:
                    return {"total":0,"items":[]}
                clauses.append("EXISTS (SELECT 1 FROM collection_asset_events e WHERE e.asset_sha=a.sha256 AND "+" AND ".join(filters)+")")
            latest="(SELECT MAX(e.collected_at) FROM collection_asset_events e WHERE e.asset_sha=a.sha256)" if "collection_asset_events" in tables else "NULL"
            where=" WHERE "+" AND ".join(clauses) if clauses else ""
            base=" FROM crawler_assets a"+join+where
            total=conn.execute("SELECT COUNT(*)"+base,args).fetchone()[0]
            rows=conn.execute("SELECT a.sha256,a.payload,"+("t.status,t.payload" if join else "NULL,NULL")+","+latest+" AS latest_collection"+base+" ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?",(*args,limit,offset))
            items=[]
            for sha,raw,status_value,tags,collected_at in rows:
                asset=json.loads(raw)
                manual=conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?",(sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags=manual[0]
                items.append({"image_sha":sha,"collected_at":collected_at,"width":asset.get("width"),"height":asset.get("height"),"status":"manual" if manual else (status_value or "pending"),"tags":json.loads(tags) if tags else {}})
            return {"total":total,"items":items}
    @app.get("/api/reviews")
    def reviews(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_review_queue'").fetchone():
                return []
            return [{"image_sha":sha,"primary_model":primary,"backup_model":backup,"state":state,"detail":json.loads(raw)} for sha,primary,backup,state,raw in conn.execute("SELECT image_sha,primary_model,backup_model,state,payload FROM tag_review_queue ORDER BY image_sha LIMIT ? OFFSET ?",(limit,offset))]
    @app.get("/api/pipeline")
    def pipeline():
        return status(root)
    @app.get("/api/images/{sha}")
    def image(sha:str):
        with db() as conn:
            row=conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?",(sha,)).fetchone()
        if not row:
            raise HTTPException(404,"Image not found")
        path=root/"images"/Path(json.loads(row[0])["path"]).name
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404,"Image not found")
        return FileResponse(path)
    def retrieve(query,limit,color,style,shape,include_unreviewed):
        try:
            return search(root,identity,query,limit=limit,color=color,style=style,shape=shape,eligible_only=not include_unreviewed)
        except sqlite3.OperationalError:
            raise HTTPException(503,"Search index not initialized")
    @app.get("/api/search")
    def text_search(q:str=Query("",max_length=300),limit:int=Query(20,ge=1,le=100),color:str|None=None,style:str|None=None,shape:str|None=None,include_unreviewed:bool=False):
        query=None
        if q.strip():
            with lock:
                query=get_encoder().text(q)
        return retrieve(query,limit,color,style,shape,include_unreviewed)
    @app.post("/api/search/image")
    def image_search(file:UploadFile=File(...),limit:int=Query(20,ge=1,le=100)):
        raw=file.file.read(10*1024*1024+1)
        if len(raw)>10*1024*1024:
            raise HTTPException(413,"Image too large")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.width*img.height>25_000_000 or img.format not in ("JPEG","PNG","WEBP"):
                    raise ValueError("Invalid image")
                img.load()
                with lock:
                    query=get_encoder().image(img)
        except (ValueError,OSError,Image.DecompressionBombError):
            raise HTTPException(400,"Invalid image")
        return retrieve(query,limit,None,None,None,False)
    return app

app=create_app()
)

class SchedulerStart(BaseModel):
    authorized: bool = False

class CollectionEdit(BaseModel):
    id: str
    keyword: str = Field(max_length=200)
    limit: int = Field(ge=1,le=20)
    interval_hours: int = Field(ge=1,le=8760)
    enabled: bool

class CollectionTask(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    platform: Literal['baidu','xiaohongshu','douyin','tiktok']
    keyword: str = Field(default='',max_length=200)
    input: str = Field(default='',max_length=1000)
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(default_factory=list, max_length=5)

def create_app(root=None):
    root=Path(root or os.environ.get("NAIL_MEDIA_ROOT","runtime/media-library")).resolve()
    app=FastAPI(title="Nail Media AI")
    lock=Lock()
    jobs=Jobs(root)
    scheduler_jobs=SchedulerJobs(root)
    @app.get('/api/jobs')
    def job_status():
        return jobs.status()
    @app.post('/api/jobs')
    def start_job(body:JobInput, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        try:
            return jobs.start(body.kind,body.limit,body.authorized,body.task_id,**({k:v for k,v in body.model_dump(exclude_defaults=True).items() if k in {'retry_failed','scope','force','review_model','image_sha','full'}}))
        except BlockingIOError:
            raise HTTPException(409,'Another production job is running')
        except (ValueError,PermissionError) as exc:
            raise HTTPException(400,str(exc))
    @app.put('/api/assets/{sha}/review')
    def manual_review(sha:str, body:TagsV2, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        result=body.result()
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    if not conn.execute('SELECT 1 FROM crawler_assets WHERE sha256=?',(sha,)).fetchone():
                        raise HTTPException(404,'Asset not found')
                    conn.execute('CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)')
                    conn.execute('INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)',(sha,json.dumps(result,ensure_ascii=False)))
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return result
    def check_write(request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
    @app.get('/api/nail-part-candidates')
    def nail_part_candidates(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'nail_part_candidates' not in tables:
                return {"total":0,"items":[]}
            total=conn.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
            rows=conn.execute("SELECT image_sha,source_model,review_model,state,payload,updated_at FROM nail_part_candidates ORDER BY updated_at DESC,image_sha LIMIT ? OFFSET ?",(limit,offset))
            return {"total":total,"items":[{"image_sha":sha,"source_model":source,"review_model":model,"state":state,"candidate":json.loads(payload),"updated_at":updated} for sha,source,model,state,payload,updated in rows]}
    @app.post('/api/nail-part-candidates/{sha}/confirm')
    def confirm_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    row=conn.execute("SELECT source_payload,payload,state FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model)).fetchone()
                    if not row or row[2]!='review':
                        raise HTTPException(409,'Candidate unavailable')
                    conn.execute("CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    if conn.execute("SELECT 1 FROM manual_tags WHERE image_sha=?",(sha,)).fetchone():
                        raise HTTPException(409,'Manual tags already exist')
                    current=conn.execute("SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version='v2'",(sha,source_model)).fetchone()
                    if not current or current[0]!=row[0]:
                        raise HTTPException(409,'Source tags changed')
                    from .nail_part_review import PartResult
                    candidate=json.loads(row[1])
                    part=PartResult.model_validate({k:v for k,v in candidate.items() if k not in ('original_part','full_tags')})
                    if part.nail_part=='unknown':
                        raise HTTPException(409,'Unknown part cannot be confirmed')
                    original=json.loads(row[0])
                    if 'full_tags' in candidate:
                        original=candidate['full_tags']
                    original['nail_part']=part.nail_part
                    result=TagsV2.model_validate({k:v for k,v in original.items() if k in TagsV2.model_fields}).result()
                    conn.execute("INSERT INTO manual_tags(image_sha,payload) VALUES (?,?)",(sha,json.dumps(result,ensure_ascii=False)))
                    conn.execute("UPDATE nail_part_candidates SET state='confirmed' WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model))
                    return result
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.post('/api/nail-part-candidates/{sha}/reject')
    def reject_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    changed=conn.execute("UPDATE nail_part_candidates SET state='rejected' WHERE image_sha=? AND source_model=? AND review_model=? AND state='review'",(sha,source_model,review_model)).rowcount
                    if not changed:
                        raise HTTPException(409,'Candidate unavailable')
                    return {"rejected":True}
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.get('/api/nail-part-candidates/{sha}/history')
    def nail_part_history(sha:str):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='nail_part_history'").fetchone():
                return {"items":[]}
            rows=conn.execute("SELECT source_model,review_model,state,payload,updated_at FROM nail_part_history WHERE image_sha=? ORDER BY id DESC LIMIT 100",(sha,))
            return {"items":[{"source_model":s,"review_model":m,"state":st,"candidate":json.loads(p),"updated_at":t} for s,m,st,p,t in rows]}
    @app.post('/api/jobs/cancel')
    def cancel_job(request:Request):
        check_write(request)
        try:
            return jobs.cancel()
        except (ValueError,ProcessLookupError):
            raise HTTPException(409,'No locally managed running job')
    @app.get('/api/collection/runs')
    def execution_runs(limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0),task_id:str|None=None):
        return TaskRuns(root).list(limit,offset,task_id)
    @app.get('/api/collection/runs/{run_id}')
    def execution_detail(run_id:str):
        result=TaskRuns(root).get(run_id)
        if result is None:
            raise HTTPException(404,'Run not found')
        result['stages']=ProcessingRuns(root).rows(run_id)
        return result
    @app.post('/api/collection/tasks/{task_id}/reset')
    def reset_collection_task(task_id:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                store=TaskStore(root/'collection-tasks.sqlite3')
                if not any(t['id']==task_id for t in collection_admin.read()['tasks']):
                    raise HTTPException(404,'Task not found')
                if not store.reset(task_id):
                    raise HTTPException(409,'Task cannot be reset')
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return {'reset':True}
    @app.get('/api/collection/scheduler')
    def scheduler_status():
        control=SchedulerControl(root)
        with (root/'scheduler-worker.lock').open('a') as worker:
            try:
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                active=False
            except BlockingIOError:
                active=True
        return {'enabled':control.enabled(),'worker_active':active}
    @app.post('/api/collection/scheduler/start',status_code=202)
    def scheduler_start(body:SchedulerStart,request:Request):
        check_write(request)
        try:
            return scheduler_jobs.start(body.authorized)
        except BlockingIOError:
            raise HTTPException(409,'Scheduler running')
        except PermissionError:
            raise HTTPException(403,'Confirm collection authorization')
        except ValueError as exc:
            raise HTTPException(400,str(exc))
    @app.post('/api/collection/runs/{run_id}/resume',status_code=202)
    def processing_resume(run_id:str,request:Request):
        check_write(request)
        original=TaskRuns(root).get(run_id)
        if original is None:
            raise HTTPException(404,'Run not found')
        if original['state'] not in ('failed','blocked','success','empty_or_filtered'):
            raise HTTPException(409,'Run cannot resume processing')
        stages=ProcessingRuns(root).rows(run_id)
        if not stages or all(s['status']=='success' for s in stages):
            raise HTTPException(409,'No unfinished processing stages')
        try:
            return jobs.start('processing_resume',1,False,run_id)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        except ValueError as exc:
            raise HTTPException(409,str(exc))
    @app.post('/api/collection/scheduler/stop')
    def scheduler_stop(request:Request):
        check_write(request)
        SchedulerControl(root).set_enabled(False)
        return scheduler_status()
    @app.get('/api/collection/tasks')
    def collection_tasks():
        tasks=collection_admin.read()['tasks']
        path=root/'collection-tasks.sqlite3'
        states={t['id']:t for t in TaskStore(path).rows()} if path.exists() else {}
        return [{**t,"execution":states.get(t['id'],{})} for t in tasks]
    @app.get('/api/collection/history')
    def collection_history():
        from collections import deque
        path=root/'collection-history.jsonl'
        if not path.exists(): return []
        with path.open() as fp:
            return [json.loads(line) for line in reversed(deque(fp,maxlen=100))]
    @app.post('/api/collection/tasks')
    @app.put('/api/collection/tasks/{task_id}')
    def save_task(body:CollectionTask,request:Request,task_id:str|None=None):
        check_write(request)
        if body.scheduled and not body.enabled:
            body.scheduled=False
        if not body.name.strip() or (body.platform in ('baidu','tiktok') and not body.keyword.strip()) or (body.platform!='baidu' and not body.input.strip()):
            raise HTTPException(422,'Missing task configuration')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                old=next((t for t in cfg['tasks'] if t['id']==task_id),None)
                if task_id and old is None: raise HTTPException(404,'Task not found')
                if old and old.get('mode')=='detail': raise HTTPException(422,'Existing detail tasks require original configuration')
                data=body.model_dump()
                if old:
                    if old['platform']!=body.platform: raise HTTPException(422,'Platform cannot change')
                    old.update(data)
                else:
                    cfg['tasks'].append(dict(data,id=uuid4().hex))
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.delete('/api/collection/tasks/{task_id}')
    def delete_task(task_id:str,request:Request):
        check_write(request)
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                if not any(t['id']==task_id for t in cfg['tasks']): raise HTTPException(404,'Task not found')
                cfg['tasks']=[t for t in cfg['tasks'] if t['id']!=task_id]
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.get('/api/collection')
    def collection():
        cfg=json.loads(Path('config/collection.json').read_text())
        return [{k:t.get(k) for k in ('id','platform','keyword','limit','interval_hours','enabled','mode')} for t in cfg['tasks']]
    @app.put('/api/collection')
    def update_collection(body:list[CollectionEdit],request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        path=Path('config/collection.json')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=json.loads(path.read_text())
                edits={t.id:t for t in body}
                if len(edits)!=len(body) or set(edits)!={t['id'] for t in cfg['tasks']}:
                    raise HTTPException(422,'Task IDs must match existing configuration')
                for task in cfg['tasks']:
                    task.update(edits[task['id']].model_dump(exclude={'id'}))
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
                temp.replace(path)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection()
    @app.get('/api/tag-dictionary')
    def dictionary():
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        return tag_dictionary.list_tags(root/'catalog.sqlite3')
    @app.post('/api/tag-dictionary')
    def edit_dictionary(body:DictionaryEdit,request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        try:
            return tag_dictionary.change(root/'catalog.sqlite3',**body.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Duplicate tag code or label')
        except KeyError:
            raise HTTPException(404,'Tag not found')
        except ValueError as exc:
            raise HTTPException(422,str(exc))
    @app.get('/api/tag-schema')
    def tag_schema():
        return TagsV2.model_json_schema()
    encoder=None
    identity=DEFAULT_MODEL+":"+DEFAULT_WEIGHTS+":v1"
    def get_encoder():
        nonlocal encoder
        if encoder is None:
            encoder=Encoder()
        return encoder
    def db():
        path=root/"catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503,"Catalog not initialized")
        return sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    @app.get("/api/health")
    def health():
        return {"ready":(root/"catalog.sqlite3").is_file()}
    @app.get("/api/statistics")
    def statistics():
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {t:conn.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] if t in tables else 0 for t in ("crawler_assets","video_assets","image_clusters","image_tags","image_vectors","tag_review_queue")}
    @app.get("/api/collection/assets")
    def collection_assets(task_id:str|None=None,run_id:str|None=None,start:float|None=None,end:float|None=None,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        if start is not None and end is not None and start>=end:
            raise HTTPException(422,"Invalid collection time range")
        if run_id and TaskRuns(root).get(run_id) is None:
            raise HTTPException(404,"Run not found")
        with db() as conn:
            return query(conn,task_id=task_id,run_id=run_id,start=start,end=end,limit=limit,offset=offset)
    @app.get("/api/assets/{sha}/provenance")
    def asset_provenance(sha:str,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        with db() as conn:
            return query(conn,asset_sha=sha,limit=limit,offset=offset)
    @app.get("/api/assets")
    def assets(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0),state:str="",platform:str="",keyword:str="",task_id:str="",run_id:str="",start:float|None=None,end:float|None=None):
        import math
        if any(v is not None and not math.isfinite(v) for v in (start,end)) or (start is not None and end is not None and start>=end):
            raise HTTPException(422,"Invalid collection time range")
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total":0,"items":[]}
            join=" LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            clauses=[]
            args=[]
            if state:
                status_expr="COALESCE(t.status,'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr="CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE "+status_expr+" END"
                clauses.append("("+status_expr+")=?")
                args.append(state)
            filters=[]
            for col,op,val in (("platform","=",platform),("keyword","=",keyword),("task_id","=",task_id),("run_id","=",run_id),("collected_at",">=",start),("collected_at","<",end)):
                if val is not None and val!="":
                    filters.append("e."+col+op+"?")
                    args.append(val)
            if filters:
                if "collection_asset_events" not in tables:
                    return {"total":0,"items":[]}
                clauses.append("EXISTS (SELECT 1 FROM collection_asset_events e WHERE e.asset_sha=a.sha256 AND "+" AND ".join(filters)+")")
            latest="(SELECT MAX(e.collected_at) FROM collection_asset_events e WHERE e.asset_sha=a.sha256)" if "collection_asset_events" in tables else "NULL"
            where=" WHERE "+" AND ".join(clauses) if clauses else ""
            base=" FROM crawler_assets a"+join+where
            total=conn.execute("SELECT COUNT(*)"+base,args).fetchone()[0]
            rows=conn.execute("SELECT a.sha256,a.payload,"+("t.status,t.payload" if join else "NULL,NULL")+","+latest+" AS latest_collection"+base+" ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?",(*args,limit,offset))
            items=[]
            for sha,raw,status_value,tags,collected_at in rows:
                asset=json.loads(raw)
                manual=conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?",(sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags=manual[0]
                items.append({"image_sha":sha,"collected_at":collected_at,"width":asset.get("width"),"height":asset.get("height"),"status":"manual" if manual else (status_value or "pending"),"tags":json.loads(tags) if tags else {}})
            return {"total":total,"items":items}
    @app.get("/api/reviews")
    def reviews(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_review_queue'").fetchone():
                return []
            return [{"image_sha":sha,"primary_model":primary,"backup_model":backup,"state":state,"detail":json.loads(raw)} for sha,primary,backup,state,raw in conn.execute("SELECT image_sha,primary_model,backup_model,state,payload FROM tag_review_queue ORDER BY image_sha LIMIT ? OFFSET ?",(limit,offset))]
    @app.get("/api/pipeline")
    def pipeline():
        return status(root)
    @app.get("/api/images/{sha}")
    def image(sha:str):
        with db() as conn:
            row=conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?",(sha,)).fetchone()
        if not row:
            raise HTTPException(404,"Image not found")
        path=root/"images"/Path(json.loads(row[0])["path"]).name
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404,"Image not found")
        return FileResponse(path)
    def retrieve(query,limit,color,style,shape,include_unreviewed):
        try:
            return search(root,identity,query,limit=limit,color=color,style=style,shape=shape,eligible_only=not include_unreviewed)
        except sqlite3.OperationalError:
            raise HTTPException(503,"Search index not initialized")
    @app.get("/api/search")
    def text_search(q:str=Query("",max_length=300),limit:int=Query(20,ge=1,le=100),color:str|None=None,style:str|None=None,shape:str|None=None,include_unreviewed:bool=False):
        query=None
        if q.strip():
            with lock:
                query=get_encoder().text(q)
        return retrieve(query,limit,color,style,shape,include_unreviewed)
    @app.post("/api/search/image")
    def image_search(file:UploadFile=File(...),limit:int=Query(20,ge=1,le=100)):
        raw=file.file.read(10*1024*1024+1)
        if len(raw)>10*1024*1024:
            raise HTTPException(413,"Image too large")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.width*img.height>25_000_000 or img.format not in ("JPEG","PNG","WEBP"):
                    raise ValueError("Invalid image")
                img.load()
                with lock:
                    query=get_encoder().image(img)
        except (ValueError,OSError,Image.DecompressionBombError):
            raise HTTPException(400,"Invalid image")
        return retrieve(query,limit,None,None,None,False)
    return app

app=create_app()
)

class SchedulerStart(BaseModel):
    authorized: bool = False

class CollectionEdit(BaseModel):
    id: str
    keyword: str = Field(max_length=200)
    limit: int = Field(ge=1,le=20)
    interval_hours: int = Field(ge=1,le=8760)
    enabled: bool

class CollectionTask(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    platform: Literal['baidu','xiaohongshu','douyin','tiktok']
    keyword: str = Field(default='',max_length=200)
    input: str = Field(default='',max_length=1000)
    limit: int = Field(default=10,ge=1,le=20)
    interval_hours: int = Field(default=24,ge=1,le=8760)
    enabled: bool = True
    scheduled: bool = False
    postprocess: list[Literal['frames','cluster','primary_tags','recommendation','index']] = Field(default_factory=list, max_length=5)

def create_app(root=None):
    root=Path(root or os.environ.get("NAIL_MEDIA_ROOT","runtime/media-library")).resolve()
    app=FastAPI(title="Nail Media AI")
    lock=Lock()
    jobs=Jobs(root)
    scheduler_jobs=SchedulerJobs(root)
    @app.get('/api/jobs')
    def job_status():
        return jobs.status()
    @app.post('/api/jobs')
    def start_job(body:JobInput, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        try:
            return jobs.start(body.kind,body.limit,body.authorized,body.task_id,**({'retry_failed':True} if body.retry_failed else {}))
        except BlockingIOError:
            raise HTTPException(409,'Another production job is running')
        except (ValueError,PermissionError) as exc:
            raise HTTPException(400,str(exc))
    @app.put('/api/assets/{sha}/review')
    def manual_review(sha:str, body:TagsV2, request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        result=body.result()
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    if not conn.execute('SELECT 1 FROM crawler_assets WHERE sha256=?',(sha,)).fetchone():
                        raise HTTPException(404,'Asset not found')
                    conn.execute('CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)')
                    conn.execute('INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)',(sha,json.dumps(result,ensure_ascii=False)))
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return result
    def check_write(request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
    @app.get('/api/nail-part-candidates')
    def nail_part_candidates(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'nail_part_candidates' not in tables:
                return {"total":0,"items":[]}
            total=conn.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
            rows=conn.execute("SELECT image_sha,source_model,review_model,state,payload,updated_at FROM nail_part_candidates ORDER BY updated_at DESC,image_sha LIMIT ? OFFSET ?",(limit,offset))
            return {"total":total,"items":[{"image_sha":sha,"source_model":source,"review_model":model,"state":state,"candidate":json.loads(payload),"updated_at":updated} for sha,source,model,state,payload,updated in rows]}
    @app.post('/api/nail-part-candidates/{sha}/confirm')
    def confirm_nail_part(sha:str,source_model:str,review_model:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    row=conn.execute("SELECT source_payload,payload,state FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model)).fetchone()
                    if not row or row[2]!='review':
                        raise HTTPException(409,'Candidate unavailable')
                    conn.execute("CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    if conn.execute("SELECT 1 FROM manual_tags WHERE image_sha=?",(sha,)).fetchone():
                        raise HTTPException(409,'Manual tags already exist')
                    current=conn.execute("SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version='v2'",(sha,source_model)).fetchone()
                    if not current or current[0]!=row[0]:
                        raise HTTPException(409,'Source tags changed')
                    from .nail_part_review import PartResult
                    candidate=json.loads(row[1])
                    part=PartResult.model_validate({k:v for k,v in candidate.items() if k!='original_part'})
                    if part.nail_part=='unknown':
                        raise HTTPException(409,'Unknown part cannot be confirmed')
                    original=json.loads(row[0])
                    original['nail_part']=part.nail_part
                    result=TagsV2.model_validate({k:v for k,v in original.items() if k in TagsV2.model_fields}).result()
                    conn.execute("INSERT INTO manual_tags(image_sha,payload) VALUES (?,?)",(sha,json.dumps(result,ensure_ascii=False)))
                    conn.execute("UPDATE nail_part_candidates SET state='confirmed' WHERE image_sha=? AND source_model=? AND review_model=?",(sha,source_model,review_model))
                    return result
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
    @app.post('/api/jobs/cancel')
    def cancel_job(request:Request):
        check_write(request)
        try:
            return jobs.cancel()
        except (ValueError,ProcessLookupError):
            raise HTTPException(409,'No locally managed running job')
    @app.get('/api/collection/runs')
    def execution_runs(limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0),task_id:str|None=None):
        return TaskRuns(root).list(limit,offset,task_id)
    @app.get('/api/collection/runs/{run_id}')
    def execution_detail(run_id:str):
        result=TaskRuns(root).get(run_id)
        if result is None:
            raise HTTPException(404,'Run not found')
        result['stages']=ProcessingRuns(root).rows(run_id)
        return result
    @app.post('/api/collection/tasks/{task_id}/reset')
    def reset_collection_task(task_id:str,request:Request):
        check_write(request)
        try:
            with production_lock(root):
                store=TaskStore(root/'collection-tasks.sqlite3')
                if not any(t['id']==task_id for t in collection_admin.read()['tasks']):
                    raise HTTPException(404,'Task not found')
                if not store.reset(task_id):
                    raise HTTPException(409,'Task cannot be reset')
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return {'reset':True}
    @app.get('/api/collection/scheduler')
    def scheduler_status():
        control=SchedulerControl(root)
        with (root/'scheduler-worker.lock').open('a') as worker:
            try:
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                active=False
            except BlockingIOError:
                active=True
        return {'enabled':control.enabled(),'worker_active':active}
    @app.post('/api/collection/scheduler/start',status_code=202)
    def scheduler_start(body:SchedulerStart,request:Request):
        check_write(request)
        try:
            return scheduler_jobs.start(body.authorized)
        except BlockingIOError:
            raise HTTPException(409,'Scheduler running')
        except PermissionError:
            raise HTTPException(403,'Confirm collection authorization')
        except ValueError as exc:
            raise HTTPException(400,str(exc))
    @app.post('/api/collection/runs/{run_id}/resume',status_code=202)
    def processing_resume(run_id:str,request:Request):
        check_write(request)
        original=TaskRuns(root).get(run_id)
        if original is None:
            raise HTTPException(404,'Run not found')
        if original['state'] not in ('failed','blocked','success','empty_or_filtered'):
            raise HTTPException(409,'Run cannot resume processing')
        stages=ProcessingRuns(root).rows(run_id)
        if not stages or all(s['status']=='success' for s in stages):
            raise HTTPException(409,'No unfinished processing stages')
        try:
            return jobs.start('processing_resume',1,False,run_id)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        except ValueError as exc:
            raise HTTPException(409,str(exc))
    @app.post('/api/collection/scheduler/stop')
    def scheduler_stop(request:Request):
        check_write(request)
        SchedulerControl(root).set_enabled(False)
        return scheduler_status()
    @app.get('/api/collection/tasks')
    def collection_tasks():
        tasks=collection_admin.read()['tasks']
        path=root/'collection-tasks.sqlite3'
        states={t['id']:t for t in TaskStore(path).rows()} if path.exists() else {}
        return [{**t,"execution":states.get(t['id'],{})} for t in tasks]
    @app.get('/api/collection/history')
    def collection_history():
        from collections import deque
        path=root/'collection-history.jsonl'
        if not path.exists(): return []
        with path.open() as fp:
            return [json.loads(line) for line in reversed(deque(fp,maxlen=100))]
    @app.post('/api/collection/tasks')
    @app.put('/api/collection/tasks/{task_id}')
    def save_task(body:CollectionTask,request:Request,task_id:str|None=None):
        check_write(request)
        if body.scheduled and not body.enabled:
            body.scheduled=False
        if not body.name.strip() or (body.platform in ('baidu','tiktok') and not body.keyword.strip()) or (body.platform!='baidu' and not body.input.strip()):
            raise HTTPException(422,'Missing task configuration')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                old=next((t for t in cfg['tasks'] if t['id']==task_id),None)
                if task_id and old is None: raise HTTPException(404,'Task not found')
                if old and old.get('mode')=='detail': raise HTTPException(422,'Existing detail tasks require original configuration')
                data=body.model_dump()
                if old:
                    if old['platform']!=body.platform: raise HTTPException(422,'Platform cannot change')
                    old.update(data)
                else:
                    cfg['tasks'].append(dict(data,id=uuid4().hex))
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.delete('/api/collection/tasks/{task_id}')
    def delete_task(task_id:str,request:Request):
        check_write(request)
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=collection_admin.read()
                if not any(t['id']==task_id for t in cfg['tasks']): raise HTTPException(404,'Task not found')
                cfg['tasks']=[t for t in cfg['tasks'] if t['id']!=task_id]
                collection_admin.save(cfg)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection_tasks()
    @app.get('/api/collection')
    def collection():
        cfg=json.loads(Path('config/collection.json').read_text())
        return [{k:t.get(k) for k in ('id','platform','keyword','limit','interval_hours','enabled','mode')} for t in cfg['tasks']]
    @app.put('/api/collection')
    def update_collection(body:list[CollectionEdit],request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        path=Path('config/collection.json')
        root.mkdir(parents=True,exist_ok=True)
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
                cfg=json.loads(path.read_text())
                edits={t.id:t for t in body}
                if len(edits)!=len(body) or set(edits)!={t['id'] for t in cfg['tasks']}:
                    raise HTTPException(422,'Task IDs must match existing configuration')
                for task in cfg['tasks']:
                    task.update(edits[task['id']].model_dump(exclude={'id'}))
                temp=path.with_suffix('.tmp')
                temp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
                temp.replace(path)
        except BlockingIOError:
            raise HTTPException(409,'Production job running')
        return collection()
    @app.get('/api/tag-dictionary')
    def dictionary():
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        return tag_dictionary.list_tags(root/'catalog.sqlite3')
    @app.post('/api/tag-dictionary')
    def edit_dictionary(body:DictionaryEdit,request:Request):
        if os.environ.get('NAIL_MEDIA_ENABLE_WRITES')!='1' or request.headers.get('origin') not in ('http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:5174','http://localhost:5174','http://127.0.0.1:8000'):
            raise HTTPException(403,'Local writes disabled or invalid origin')
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503,'Catalog not initialized')
        try:
            return tag_dictionary.change(root/'catalog.sqlite3',**body.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Duplicate tag code or label')
        except KeyError:
            raise HTTPException(404,'Tag not found')
        except ValueError as exc:
            raise HTTPException(422,str(exc))
    @app.get('/api/tag-schema')
    def tag_schema():
        return TagsV2.model_json_schema()
    encoder=None
    identity=DEFAULT_MODEL+":"+DEFAULT_WEIGHTS+":v1"
    def get_encoder():
        nonlocal encoder
        if encoder is None:
            encoder=Encoder()
        return encoder
    def db():
        path=root/"catalog.sqlite3"
        if not path.is_file():
            raise HTTPException(503,"Catalog not initialized")
        return sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
    @app.get("/api/health")
    def health():
        return {"ready":(root/"catalog.sqlite3").is_file()}
    @app.get("/api/statistics")
    def statistics():
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {t:conn.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] if t in tables else 0 for t in ("crawler_assets","video_assets","image_clusters","image_tags","image_vectors","tag_review_queue")}
    @app.get("/api/collection/assets")
    def collection_assets(task_id:str|None=None,run_id:str|None=None,start:float|None=None,end:float|None=None,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        if start is not None and end is not None and start>=end:
            raise HTTPException(422,"Invalid collection time range")
        if run_id and TaskRuns(root).get(run_id) is None:
            raise HTTPException(404,"Run not found")
        with db() as conn:
            return query(conn,task_id=task_id,run_id=run_id,start=start,end=end,limit=limit,offset=offset)
    @app.get("/api/assets/{sha}/provenance")
    def asset_provenance(sha:str,limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0)):
        from .collection_provenance import query
        with db() as conn:
            return query(conn,asset_sha=sha,limit=limit,offset=offset)
    @app.get("/api/assets")
    def assets(limit:int=Query(24,ge=1,le=100),offset:int=Query(0,ge=0),state:str="",platform:str="",keyword:str="",task_id:str="",run_id:str="",start:float|None=None,end:float|None=None):
        import math
        if any(v is not None and not math.isfinite(v) for v in (start,end)) or (start is not None and end is not None and start>=end):
            raise HTTPException(422,"Invalid collection time range")
        with db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total":0,"items":[]}
            join=" LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            clauses=[]
            args=[]
            if state:
                status_expr="COALESCE(t.status,'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr="CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE "+status_expr+" END"
                clauses.append("("+status_expr+")=?")
                args.append(state)
            filters=[]
            for col,op,val in (("platform","=",platform),("keyword","=",keyword),("task_id","=",task_id),("run_id","=",run_id),("collected_at",">=",start),("collected_at","<",end)):
                if val is not None and val!="":
                    filters.append("e."+col+op+"?")
                    args.append(val)
            if filters:
                if "collection_asset_events" not in tables:
                    return {"total":0,"items":[]}
                clauses.append("EXISTS (SELECT 1 FROM collection_asset_events e WHERE e.asset_sha=a.sha256 AND "+" AND ".join(filters)+")")
            latest="(SELECT MAX(e.collected_at) FROM collection_asset_events e WHERE e.asset_sha=a.sha256)" if "collection_asset_events" in tables else "NULL"
            where=" WHERE "+" AND ".join(clauses) if clauses else ""
            base=" FROM crawler_assets a"+join+where
            total=conn.execute("SELECT COUNT(*)"+base,args).fetchone()[0]
            rows=conn.execute("SELECT a.sha256,a.payload,"+("t.status,t.payload" if join else "NULL,NULL")+","+latest+" AS latest_collection"+base+" ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?",(*args,limit,offset))
            items=[]
            for sha,raw,status_value,tags,collected_at in rows:
                asset=json.loads(raw)
                manual=conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?",(sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags=manual[0]
                items.append({"image_sha":sha,"collected_at":collected_at,"width":asset.get("width"),"height":asset.get("height"),"status":"manual" if manual else (status_value or "pending"),"tags":json.loads(tags) if tags else {}})
            return {"total":total,"items":items}
    @app.get("/api/reviews")
    def reviews(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_review_queue'").fetchone():
                return []
            return [{"image_sha":sha,"primary_model":primary,"backup_model":backup,"state":state,"detail":json.loads(raw)} for sha,primary,backup,state,raw in conn.execute("SELECT image_sha,primary_model,backup_model,state,payload FROM tag_review_queue ORDER BY image_sha LIMIT ? OFFSET ?",(limit,offset))]
    @app.get("/api/pipeline")
    def pipeline():
        return status(root)
    @app.get("/api/images/{sha}")
    def image(sha:str):
        with db() as conn:
            row=conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?",(sha,)).fetchone()
        if not row:
            raise HTTPException(404,"Image not found")
        path=root/"images"/Path(json.loads(row[0])["path"]).name
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404,"Image not found")
        return FileResponse(path)
    def retrieve(query,limit,color,style,shape,include_unreviewed):
        try:
            return search(root,identity,query,limit=limit,color=color,style=style,shape=shape,eligible_only=not include_unreviewed)
        except sqlite3.OperationalError:
            raise HTTPException(503,"Search index not initialized")
    @app.get("/api/search")
    def text_search(q:str=Query("",max_length=300),limit:int=Query(20,ge=1,le=100),color:str|None=None,style:str|None=None,shape:str|None=None,include_unreviewed:bool=False):
        query=None
        if q.strip():
            with lock:
                query=get_encoder().text(q)
        return retrieve(query,limit,color,style,shape,include_unreviewed)
    @app.post("/api/search/image")
    def image_search(file:UploadFile=File(...),limit:int=Query(20,ge=1,le=100)):
        raw=file.file.read(10*1024*1024+1)
        if len(raw)>10*1024*1024:
            raise HTTPException(413,"Image too large")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.width*img.height>25_000_000 or img.format not in ("JPEG","PNG","WEBP"):
                    raise ValueError("Invalid image")
                img.load()
                with lock:
                    query=get_encoder().image(img)
        except (ValueError,OSError,Image.DecompressionBombError):
            raise HTTPException(400,"Invalid image")
        return retrieve(query,limit,None,None,None,False)
    return app

app=create_app()
