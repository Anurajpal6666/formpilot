"""Comprehensive tests covering rotated pages, low-quality scans, boxed forms, duplicates, Smart Form, and persistence."""

from __future__ import annotations

import uuid
from pathlib import Path

import cv2
import numpy as np
import pymupdf as fitz
from fastapi.testclient import TestClient

from formpilot.api import app
from formpilot.field_extraction import extract_fields_from_page
from formpilot.pipeline import process_document
from formpilot.preprocessing import preprocess_for_ocr, rotate_image
from formpilot.schemas import (
    BoundingBox,
    ExtractionSource,
    RequiredStatus,
    ReviewStatus,
    TextSpan,
)
from formpilot.validation import validate_field


def test_rotated_page_deskew_and_low_quality_warnings() -> None:
    """Rotated pages should be deskewed; low-res/blurry scans must emit honest warnings."""
    # Create a synthetic image with clear horizontal text bars rotated by +4 degrees
    canvas = np.full((600, 500, 3), 255, dtype=np.uint8)
    for y in range(80, 520, 60):
        cv2.putText(canvas, "FULL NAME: JORDAN ELLIS", (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 2)
    tilted = rotate_image(canvas, 4.0)

    _, _, report = preprocess_for_ocr(tilted)
    assert any(step.startswith("upscale_") for step in report.applied_steps)
    assert any("low source resolution" in w.lower() for w in report.quality_warnings)
    assert abs(report.skew_angle_deg) >= 0.4  # Skew detected

    # Severely blurred image should emit a blur warning
    blurry = cv2.GaussianBlur(canvas, (21, 21), 8)
    _, _, blur_report = preprocess_for_ocr(blurry)
    assert any("blurry" in w.lower() for w in blur_report.quality_warnings)


def test_boxed_stacked_government_form_extraction() -> None:
    """Boxed/stacked all-caps form labels without colons should pair with values directly below them."""
    spans = [
        TextSpan(text="1. FULL NAME", confidence=0.92, bbox=BoundingBox(x1=20, y1=40, x2=180, y2=58), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="ELLIS, JORDAN M", confidence=0.90, bbox=BoundingBox(x1=20, y1=64, x2=210, y2=82), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="2. DATE OF BIRTH", confidence=0.91, bbox=BoundingBox(x1=240, y1=40, x2=400, y2=58), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="1991-04-18", confidence=0.93, bbox=BoundingBox(x1=240, y1=64, x2=360, y2=82), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="3. PAY GRADE", confidence=0.88, bbox=BoundingBox(x1=20, y1=110, x2=160, y2=128), page_number=1, source=ExtractionSource.OCR),
        # Intentionally blank value below PAY GRADE
    ]
    fields = extract_fields_from_page(spans, page_number=1)
    by_label = {f.original_label: f for f in fields}
    assert "1. FULL NAME" in by_label
    assert by_label["1. FULL NAME"].extracted_text == "ELLIS, JORDAN M"
    assert "2. DATE OF BIRTH" in by_label
    assert by_label["2. DATE OF BIRTH"].extracted_text == "1991-04-18"
    assert "3. PAY GRADE" in by_label
    assert by_label["3. PAY GRADE"].extracted_text == ""  # Never invent missing text


def test_duplicate_labels_and_garbled_extraction_flagging() -> None:
    """Duplicate labels must get unique field_names; garbled text must be flagged unreadable."""
    spans = [
        TextSpan(text="Phone *: 555-010-1111", confidence=0.95, bbox=BoundingBox(x1=20, y1=40, x2=250, y2=58), page_number=1, source=ExtractionSource.PDF_TEXT),
        TextSpan(text="Phone (Optional): 555-010-2222", confidence=0.95, bbox=BoundingBox(x1=20, y1=80, x2=250, y2=98), page_number=1, source=ExtractionSource.PDF_TEXT),
        TextSpan(text="Address *: %%%###@@@", confidence=0.85, bbox=BoundingBox(x1=20, y1=120, x2=250, y2=138), page_number=1, source=ExtractionSource.OCR),
    ]
    fields = extract_fields_from_page(spans, page_number=1)
    names = [f.field_name for f in fields]
    assert len(names) == len(set(names))  # All field_names unique

    addr = next(f for f in fields if "address" in f.field_name)
    validated = validate_field(addr)
    assert validated.review_status == ReviewStatus.FLAGGED_UNREADABLE
    assert "unreadable_text_pattern" in validated.flags


def test_multipage_digital_pdf_and_original_ocr_preservation(tmp_path: Path) -> None:
    """Multi-page PDF should preserve page numbers, and Smart Form edits must preserve original extracted_text."""
    pdf_path = tmp_path / "multipage_dummy.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 60), "Full Name *: Jordan Ellis", fontsize=11)
    p1.insert_text((50, 90), "Email Address *: jordan@example.org", fontsize=11)
    p1.insert_text((50, 120), "Notes (Optional): Page one note", fontsize=11)
    p1.insert_text((50, 150), "Applicant Phone *: 555-010-2222", fontsize=11)

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 60), "Emergency Contact *: ________", fontsize=11)
    p2.insert_text((50, 90), "Start Date *: 2026-07-01", fontsize=11)
    p2.insert_text((50, 120), "Department: Engineering", fontsize=11)
    p2.insert_text((50, 150), "[x] Confirm accuracy *", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    res = process_document(pdf_path, save_previews=False)
    assert res.summary.total_pages == 2
    p2_fields = [f for f in res.fields if f.page_number == 2]
    assert len(p2_fields) >= 3

    # Upload via authenticated API and verify original extracted_text is preserved after Smart Form edit
    client = TestClient(app)
    email = f"multi_{uuid.uuid4().hex[:8]}@example.org"
    client.post("/api/auth/register", json={"full_name": "Multi Tester", "email": email, "password": "TestPassword2026!"})

    with pdf_path.open("rb") as fh:
        up = client.post("/api/applications/upload", files={"file": ("multipage_dummy.pdf", fh, "application/pdf")})
    assert up.status_code == 200
    app_data = up.json()
    app_id = app_data["id"]

    name_q = next(q for q in app_data["questions"] if "full_name" in q["field_name"])
    assert name_q["extracted_text"] == "Jordan Ellis"

    # User edits answer in Smart Form
    updated = client.put(
        f"/api/applications/{app_id}/answers",
        json={"answers": {name_q["field_id"]: {"value": "Jordan M. Ellis", "confirmed": True}}},
    )
    assert updated.status_code == 200
    updated_q = next(q for q in updated.json()["questions"] if q["field_id"] == name_q["field_id"])
    assert updated_q["current_value"] == "Jordan M. Ellis"
    assert updated_q["extracted_text"] == "Jordan Ellis"  # Original extraction preserved!

    client.delete(f"/api/applications/{app_id}")
