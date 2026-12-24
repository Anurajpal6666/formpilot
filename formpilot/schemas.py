"""Pydantic schemas for FormPilot Phase 1 structured outputs and API payloads."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class FieldType(str, Enum):
    TEXT = "text"
    DATE = "date"
    EMAIL = "email"
    PHONE = "phone"
    NUMBER = "number"
    CHECKBOX = "checkbox"
    SIGNATURE = "signature"
    ADDRESS = "address"
    ID_NUMBER = "id_number"
    SELECT = "select"
    TEXTAREA = "textarea"
    UNKNOWN = "unknown"


class RequiredStatus(str, Enum):
    REQUIRED = "required"
    OPTIONAL = "optional"
    UNCERTAIN = "uncertain"


class ReviewStatus(str, Enum):
    VERIFIED = "verified"
    NEEDS_REVIEW = "needs_review"
    FLAGGED_UNREADABLE = "flagged_unreadable"
    FLAGGED_AMBIGUOUS = "flagged_ambiguous"
    FLAGGED_MISSING = "flagged_missing"
    MANUALLY_CORRECTED = "manually_corrected"


class ExtractionSource(str, Enum):
    PDF_TEXT = "pdf_text"
    PDF_WIDGET = "pdf_widget"
    OCR = "ocr"
    MANUAL = "manual"


class PageType(str, Enum):
    DIGITAL_TEXT = "digital_text"
    SCANNED_IMAGE = "scanned_image"
    HYBRID = "hybrid"
    EMPTY = "empty"


class BoundingBox(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float


class TextSpan(BaseModel):
    """Normalized text line/span from either PyMuPDF or PaddleOCR."""

    text: str
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: BoundingBox
    page_number: int = Field(ge=1)
    source: ExtractionSource
    is_bold: bool = False
    font_size: Optional[float] = None


class CheckboxCandidate(BaseModel):
    """Detected checkbox from either text symbols or OpenCV contour analysis."""

    bbox: Optional[BoundingBox] = None
    checked: Optional[bool] = None  # None means ambiguous
    confidence: float = Field(ge=0.0, le=1.0)
    page_number: int = Field(ge=1)
    label: str = ""
    source: ExtractionSource = ExtractionSource.OCR


class PreprocessingReport(BaseModel):
    """Audit record of OpenCV preprocessing operations and image quality metrics."""

    applied_steps: list[str] = Field(default_factory=list)
    original_width: int = 0
    original_height: int = 0
    processed_width: int = 0
    processed_height: int = 0
    skew_angle_deg: float = 0.0
    blur_score: float = 0.0
    contrast_score: float = 0.0
    quality_warnings: list[str] = Field(default_factory=list)


class PageAnalysis(BaseModel):
    """Per-page extraction summary."""

    page_number: int = Field(ge=1)
    page_type: PageType
    extraction_method: str
    char_count: int = 0
    avg_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    raw_text: str = ""
    preprocessing: Optional[PreprocessingReport] = None
    preview_url: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class ManualCorrectionRecord(BaseModel):
    """Immutable audit log entry when a reviewer modifies a field."""

    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    previous_text: str
    new_text: str
    previous_required_status: RequiredStatus
    new_required_status: RequiredStatus
    previous_field_type: FieldType
    new_field_type: FieldType
    previous_review_status: ReviewStatus
    new_review_status: ReviewStatus
    note: str = ""


class ExtractedField(BaseModel):
    """Structured representation of a single form field."""

    field_id: str
    field_name: str
    original_label: str
    field_type: FieldType = FieldType.TEXT
    required_status: RequiredStatus = RequiredStatus.UNCERTAIN
    extracted_text: str = ""
    confidence_score: float = Field(ge=0.0, le=1.0)
    page_number: int = Field(ge=1)
    review_status: ReviewStatus = ReviewStatus.NEEDS_REVIEW
    source: ExtractionSource = ExtractionSource.PDF_TEXT
    bbox: Optional[BoundingBox] = None
    flags: list[str] = Field(default_factory=list)
    ai_reasoning: str = ""
    interpretation_mode: str = "heuristic"
    correction_history: list[ManualCorrectionRecord] = Field(default_factory=list)


class DocumentSummary(BaseModel):
    """Aggregate statistics for a processed document."""

    total_pages: int = 0
    digital_pages: int = 0
    scanned_pages: int = 0
    total_fields: int = 0
    required_fields: int = 0
    optional_fields: int = 0
    uncertain_fields: int = 0
    needs_review_count: int = 0
    flagged_count: int = 0
    verified_count: int = 0
    manually_corrected_count: int = 0
    avg_confidence: float = 0.0


class DocumentResult(BaseModel):
    """Complete structured output returned for an uploaded document."""

    document_id: str
    filename: str
    file_type: str
    file_size_bytes: int
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    interpretation_mode: str = "heuristic"
    summary: DocumentSummary
    pages: list[PageAnalysis] = Field(default_factory=list)
    fields: list[ExtractedField] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DocumentListItem(BaseModel):
    """Lightweight document card representation for history lists."""

    document_id: str
    filename: str
    file_type: str
    created_at: str
    total_pages: int
    total_fields: int
    needs_review_count: int
    flagged_count: int
    avg_confidence: float


class FieldCorrectionRequest(BaseModel):
    """Payload for manual correction or verification of an extracted field."""

    extracted_text: Optional[str] = None
    original_label: Optional[str] = None
    field_name: Optional[str] = None
    field_type: Optional[FieldType] = None
    required_status: Optional[RequiredStatus] = None
    review_status: Optional[ReviewStatus] = None
    note: str = ""


class NewFieldRequest(BaseModel):
    """Payload for manually adding a field missed by automated extraction."""

    original_label: str = Field(min_length=1)
    field_name: Optional[str] = None
    field_type: FieldType = FieldType.TEXT
    required_status: RequiredStatus = RequiredStatus.UNCERTAIN
    extracted_text: str = ""
    page_number: int = Field(default=1, ge=1)
    note: str = ""
