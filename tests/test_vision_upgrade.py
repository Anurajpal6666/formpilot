"""Tests for profile-aware smart document requests and voluntary profile document extraction."""

from __future__ import annotations

import uuid
from pathlib import Path
from fastapi.testclient import TestClient

from formpilot.api import app
from formpilot.config import settings


def test_profile_aware_smart_document_requests_skip_covered_docs() -> None:
    """When user's profile already has Name, DOB, and Address, Aadhaar should NOT be requested."""
    client = TestClient(app)
    email = f"smartdoc_{uuid.uuid4().hex[:8]}@example.org"
    client.post(
        "/api/auth/register",
        json={"full_name": "Aarav Sharma", "email": email, "password": "TestPassword2026!"},
    ).raise_for_status()

    # Save basic personal profile info
    for key, label, val, cat in [
        ("full_name", "Full Name", "Aarav Sharma", "identity"),
        ("date_of_birth", "Date of Birth", "2002-08-15", "identity"),
        ("home_address", "Address", "24 Green Park Road, Pune", "contact"),
        ("email_address", "Email Address", email, "contact"),
        ("phone_number", "Phone Number", "+91 98000 12345", "contact"),
    ]:
        client.put(
            "/api/profile",
            json={"field_key": key, "label": label, "value": val, "category": cat},
        ).raise_for_status()

    # Upload Scholarship Application
    sch = client.post("/api/applications/from-sample/04_national_scholarship_application.pdf")
    assert sch.status_code == 200
    data = sch.json()
    reqs = data["requirements"]

    already_keys = {x["canonical_key"] for x in reqs["already_in_profile"]}
    assert {"applicant_name", "date_of_birth", "address", "email", "phone"}.issubset(already_keys)

    requested_types = {d["doc_type"] for d in reqs["requested_documents"]}
    # Aadhaar should NOT be requested since Name/DOB/Address are already in Profile!
    assert "aadhaar" not in requested_types
    # Marksheet & Bank Passbook ARE still requested for missing academic & bank fields!
    assert "marksheet" in requested_types
    assert "bank_passbook" in requested_types

    client.delete(f"/api/applications/{data['id']}")


def test_voluntary_profile_document_extraction_skips_sensitive_numbers() -> None:
    """Profile doc extraction must require consent, extract basic fields, and skip sensitive ID numbers."""
    client = TestClient(app)
    client.post("/api/auth/demo-login").raise_for_status()

    aadhaar_path = settings.samples_dir / "supporting" / "dummy_aadhaar.pdf"
    assert aadhaar_path.exists()

    # Without consent -> 400
    with aadhaar_path.open("rb") as fh:
        bad = client.post(
            "/api/profile/extract-document",
            data={"consent_granted": "false"},
            files={"file": ("dummy_aadhaar.pdf", fh, "application/pdf")},
        )
    assert bad.status_code == 400

    # With explicit consent -> extracts non-sensitive fields, skips Aadhaar Number
    with aadhaar_path.open("rb") as fh:
        ok = client.post(
            "/api/profile/extract-document",
            data={"consent_granted": "true"},
            files={"file": ("dummy_aadhaar.pdf", fh, "application/pdf")},
        )
    assert ok.status_code == 200
    body = ok.json()
    assert body["detected_doc_type"] == "aadhaar"
    keys = {s["field_key"] for s in body["suggestions"]}
    assert "full_name" in keys
    assert "date_of_birth" in keys
    assert "home_address" in keys
    assert "aadhaar_number" not in keys
    assert any("aadhaar" in s.lower() for s in body["skipped_sensitive"])


def test_automatic_upload_to_filled_pdf_without_manual_clicking() -> None:
    """Uploading an application auto-fills from Profile, and uploading supporting docs auto-fills remaining fields immediately."""
    client = TestClient(app)
    email = f"autoflow_{uuid.uuid4().hex[:8]}@example.org"
    client.post(
        "/api/auth/register",
        json={"full_name": "Aarav Sharma", "email": email, "password": "StrongPassword2026!"},
    ).raise_for_status()

    for key, label, val, cat in [
        ("date_of_birth", "Date of Birth", "2002-08-15", "identity"),
        ("home_address", "Address", "24 Green Park Road, Pune", "contact"),
        ("phone_number", "Phone Number", "+91 98000 12345", "contact"),
        ("father_guardian_name", "Father / Guardian Name", "Rajesh Sharma", "identity"),
    ]:
        client.put("/api/profile", json={"field_key": key, "label": label, "value": val, "category": cat}).raise_for_status()

    # 1. Upload Scholarship form -> Profile fields MUST be auto-filled immediately!
    app_res = client.post("/api/applications/from-sample/04_national_scholarship_application.pdf")
    assert app_res.status_code == 200
    app_data = app_res.json()
    app_id = app_data["id"]
    by_key = {q["canonical_key"]: q["current_value"] for q in app_data["questions"] if q.get("canonical_key")}
    assert by_key["applicant_name"] == "Aarav Sharma"
    assert by_key["date_of_birth"] == "2002-08-15"
    assert by_key["address"] == "24 Green Park Road, Pune"
    assert by_key["father_guardian_name"] == "Rajesh Sharma"

    # 2. Upload Marksheet + Bank Passbook -> Academic & Bank fields MUST auto-fill immediately!
    client.post(f"/api/applications/{app_id}/documents/from-sample/dummy_marksheet.pdf?doc_type=marksheet&consent_granted=true").raise_for_status()
    after_docs = client.post(
        f"/api/applications/{app_id}/documents/from-sample/dummy_bank_passbook.pdf?doc_type=bank_passbook&consent_granted=true"
    ).json()

    by_key_after = {q["canonical_key"]: q["current_value"] for q in after_docs["questions"] if q.get("canonical_key")}
    assert by_key_after["institution"] == "Western Institute of Technology"
    assert by_key_after["roll_number"] == "WIT2026CS042"
    assert by_key_after["academic_percentage"] == "91.4%"
    assert by_key_after["bank_name"] == "State Bank of Demo"
    assert by_key_after["bank_account_number"] == "400012345678"
    assert by_key_after["ifsc_code"] == "SBIN0001234"

    # 3. Verify passes with 0 blocking issues and generates completed PDF!
    ver = client.post(f"/api/applications/{app_id}/verify").json()["verification"]
    assert ver["ready_for_preview"] is True, ver["issues"]

    pdf_resp = client.get(f"/api/applications/{app_id}/download/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    client.delete("/api/auth/account")
