"""Security tests: Argon2id, AES-256-GCM envelope encryption, field encryption, user isolation, rate limits, audit logs, backups, deletion."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

from formpilot.api import app
from formpilot.auth import hash_password, verify_password
from formpilot.backup import create_encrypted_backup
from formpilot.config import settings
from formpilot.security import (
    ENVELOPE_PREFIX,
    decrypt_bytes_envelope,
    encrypt_bytes_envelope,
)
from formpilot.security_middleware import rate_limiter


def test_argon2id_password_hashing() -> None:
    hashed = hash_password("StrongPass!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass!2026", hashed) is True
    assert verify_password("WrongPass!2026", hashed) is False


def test_aes256_gcm_envelope_encryption_and_aad_tamper_protection() -> None:
    plaintext = b"Sensitive Aadhaar 9000 0000 4321"
    tok1 = encrypt_bytes_envelope(plaintext, aad="user:123")
    tok2 = encrypt_bytes_envelope(plaintext, aad="user:123")
    assert tok1.startswith(ENVELOPE_PREFIX)
    # Unique random DEK + nonces every time
    assert tok1 != tok2
    assert b"9000" not in tok1.encode("ascii")
    assert decrypt_bytes_envelope(tok1, aad="user:123") == plaintext

    # Wrong AAD must fail authentication tag check
    with pytest.raises(InvalidTag):
        decrypt_bytes_envelope(tok1, aad="user:999")


def test_field_level_encryption_in_database_and_security_headers() -> None:
    rate_limiter.reset()
    client = TestClient(app)
    email = f"enc_{uuid.uuid4().hex[:8]}@example.org"
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Encrypted User",
            "email": email,
            "password": "StrongPassword2026!",
            "phone_number": "+91 98765 43210",
            "city": "Kolkata",
        },
    )
    assert reg.status_code == 200
    # Verify hardened security headers on response
    assert reg.headers.get("x-content-type-options") == "nosniff"
    assert reg.headers.get("x-frame-options") == "DENY"
    assert "content-security-policy" in reg.headers

    # Verify raw database value is AES-256-GCM encrypted (plaintext NOT stored raw)
    user_id = reg.json()["user"]["id"]
    conn = sqlite3.connect(settings.data_dir / "formpilot.db")
    rows = conn.execute(
        "SELECT field_key, value FROM saved_profile_items WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    conn.close()
    assert len(rows) >= 3
    for _key, raw_val in rows:
        assert raw_val.startswith(ENVELOPE_PREFIX)
        assert "98765" not in raw_val
        assert "Kolkata" not in raw_val

    # API decrypts transparently for the authenticated owner
    prof = client.get("/api/profile").json()
    by_key = {it["field_key"]: it["value"] for it in prof["items"]}
    assert by_key["phone_number"] == "+91 98765 43210"
    assert by_key["city"] == "Kolkata"

    # Clean up via self-service account deletion
    assert client.delete("/api/auth/account").status_code == 200


def test_strict_user_isolation_unauthorized_access_and_audit_logs() -> None:
    rate_limiter.reset()
    client_a = TestClient(app)
    client_b = TestClient(app)
    anon = TestClient(app)

    # Unauthenticated requests must be rejected
    assert anon.get("/api/dashboard").status_code == 401
    assert anon.get("/api/profile").status_code == 401
    assert anon.get("/api/applications").status_code == 401

    # Register User A & create an application
    email_a = f"usera_{uuid.uuid4().hex[:8]}@example.org"
    client_a.post(
        "/api/auth/register",
        json={"full_name": "User A", "email": email_a, "password": "StrongPassword2026!"},
    ).raise_for_status()
    app_a = client_a.post("/api/applications/from-sample/01_patient_intake_digital.pdf").json()
    app_id = app_a["id"]
    doc_id = app_a["document_id"]

    # Register User B
    email_b = f"userb_{uuid.uuid4().hex[:8]}@example.org"
    client_b.post(
        "/api/auth/register",
        json={"full_name": "User B", "email": email_b, "password": "StrongPassword2026!"},
    ).raise_for_status()

    # User B MUST NOT be able to read, modify, delete, or view previews of User A's application
    assert client_b.get(f"/api/applications/{app_id}").status_code == 404
    assert client_b.delete(f"/api/applications/{app_id}").status_code == 404
    assert client_b.get(f"/previews/{doc_id}/page_1.png").status_code == 403
    assert anon.get(f"/previews/{doc_id}/page_1.png").status_code == 403

    # User A CAN access their own preview & audit logs
    assert client_a.get(f"/previews/{doc_id}/page_1.png").status_code == 200
    logs = client_a.get("/api/audit-logs").json()
    assert any(l["action"] == "register" for l in logs)

    # CSRF Origin check blocks untrusted cross-origin state-changing requests
    csrf_resp = client_a.post(
        "/api/auth/logout",
        headers={"Origin": "https://evil-attacker.example"},
    )
    assert csrf_resp.status_code == 403

    # Clean up both accounts
    assert client_a.delete("/api/auth/account").status_code == 200
    assert client_b.delete("/api/auth/account").status_code == 200


def test_brute_force_login_rate_limiting_and_encrypted_backup(tmp_path: Path) -> None:
    rate_limiter.reset()
    client = TestClient(app)
    target_email = f"victim_{uuid.uuid4().hex[:8]}@example.org"

    # 8 failed login attempts allowed -> 9th must return 429 Too Many Requests
    for _ in range(8):
        resp = client.post("/api/auth/login", json={"email": target_email, "password": "wrong"})
        assert resp.status_code == 401

    blocked = client.post("/api/auth/login", json={"email": target_email, "password": "wrong"})
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers
    rate_limiter.reset()

    # Verify AES-256-GCM encrypted backup creation
    backup_file = create_encrypted_backup(tmp_path)
    assert backup_file.exists()
    raw = backup_file.read_text(encoding="utf-8")
    assert raw.startswith(ENVELOPE_PREFIX)
