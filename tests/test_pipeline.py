"""Automated tests for FormPilot Phase 1 modules, API, and safety invariants."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from evaluation.generate_samples import generate_all_samples
from evaluation.metrics import character_error_rate, evaluate_sample
from formpilot.api import app
from formpilot.pipeline import process_document
from formpilot.schemas import (
    ExtractedField,
    FieldType,
    RequiredStatus,
    ReviewStatus,
)
from formpilot.validation import validate_field


def test_never_silently_verifies_uncertain_or_missing_fields() -> None:
    """Core safety invariant: missing required or uncertain fields must never be marked verified."""
    missing_req = ExtractedField(
        field_id="fld_1",
        field_name="emergency_phone",
        original_label="Emergency Contact Phone *",
        field_type=FieldType.PHONE,
        required_status=RequiredStatus.REQUIRED,
        extracted_text="",
        confidence_score=0.99,
        page_number=1,
    )
    checked_missing = validate_field(missing_req)
    assert checked_missing.review_status == ReviewStatus.FLAGGED_MISSING
    assert "missing_required_value" in checked_missing.flags
    assert checked_missing.extracted_text == ""  # Never invent missing text

    uncertain_fld = ExtractedField(
        field_id="fld_2",
        field_name="insurance_group",
        original_label="Insurance Group Number",
        field_type=FieldType.TEXT,
        required_status=RequiredStatus.UNCERTAIN,
        extracted_text="GRP-440219",
        confidence_score=0.99,
        page_number=1,
    )
    checked_uncertain = validate_field(uncertain_fld)
    assert checked_uncertain.review_status == ReviewStatus.NEEDS_REVIEW
    assert checked_uncertain.review_status != ReviewStatus.VERIFIED

    low_conf = ExtractedField(
        field_id="fld_3",
        field_name="applicant_name",
        original_label="Applicant Name *",
        field_type=FieldType.TEXT,
        required_status=RequiredStatus.REQUIRED,
        extracted_text="Avry Chn",
        confidence_score=0.42,
        page_number=1,
    )
    checked_low = validate_field(low_conf)
    assert checked_low.review_status == ReviewStatus.FLAGGED_UNREADABLE
    assert "very_low_confidence" in checked_low.flags


def test_cer_and_evaluation_metrics() -> None:
    assert character_error_rate("Jordan Ellis", "Jordan Ellis") == 0.0
    assert character_error_rate("Jordan", "Jordxn") == round(1 / 6, 4)

    res = evaluate_sample(
        expected_fields=[
            {"label": "Full Name *", "extracted_text": "Jordan Ellis", "required_status": "required"},
            {"label": "Middle Name (Optional)", "extracted_text": "", "required_status": "optional"},
        ],
        predicted_fields=[
            {"original_label": "Full Name *", "extracted_text": "Jordan Ellis", "required_status": "required"},
            {"original_label": "Middle Name (Optional)", "extracted_text": "", "required_status": "optional"},
        ],
    )
    assert res["precision"] == 1.0
    assert res["recall"] == 1.0
    assert res["cer"] == 0.0
    assert res["required_accuracy"] == 1.0


def test_digital_pdf_pipeline_and_api_manual_correction(tmp_path: Path) -> None:
    """End-to-end test: generate digital PDF, upload via FastAPI, inspect flags, and manually correct."""
    generate_all_samples(tmp_path)
    pdf_path = tmp_path / "01_patient_intake_digital.pdf"

    result = process_document(pdf_path, save_previews=False)
    assert result.summary.total_pages == 1
    assert result.summary.digital_pages == 1
    assert result.summary.scanned_pages == 0
    assert result.summary.total_fields >= 10

    # Verify missing required field was flagged and left blank
    emergency = next(f for f in result.fields if "emergency" in f.field_name)
    assert emergency.extracted_text == ""
    assert emergency.required_status == RequiredStatus.REQUIRED
    assert emergency.review_status == ReviewStatus.FLAGGED_MISSING

    # Test API upload + manual correction + export
    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    with pdf_path.open("rb") as fh:
        up = client.post(
            "/api/documents/upload",
            files={"file": ("01_patient_intake_digital.pdf", fh, "application/pdf")},
        )
    assert up.status_code == 200
    doc = up.json()
    doc_id = doc["document_id"]
    target_fld = next(f for f in doc["fields"] if "emergency" in f["field_name"])

    patch = client.patch(
        f"/api/documents/{doc_id}/fields/{target_fld['field_id']}",
        json={
            "extracted_text": "(555) 010-9900",
            "review_status": "manually_corrected",
            "note": "Verified by phone with applicant",
        },
    )
    assert patch.status_code == 200
    updated_doc = patch.json()
    corrected = next(f for f in updated_doc["fields"] if f["field_id"] == target_fld["field_id"])
    assert corrected["extracted_text"] == "(555) 010-9900"
    assert corrected["review_status"] == "manually_corrected"
    assert len(corrected["correction_history"]) == 1

    exp = client.get(f"/api/documents/{doc_id}/export")
    assert exp.status_code == 200

    # Clean up test document
    del_res = client.delete(f"/api/documents/{doc_id}")
    assert del_res.status_code == 200
