import os
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .database import initialize, preview_conflicts, save_batch
from .imports import MAX_BYTES, Issue, Product, parse_csv


HERE = Path(__file__).resolve().parent
PREVIEW_LIFETIME = 15 * 60
MAX_PREVIEWS = 16
PREVIEW_ROWS = 20


def create_app(database_path: Path | None = None) -> FastAPI:
    path = database_path if database_path is not None else Path(
        os.environ.get("CATALOGBATCHER_DB", HERE.parent / "data" / "catalog.sqlite3"),
    )
    previews: dict[str, tuple[float, list[Product]]] = {}
    lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app):
        initialize(path)
        yield
        previews.clear()

    app = FastAPI(title="CatalogBatcher", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    def page(request: Request, status_code: int = 200, **context):
        return templates.TemplateResponse(
            request, "index.html", context, status_code=status_code, headers={"Cache-Control": "no-store"},
        )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return page(request)

    @app.get("/example.csv")
    def example():
        return FileResponse(HERE.parent / "examples" / "products.csv", filename="products.csv", media_type="text/csv")

    @app.post("/preview", response_class=HTMLResponse)
    def preview(request: Request, file: Annotated[UploadFile | None, File()] = None):
        if file is None or not file.filename:
            return page(request, 400, issues=[Issue(None, "arquivo", "Selecione um arquivo CSV.")])
        products, issues = parse_csv(file.file.read(MAX_BYTES + 1))
        try:
            issues.extend(preview_conflicts(path, products))
        except sqlite3.Error:
            return page(request, 503, issues=[Issue(None, "banco", "Não foi possível consultar o cadastro. Tente novamente.")])
        if issues:
            issues.sort(key=lambda issue: issue.line if issue.line is not None else 0)
            return page(request, 400, issues=issues)

        token = secrets.token_urlsafe(24)
        with lock:
            if len(previews) >= MAX_PREVIEWS:
                previews.pop(next(iter(previews)))
            previews[token] = (time.monotonic() + PREVIEW_LIFETIME, products)
        return page(request, token=token, products=products[:PREVIEW_ROWS], total=len(products), filename=file.filename)

    @app.post("/cancel")
    def cancel(token: Annotated[str, Form()] = ""):
        with lock:
            previews.pop(token, None)
        return RedirectResponse("/", status_code=303)

    @app.post("/import", response_class=HTMLResponse)
    def import_batch(request: Request, token: Annotated[str, Form()] = ""):
        with lock:
            preview = previews.pop(token, None)
        if preview is None or preview[0] <= time.monotonic():
            return page(request, 409, issues=[Issue(None, "prévia", "Envie o CSV novamente para gerar uma nova prévia.")])

        _, products = preview
        try:
            issues = save_batch(path, products)
        except sqlite3.Error:
            return page(request, 503, issues=[Issue(None, "banco", "Falha ao gravar. Envie o CSV para tentar novamente.")])
        if issues:
            return page(request, 409, issues=issues)
        return page(request, imported=len(products))

    return app


app = create_app()
