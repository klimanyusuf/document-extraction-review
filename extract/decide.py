"""Decide whether an extraction can be auto-accepted or must go to a human.

Routing rules (any one sends the document to review):
  - a required field is missing or unreadable
  - a required field's OCR confidence is below the threshold
  - the line items do not add up to the stated total
  - a line item's quantity times unit price does not equal its amount
"""
from __future__ import annotations

from decimal import Decimal

from .rules import Extraction

REQUIRED = ("invoice_number", "date", "total")
MIN_CONFIDENCE = 0.85


def decide(ex: Extraction) -> tuple[str, list[str]]:
    reasons: list[str] = []
    for name in REQUIRED:
        if name not in ex.fields:
            reasons.append(f"missing:{name}")
            continue
        value, conf = ex.fields[name]
        if value.startswith("INVALID:"):
            reasons.append(f"unreadable:{name}")
        elif conf < MIN_CONFIDENCE:
            reasons.append(f"low_confidence:{name}")
    for item in ex.items:
        if item.qty * item.unit != item.amount:
            reasons.append(f"line_math:{item.description}")
    if ex.items and "total" in ex.fields:
        total = Decimal(ex.fields["total"][0])
        if sum((i.amount for i in ex.items), Decimal("0")) != total:
            reasons.append("total_mismatch")
    return ("accepted" if not reasons else "queued"), reasons
