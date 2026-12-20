import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import httpx

from catalogbatcher.app import create_app
from catalogbatcher.imports import MAX_BYTES, parse_csv


HEADER = "sku,name,price,stock\n"


class ImportTests(unittest.IsolatedAsyncioTestCase):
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
        return await self.client.post("/preview", files={"file": ("products.csv", content, "text/csv")})

    def token(self, response):
        match = re.search(r'name="token" value="([^"]+)"', response.text)
        self.assertIsNotNone(match, response.text)
        return match.group(1)

    async def test_preview_does_not_write_and_confirmation_saves_full_batch_once(self):
        response = await self.preview(HEADER + '001,"Caneta, azul",4.50,30\n002,Caderno,19.90,12\nP-003,Estojo,24,7\n')
        self.assertEqual(response.status_code, 200)
        self.assertIn("Prévia da importação", response.text)
        self.assertIn("4,50", response.text)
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

    async def test_reports_field_errors_and_rejects_all_rows(self):
        response = await self.preview(HEADER + "1,Caneta,2,3\n2,,-0.5,1.5\n003,Grampeador,3.124,1\n")
        self.assertEqual(response.status_code, 400)
        for field in ("name", "price", "stock"):
            self.assertIn(f"<td>{field}</td>", response.text)
        self.assertIn("<td>3</td>", response.text)
        self.assertIn("<td>4</td>", response.text)
        self.assertNotIn('name="token"', response.text)
        self.assertEqual(self.rows(), [])

    async def test_rejects_duplicates_in_file_and_database(self):
        initial = await self.preview(HEADER + "BASE,Existente,10,3\n")
        await self.client.post("/import", data={"token": self.token(initial)})
        response = await self.preview(HEADER + "a01,Primeiro,2,0\n A01 ,Segundo,3,1\n base ,Terceiro,8,1\n")
        self.assertEqual(response.status_code, 400)
        self.assertIn("primeira ocorrência está na linha 2", response.text)
        self.assertIn("O código base já está cadastrado", response.text)
        self.assertEqual(self.rows(), [("BASE", "Existente", 1000, 3)])

    async def test_rechecks_duplicates_after_preview_and_cancels_entire_batch(self):
        response = await self.preview(HEADER + "001,Caneta,4,1\n002,Caderno,10,2\n")
        competing = await self.preview(HEADER + "002,Existente,99,1\n")
        self.assertEqual((await self.client.post("/import", data={"token": self.token(competing)})).status_code, 200)
        result = await self.client.post("/import", data={"token": self.token(response)})
        self.assertEqual(result.status_code, 409)
        self.assertIn("O código 002 já está cadastrado", result.text)
        self.assertEqual(self.rows(), [("002", "Existente", 9900, 1)])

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


class ParserTests(unittest.TestCase):
    def test_uses_physical_line_after_quoted_newline_and_preserves_bom_input(self):
        content = '\ufeff' + HEADER + '007,"Produto\nem oferta",0.05,0\n8,Outro,-1,0\n'
        products, issues = parse_csv(content.encode("utf-8"))
        self.assertEqual([(p.line, p.sku, p.price_cents) for p in products], [(2, "007", 5)])
        self.assertEqual([(i.line, i.field) for i in issues], [(4, "price")])

    def test_bounds_numbers_and_file_size_and_flags_malformed_csv(self):
        _, huge = parse_csv((HEADER + "1,Nome,92233720368547758.08,9223372036854775808\n").encode())
        self.assertEqual([i.field for i in huge], ["price", "stock"])
        self.assertIsNone(parse_csv(b"0" * (MAX_BYTES + 1))[1][0].line)
        self.assertEqual(parse_csv((HEADER + 'X,"sem fechar,2,3').encode())[1][0].line, 2)
