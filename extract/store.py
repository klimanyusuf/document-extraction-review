"""Review queue backed by SQLite. Every decision is written to an append-only audit table."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from .rules import Extraction

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    reasons TEXT NOT NULL,
    proposed TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    final TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL,
    at TEXT NOT NULL
);
"""


class CorrectionError(ValueError):
    pass


class ReviewStore:
    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def enqueue(self, doc_id: str, ex: Extraction, reasons: list[str]) -> int:
        proposed = {k: v[0] for k, v in ex.fields.items()}
        cur = self.db.execute("INSERT INTO reviews (doc_id, reasons, proposed) VALUES (?, ?, ?)",
                              (doc_id, json.dumps(reasons), json.dumps(proposed)))
        self.db.commit()
        review_id = cur.lastrowid
        self._audit(review_id, "enqueued", "system", json.dumps(reasons))
        return review_id

    def pending(self) -> list[dict]:
        rows = self.db.execute("SELECT * FROM reviews WHERE status = 'pending' ORDER BY id").fetchall()
        return [{"id": r["id"], "doc_id": r["doc_id"], "reasons": json.loads(r["reasons"]),
                 "proposed": json.loads(r["proposed"])} for r in rows]

    def approve(self, review_id: int, reviewer: str, corrections: dict[str, str]) -> dict:
        row = self.db.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
        if row is None:
            raise KeyError(review_id)
        if row["status"] != "pending":
            raise CorrectionError("review already decided")
        final = json.loads(row["proposed"]) | validate_corrections(corrections)
        self.db.execute("UPDATE reviews SET status = 'approved', final = ? WHERE id = ?",
                        (json.dumps(final), review_id))
        self.db.commit()
        self._audit(review_id, "approved", reviewer, json.dumps(corrections, sort_keys=True))
        return final

    def audit_trail(self, review_id: int) -> list[dict]:
        rows = self.db.execute("SELECT action, actor, detail FROM audit WHERE review_id = ? ORDER BY id",
                               (review_id,)).fetchall()
        return [dict(r) for r in rows]

    def _audit(self, review_id: int, action: str, actor: str, detail: str) -> None:
        self.db.execute("INSERT INTO audit (review_id, action, actor, detail, at) VALUES (?, ?, ?, ?, ?)",
                        (review_id, action, actor, detail, datetime.now(timezone.utc).isoformat()))
        self.db.commit()


def validate_corrections(corr: dict[str, str]) -> dict[str, str]:
    """Reviewers can fix fields, but a correction must still satisfy the same rules as extraction."""
    allowed = {"vendor", "invoice_number", "date", "total"}
    unknown = set(corr) - allowed
    if unknown:
        raise CorrectionError(f"unknown fields: {sorted(unknown)}")
    if "total" in corr:
        try:
            value = Decimal(corr["total"].replace(",", ""))
        except InvalidOperation:
            raise CorrectionError("total is not a number")
        if value <= 0:
            raise CorrectionError("total must be positive")
    if "date" in corr:
        from datetime import date as _d
        try:
            _d.fromisoformat(corr["date"])
        except ValueError:
            raise CorrectionError("date must be ISO yyyy-mm-dd")
    if "invoice_number" in corr and not corr["invoice_number"].strip():
        raise CorrectionError("invoice_number cannot be blank")
    return corr
