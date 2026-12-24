"""End-to-end tests for intelligent document collection, consent, encryption, masking, smart mapping, and live checklist."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from evaluation.generate_samples import generate_all_samples
from formpilot.api import app
from formpilot.db import init_db
from formpilot.security import decrypt_json, encrypt_json, mask_sensitive_value


def test_encryption_and_sensitive_masking() -> None:
    secret_payload = [{"canonical_key": "aadhaar_number", "value": "9000 0000 4321"}]
    token = encrypt_json(secret_payload)
    assert "9000" not in token
    assert decrypt_json(token) == secret_payload

    assert mask_sensitive_value("aadhaar_number", "9000 0000 4321") == "XXXX XXXX 4321"
    assert mask_sensitive_value("pan_number", "ABCDE1234F") == "AB••••234F"
    assert mask_sensitive_value("bank_account_number", "400012345678").endswith("5678")
    assert mask_sensitive_value("ifsc_code", "SBIN0001234") == "SBIN•••234"
    assert mask_sensitive_value("applicant_name", "Aarav Sharma") == "Aarav Sharma"


def test_complete_supporting_docs_smart_mapping_and_role_separation() -> None:
    init_db()
    generate_all_samples()
    client = TestClient(app)

    # 1. Register synthetic test user
    email = f"scholar_{uuid.uuid4().hex[:8]}@example.org"
    reg = client.post(
        "/api/auth/register",
        json={"full_name": "Aarav Sharma (Dummy)", "email": email, "password": "TestPassword2026!"},
    )
    assert reg.status_code == 200

    # 2. Verify Patient Intake form does NOT request Marksheet or Bank Passbook
    intake = client.post("/api/applications/from-sample/01_patient_intake_digital.pdf")
    assert intake.status_code == 200
    intake_doc_types = {d["doc_type"] for d in intake.json()["requirements"]["requested_documents"]}
    assert "marksheet" not in intake_doc_types
    assert "bank_passbook" not in intake_doc_types
    client.delete(f"/api/applications/{intake.json()['id']}")

    # 3. Upload Scholarship & Stipend Application (requires Aadhaar/PAN/Marksheet/Bank Passbook)
    sch = client.post("/api/applications/from-sample/04_national_scholarship_application.pdf")
    assert sch.status_code == 200
    app_data = sch.json()
    app_id = app_data["id"]

    req_doc_types = {d["doc_type"] for d in app_data["requirements"]["requested_documents"]}
    assert {"aadhaar", "pan", "marksheet", "bank_passbook"}.issubset(req_doc_types)
    assert app_data["checklist"]["missing_count"] >= 10

    # 4. Enforce explicit consent — uploading without consent MUST fail with 400
    no_consent = client.post(
        f"/api/applications/{app_id}/documents/from-sample/dummy_aadhaar.pdf?doc_type=aadhaar&consent_granted=false"
    )
    assert no_consent.status_code == 400

    # 5. Upload synthetic dummy Aadhaar, Marksheet, and Bank Passbook WITH explicit consent
    r_aadhaar = client.post(
        f"/api/applications/{app_id}/documents/from-sample/dummy_aadhaar.pdf?doc_type=aadhaar&consent_granted=true"
    )
    assert r_aadhaar.status_code == 200

    r_marksheet = client.post(
        f"/api/applications/{app_id}/documents/from-sample/dummy_marksheet.pdf?doc_type=marksheet&consent_granted=true"
    )
    assert r_marksheet.status_code == 200

    r_bank = client.post(
        f"/api/applications/{app_id}/documents/from-sample/dummy_bank_passbook.pdf?doc_type=bank_passbook&consent_granted=true"
    )
    assert r_bank.status_code == 200
    state = r_bank.json()

    # 6. Verify sensitive numbers are masked in supporting_documents API response
    bank_doc = next(d for d in state["supporting_documents"] if d["requested_doc_type"] == "bank_passbook")
    acc_entity = next(e for e in bank_doc["entities"] if e["canonical_key"] == "bank_account_number")
    assert acc_entity["masked_value"].endswith("5678")
    assert "40001234" not in acc_entity["masked_value"]

    # 7. Verify strict role separation: Applicant Name != Guardian Name
    q_by_name = {q["canonical_key"]: q for q in state["questions"] if q.get("canonical_key")}
    assert q_by_name["applicant_name"]["mapped_suggestion"]["value"] == "Aarav Sharma"
    assert q_by_name["father_guardian_name"]["mapped_suggestion"]["value"] == "Rajesh Sharma"
    assert q_by_name["academic_percentage"]["mapped_suggestion"]["value"] == "91.4%"
    assert q_by_name["bank_account_number"]["mapped_suggestion"]["value"] == "400012345678"
    assert q_by_name["ifsc_code"]["mapped_suggestion"]["value"] == "SBIN0001234"

    # 8. Confirm & apply all mapped fields via API
    for q in state["questions"]:
        if q.get("mapped_suggestion"):
            res_apply = client.post(f"/api/applications/{app_id}/apply-mapping/{q['field_id']}")
            assert res_apply.status_code == 200
            state = res_apply.json()

    # 9. Fill remaining basic fields (email + phone)
    extra_answers = {}
    for q in state["questions"]:
        if q.get("canonical_key") == "email":
            extra_answers[q["field_id"]] = {"value": "aarav.sharma@example.org", "confirmed": True}
        elif q.get("canonical_key") == "phone":
            extra_answers[q["field_id"]] = {"value": "+91 98000 12345", "confirmed": True}
    client.put(f"/api/applications/{app_id}/answers", json={"answers": extra_answers}).raise_for_status()

    # 10. Final Verification MUST pass with 0 blocking issues
    ver = client.post(f"/api/applications/{app_id}/verify")
    assert ver.status_code == 200
    assert ver.json()["verification"]["ready_for_preview"] is True, ver.json()["verification"]["issues"]
    assert ver.json()["verification"]["blocking_count"] == 0

    # 11. Delete a supporting document and verify it is removed
    del_sup = client.delete(f"/api/applications/{app_id}/documents/{bank_doc['id']}")
    assert del_sup.status_code == 200
    assert len(del_sup.json()["supporting_documents"]) == 2

    # Clean up test application
    client.delete(f"/api/applications/{app_id}")
