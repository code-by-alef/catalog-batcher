import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .catalog import ProductFields, catalog_router
from .database import initialize, preview_conflicts, save_batch
from .imports import MAX_BYTES, DraftRow, Issue, parse_csv, validate_product, validate_rows


HERE = Path(__file__).resolve().parent
PREVIEW_LIFETIME = 15 * 60
MAX_PREVIEWS = 16
PREVIEW_ROWS = 20


@dataclass
class Draft:
    expires: float
    filename: str
    rows: dict[int, DraftRow]


def create_app(database_path: Path | None = None) -> FastAPI:
    path = database_path if database_path is not None else Path(
        os.environ.get("CATALOGBATCHER_DB", HERE.parent / "data" / "catalog.sqlite3"),
    )
    previews: dict[str, Draft] = {}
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

    def render(request: Request, template: str = "index.html", status_code: int = 200, **context):
        return templates.TemplateResponse(
            request, template, context, status_code=status_code,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    app.include_router(catalog_router(path, render))

    def unavailable(request: Request):
        return render(
            request, status_code=409,
            issues=[Issue(None, "prévia", "Esta prévia já foi concluída, cancelada ou expirou. Envie o CSV novamente.")],
        )

    def draft_for(token: str) -> Draft | None:
        draft = previews.get(token)
        if draft is not None and draft.expires <= time.monotonic():
            del previews[token]
            return None
        return draft

    def draft_url(request, token):
        return request.url_for("view_preview", token=token)

    def show_draft(request, token, draft, *, current=1, status=200, extra_issues=()):
        products, issues = validate_rows(draft.rows)
        notices = [issue for issue in extra_issues if issue.line is None]
        issues.extend(issue for issue in extra_issues if issue.line is not None)
        try:
            issues.extend(preview_conflicts(path, {
                line: row.fields.sku.strip()
                for line, row in draft.rows.items() if row.fields.sku.strip()
            }))
        except sqlite3.Error:
            notices.append(Issue(None, "banco", "Não foi possível validar os códigos no cadastro. Tente novamente."))
            status = 503
        grouped = defaultdict(list)
        for issue in issues:
            if issue not in grouped[issue.line]:
                grouped[issue.line].append(issue)
        ordered = sorted(draft.rows, key=lambda line: (line not in grouped, line))
        pages = max(1, (len(ordered) + PREVIEW_ROWS - 1) // PREVIEW_ROWS)
        current = min(current, pages)
        visible_lines = ordered[(current - 1) * PREVIEW_ROWS:current * PREVIEW_ROWS]
        return render(
            request, "preview.html", status, token=token, filename=draft.filename,
            rows=[(line, draft.rows[line], grouped.get(line, [])) for line in visible_lines],
            total=len(draft.rows), pending=len(grouped), current=current, pages=pages,
            ready=bool(products) and not grouped and not notices, notices=notices,
        )

    def row_form(request, token, line, row, issues=(), status=200):
        return render(
            request, "product_form.html", status, title=f"Editar linha {line}", fields=row.fields,
            issues=issues, extra=row.extra, submit="Salvar na prévia",
            action=request.url_for("update_row", token=token, line=line), back=draft_url(request, token),
        )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return render(request)

    @app.get("/example.csv")
    def example():
        return FileResponse(HERE.parent / "examples" / "products.csv", filename="products.csv", media_type="text/csv")

    @app.post("/preview")
    def preview(request: Request, file: Annotated[UploadFile | None, File()] = None):
        if file is None or not file.filename:
            return render(request, status_code=400, issues=[Issue(None, "arquivo", "Selecione um arquivo CSV.")])
        rows, issues = parse_csv(file.file.read(MAX_BYTES + 1))
        if issues:
            return render(request, status_code=400, issues=issues)

        token = secrets.token_urlsafe(24)
        with lock:
            if len(previews) >= MAX_PREVIEWS:
                previews.pop(next(iter(previews)))
            previews[token] = Draft(time.monotonic() + PREVIEW_LIFETIME, file.filename, rows)
        return RedirectResponse(draft_url(request, token), status_code=303)

    @app.get("/preview/{token}", response_class=HTMLResponse)
    def view_preview(request: Request, token: str, p: Annotated[int, Query(ge=1)] = 1):
        with lock:
            draft = draft_for(token)
            if draft is None:
                return unavailable(request)
            return show_draft(request, token, draft, current=p)

    @app.get("/preview/{token}/rows/{line}", response_class=HTMLResponse)
    def edit_row(request: Request, token: str, line: int):
        with lock:
            draft = draft_for(token)
            if draft is None:
                return unavailable(request)
            row = draft.rows.get(line)
            if row is None:
                return RedirectResponse(draft_url(request, token), status_code=303)
            _, issues = validate_rows(draft.rows)
            return row_form(request, token, line, row, [issue for issue in issues if issue.line == line])

    @app.post("/preview/{token}/rows/{line}")
    def update_row(request: Request, token: str, line: int, fields: ProductFields):
        with lock:
            draft = draft_for(token)
            if draft is None:
                return unavailable(request)
            if line in draft.rows:
                product, issues = validate_product(fields, line)
                if product is None:
                    return row_form(request, token, line, DraftRow(fields), issues, 400)
                draft.rows[line] = DraftRow(product.fields)
        return RedirectResponse(draft_url(request, token), status_code=303)

    @app.post("/preview/{token}/rows/{line}/remove")
    def remove_row(request: Request, token: str, line: int):
        with lock:
            draft = draft_for(token)
            if draft is None:
                return unavailable(request)
            draft.rows.pop(line, None)
        return RedirectResponse(draft_url(request, token), status_code=303)

    @app.post("/cancel")
    def cancel(token: Annotated[str, Form()] = ""):
        with lock:
            previews.pop(token, None)
        return RedirectResponse("/", status_code=303)

    @app.post("/import", response_class=HTMLResponse)
    def import_batch(request: Request, token: Annotated[str, Form()] = ""):
        with lock:
            draft = draft_for(token)
            if draft is None:
                return unavailable(request)
            products, issues = validate_rows(draft.rows)
            if issues or not products:
                return show_draft(request, token, draft, status=409)
            try:
                conflicts = save_batch(path, products)
            except sqlite3.Error:
                return show_draft(
                    request, token, draft, status=503,
                    extra_issues=[Issue(None, "banco", "Falha ao gravar. Nenhum produto deste lote foi gravado. Tente novamente.")],
                )
            if conflicts:
                return show_draft(request, token, draft, status=409, extra_issues=conflicts)
            del previews[token]
        return render(request, imported=len(products))

    return app


app = create_app()
