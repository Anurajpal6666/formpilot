"""Quality tests verifying exact original form preservation across diverse synthetic form layouts."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient

from formpilot.api import app
from formpilot.config import settings
from formpilot.db import SessionLocal
from formpilot.models import ApplicationRecord
from formpilot.original_form_filler import fill_original_form_pdf

client = TestClient(app)


def _register_and_login() -> dict[str, str]:
    email = f"origfill_{uuid.uuid4().hex[:8]}@example.org"
    res = client.post(
        "/api/auth/register",
        json={"full_name": "Aarav Sharma", "email": email, "password": "StrongPassword2026!"},
    )
    assert res.status_code == 200, res.text
    return {"email": email}


def test_digital_scholarship_pdf_preserves_exact_page_count_dimensions_and_fills_in_place() -> None:
    _register_and_login()
    orig_path = settings.samples_dir / "04_national_scholarship_application.pdf"
    with fitz.open(str(orig_path)) as orig_pdf:
        orig_pages = len(orig_pdf)
        orig_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in orig_pdf]

    r = client.post("/api/applications/from-sample/04_national_scholarship_application.pdf")
    assert r.status_code == 200
    app_data = r.json()
    app_id = app_data["id"]

    # Fill fields and save
    answers = {}
    for q in app_data["questions"]:
        lbl = q["original_label"].lower()
        val = q["current_value"]
        if "guardian" in lbl:
            val = "Rajesh Sharma"
        elif "date of birth" in lbl:
            val = "2002-08-15"
        elif "email" in lbl:
            val = "aarav.sharma@example.org"
        elif "phone" in lbl:
            val = "+91 98000 12345"
        elif "address" in lbl:
            val = "24 Green Park Road, Pune 411001"
        elif "institution" in lbl:
            val = "National Institute of Demo"
        elif "roll" in lbl:
            val = "NID2026CS01"
        elif "percentage" in lbl:
            val = "92.5%"
        elif "bank name" in lbl:
            val = "State Bank of Demo"
        elif "account number" in lbl:
            val = "400012345678"
        elif "ifsc" in lbl:
            val = "SBIN0001234"
        answers[q["field_id"]] = {"value": val, "confirmed": True}

    save_r = client.put(f"/api/applications/{app_id}/answers", json={"answers": answers})
    assert save_r.status_code == 200

    # Check fill report
    rep_r = client.get(f"/api/applications/{app_id}/fill-report")
    assert rep_r.status_code == 200
    rep = rep_r.json()
    assert rep["original_preserved"] is True
    assert rep["original_page_count"] == orig_pages
    assert rep["output_page_count"] == orig_pages
    assert rep["page_dimensions_preserved"] is True
    assert rep["placed_count"] >= 10
    assert rep["unplaced_fields"] == []

    # Download filled original PDF and inspect with PyMuPDF
    dl = client.get(f"/api/applications/{app_id}/download/pdf")
    assert dl.status_code == 200
    assert dl.headers.get("X-FormPilot-Original-Preserved") == "true"

    with fitz.open(stream=dl.content, filetype="pdf") as filled_pdf:
        assert len(filled_pdf) == orig_pages
        filled_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in filled_pdf]
        assert filled_dims == orig_dims
        page_text = filled_pdf[0].get_text("text")
        assert "NATIONAL MERIT SCHOLARSHIP" in page_text
        assert "Rajesh Sharma" in page_text
        assert "SBIN0001234" in page_text
        assert "92.5%" in page_text


def test_multipage_2page_pdf_preserves_exact_2_pages_and_dimensions() -> None:
    _register_and_login()
    orig_path = settings.samples_dir / "03_scholarship_mixed_2page.pdf"
    with fitz.open(str(orig_path)) as orig_pdf:
        assert len(orig_pdf) == 2
        orig_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in orig_pdf]

    r = client.post("/api/applications/from-sample/03_scholarship_mixed_2page.pdf")
    assert r.status_code == 200
    app_id = r.json()["id"]

    dl = client.get(f"/api/applications/{app_id}/download/pdf")
    assert dl.status_code == 200
    with fitz.open(stream=dl.content, filetype="pdf") as filled_pdf:
        assert len(filled_pdf) == 2
        filled_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in filled_pdf]
        assert filled_dims == orig_dims


def test_native_acroform_pdf_fills_real_widgets_in_place(tmp_path: Path) -> None:
    _register_and_login()
    # Create a real synthetic interactive AcroForm PDF (text + checkbox widgets)
    acro_path = tmp_path / "synthetic_acroform.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((50, 60), "CITIZEN BENEFIT APPLICATION (INTERACTIVE PDF)", fontsize=14, fontname="hebo")
    page.insert_text((50, 110), "Applicant Full Name *:", fontsize=11)
    w1 = fitz.Widget()
    w1.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w1.field_name = "applicant_full_name"
    w1.field_label = "Applicant Full Name *"
    w1.rect = fitz.Rect(210, 96, 460, 116)
    page.add_widget(w1)

    page.insert_text((50, 150), "City *:", fontsize=11)
    w2 = fitz.Widget()
    w2.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w2.field_name = "city"
    w2.field_label = "City *"
    w2.rect = fitz.Rect(210, 136, 460, 156)
    page.add_widget(w2)
    doc.save(str(acro_path))
    doc.close()

    with acro_path.open("rb") as f:
        up = client.post(
            "/api/applications/upload",
            files={"file": ("synthetic_acroform.pdf", f, "application/pdf")},
        )
    assert up.status_code == 200, up.text
    app_data = up.json()
    app_id = app_data["id"]

    answers = {}
    for q in app_data["questions"]:
        if "city" in q["original_label"].lower():
            answers[q["field_id"]] = {"value": "Kolkata", "confirmed": True}
        else:
            answers[q["field_id"]] = {"value": "Aarav Sharma", "confirmed": True}
    client.put(f"/api/applications/{app_id}/answers", json={"answers": answers})

    rep = client.get(f"/api/applications/{app_id}/fill-report").json()
    assert rep["original_preserved"] is True
    assert rep["original_page_count"] == 1
    assert rep["output_page_count"] == 1
    assert rep["widget_count"] >= 2

    dl = client.get(f"/api/applications/{app_id}/download/pdf")
    assert dl.status_code == 200
    with fitz.open(stream=dl.content, filetype="pdf") as filled:
        assert len(filled) == 1
        assert (round(filled[0].rect.width, 1), round(filled[0].rect.height, 1)) == (612.0, 792.0)
        widget_vals = {w.field_name: w.field_value for w in filled[0].widgets()}
        assert widget_vals.get("city") == "Kolkata"
        assert widget_vals.get("applicant_full_name") == "Aarav Sharma"


def test_missing_original_file_reports_honest_limitation_instead_of_redesigning() -> None:
    _register_and_login()
    r = client.post("/api/applications/from-sample/01_patient_intake_digital.pdf")
    assert r.status_code == 200
    app_id = r.json()["id"]

    # Point filename & document_id to a non-existent source file to verify honest limitation reporting
    db = SessionLocal()
    rec = db.query(ApplicationRecord).filter(ApplicationRecord.id == app_id).first()
    assert rec is not None
    rec.document_id = "doc_missing_source"
    rec.filename = "deleted_original.pdf"
    db.commit()
    db.close()

    rep = client.get(f"/api/applications/{app_id}/fill-report").json()
    assert rep["original_preserved"] is False
    assert rep["limitation_message"]

    dl = client.get(f"/api/applications/{app_id}/download/pdf")
    assert dl.status_code == 422

    # Separate explicit Summary PDF alternative still works cleanly
    summary_dl = client.get(f"/api/applications/{app_id}/download/summary")
    assert summary_dl.status_code == 200
    assert summary_dl.content.startswith(b"%PDF")
