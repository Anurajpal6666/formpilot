"""End-to-end automated tests for FormPilot Phase 2: Auth, Applications, Smart Form, Verification, PDF Export, Profile."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from formpilot.api import app


def test_phase2_complete_user_journey() -> None:
    client = TestClient(app)

    # 1. Register a fresh dummy user
    email = f"tester_{uuid.uuid4().hex[:8]}@example.org"
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Taylor Morgan (Dummy)",
            "email": email,
            "password": "TestPassword2026!",
        },
    )
    assert reg.status_code == 200
    assert reg.json()["user"]["email"] == email

    # 2. Verify session cookie works on /api/auth/me
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["authenticated"] is True

    # 3. Profile privacy guard: block sensitive identity numbers by default
    blocked = client.put(
        "/api/profile",
        json={"label": "Social Security Number", "value": "000-00-0000", "category": "identity"},
    )
    assert blocked.status_code == 400

    # Save a non-sensitive reusable contact detail
    saved = client.put(
        "/api/profile",
        json={"label": "Phone Number", "value": "(555) 014-8821", "category": "contact"},
    )
    assert saved.status_code == 200

    # 4. Create an application from built-in dummy digital PDF sample
    created = client.post("/api/applications/from-sample/01_patient_intake_digital.pdf")
    assert created.status_code == 200
    app_data = created.json()
    app_id = app_data["id"]
    assert app_data["progress"]["total_fields"] == 12

    # 5. Verification MUST catch the blank required Emergency Contact Phone * field
    v1 = client.post(f"/api/applications/{app_id}/verify")
    assert v1.status_code == 200
    rep1 = v1.json()["verification"]
    assert rep1["ready_for_preview"] is False
    assert rep1["blocking_count"] >= 1

    # 6. Complete the missing required field & confirm all fields via Smart Form Filling
    answers_payload = {}
    for q in app_data["questions"]:
        val = q["current_value"]
        if "emergency" in q["field_name"]:
            val = "(555) 019-9900"
        answers_payload[q["field_id"]] = {"value": val, "confirmed": True}

    save_ans = client.put(f"/api/applications/{app_id}/answers", json={"answers": answers_payload})
    assert save_ans.status_code == 200

    # 7. Re-run Verification — should now pass all required checks
    v2 = client.post(f"/api/applications/{app_id}/verify")
    assert v2.status_code == 200
    rep2 = v2.json()["verification"]
    assert rep2["ready_for_preview"] is True
    assert rep2["blocking_count"] == 0

    # 8. Download completed PDF summary & JSON export
    pdf_resp = client.get(f"/api/applications/{app_id}/download/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    json_resp = client.get(f"/api/applications/{app_id}/download/json")
    assert json_resp.status_code == 200

    # 9. Dashboard lists the application
    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert any(a["id"] == app_id for a in dash.json()["recent_applications"])

    # 10. Delete application and verify cleanup
    deleted = client.delete(f"/api/applications/{app_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/applications/{app_id}").status_code == 404

    # 11. Sign out and verify protected route returns 401
    client.post("/api/auth/logout")
    assert client.get("/api/dashboard").status_code == 401
