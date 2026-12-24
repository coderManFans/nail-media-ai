"""检索路由：文本检索与以图搜图。"""
import io

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from PIL import Image


def register(app: FastAPI, ctx) -> None:
    @app.get("/api/search")
    def text_search(q: str = Query("", max_length=300), text: str = Query("", max_length=60),
                    limit: int = Query(20, ge=1, le=100), color: str | None = None,
                    style: str | None = None, shape: str | None = None,
                    include_unreviewed: bool = False):
        """`q` 搜画面语义，`text` 搜图上文字（OCR）；两者可同时给出。"""
        query = None
        if q.strip():
            with ctx.lock:
                query = ctx.encoder().text(q)
        if not q.strip() and text.strip():
            # 只按文字检索时不需要向量模型：省掉一次文本编码
            return ctx.retrieve(None, limit, color, style, shape, include_unreviewed,
                                image_text=text)
        return ctx.retrieve(query, limit, color, style, shape, include_unreviewed,
                            image_text=text)

    @app.post("/api/search/image")
    def image_search(file: UploadFile = File(...), limit: int = Query(20, ge=1, le=100)):
        raw = file.file.read(10*1024*1024+1)
        if len(raw) > 10*1024*1024:
            raise HTTPException(413, "Image too large")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                if img.width*img.height > 25_000_000 or img.format not in ("JPEG", "PNG", "WEBP"):
                    raise ValueError("Invalid image")
                img.load()
                with ctx.lock:
                    query = ctx.encoder().image(img)
        except (ValueError, OSError, Image.DecompressionBombError):
            raise HTTPException(400, "Invalid image")
        return ctx.retrieve(query, limit, None, None, None, False)