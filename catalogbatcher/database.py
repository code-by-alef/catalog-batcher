import sqlite3
from contextlib import closing
from pathlib import Path

from .imports import Issue, Product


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


def find_conflicts(connection: sqlite3.Connection, products: list[Product]) -> list[Issue]:
    keys = list(dict.fromkeys(product.sku_key for product in products))
    existing = set()
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        placeholders = ", ".join("?" for _ in chunk)
        existing.update(key for (key,) in connection.execute(
            f"SELECT sku_key FROM products WHERE sku_key IN ({placeholders})", chunk,
        ))
    return [
        Issue(product.line, "sku", f"O código {product.sku} já está cadastrado.")
        for product in products if product.sku_key in existing
    ]


def preview_conflicts(path: Path, products: list[Product]) -> list[Issue]:
    with closing(sqlite3.connect(path)) as connection:
        return find_conflicts(connection, products)


def save_batch(path: Path, products: list[Product]) -> list[Issue]:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        conflicts = find_conflicts(connection, products)
        if conflicts:
            return conflicts
        connection.executemany(
            "INSERT INTO products (sku_key, sku, name, price_cents, stock) VALUES (?, ?, ?, ?, ?)",
            ((product.sku_key, product.sku, product.name, product.price_cents, product.stock) for product in products),
        )
    return []
