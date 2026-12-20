import csv
import io
import secrets
import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response

from . import database
from .imports import HEADER, Fields, Issue, validate_product


PAGE_SIZE = 50
NOTICES = {
    "created": "Produto cadastrado.",
    "updated": "Produto atualizado.",
    "deleted": "Produto excluído.",
}


def product_fields(
    sku: Annotated[str, Form(max_length=4096)] = "",
    name: Annotated[str, Form(max_length=4096)] = "",
    price: Annotated[str, Form(max_length=4096)] = "",
    stock: Annotated[str, Form(max_length=4096)] = "",
) -> Fields:
    return Fields(sku, name, price, stock)


ProductFields = Annotated[Fields, Depends(product_fields)]


def catalog_router(path: Path, render) -> APIRouter:
    router = APIRouter(prefix="/products")
    csrf = secrets.token_urlsafe(24)

    def verify_form(token: Annotated[str, Form(alias="csrf")] = ""):
        if not secrets.compare_digest(csrf.encode(), token.encode()):
            raise HTTPException(403, "Abra o formulário pelo CatalogBatcher e tente novamente.")

    def form(request, title, fields, *, key="", revision="", issues=(), status=200):
        endpoint = "update_product" if key else "create_product"
        return render(
            request, "product_form.html", status, title=title, fields=fields, issues=issues,
            action=request.url_for(endpoint), key=key, revision=revision, csrf=csrf,
            submit="Salvar alterações" if key else "Cadastrar produto", back=request.url_for("catalog"),
        )

    def issue_page(request, message, status):
        return render(request, "catalog.html", status, error=message)

    def saved(request, action):
        return RedirectResponse(request.url_for("catalog").include_query_params(saved=action), status_code=303)

    @router.get("")
    def catalog(
        request: Request, q: Annotated[str, Query(max_length=200)] = "",
        p: Annotated[int, Query(ge=1)] = 1, saved: str = "",
    ):
        try:
            products, count, current = database.list_products(path, q.strip(), p, PAGE_SIZE)
        except sqlite3.Error:
            return issue_page(request, "Não foi possível consultar o catálogo. Tente novamente.", 503)
        return render(
            request, "catalog.html", products=products, count=count, query=q, current=current,
            pages=max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE), notice=NOTICES.get(saved),
        )

    @router.get("/export.csv")
    def export_catalog(request: Request):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(HEADER)
        try:
            for product in database.export_products(path):
                writer.writerow((product.sku, product.name, product.decimal_price, product.stock))
        except sqlite3.Error:
            return issue_page(request, "Não foi possível exportar o catálogo. Tente novamente.", 503)
        return Response(
            output.getvalue(), media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="catalogo.csv"', "Cache-Control": "no-store"},
        )

    @router.get("/new")
    def new_product(request: Request):
        return form(request, "Cadastrar produto", Fields())

    @router.post("/new", dependencies=[Depends(verify_form)])
    def create_product(request: Request, fields: ProductFields):
        product, issues = validate_product(fields)
        if product is None:
            return form(request, "Cadastrar produto", fields, issues=issues, status=400)
        try:
            database.create_product(path, product)
        except database.DuplicateSku:
            return form(request, "Cadastrar produto", fields, issues=[Issue(None, "sku", "Esse SKU já está cadastrado.")], status=409)
        except sqlite3.Error:
            return form(request, "Cadastrar produto", fields, issues=[Issue(None, "banco", "Falha ao gravar. Tente novamente.")], status=503)
        return saved(request, "created")

    @router.get("/edit")
    def edit_product(request: Request, key: str):
        try:
            product = database.read_product(path, key)
        except sqlite3.Error:
            return issue_page(request, "Não foi possível consultar o produto. Tente novamente.", 503)
        if product is None:
            return issue_page(request, "Produto não encontrado.", 404)
        return form(request, "Editar produto", product.fields, key=key, revision=database.revision(product))

    @router.post("/edit", dependencies=[Depends(verify_form)])
    def update_product(
        request: Request, fields: ProductFields, key: Annotated[str, Form()], revision: Annotated[str, Form()],
    ):
        product, issues = validate_product(fields)
        if product is None:
            return form(request, "Editar produto", fields, key=key, revision=revision, issues=issues, status=400)
        try:
            database.update_product(path, key, revision, product)
        except database.DuplicateSku:
            issues = [Issue(None, "sku", "Esse SKU já está cadastrado.")]
            return form(request, "Editar produto", fields, key=key, revision=revision, issues=issues, status=409)
        except database.StaleProduct:
            return issue_page(request, "O produto mudou. Abra o cadastro novamente para editar.", 409)
        except sqlite3.Error:
            issues = [Issue(None, "banco", "Falha ao gravar. Tente novamente.")]
            return form(request, "Editar produto", fields, key=key, revision=revision, issues=issues, status=503)
        return saved(request, "updated")

    @router.get("/delete")
    def confirm_delete(request: Request, key: str):
        try:
            product = database.read_product(path, key)
        except sqlite3.Error:
            return issue_page(request, "Não foi possível consultar o produto. Tente novamente.", 503)
        if product is None:
            return issue_page(request, "Produto não encontrado.", 404)
        return render(
            request, "delete_product.html", product=product, revision=database.revision(product), csrf=csrf,
        )

    @router.post("/delete", dependencies=[Depends(verify_form)])
    def delete_product(request: Request, key: Annotated[str, Form()], revision: Annotated[str, Form()]):
        try:
            database.delete_product(path, key, revision)
        except database.StaleProduct:
            return issue_page(request, "O produto mudou. Abra o cadastro novamente para confirmar a exclusão.", 409)
        except sqlite3.Error:
            return issue_page(request, "Falha ao excluir o produto. Tente novamente.", 503)
        return saved(request, "deleted")

    return router
