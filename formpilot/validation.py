"""Validation, uncertainty detection, flagging, and summary aggregation for FormPilot.

Core safety invariant:
Never invent missing text and never silently mark uncertain, low-confidence,
or flagged fields as 'verified'.
"""

from __future__ import annotations

import re

from formpilot.config import settings
from formpilot.schemas import (
    DocumentSummary,
    ExtractedField,
    FieldType,
    PageAnalysis,
    PageType,
    RequiredStatus,
    ReviewStatus,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_RE = re.compile(
    r"^(?:\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}|\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{2,4})$",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"^[\+]?[\d\s\-\(\)\.]{7,20}$")


def _looks_garbled(text: str) -> bool:
    """Detect likely unreadable OCR noise (excessive symbols or broken glyph clusters)."""
    stripped = text.strip()
    if len(stripped) < 3:
        return False
    alnum = sum(1 for ch in stripped if ch.isalnum() or ch.isspace())
    ratio = alnum / float(len(stripped))
    if ratio < 0.55:
        return True
    # Repeated non-word punctuation bursts like "|||" or "~~~"
    if re.search(r"[^\w\s]{4,}", stripped):
        return True
    return False


def _check_format_consistency(field: ExtractedField) -> list[str]:
    """Flag obvious format anomalies without modifying extracted_text."""
    val = field.extracted_text.strip()
    if not val:
        return []
    flags: list[str] = []
    if field.field_type == FieldType.EMAIL and not EMAIL_RE.match(val):
        flags.append("invalid_email_format")
    elif field.field_type == FieldType.DATE and not DATE_RE.match(val):
        flags.append("ambiguous_date_format")
    elif field.field_type == FieldType.PHONE and not PHONE_RE.match(val):
        flags.append("ambiguous_phone_format")
    return flags


def validate_field(field: ExtractedField, page_blur_warning: bool = False) -> ExtractedField:
    """Evaluate a single field and assign deterministic flags and review_status."""
    # Preserve human manual corrections
    if field.review_status == ReviewStatus.MANUALLY_CORRECTED:
        return field

    flags = list(dict.fromkeys(field.flags))  # deduplicate while preserving order
    val = field.extracted_text.strip()
    conf = field.confidence_score

    # 1. Unreadable / low-confidence checks
    is_unreadable = False
    if conf < settings.ocr_low_confidence_threshold:
        flags.append("very_low_confidence")
        is_unreadable = True
    elif conf < settings.ocr_confidence_threshold:
        flags.append("moderate_confidence")

    if val and _looks_garbled(val):
        flags.append("unreadable_text_pattern")
        is_unreadable = True

    if page_blur_warning and conf < 0.85:
        flags.append("blurry_source_page")

    # 2. Missing value checks
    is_missing = False
    if not val:
        if field.required_status == RequiredStatus.REQUIRED:
            flags.append("missing_required_value")
            is_missing = True
        elif field.required_status == RequiredStatus.UNCERTAIN:
            flags.append("blank_uncertain_field")

    # 3. Ambiguity & format checks
    format_flags = _check_format_consistency(field)
    flags.extend(format_flags)
    if field.required_status == RequiredStatus.UNCERTAIN:
        flags.append("uncertain_required_status")

    flags = list(dict.fromkeys(flags))

    is_ambiguous = any(
        f in flags
        for f in (
            "ambiguous_checkbox_state",
            "ambiguous_layout",
            "conflicting_required_indicators",
            "invalid_email_format",
            "ambiguous_date_format",
            "ambiguous_phone_format",
        )
    )

    # 4. Determine review_status — strictly conservative, never silently verifies uncertain fields
    if is_unreadable:
        status = ReviewStatus.FLAGGED_UNREADABLE
    elif is_missing:
        status = ReviewStatus.FLAGGED_MISSING
    elif is_ambiguous:
        status = ReviewStatus.FLAGGED_AMBIGUOUS
    elif field.required_status == RequiredStatus.UNCERTAIN or conf < settings.ocr_confidence_threshold:
        status = ReviewStatus.NEEDS_REVIEW
    else:
        status = ReviewStatus.VERIFIED

    return field.model_copy(update={"flags": flags, "review_status": status})


def validate_fields(
    fields: list[ExtractedField],
    pages: list[PageAnalysis],
) -> list[ExtractedField]:
    """Validate all extracted fields against confidence thresholds and page quality."""
    blurry_pages = {
        p.page_number
        for p in pages
        if p.preprocessing and any("blurry" in w.lower() for w in p.preprocessing.quality_warnings)
    }
    return [validate_field(f, page_blur_warning=(f.page_number in blurry_pages)) for f in fields]


def compute_document_summary(
    pages: list[PageAnalysis],
    fields: list[ExtractedField],
) -> DocumentSummary:
    """Compute aggregate metrics for a DocumentResult."""
    digital_pages = sum(1 for p in pages if p.page_type == PageType.DIGITAL_TEXT)
    scanned_pages = sum(
        1 for p in pages if p.page_type in (PageType.SCANNED_IMAGE, PageType.HYBRID)
    )
    flagged_statuses = {
        ReviewStatus.FLAGGED_UNREADABLE,
        ReviewStatus.FLAGGED_AMBIGUOUS,
        ReviewStatus.FLAGGED_MISSING,
    }
    avg_conf = (
        round(sum(f.confidence_score for f in fields) / len(fields), 4) if fields else 0.0
    )
    return DocumentSummary(
        total_pages=len(pages),
        digital_pages=digital_pages,
        scanned_pages=scanned_pages,
        total_fields=len(fields),
        required_fields=sum(1 for f in fields if f.required_status == RequiredStatus.REQUIRED),
        optional_fields=sum(1 for f in fields if f.required_status == RequiredStatus.OPTIONAL),
        uncertain_fields=sum(1 for f in fields if f.required_status == RequiredStatus.UNCERTAIN),
        needs_review_count=sum(1 for f in fields if f.review_status == ReviewStatus.NEEDS_REVIEW),
        flagged_count=sum(1 for f in fields if f.review_status in flagged_statuses),
        verified_count=sum(1 for f in fields if f.review_status == ReviewStatus.VERIFIED),
        manually_corrected_count=sum(
            1 for f in fields if f.review_status == ReviewStatus.MANUALLY_CORRECTED
        ),
        avg_confidence=avg_conf,
    )
