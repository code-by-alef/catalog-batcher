import csv
import io
import re
from dataclasses import dataclass


HEADER = ["sku", "name", "price", "stock"]
MAX_BYTES = 1024 * 1024
MAX_ROWS = 2000
SQLITE_MAX_INTEGER = 2**63 - 1


@dataclass(frozen=True)
class Issue:
    line: int | None
    field: str
    message: str


@dataclass(frozen=True)
class Product:
    line: int
    sku: str
    name: str
    price_cents: int
    stock: int

    @property
    def sku_key(self) -> str:
        return self.sku.casefold()

    @property
    def display_price(self) -> str:
        return f"{self.price_cents // 100},{self.price_cents % 100:02d}"


def price_cents(value: str) -> int | None:
    if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value):
        return None
    whole, _, fraction = value.partition(".")
    digits = (whole + fraction.ljust(2, "0")).lstrip("0")
    if len(digits) > 19:
        return None
    cents = int(digits or "0")
    return cents if cents <= SQLITE_MAX_INTEGER else None


def stock_count(value: str) -> int | None:
    if not re.fullmatch(r"[0-9]+", value):
        return None
    digits = value.lstrip("0")
    if len(digits) > 19:
        return None
    count = int(digits or "0")
    return count if count <= SQLITE_MAX_INTEGER else None


def parse_csv(content: bytes) -> tuple[list[Product], list[Issue]]:
    if len(content) > MAX_BYTES:
        return [], [Issue(None, "arquivo", "O CSV excede o limite de 1 MiB.")]
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [Issue(None, "arquivo", "Salve o CSV com codificação UTF-8.")]

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    products: list[Product] = []
    issues: list[Issue] = []
    seen: dict[str, int] = {}
    count = 0
    line = 1
    try:
        if next(reader, None) != HEADER:
            return [], [Issue(1, "cabeçalho", "Use as colunas sku,name,price,stock, nessa ordem e separadas por vírgula.")]

        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not row:
                continue
            count += 1
            if count > MAX_ROWS:
                issues.append(Issue(line, "arquivo", f"O limite é de {MAX_ROWS} linhas de produtos por lote."))
                break
            if len(row) != len(HEADER):
                issues.append(Issue(line, "colunas", "A linha deve ter exatamente quatro campos."))
                continue

            sku, name, raw_price, raw_stock = (value.strip() for value in row)
            before = len(issues)
            if not sku or len(sku) > 80 or any(ord(char) < 32 for char in sku):
                issues.append(Issue(line, "sku", "Informe um código de 1 a 80 caracteres em uma única linha."))
            else:
                first = seen.setdefault(sku.casefold(), line)
                if first != line:
                    issues.append(Issue(line, "sku", f"Código repetido no CSV. A primeira ocorrência está na linha {first}."))
            if not name or len(name) > 200 or "\0" in name:
                issues.append(Issue(line, "name", "Informe um nome de 1 a 200 caracteres, sem caracteres nulos."))
            cents = price_cents(raw_price)
            if cents is None:
                issues.append(Issue(line, "price", "Use um preço não negativo com até duas casas decimais e ponto decimal, dentro do limite do banco."))
            stock = stock_count(raw_stock)
            if stock is None:
                issues.append(Issue(line, "stock", "Use um inteiro não negativo dentro do limite do banco."))
            if len(issues) == before and cents is not None and stock is not None:
                products.append(Product(line, sku, name, cents, stock))
    except csv.Error:
        issues.append(Issue(line, "arquivo", "O formato CSV é inválido nesta linha. Confira separadores, aspas e tamanho dos campos."))

    if not count and not issues:
        issues.append(Issue(None, "arquivo", "Inclua pelo menos um produto no CSV."))
    return products, issues
