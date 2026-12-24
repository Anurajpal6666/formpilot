"""Tests for advanced Computer Vision (perspective warp, table detection) and AI Document Intelligence (income certs, conflicts)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from evaluation.generate_samples import generate_all_samples
from formpilot.application_service import run_application_verification
from formpilot.document_intelligence import (
    detect_cross_document_conflicts,
    detect_supporting_document_type,
    extract_supporting_document,
)
from formpilot.field_extraction import extract_fields_from_page
from formpilot.models import SupportingDocumentRecord
from formpilot.preprocessing import (
    detect_and_warp_document_boundary,
    detect_table_regions,
    load_image_bgr,
    preprocess_for_ocr,
)
from formpilot.schemas import (
    BoundingBox,
    DocumentResult,
    DocumentSummary,
    ExtractedField,
    ExtractionSource,
    FieldType,
    RequiredStatus,
    TextSpan,
)
from formpilot.security import encrypt_json


def test_perspective_boundary_warp_on_camera_capture(tmp_path: Path) -> None:
    """4-point perspective boundary detector should rectify a camera-captured document on a dark desk."""
    generate_all_samples(tmp_path)
    cam_path = tmp_path / "05_camera_perspective_scan.png"
    img = load_image_bgr(cam_path)

    warped, did_warp = detect_and_warp_document_boundary(img)
    assert did_warp is True
    assert warped.shape[1] < img.shape[1]  # Dark desk border cropped out
    assert warped.shape[0] < img.shape[0]

    _, _, report = preprocess_for_ocr(img)
    assert "perspective_boundary_warp" in report.applied_steps


def test_opencv_table_detection_and_kv_extraction() -> None:
    """OpenCV table detector should find a drawn 2-column grid and extract label-value rows."""
    canvas = np.full((600, 900), 255, dtype=np.uint8)
    # Draw 3-row, 2-column table grid
    for y in (100, 200, 300, 400):
        cv2.line(canvas, (80, y), (820, y), 0, 3)
    for x in (80, 400, 820):
        cv2.line(canvas, (x, 100), (x, 400), 0, 3)

    binary_inv = 255 - canvas
    tables = detect_table_regions(binary_inv)
    assert len(tables) == 1
    assert len(tables[0].row_lines) >= 3
    assert len(tables[0].col_lines) >= 2

    spans = [
        TextSpan(text="Field", confidence=0.98, bbox=BoundingBox(x1=100, y1=130, x2=180, y2=160), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="Value", confidence=0.98, bbox=BoundingBox(x1=430, y1=130, x2=520, y2=160), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="Institution Name *", confidence=0.95, bbox=BoundingBox(x1=100, y1=230, x2=320, y2=260), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="Western Institute", confidence=0.94, bbox=BoundingBox(x1=430, y1=230, x2=680, y2=260), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="Academic Percentage *", confidence=0.96, bbox=BoundingBox(x1=100, y1=330, x2=340, y2=360), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="91.4%", confidence=0.97, bbox=BoundingBox(x1=430, y1=330, x2=520, y2=360), page_number=1, source=ExtractionSource.OCR),
    ]
    fields = extract_fields_from_page(spans, page_number=1, tables=tables)
    by_label = {f.original_label: f.extracted_text for f in fields}
    assert by_label.get("Institution Name *") == "Western Institute"
    assert by_label.get("Academic Percentage *") == "91.4%"
    assert "Field" not in by_label  # Table header skipped cleanly


def test_income_certificate_detection_and_extraction(tmp_path: Path) -> None:
    """Income certificate should be classified accurately and extract annual_income & certificate_number."""
    generate_all_samples(tmp_path)
    inc_path = tmp_path / "supporting" / "dummy_income_certificate.pdf"
    res = extract_supporting_document(inc_path, "dummy_income_certificate.pdf", "income_certificate")
    assert res["detected_doc_type"] == "income_certificate"
    by_key = {e["canonical_key"]: e["value"] for e in res["entities"]}
    assert by_key["annual_income"] == "240000"
    assert by_key["certificate_number"] == "INC-2026-88421"
    assert "Tehsildar" in by_key["issuing_authority"]


def test_cross_document_conflict_detection_blocks_verification() -> None:
    """Conflicting DOB across Aadhaar and PAN must be detected and block verification until confirmed."""
    rec_aadhaar = SupportingDocumentRecord(
        id="sup_1",
        application_id="app_1",
        user_id="usr_1",
        requested_doc_type="aadhaar",
        detected_doc_type="aadhaar",
        filename="dummy_aadhaar.pdf",
        file_type="pdf",
        stored_path="",
        consent_granted=True,
        avg_confidence=0.98,
        status="extracted",
        extracted_encrypted=encrypt_json(
            [{"canonical_key": "date_of_birth", "label": "Date of Birth", "value": "2002-08-15", "confidence": 0.98, "page_number": 1}]
        ),
    )
    rec_pan = SupportingDocumentRecord(
        id="sup_2",
        application_id="app_1",
        user_id="usr_1",
        requested_doc_type="pan",
        detected_doc_type="pan",
        filename="dummy_pan.pdf",
        file_type="pdf",
        stored_path="",
        consent_granted=True,
        avg_confidence=0.97,
        status="extracted",
        extracted_encrypted=encrypt_json(
            [{"canonical_key": "date_of_birth", "label": "Date of Birth", "value": "2002-09-15", "confidence": 0.97, "page_number": 1}]
        ),
    )

    conflicts = detect_cross_document_conflicts([rec_aadhaar, rec_pan])
    assert len(conflicts) == 1
    assert conflicts[0]["canonical_key"] == "date_of_birth"

    doc = DocumentResult(
        document_id="doc_test",
        filename="form.pdf",
        file_type="pdf",
        file_size_bytes=100,
        summary=DocumentSummary(total_pages=1, total_fields=1),
        fields=[
            ExtractedField(
                field_id="fld_dob",
                field_name="date_of_birth",
                original_label="Date of Birth *",
                field_type=FieldType.DATE,
                required_status=RequiredStatus.REQUIRED,
                extracted_text="2002-08-15",
                confidence_score=0.98,
                page_number=1,
            )
        ],
    )
    # Unconfirmed DOB with conflicting documents MUST fail verification
    ver = run_application_verification(
        doc,
        answers_map={"fld_dob": {"value": "2002-08-15", "confirmed": False}},
        supporting_records=[rec_aadhaar, rec_pan],
    )
    assert ver["ready_for_preview"] is False
    assert any(i["category"] == "inconsistent_answers" for i in ver["issues"])


def test_blank_indian_scholarship_form_filters_template_hints_and_splits_subfields() -> None:
    """Blank form template hints (Mr./Mrs./Miss, YES/NO, next field labels) must never be treated as filled values."""
    spans = [
        TextSpan(text="1. Full Name of Applicant: Mr./Mrs./Miss", confidence=0.97, bbox=BoundingBox(x1=20, y1=40, x2=400, y2=58), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="3. Date of Birth: 4.Marital status: pasted here& other duly attested", confidence=0.95, bbox=BoundingBox(x1=20, y1=80, x2=450, y2=98), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="10. Whether in full time employment: YES/NO", confidence=0.98, bbox=BoundingBox(x1=20, y1=120, x2=400, y2=138), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="b)Permanent Address: P.O.", confidence=0.96, bbox=BoundingBox(x1=20, y1=160, x2=300, y2=178), page_number=1, source=ExtractionSource.OCR),
        TextSpan(text="c) S.B A/C No d) IFSC Code", confidence=0.94, bbox=BoundingBox(x1=20, y1=200, x2=350, y2=218), page_number=1, source=ExtractionSource.OCR),
    ]
    fields = extract_fields_from_page(spans, page_number=1)
    by_label = {f.original_label: f.extracted_text for f in fields}

    assert by_label["1. Full Name of Applicant"] == ""
    assert by_label["10. Whether in full time employment"] == ""
    assert by_label["b)Permanent Address"] == ""
    # Multi-field line split cleanly into separate fields
    assert any("S.B A/C No" in lbl for lbl in by_label)
    assert any("IFSC Code" in lbl for lbl in by_label)
    # No template hint leaked into any extracted_text
    assert all(val == "" for val in by_label.values())


def test_one_click_autofill_and_save_to_account_vault() -> None:
    """1-click auto-fill should populate blank fields from supporting docs + Account Profile, and save-to-account should persist."""
    from fastapi.testclient import TestClient
    from formpilot.api import app

    client = TestClient(app)
    client.post("/api/auth/demo-login").raise_for_status()

    sch = client.post("/api/applications/from-sample/04_national_scholarship_application.pdf")
    assert sch.status_code == 200
    app_id = sch.json()["id"]

    # Upload dummy Marksheet + Bank Passbook with consent
    client.post(f"/api/applications/{app_id}/documents/from-sample/dummy_marksheet.pdf?doc_type=marksheet&consent_granted=true").raise_for_status()
    client.post(f"/api/applications/{app_id}/documents/from-sample/dummy_bank_passbook.pdf?doc_type=bank_passbook&consent_granted=true").raise_for_status()

    # Automatic filling already populated fields on upload + doc upload; auto-fill-all fills any remaining
    auto = client.post(f"/api/applications/{app_id}/auto-fill-all")
    assert auto.status_code == 200
    data = auto.json()
    assert data["progress"]["answered_fields"] >= 9

    # Save reusable answers back to user's Account Profile
    saved = client.post(f"/api/applications/{app_id}/save-to-account")
    assert saved.status_code == 200
    assert saved.json()["saved_count"] >= 4

    client.delete(f"/api/applications/{app_id}")
