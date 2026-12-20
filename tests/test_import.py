import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import httpx

from catalogbatcher.app import create_app
from catalogbatcher.imports import MAX_BYTES, parse_csv, validate_rows


HEADER = "sku,name,price,stock\n"


class CatalogBatcherTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="catalogbatcher-tests-")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "test.sqlite3"
        app = create_app(self.path)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        self.addAsyncCleanup(lifespan.__aexit__, None, None, None)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1")
        self.addAsyncCleanup(self.client.aclose)

    def rows(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return connection.execute("SELECT sku, name, price_cents, stock FROM products ORDER BY sku").fetchall()

    async def preview(self, content):
        if isinstance(content, str):
            content = content.encode("utf-8")
        return await self.client.post(
            "/preview", files={"file": ("products.csv", content, "text/csv")}, follow_redirects=True,
        )

    def token(self, response):
        match = re.search(r'name="token" value="([^"]+)"', response.text)
        self.assertIsNotNone(match, response.text)
        return match.group(1)

    async def test_preview_does_not_write_and_confirmation_saves_full_batch_once(self):
        response = await self.preview(HEADER + '001,"Caneta, azul",4.50,30\n002,Caderno,19.90,12\nP-003,Estojo,24,7\n')
        self.assertEqual(response.status_code, 200)
        self.assertIn("Prévia da importação", response.text)
        self.assertIn("4.50", response.text)
        self.assertEqual(self.rows(), [])
        token = self.token(response)

        confirmed = await self.client.post("/import", data={"token": token})
        self.assertEqual(confirmed.status_code, 200)
        self.assertIn("3 produtos foram gravados", confirmed.text)
        self.assertEqual(self.rows(), [("001", "Caneta, azul", 450, 30), ("002", "Caderno", 1990, 12), ("P-003", "Estojo", 2400, 7)])
        replay = await self.client.post("/import", data={"token": token})
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(len(self.rows()), 3)

    async def test_cancel_discards_preview(self):
        preview = await self.preview(HEADER + "001,Caneta,4,1\n")
        data = {"token": self.token(preview)}
        canceled = await self.client.post("/cancel", data=data)
        self.assertEqual((canceled.status_code, canceled.headers["location"]), (303, "/"))
        self.assertEqual((await self.client.post("/import", data=data)).status_code, 409)
        self.assertEqual(self.rows(), [])

    async def test_repairs_invalid_row_and_removes_another_before_import(self):
        response = await self.preview(HEADER + "1,Caneta,2,3\n2,,-0.5,1.5\n003,Grampeador,3.124,1\n")
        self.assertEqual(response.status_code, 200)
        for field in ("name", "price", "stock"):
            self.assertIn(f"<strong>{field}</strong>", response.text)
        token = self.token(response)
        result = await self.client.post("/import", data={"token": token})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.rows(), [])

        edit = await self.client.get(f"/preview/{token}/rows/3")
        self.assertIn("Editar linha 3", edit.text)
        data = {"sku": "002", "name": "Caderno", "price": "3.50", "stock": "1"}
        self.assertEqual((await self.client.post(f"/preview/{token}/rows/3", data=data)).status_code, 303)
        self.assertEqual((await self.client.post(f"/preview/{token}/rows/4/remove")).status_code, 303)
        self.assertEqual(self.rows(), [])

        done = await self.client.post("/import", data={"token": token})
        self.assertIn("2 produtos foram gravados", done.text)
        self.assertEqual(self.rows(), [("002", "Caderno", 350, 1), ("1", "Caneta", 200, 3)])

    async def test_resolves_duplicates_without_changing_existing_catalog_product(self):
        initial = await self.preview(HEADER + "BASE,Existente,10,3\n")
        await self.client.post("/import", data={"token": self.token(initial)})
        response = await self.preview(HEADER + "a01,Primeiro,2,0\n A01 ,Segundo,3,1\n base ,Terceiro,8,1\n")
        self.assertEqual(response.status_code, 200)
        self.assertIn("primeira ocorrência está na linha 2", response.text)
        self.assertIn("O código base já está cadastrado", response.text)
        self.assertEqual(self.rows(), [("BASE", "Existente", 1000, 3)])
        token = self.token(response)
        await self.client.post(f"/preview/{token}/rows/2/remove")
        await self.client.post(f"/preview/{token}/rows/4/remove")
        finished = await self.client.post("/import", data={"token": token})
        self.assertEqual(finished.status_code, 200)
        self.assertEqual(self.rows(), [("A01", "Segundo", 300, 1), ("BASE", "Existente", 1000, 3)])

    async def test_rechecks_duplicates_after_preview_and_keeps_draft_for_repair(self):
        response = await self.preview(HEADER + "001,Caneta,4,1\n002,Caderno,10,2\n")
        competing = await self.preview(HEADER + "002,Existente,99,1\n")
        self.assertEqual((await self.client.post("/import", data={"token": self.token(competing)})).status_code, 200)
        result = await self.client.post("/import", data={"token": self.token(response)})
        self.assertEqual(result.status_code, 409)
        self.assertIn("O código 002 já está cadastrado", result.text)
        self.assertEqual(self.rows(), [("002", "Existente", 9900, 1)])
        token = self.token(result)
        await self.client.post(f"/preview/{token}/rows/3/remove")
        self.assertEqual((await self.client.post("/import", data={"token": token})).status_code, 200)
        self.assertEqual(self.rows(), [("001", "Caneta", 400, 1), ("002", "Existente", 9900, 1)])

    async def test_database_failure_on_second_insert_rolls_back_first_insert(self):
        response = await self.preview(HEADER + "001,Caneta,4,1\n002,Caderno,10,2\n")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TRIGGER reject_second BEFORE INSERT ON products
                WHEN NEW.sku = '002' BEGIN SELECT RAISE(ABORT, 'test write error'); END
            """)
        result = await self.client.post("/import", data={"token": self.token(response)})
        self.assertEqual(result.status_code, 503)
        self.assertIn("Falha ao gravar", result.text)
        self.assertEqual(self.rows(), [])

    async def test_paginates_large_previews_and_repairs_wrong_number_of_columns(self):
        content = HEADER + "".join(f"{number},Produto,1,1\n" for number in range(1, 26))
        response = await self.preview(content + "099,Produto,1,1,extra\n")
        token = self.token(response)
        self.assertIn("Página 1 de 2", response.text)
        self.assertIn('aria-label="Editar linha 27"', response.text)
        second = await self.client.get(f"/preview/{token}", params={"p": 2})
        self.assertIn("Página 2 de 2", second.text)
        self.assertIn('aria-label="Editar linha 26"', second.text)
        data = {"sku": "099", "name": "Produto", "price": "1", "stock": "1"}
        await self.client.post(f"/preview/{token}/rows/27", data=data)
        self.assertEqual((await self.client.post("/import", data={"token": token})).status_code, 200)
        self.assertEqual(len(self.rows()), 26)

    async def test_rejects_bad_header_invalid_encoding_and_bare_confirmation(self):
        wrong = await self.preview("name,sku,price,stock\nCaneta,001,4,1\n")
        encoded = await self.preview(b"sku,name,price,stock\n1,\xe9,4,1\n")
        unconfirmed = await self.client.post("/import", data={"token": "invented"})
        self.assertEqual((wrong.status_code, encoded.status_code, unconfirmed.status_code), (400, 400, 409))
        self.assertIn("cabeçalho", wrong.text)
        self.assertIn("UTF-8", encoded.text)
        self.assertEqual(self.rows(), [])

    async def test_example_download_is_valid_and_does_not_write(self):
        response = await self.client.get("/example.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("products.csv", response.headers["content-disposition"])
        products, issues = parse_csv(response.content)
        self.assertEqual((len(products), issues, self.rows()), (3, [], []))

    def form_values(self, response, *names):
        result = {}
        for name in names:
            match = re.search(rf'name="{name}" value="([^"]*)"', response.text)
            self.assertIsNotNone(match, f"Missing {name} on {response.url}: {response.status_code}")
            result[name] = match.group(1)
        return result

    async def test_catalog_crud_and_csv_export_round_trip(self):
        new = await self.client.get("/products/new")
        csrf = self.form_values(new, "csrf")
        fields = {"sku": "007/á", "name": 'Lápis, "azul"', "price": "2.50", "stock": "12"}
        self.assertEqual((await self.client.post("/products/new", data=fields)).status_code, 403)
        self.assertEqual((await self.client.post("/products/new", data={**csrf, **fields, "price": "-2"})).status_code, 400)
        created = await self.client.post("/products/new", data={**csrf, **fields}, follow_redirects=True)
        self.assertIn("Produto cadastrado.", created.text)
        self.assertEqual((await self.client.post("/products/new", data={**csrf, **fields, "sku": " 007/Á "})).status_code, 409)
        for query in ("007/Á", "LÁPIS,"):
            found = await self.client.get("/products", params={"q": query})
            self.assertIn("007/á", found.text)
        self.assertIn("Nenhum produto", (await self.client.get("/products", params={"q": "%"})).text)

        edit = await self.client.get("/products/edit", params={"key": "007/á"})
        revision = self.form_values(edit, "csrf", "revision")
        update = {**revision, **fields, "key": "007/á", "sku": "008", "stock": "10"}
        updated = await self.client.post("/products/edit", data=update, follow_redirects=True)
        self.assertIn("Produto atualizado.", updated.text)
        self.assertEqual((await self.client.post("/products/edit", data=update)).status_code, 409)
        self.assertEqual((await self.client.get("/products/edit", params={"key": "007/á"})).status_code, 404)

        exported = await self.client.get("/products/export.csv")
        self.assertIn('filename="catalogo.csv"', exported.headers["content-disposition"])
        rows, file_issues = parse_csv(exported.content)
        products, row_issues = validate_rows(rows)
        self.assertEqual((file_issues, row_issues), ([], []))
        self.assertEqual([(p.sku, p.name, p.price_cents, p.stock) for p in products], self.rows())

        confirm = await self.client.get("/products/delete", params={"key": "008"})
        self.assertIn("Confirma a exclusão", confirm.text)
        self.assertEqual(len(self.rows()), 1)
        delete = {**self.form_values(confirm, "csrf", "revision"), "key": "008"}
        deleted = await self.client.post("/products/delete", data=delete, follow_redirects=True)
        self.assertIn("Produto excluído.", deleted.text)
        self.assertEqual(self.rows(), [])
        preview = await self.preview(exported.content)
        self.assertEqual((await self.client.post("/import", data={"token": self.token(preview)})).status_code, 200)
        self.assertEqual(self.rows(), [("008", 'Lápis, "azul"', 250, 10)])

    async def test_catalog_validates_conflicting_edit_and_rejects_stale_delete(self):
        preview = await self.preview(HEADER + "001,Caneta,4,1\n002,Caderno,10,2\n")
        await self.client.post("/import", data={"token": self.token(preview)})
        delete_form = await self.client.get("/products/delete", params={"key": "001"})
        edit = await self.client.get("/products/edit", params={"key": "001"})
        fields = {"key": "001", "sku": "002", "name": "Caneta", "price": "5.10", "stock": "2"}
        fields.update(self.form_values(edit, "csrf", "revision"))
        conflict = await self.client.post("/products/edit", data=fields)
        self.assertEqual(conflict.status_code, 409)
        self.assertIn("Esse SKU já está cadastrado.", conflict.text)
        self.assertEqual((await self.client.post("/products/edit", data={**fields, "sku": "001"})).status_code, 303)
        delete = {**self.form_values(delete_form, "csrf", "revision"), "key": "001"}
        self.assertEqual((await self.client.post("/products/delete", data=delete)).status_code, 409)
        self.assertEqual(self.rows(), [("001", "Caneta", 510, 2), ("002", "Caderno", 1000, 2)])


class ParserTests(unittest.TestCase):
    def test_uses_physical_line_after_quoted_newline_and_preserves_bom_input(self):
        content = '\ufeff' + HEADER + '007,"Produto\nem oferta",0.05,0\n8,Outro,-1,0\n'
        rows, file_issues = parse_csv(content.encode("utf-8"))
        self.assertEqual(file_issues, [])
        products, issues = validate_rows(rows)
        self.assertEqual([(p.line, p.sku, p.price_cents) for p in products], [(2, "007", 5)])
        self.assertEqual([(i.line, i.field) for i in issues], [(4, "price")])

    def test_bounds_numbers_and_file_size_and_flags_malformed_csv(self):
        rows, _ = parse_csv((HEADER + "1,Nome,92233720368547758.08,9223372036854775808\n").encode())
        _, huge = validate_rows(rows)
        self.assertEqual([i.field for i in huge], ["price", "stock"])
        self.assertIsNone(parse_csv(b"0" * (MAX_BYTES + 1))[1][0].line)
        self.assertEqual(parse_csv((HEADER + 'X,"sem fechar,2,3').encode())[1][0].line, 2)
