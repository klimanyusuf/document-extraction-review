"""HTTP API: submit OCR output, review queued documents, record reviewer decisions."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .decide import decide
from .rules import WordIn, extract
from .store import CorrectionError, ReviewStore


class DocumentIn(BaseModel):
    doc_id: str = Field(min_length=1, max_length=128)
    lines: list[list[WordIn]] = Field(min_length=1)


class DecisionIn(BaseModel):
    reviewer: str = Field(min_length=1, max_length=64)
    corrections: dict[str, str] = Field(default_factory=dict)


def create_app(store: ReviewStore) -> FastAPI:
    app = FastAPI(title="document-extraction-review")

    @app.post("/v1/documents")
    def submit(doc: DocumentIn) -> dict:
        ex = extract(doc.lines)
        status, reasons = decide(ex)
        if status == "accepted":
            return {"status": "accepted", "fields": {k: v[0] for k, v in ex.fields.items()}}
        review_id = store.enqueue(doc.doc_id, ex, reasons)
        return {"status": "queued", "review_id": review_id, "reasons": reasons}

    @app.get("/v1/reviews")
    def pending() -> dict:
        return {"pending": store.pending()}

    @app.post("/v1/reviews/{review_id}/approve")
    def approve(review_id: int, body: DecisionIn) -> dict:
        try:
            final = store.approve(review_id, body.reviewer, body.corrections)
        except KeyError:
            raise HTTPException(status_code=404, detail="no such review")
        except CorrectionError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"status": "approved", "final": final}

    return app
