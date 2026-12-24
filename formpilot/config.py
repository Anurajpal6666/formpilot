"""Centralized configuration and logging setup for FormPilot Phase 1."""

from __future__ import annotations

import logging
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_prefix="FORMPILOT_",
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    max_upload_mb: int = 20

    # Database & Security (PostgreSQL recommended; falls back to local SQLite if unset/unreachable)
    database_url: str = ""
    session_secret: str = "change-this-session-secret-in-production"
    master_key: str = ""  # Optional base64 32-byte KMS/Master KEK for AES-256-GCM envelope encryption
    session_cookie_name: str = "formpilot_session"
    session_ttl_hours: int = 72
    cookie_secure: bool = False  # Set True behind HTTPS/TLS in production

    # OCR settings (pretrained PaddleOCR mobile models)
    ocr_lang: str = "en"
    ocr_render_dpi: int = 180
    ocr_confidence_threshold: float = 0.75
    ocr_low_confidence_threshold: float = 0.55

    # PDF readable-text detection thresholds
    pdf_min_chars_for_digital: int = 40
    pdf_min_words_for_digital: int = 8

    # Optional LLM settings for semantic field interpretation
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: int = 25

    # Directories
    data_dir: Path = BASE_DIR / "data"
    uploads_dir: Path = BASE_DIR / "data" / "uploads"
    documents_dir: Path = BASE_DIR / "data" / "documents"
    previews_dir: Path = BASE_DIR / "data" / "previews"
    samples_dir: Path = BASE_DIR / "evaluation" / "samples"
    eval_results_dir: Path = BASE_DIR / "evaluation" / "results"

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.data_dir,
            self.uploads_dir,
            self.documents_dir,
            self.previews_dir,
            self.samples_dir,
            self.eval_results_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_directories()


def configure_logging(level: str | None = None) -> None:
    """Configure structured, readable application logging."""
    resolved_level = getattr(logging, (level or settings.log_level).upper(), logging.INFO)
    logging.basicConfig(
        level=resolved_level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
