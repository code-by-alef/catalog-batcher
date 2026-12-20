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
        return self.decimal_price.replace(".", ",")

    @property
    def decimal_price(self) -> str:
        return f"{self.price_cents // 100}.{self.price_cents % 100:02d}"

    @property
    def fields(self) -> "Fields":
        return Fields(self.sku, self.name, self.decimal_price, str(self.stock))


@dataclass(frozen=True)
class Fields:
    sku: str = ""
    name: str = ""
    price: str = ""
    stock: str = ""


@dataclass(frozen=True)
class DraftRow:
    fields: Fields
    column_count: int = 4
    extra: tuple[str, ...] = ()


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


def validate_product(fields: Fields, line: int = 0) -> tuple[Product | None, list[Issue]]:
    sku, name = fields.sku.strip(), fields.name.strip()
    issues = []
    if not sku or len(sku) > 80 or any(ord(char) < 32 for char in sku):
        issues.append(Issue(line, "sku", "Informe um código de 1 a 80 caracteres em uma única linha."))
    if not name or len(name) > 200 or "\0" in name:
        issues.append(Issue(line, "name", "Informe um nome de 1 a 200 caracteres, sem caracteres nulos."))
    cents = price_cents(fields.price.strip())
    if cents is None:
        issues.append(Issue(line, "price", "Use um preço não negativo com até duas casas decimais e ponto decimal, dentro do limite do banco."))
    stock = stock_count(fields.stock.strip())
    if stock is None:
        issues.append(Issue(line, "stock", "Use um inteiro não negativo dentro do limite do banco."))
    if issues:
        return None, issues
    return Product(line, sku, name, cents, stock), []


def validate_rows(rows: dict[int, DraftRow]) -> tuple[list[Product], list[Issue]]:
    products = []
    issues = []
    seen: dict[str, int] = {}
    for line, row in rows.items():
        product, field_issues = validate_product(row.fields, line)
        issues.extend(field_issues)
        if row.column_count != len(HEADER):
            issues.append(Issue(line, "colunas", "A linha deve ter exatamente quatro campos. Revise e salve os quatro valores."))
        sku = row.fields.sku.strip().casefold()
        if sku and not any(issue.field == "sku" for issue in field_issues):
            first = seen.setdefault(sku, line)
            if first != line:
                issues.append(Issue(line, "sku", f"Código repetido no CSV. A primeira ocorrência está na linha {first}."))
        if product:
            products.append(product)
    return products, issues


def parse_csv(content: bytes) -> tuple[dict[int, DraftRow], list[Issue]]:
    if len(content) > MAX_BYTES:
        return {}, [Issue(None, "arquivo", "O CSV excede o limite de 1 MiB.")]
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {}, [Issue(None, "arquivo", "Salve o CSV com codificação UTF-8.")]

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows: dict[int, DraftRow] = {}
    line = 1
    try:
        if next(reader, None) != HEADER:
            return {}, [Issue(1, "cabeçalho", "Use as colunas sku,name,price,stock, nessa ordem e separadas por vírgula.")]

        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not row:
                continue
            if len(rows) >= MAX_ROWS:
                return {}, [Issue(line, "arquivo", f"O limite é de {MAX_ROWS} linhas de produtos por lote.")]
            rows[line] = DraftRow(Fields(*row[:4]), len(row), tuple(row[4:]))
    except csv.Error:
        return {}, [Issue(line, "arquivo", "O formato CSV é inválido nesta linha. Confira separadores, aspas e tamanho dos campos.")]

    if not rows:
        return {}, [Issue(None, "arquivo", "Inclua pelo menos um produto no CSV.")]
    return rows, []
