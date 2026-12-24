"""AES-256-GCM Envelope Encryption, field-level encryption, KMS key abstraction, and sensitive masking.

Architecture note (honest security model):
FormPilot uses server-side AES-256-GCM envelope encryption at rest with a KMS-ready Key Encryption Key (KEK)
and a unique random 256-bit Data Encryption Key (DEK) per encrypted record/field. Because server-side OCR
and layout AI must read uploaded documents during extraction, this is NOT end-to-end client-only encryption;
instead, documents are stored privately, decrypted strictly in memory for authenticated owner requests,
and sensitive numbers are masked in UI responses and excluded from logs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from formpilot.config import settings

SENSITIVE_KEYS = {
    "aadhaar_number",
    "pan_number",
    "bank_account_number",
    "ifsc_code",
    "micr_code",
    "ssn",
    "passport_number",
    "national_id",
}

SENSITIVE_LABEL_RE = re.compile(
    r"\b(aadhaar|aadhar|pan\s*number|pan\s*no|account\s*number|account\s*no|s\.?\s*b\.?\s*a/?c|ifsc|micr|ssn|social\s+security|passport|pin\s*number|atm\s*pin|otp|password)\b",
    re.IGNORECASE,
)

ENVELOPE_PREFIX = "env2:"


class KeyManager:
    """KMS-ready Master Key Encryption Key (KEK) provider.

    In production, replace `get_master_kek()` with AWS KMS, GCP Cloud KMS, or Azure Key Vault
    `GenerateDataKey` / `Decrypt` calls while keeping the envelope format identical.
    """

    @staticmethod
    def get_master_kek() -> bytes:
        configured = settings.master_key.strip()
        if configured:
            try:
                raw = base64.urlsafe_b64decode(configured.encode("ascii"))
                if len(raw) == 32:
                    return raw
            except Exception:
                pass
            return hashlib.sha256(configured.encode("utf-8")).digest()
        # Local development fallback derived via SHA-256 from session_secret
        return hashlib.sha256(f"formpilot-kek-v2:{settings.session_secret}".encode("utf-8")).digest()


def _legacy_fernet() -> Fernet:
    """Legacy v1 Fernet helper kept only for backward-compatible decryption of older dev records."""
    digest = hashlib.sha256(f"formpilot-enc-v1:{settings.session_secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_bytes_envelope(plaintext: bytes, aad: str = "") -> str:
    """Encrypt bytes using AES-256-GCM envelope encryption (unique 256-bit DEK wrapped by KEK)."""
    dek = os.urandom(32)
    data_nonce = os.urandom(12)
    kek_nonce = os.urandom(12)
    aad_bytes = aad.encode("utf-8") if aad else None

    ciphertext = AESGCM(dek).encrypt(data_nonce, plaintext, aad_bytes)
    wrapped_dek = AESGCM(KeyManager.get_master_kek()).encrypt(kek_nonce, dek, aad_bytes)

    envelope = {
        "v": 2,
        "alg": "AES-256-GCM-ENVELOPE",
        "wk": base64.b64encode(wrapped_dek).decode("ascii"),
        "kn": base64.b64encode(kek_nonce).decode("ascii"),
        "dn": base64.b64encode(data_nonce).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }
    return ENVELOPE_PREFIX + base64.urlsafe_b64encode(
        json.dumps(envelope, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")


def decrypt_bytes_envelope(token: str, aad: str = "") -> bytes:
    """Decrypt an AES-256-GCM envelope token (with automatic fallback for legacy v1 Fernet tokens)."""
    if not token:
        return b""
    if token.startswith(ENVELOPE_PREFIX):
        encoded = token[len(ENVELOPE_PREFIX) :]
        envelope = json.loads(base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8"))
        aad_bytes = aad.encode("utf-8") if aad else None

        wrapped_dek = base64.b64decode(envelope["wk"])
        kek_nonce = base64.b64decode(envelope["kn"])
        data_nonce = base64.b64decode(envelope["dn"])
        ciphertext = base64.b64decode(envelope["ct"])

        dek = AESGCM(KeyManager.get_master_kek()).decrypt(kek_nonce, wrapped_dek, aad_bytes)
        return AESGCM(dek).decrypt(data_nonce, ciphertext, aad_bytes)

    # Backward compatibility for pre-upgrade Fernet tokens
    return _legacy_fernet().decrypt(token.encode("ascii"))


def encrypt_json(payload: Any, aad: str = "") -> str:
    """Encrypt a JSON-serializable object using AES-256-GCM envelope encryption."""
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return encrypt_bytes_envelope(raw, aad=aad)


def decrypt_json(token: str, aad: str = "") -> Any:
    """Decrypt an encrypted JSON envelope back into a Python object."""
    if not token:
        return {}
    raw = decrypt_bytes_envelope(token, aad=aad)
    return json.loads(raw.decode("utf-8"))


def encrypt_field_value(value: str, aad: str = "") -> str:
    """Field-level AES-256-GCM envelope encryption for individual sensitive DB columns."""
    if not value:
        return ""
    return encrypt_bytes_envelope(value.encode("utf-8"), aad=aad)


def decrypt_field_value(stored: str, aad: str = "") -> str:
    """Decrypt a field-level encrypted column (transparently handles legacy plaintext dev values)."""
    if not stored:
        return ""
    if stored.startswith(ENVELOPE_PREFIX):
        return decrypt_bytes_envelope(stored, aad=aad).decode("utf-8")
    return stored


def is_sensitive_key_or_label(key: str, label: str = "") -> bool:
    if key.lower() in SENSITIVE_KEYS:
        return True
    return bool(SENSITIVE_LABEL_RE.search(f"{key} {label}"))


def mask_sensitive_value(key: str, value: str, label: str = "") -> str:
    """Mask sensitive identity/financial numbers so full values are never exposed unnecessarily."""
    cleaned = value.strip()
    if not cleaned:
        return ""
    if not is_sensitive_key_or_label(key, label):
        return cleaned

    digits_or_alnum = re.sub(r"[^A-Za-z0-9]", "", cleaned)
    if len(digits_or_alnum) <= 4:
        return "•" * len(digits_or_alnum)

    low_key = f"{key} {label}".lower()
    if "aadhaar" in low_key or "aadhar" in low_key:
        return f"XXXX XXXX {digits_or_alnum[-4:]}"
    if "pan" in low_key and len(digits_or_alnum) == 10:
        return f"{digits_or_alnum[:2]}••••{digits_or_alnum[-4:]}"
    if "ifsc" in low_key and len(digits_or_alnum) >= 7:
        return f"{digits_or_alnum[:4]}•••{digits_or_alnum[-3:]}"
    return f"{'•' * max(4, len(digits_or_alnum) - 4)}{digits_or_alnum[-4:]}"
