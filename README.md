# document-extraction-review

Turns OCR output from invoices into structured fields. Each document is either accepted automatically or routed to a human reviewer, and every decision is logged.

## Why routing matters more than extraction accuracy

Extraction rules will sometimes be wrong. The safe behavior is to know which results to distrust. This system checks four things before accepting a document:

- the required fields are present and readable
- each field's OCR confidence clears 0.85, based on the lowest word confidence on its line
- every line item satisfies quantity times unit price equals amount
- the line items add up to the stated total

A failing document goes to a review queue with the reasons attached. Reviewer corrections go through the same validation rules as extraction, so a reviewer can't approve a negative total or a date that is not ISO. Each decision is recorded in an append-only audit table with the reviewer's name.

## Pieces

- **`extract/rules.py`**: line-oriented extraction. Money uses `Decimal`, not floats. Dates are normalized to ISO, and impossible dates are flagged rather than guessed.
- **`extract/decide.py`**: the routing rules above.
- **`extract/store.py`**: SQLite review queue, audit log and correction validation.
- **`extract/api.py`**: `POST /v1/documents`, `GET /v1/reviews`, `POST /v1/reviews/{id}/approve`.

## Run

```bash
pip install -r requirements.txt
pytest -q   # 11 tests
```

## Limits

- No OCR engine is included. The input is OCR output (words with confidences), so any engine (Tesseract, a cloud OCR API) can feed it.
- Extraction is rule-based and tuned to the invoice format in the tests. A real deployment needs format-specific rules or a layout-aware model, and the same routing still applies.
- The API has no authentication. A real deployment needs reviewer identity from the auth layer, not from the request body.
