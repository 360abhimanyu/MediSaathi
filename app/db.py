"""SQLite storage for prescriptions, reports and reminder history."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from .config import DATA_DIR

DB_PATH = DATA_DIR / "medisaathi.db"


@contextmanager
def conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init() -> None:
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS prescriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                redacted_text TEXT,
                medicines TEXT NOT NULL,
                diagnoses TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                filename TEXT,
                tests TEXT NOT NULL
            );
            """
        )


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add_prescription(redacted_text: str, medicines: list, diagnoses: list) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO prescriptions (created_at, redacted_text, medicines, diagnoses) VALUES (?,?,?,?)",
            (_now(), redacted_text, json.dumps(medicines), json.dumps(diagnoses)),
        )
        return cur.lastrowid


def add_report(filename: str, tests: list) -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO reports (created_at, filename, tests) VALUES (?,?,?)",
                        (_now(), filename, json.dumps(tests)))
        return cur.lastrowid


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in ("medicines", "diagnoses", "tests"):
        if k in d:
            d[k] = json.loads(d[k])
    return d


def latest_prescription() -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM prescriptions ORDER BY id DESC LIMIT 1").fetchone()
    return _row(r) if r else None


def latest_report() -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM reports ORDER BY id DESC LIMIT 1").fetchone()
    return _row(r) if r else None


def list_prescriptions() -> list[dict]:
    with conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM prescriptions ORDER BY id DESC")]


def list_reports() -> list[dict]:
    with conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM reports ORDER BY id DESC")]


def delete(kind: str, item_id: int) -> None:
    table = {"prescription": "prescriptions", "report": "reports"}[kind]
    with conn() as c:
        c.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))


def test_trends() -> dict[str, list[dict]]:
    """Values of each test across all reports, oldest first - for the History page."""
    trends: dict[str, list[dict]] = {}
    for rep in reversed(list_reports()):
        for t in rep["tests"]:
            trends.setdefault(t["name"], []).append(
                {"date": rep["created_at"], "value": t["value"], "unit": t["unit"], "status": t["status"]}
            )
    return {k: v for k, v in trends.items() if len(v) >= 1}
