from fastapi.testclient import TestClient

from extract.api import create_app
from extract.decide import decide
from extract.rules import WordIn, extract
from extract.store import CorrectionError, ReviewStore, validate_corrections


def line(text: str, conf: float = 0.98) -> list[WordIn]:
    return [WordIn(text=w, conf=conf) for w in text.split()]


def good_invoice(total_conf: float = 0.98) -> list[list[WordIn]]:
    return [
        line("Acme Supplies Ltd"),
        line("Invoice No: INV-2024-031"),
        line("Date 2024-03-14"),
        line("Widget 2 x 10.00 = 20.00"),
        line("Gadget 1 x 30.00 = 30.00"),
        [WordIn(text="Total", conf=total_conf), WordIn(text="50.00", conf=total_conf)],
    ]


def test_clean_invoice_is_auto_accepted():
    status, reasons = decide(extract(good_invoice()))
    assert status == "accepted" and reasons == []


def test_low_confidence_total_is_routed_to_review():
    status, reasons = decide(extract(good_invoice(total_conf=0.6)))
    assert status == "queued" and "low_confidence:total" in reasons


def test_total_that_disagrees_with_line_items_is_routed_to_review():
    lines = good_invoice()
    lines[-1] = [WordIn(text="Total", conf=0.99), WordIn(text="99.00", conf=0.99)]
    status, reasons = decide(extract(lines))
    assert status == "queued" and "total_mismatch" in reasons


def test_line_math_error_is_caught():
    lines = good_invoice()
    lines[3] = line("Widget 3 x 10.00 = 20.00")
    status, reasons = decide(extract(lines))
    assert any(r.startswith("line_math:Widget") for r in reasons)


def test_missing_invoice_number_is_routed_to_review():
    lines = [l for l in good_invoice() if "Invoice" not in " ".join(w.text for w in l)]
    status, reasons = decide(extract(lines))
    assert "missing:invoice_number" in reasons


def test_impossible_date_is_unreadable_not_silently_accepted():
    lines = good_invoice()
    lines[2] = line("Date 2024-02-31")
    status, reasons = decide(extract(lines))
    assert "unreadable:date" in reasons


def test_european_date_is_normalized_to_iso():
    lines = good_invoice()
    lines[2] = line("Date 14/03/2024")
    assert extract(lines).fields["date"][0] == "2024-03-14"


def test_subtotal_is_not_mistaken_for_total():
    lines = good_invoice()
    lines.append(line("Subtotal 999.00"))
    assert extract(lines).fields["total"][0] == "50.00"


def test_corrections_must_still_pass_validation():
    import pytest
    with pytest.raises(CorrectionError):
        validate_corrections({"total": "-5.00"})
    with pytest.raises(CorrectionError):
        validate_corrections({"date": "14 March"})
    with pytest.raises(CorrectionError):
        validate_corrections({"bank_account": "123"})


def test_approval_records_an_audit_trail_and_cannot_repeat():
    store = ReviewStore()
    ex = extract(good_invoice(total_conf=0.5))
    _, reasons = decide(ex)
    rid = store.enqueue("doc-1", ex, reasons)
    final = store.approve(rid, "dana", {"total": "50.00"})
    assert final["total"] == "50.00"
    assert [e["action"] for e in store.audit_trail(rid)] == ["enqueued", "approved"]
    import pytest
    with pytest.raises(CorrectionError):
        store.approve(rid, "dana", {})


def test_api_queues_bad_documents_and_accepts_good_ones():
    client = TestClient(create_app(ReviewStore()))
    ok = client.post("/v1/documents", json={"doc_id": "a", "lines": [
        [{"text": w, "conf": 0.99} for w in t.split()] for t in
        ["Acme Ltd", "Invoice No: INV-9", "Date 2024-01-02", "Total 5.00"]]})
    assert ok.json()["status"] == "accepted"
    bad = client.post("/v1/documents", json={"doc_id": "b", "lines": [
        [{"text": w, "conf": 0.4} for w in t.split()] for t in
        ["Acme Ltd", "Invoice No: INV-10", "Date 2024-01-02", "Total 9.00"]]})
    body = bad.json()
    assert body["status"] == "queued" and "low_confidence:total" in body["reasons"]
    pending = client.get("/v1/reviews").json()["pending"]
    assert [p["doc_id"] for p in pending] == ["b"]
    decided = client.post(f"/v1/reviews/{body['review_id']}/approve",
                          json={"reviewer": "dana", "corrections": {"total": "9.00"}})
    assert decided.status_code == 200 and decided.json()["final"]["total"] == "9.00"
    assert client.post(f"/v1/reviews/{body['review_id']}/approve",
                       json={"reviewer": "x"}).status_code == 422
