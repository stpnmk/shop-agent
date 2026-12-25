import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from support.db import open_shop


def test_seed(tmp_path):
    with closing(open_shop(tmp_path / "shop.db")) as db:
        tables = ("customers", "courses", "orders", "refunds", "certificates")
        counts = tuple(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in tables
        )
        assert counts == (50, 10, 120, 17, 5)
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_fresh_db(tmp_path):
    path = tmp_path / "demo.db"
    read = "SELECT amount FROM orders WHERE id='A-107'"
    with closing(open_shop(path)) as db, db:
        db.execute("UPDATE orders SET amount=100 WHERE id='A-107'")

    with (
        closing(open_shop(path)) as demo,
        closing(open_shop(tmp_path / "eval.db")) as fresh,
    ):
        assert demo.execute(read).fetchone()[0] == 100
        assert fresh.execute(read).fetchone()[0] == 7920
        assert demo.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_reject_broken_references(tmp_path):
    path = tmp_path / "broken.db"
    with closing(open_shop(path)) as db, db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("UPDATE orders SET customer_id=999 WHERE id='A-107'")
    with pytest.raises(sqlite3.IntegrityError):
        open_shop(path)


def test_concurrent_seed(tmp_path):
    path = tmp_path / "shared.db"
    path.touch()
    ready = Barrier(4, timeout=5)

    def open_and_count():
        ready.wait()
        with closing(open_shop(path)) as db:
            assert not db.in_transaction
            assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            return db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [pool.submit(open_and_count) for _ in range(4)]
        assert [f.result() for f in results] == [120] * 4
