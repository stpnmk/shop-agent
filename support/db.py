"""Открытие постоянной демобазы или отдельной копии для сценария."""

import sqlite3
from pathlib import Path

DUMP = Path(__file__).resolve().parents[1] / "data" / "shop.sql"


def open_shop(path: Path) -> sqlite3.Connection:
    # В режиме LEGACY executescript сам сделал бы COMMIT до загрузки дампа.
    db = sqlite3.connect(path, autocommit=True)
    try:
        # Только один клиент может проверить пустоту базы и заполнить её.
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone() is None:
            dump = DUMP.read_text(encoding="utf-8").strip()
            body = dump.partition("BEGIN TRANSACTION;")[2].removesuffix("COMMIT;")
            if not body or not dump.endswith("COMMIT;"):
                raise sqlite3.DatabaseError("Неверный формат дампа магазина.")
            db.executescript(body)
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise sqlite3.IntegrityError("В базе магазина нарушены внешние ключи.")
        db.execute("COMMIT")
        db.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
        db.execute("PRAGMA foreign_keys = ON")
        return db
    except BaseException:
        db.close()
        raise
