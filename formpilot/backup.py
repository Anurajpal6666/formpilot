"""Encrypted backup utility for FormPilot local database snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from formpilot.config import settings
from formpilot.security import encrypt_bytes_envelope


def create_encrypted_backup(output_dir: Path | None = None) -> Path:
    """Create an AES-256-GCM envelope-encrypted backup of the local SQLite database."""
    db_path = settings.data_dir / "formpilot.db"
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found at {db_path}")

    target_dir = output_dir or (settings.data_dir / "backups")
    target_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_file = target_dir / f"formpilot_backup_{ts}.enc"
    encrypted = encrypt_bytes_envelope(db_path.read_bytes(), aad=f"backup:{ts}")
    out_file.write_text(encrypted, encoding="utf-8")
    return out_file
