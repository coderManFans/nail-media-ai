"""标签字典与标签契约路由。"""
import sqlite3

from fastapi import FastAPI, HTTPException, Request

from nail_media.api.schemas import DictionaryEdit
from nail_media.model.tag_schema import TagsV2
from nail_media.repository import tag_dictionary


def register(app: FastAPI, ctx) -> None:
    root = ctx.root

    @app.get('/api/tag-dictionary')
    def dictionary():
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503, 'Catalog not initialized')
        return tag_dictionary.list_tags(root/'catalog.sqlite3')

    @app.post('/api/tag-dictionary')
    def edit_dictionary(body: DictionaryEdit, request: Request):
        ctx.check_write(request)
        if not (root/'catalog.sqlite3').is_file():
            raise HTTPException(503, 'Catalog not initialized')
        try:
            return tag_dictionary.change(root/'catalog.sqlite3', **body.model_dump())
        except sqlite3.IntegrityError:
            raise HTTPException(409, 'Duplicate tag code or label')
        except KeyError:
            raise HTTPException(404, 'Tag not found')
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.get('/api/tag-schema')
    def tag_schema():
        return TagsV2.model_json_schema()