"""Rule-based field extraction over OCR output. Each field carries the lowest word confidence on its line.

OCR input is lines of words with a confidence in [0, 1]. Extraction is line-oriented: a field is only
trusted with the confidence of the words that produced it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel


class WordIn(BaseModel):
    text: str
    conf: float


@dataclass(frozen=True)
class Item:
    description: str
    qty: Decimal
    unit: Decimal
    amount: Decimal


@dataclass
class Extraction:
    fields: dict[str, tuple[str, float]] = field(default_factory=dict)  # name -> (value, confidence)
    items: list[Item] = field(default_factory=list)


INVOICE_NO = re.compile(r"(?i)invoice\s*(?:no\.?|number|#)\s*[:#]?\s*([A-Z0-9][A-Z0-9-]{2,})")
DATE_ANY = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})\b")
TOTAL = re.compile(r"(?i)\btotal\b[:\s]*[£$€]?\s*([\d,]+\.\d{2})\b")
ITEM = re.compile(r"^(.+?)\s+(\d+)\s*x\s*([\d,]+\.\d{2})\s*=\s*([\d,]+\.\d{2})$")


def _money(raw: str) -> Decimal:
    return Decimal(raw.replace(",", ""))


def _iso_date(raw: str) -> str:
    if "/" in raw:
        d, m, y = raw.split("/")
        raw = f"{y}-{m}-{d}"
    date.fromisoformat(raw)  # raises ValueError on impossible dates such as 2024-02-31
    return raw


def extract(lines: list[list[WordIn]]) -> Extraction:
    out = Extraction()
    texts = [(" ".join(w.text for w in line), min((w.conf for w in line), default=0.0)) for line in lines if line]
    if texts:
        out.fields["vendor"] = (texts[0][0], texts[0][1])
    for text, conf in texts:
        if m := INVOICE_NO.search(text):
            out.fields.setdefault("invoice_number", (m.group(1), conf))
        if m := DATE_ANY.search(text):
            try:
                out.fields.setdefault("date", (_iso_date(m.group(1)), conf))
            except ValueError:
                out.fields.setdefault("date", ("INVALID:" + m.group(1), conf))
        if m := TOTAL.search(text):
            out.fields.setdefault("total", (str(_money(m.group(1))), conf))
        if m := ITEM.match(text):
            try:
                out.items.append(Item(m.group(1).strip(), Decimal(m.group(2)),
                                      _money(m.group(3)), _money(m.group(4))))
            except InvalidOperation:
                pass
    return out
