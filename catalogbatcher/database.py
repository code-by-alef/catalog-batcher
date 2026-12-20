import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from .imports import Issue, Product


PRODUCT_COLUMNS = "sku, name, price_cents, stock"
INSERT_PRODUCT = "INSERT INTO products (sku_key, sku, name, price_cents, stock) VALUES (?, ?, ?, ?, ?)"


class DuplicateSku(Exception):
    pass


class StaleProduct(Exception):
    pass


def values(product: Product) -> tuple[str, str, int, int]:
    return product.sku, product.name, product.price_cents, product.stock


def revision(product: Product) -> str:
    return sha256(repr(values(product)).encode("utf-8")).hexdigest()


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS products (
                sku_key TEXT PRIMARY KEY NOT NULL,
                sku TEXT NOT NULL,
                name TEXT NOT NULL,
                price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
                stock INTEGER NOT NULL CHECK (stock >= 0)
            )
        """)


def find_conflicts(connection: sqlite3.Connection, skus: dict[int, str]) -> list[Issue]:
    keys = list(dict.fromkeys(sku.casefold() for sku in skus.values()))
    existing = set()
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        placeholders = ", ".join("?" for _ in chunk)
        existing.update(key for (key,) in connection.execute(
            f"SELECT sku_key FROM products WHERE sku_key IN ({placeholders})", chunk,
        ))
    return [
        Issue(line, "sku", f"O código {sku} já está cadastrado.")
        for line, sku in skus.items() if sku.casefold() in existing
    ]


def preview_conflicts(path: Path, skus: dict[int, str]) -> list[Issue]:
    with closing(sqlite3.connect(path)) as connection:
        return find_conflicts(connection, skus)


def save_batch(path: Path, products: list[Product]) -> list[Issue]:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        conflicts = find_conflicts(connection, {product.line: product.sku for product in products})
        if conflicts:
            return conflicts
        connection.executemany(
            INSERT_PRODUCT, ((product.sku_key, *values(product)) for product in products),
        )
    return []


def get_product(connection: sqlite3.Connection, key: str) -> Product | None:
    row = connection.execute(f"SELECT {PRODUCT_COLUMNS} FROM products WHERE sku_key = ?", (key,)).fetchone()
    return Product(0, *row) if row else None


def read_product(path: Path, key: str) -> Product | None:
    with closing(sqlite3.connect(path)) as connection:
        return get_product(connection, key)


def list_products(path: Path, query: str, page: int, page_size: int) -> tuple[list[Product], int, int]:
    where = "WHERE instr(sku_key, ?) > 0 OR instr(casefold(name), ?) > 0" if query else ""
    params = (query.casefold(),) * 2 if query else ()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        connection.execute("BEGIN")
        count = connection.execute(f"SELECT COUNT(*) FROM products {where}", params).fetchone()[0]
        page = min(page, max(1, (count + page_size - 1) // page_size))
        rows = connection.execute(
            f"SELECT {PRODUCT_COLUMNS} FROM products {where} ORDER BY sku_key LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
    return [Product(0, *row) for row in rows], count, page


def export_products(path: Path):
    with closing(sqlite3.connect(path)) as connection:
        for row in connection.execute(f"SELECT {PRODUCT_COLUMNS} FROM products ORDER BY sku_key"):
            yield Product(0, *row)


def create_product(path: Path, product: Product) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        cursor = connection.execute(
            INSERT_PRODUCT + " ON CONFLICT(sku_key) DO NOTHING", (product.sku_key, *values(product)),
        )
        if not cursor.rowcount:
            raise DuplicateSku


def require_current(connection: sqlite3.Connection, key: str, expected_revision: str) -> None:
    current = get_product(connection, key)
    if current is None or revision(current) != expected_revision:
        raise StaleProduct


def update_product(path: Path, key: str, expected_revision: str, product: Product) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        require_current(connection, key, expected_revision)
        if product.sku_key != key and get_product(connection, product.sku_key):
            raise DuplicateSku
        connection.execute(
            "UPDATE products SET sku_key = ?, sku = ?, name = ?, price_cents = ?, stock = ? WHERE sku_key = ?",
            (product.sku_key, *values(product), key),
        )


def delete_product(path: Path, key: str, expected_revision: str) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        require_current(connection, key, expected_revision)
        connection.execute("DELETE FROM products WHERE sku_key = ?", (key,))
