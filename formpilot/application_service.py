"""Phase 2 Application lifecycle: Smart Form questions, Verification checks, and PDF export."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pymupdf as fitz

from formpilot.config import settings

from formpilot.document_intelligence import (
    AADHAAR_RE,
    IFSC_RE,
    PAN_RE,
    analyze_application_requirements,
    build_live_requirement_checklist,
    classify_canonical_field_key,
    detect_cross_document_conflicts,
    serialize_supporting_document,
    smart_map_documents_to_application,
)
from formpilot.models import ApplicationRecord, SavedProfileItem, SupportingDocumentRecord
from formpilot.original_form_filler import FillPlacementReport, fill_original_form_pdf
from formpilot.schemas import (
    DocumentResult,
    ExtractedField,
    ExtractionSource,
    FieldType,
    RequiredStatus,
    ReviewStatus,
)
from formpilot.security import decrypt_field_value, is_sensitive_key_or_label, mask_sensitive_value
from formpilot.validation import DATE_RE, EMAIL_RE, PHONE_RE

logger = logging.getLogger(__name__)

# Plain-English helper explanations for potentially confusing form fields
PLAIN_EXPLANATIONS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"insurance\s+group|group\s+number", re.I),
        "Usually printed on the front of your insurance card next to 'Group #' or 'Grp'. Leave blank only if you do not have coverage.",
    ),
    (
        re.compile(r"emergency\s+contact", re.I),
        "A trusted person the organization can call if they cannot reach you during an urgent situation.",
    ),
    (
        re.compile(r"faculty\s+advisor|endorsement", re.I),
        "The professor or academic advisor supporting your application. Use their official institutional email.",
    ),
    (
        re.compile(r"eligible\s+to\s+work", re.I),
        "Confirm whether you currently hold legal authorization to work in the country where this role is based.",
    ),
    (
        re.compile(r"relocation", re.I),
        "Check this only if you would need financial or logistical help moving closer to the workplace.",
    ),
    (
        re.compile(r"drug\s+allergies|allerg", re.I),
        "List any medications that cause allergic reactions, or enter 'None' if you have no known allergies.",
    ),
    (
        re.compile(r"signature", re.I),
        "Type your full legal name as an acknowledgment here. You may still need a handwritten or portal e-signature on the official form.",
    ),
    (
        re.compile(r"gpa", re.I),
        "Enter your cumulative Grade Point Average on your institution's scale (for example, 3.85 out of 4.00).",
    ),
    (
        re.compile(r"date\s+of\s+birth|dob", re.I),
        "Use YYYY-MM-DD format (for example, 1991-04-18) so dates stay unambiguous across portals.",
    ),
    (
        re.compile(r"student\s+id|employee\s+id|passport|ssn|national\s+id", re.I),
        "Sensitive identifier: FormPilot does not save this to your reusable profile unless you explicitly choose to.",
    ),
    (
        re.compile(r"consent", re.I),
        "Read the consent wording on the original document preview before checking this box.",
    ),
]

# Keywords that indicate sensitive identity numbers (warned on Profile save)
SENSITIVE_ID_RE = re.compile(
    r"\b(ssn|social\s+security|passport|national\s+id|tax\s+id|driver'?s?\s+licen[sc]e|credit\s+card|bank\s+account)\b",
    re.I,
)


def is_sensitive_field(key_or_label: str) -> bool:
    return bool(SENSITIVE_ID_RE.search(key_or_label))


def explain_field_simply(field: ExtractedField) -> str:
    """Return a short, plain-English explanation tailored to the extracted field."""
    for pattern, text in PLAIN_EXPLANATIONS:
        if pattern.search(field.original_label):
            return text
    if field.field_type == FieldType.DATE:
        return "Enter the date in YYYY-MM-DD format."
    if field.field_type == FieldType.EMAIL:
        return "Enter a valid email address where you can receive updates."
    if field.field_type == FieldType.PHONE:
        return "Include area code so the organization can reach you directly."
    if field.field_type == FieldType.CHECKBOX:
        return "Select whether this statement or option applies to you."
    if field.required_status == RequiredStatus.UNCERTAIN:
        return "The original form did not clearly mark whether this field is required. Confirm with the document preview."
    return "Enter the exact information requested by this field on the original form."


def infer_select_options(field: ExtractedField) -> list[str]:
    """Provide helpful dropdown options for select/question fields when appropriate."""
    label = field.original_label.lower()
    if field.original_label.strip().endswith("?"):
        if "allerg" in label:
            return ["None", "Yes (specify in notes)", "Unsure"]
        return ["Yes", "No", "Not Applicable"]
    if "department" in label:
        return ["Operations", "Engineering", "Computer Science", "Finance", "Human Resources", "Other"]
    if "gender" in label:
        return ["Prefer not to say", "Female", "Male", "Non-binary", "Other"]
    if "marital" in label:
        return ["Single", "Married", "Domestic Partnership", "Other", "Prefer not to say"]
    return []


def match_profile_suggestion(
    field: ExtractedField,
    profile_items: list[SavedProfileItem],
) -> Optional[dict[str, str]]:
    """Find an opt-in saved profile suggestion matching this field (never applied automatically)."""
    if not profile_items or is_sensitive_field(field.original_label):
        return None

    fname = field.field_name.lower()
    flabel = field.original_label.lower()

    for item in profile_items:
        pkey = item.field_key.lower()
        val = decrypt_field_value(item.value, aad=f"profile:{item.user_id}:{item.field_key}")
        if pkey == fname:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("full_name", "name") and any(k in fname for k in ("full_name", "applicant_name", "patient_name", "name_of_applicant")):
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("email", "email_address") and field.field_type == FieldType.EMAIL and "advisor" not in flabel and "emergency" not in flabel:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("phone", "phone_number") and field.field_type == FieldType.PHONE and "emergency" not in flabel:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("home_address", "address") and field.field_type == FieldType.ADDRESS:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("date_of_birth", "dob") and any(k in flabel for k in ("date of birth", "dob")):
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey == "city" and "city" in flabel:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey == "state" and "state" in flabel:
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("postal_pin_code", "pin_code") and any(k in flabel for k in ("pin code", "postal", "zip")):
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey in ("education_details", "institution") and any(k in flabel for k in ("institution", "college", "university", "education", "qualification")):
            return {"field_key": item.field_key, "label": item.label, "value": val}
        if pkey == "father_guardian_name" and any(k in flabel for k in ("father", "guardian", "parent")):
            return {"field_key": item.field_key, "label": item.label, "value": val}
    return None


def build_smart_questions(
    doc: DocumentResult,
    answers_map: dict[str, dict[str, Any]],
    profile_items: list[SavedProfileItem],
) -> list[dict[str, Any]]:
    """Generate dynamic Smart Form questions strictly from the uploaded form's fields."""
    questions: list[dict[str, Any]] = []
    for fld in doc.fields:
        saved = answers_map.get(fld.field_id, {})
        current_value = saved.get("value", fld.extracted_text)
        confirmed = bool(
            saved.get(
                "confirmed",
                fld.review_status in (ReviewStatus.VERIFIED, ReviewStatus.MANUALLY_CORRECTED),
            )
        )

        needs_ocr_confirmation = (
            not confirmed
            and fld.review_status
            in (
                ReviewStatus.NEEDS_REVIEW,
                ReviewStatus.FLAGGED_UNREADABLE,
                ReviewStatus.FLAGGED_AMBIGUOUS,
            )
        )

        input_kind = fld.field_type.value
        options = infer_select_options(fld) if fld.field_type == FieldType.SELECT else []
        if fld.field_type == FieldType.SELECT and not options:
            input_kind = "text"

        questions.append(
            {
                "field_id": fld.field_id,
                "field_name": fld.field_name,
                "original_label": fld.original_label,
                "field_type": fld.field_type.value,
                "input_kind": input_kind,
                "options": options,
                "required_status": fld.required_status.value,
                "page_number": fld.page_number,
                "extracted_text": fld.extracted_text,
                "current_value": current_value,
                "confidence_score": fld.confidence_score,
                "review_status": fld.review_status.value,
                "flags": fld.flags,
                "confirmed": confirmed,
                "needs_ocr_confirmation": needs_ocr_confirmation,
                "help_text": explain_field_simply(fld),
                "profile_suggestion": match_profile_suggestion(fld, profile_items),
            }
        )
    return questions


def run_application_verification(
    doc: DocumentResult,
    answers_map: dict[str, dict[str, Any]],
    supporting_records: Optional[list[SupportingDocumentRecord]] = None,
) -> dict[str, Any]:
    """Run complete pre-submission verification across 5 strict check categories.

    Never silently accepts missing required fields or unconfirmed uncertain OCR results.
    """
    issues: list[dict[str, Any]] = []
    seen_emails_primary: list[tuple[str, str]] = []

    for fld in doc.fields:
        ans_entry = answers_map.get(fld.field_id, {})
        val = str(ans_entry.get("value", fld.extracted_text)).strip()
        confirmed = bool(
            ans_entry.get(
                "confirmed",
                fld.review_status in (ReviewStatus.VERIFIED, ReviewStatus.MANUALLY_CORRECTED),
            )
        )

        # 1. Missing required fields (and required documents/signatures)
        if fld.required_status == RequiredStatus.REQUIRED:
            is_empty_required = (not val) or (
                fld.field_type == FieldType.CHECKBOX and val.lower() not in ("checked", "true", "yes")
            )
            if is_empty_required:
                is_sig_or_doc = fld.field_type == FieldType.SIGNATURE or any(
                    kw in fld.original_label.lower()
                    for kw in ("attachment", "document", "transcript", "id copy", "proof", "signature")
                )
                category = "missing_documents" if is_sig_or_doc else "missing_required"
                msg = (
                    f"Required signature or document item '{fld.original_label}' is not completed."
                    if is_sig_or_doc
                    else f"Required field '{fld.original_label}' is blank."
                )
                issues.append(
                    {
                        "category": category,
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": msg,
                        "fix_route": "fill",
                    }
                )

        # 2. Invalid formats (including PAN, IFSC, Aadhaar deterministic checks)
        if val:
            ckey = classify_canonical_field_key(fld)
            if ckey == "pan_number" and not PAN_RE.fullmatch(val.upper()):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": "PAN number must follow the 10-character format (e.g. ABCDE1234F).",
                        "fix_route": "fill",
                    }
                )
            elif ckey == "ifsc_code" and not IFSC_RE.fullmatch(val.upper()):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": "IFSC code must be 11 characters with '0' as the 5th character (e.g. SBIN0001234).",
                        "fix_route": "fill",
                    }
                )
            elif ckey == "aadhaar_number" and not AADHAAR_RE.fullmatch(val):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": "Aadhaar number must contain 12 digits.",
                        "fix_route": "fill",
                    }
                )
            elif fld.field_type == FieldType.EMAIL and not EMAIL_RE.match(val):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": f"'{val}' does not look like a valid email address.",
                        "fix_route": "fill",
                    }
                )
            elif fld.field_type == FieldType.DATE and not DATE_RE.match(val):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": f"'{val}' is not a recognized date format (expected YYYY-MM-DD).",
                        "fix_route": "fill",
                    }
                )
            elif fld.field_type == FieldType.PHONE and not PHONE_RE.match(val):
                issues.append(
                    {
                        "category": "invalid_format",
                        "severity": "error",
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": fld.page_number,
                        "message": f"'{val}' does not look like a valid phone number.",
                        "fix_route": "fill",
                    }
                )
            elif fld.field_type == FieldType.NUMBER:
                cleaned_num = val.replace(",", "").replace("$", "").replace("%", "").strip()
                try:
                    float(cleaned_num)
                except ValueError:
                    issues.append(
                        {
                            "category": "invalid_format",
                            "severity": "error",
                            "field_id": fld.field_id,
                            "label": fld.original_label,
                            "page_number": fld.page_number,
                            "message": f"'{val}' should be a numeric value.",
                            "fix_route": "fill",
                        }
                    )

        # 3. Inconsistent answers
        if val and fld.field_type == FieldType.DATE and any(
            k in fld.original_label.lower() for k in ("date of birth", "dob", "birth")
        ):
            try:
                parsed = date.fromisoformat(val)
                if parsed >= date.today():
                    issues.append(
                        {
                            "category": "inconsistent_answers",
                            "severity": "error",
                            "field_id": fld.field_id,
                            "label": fld.original_label,
                            "page_number": fld.page_number,
                            "message": "Date of birth cannot be today or in the future.",
                            "fix_route": "fill",
                        }
                    )
            except ValueError:
                pass

        if val and fld.field_type == FieldType.EMAIL and "advisor" not in fld.original_label.lower():
            seen_emails_primary.append((fld.field_id, val.lower()))

        # 4. Unconfirmed OCR / uncertain extraction results
        if not confirmed and fld.review_status in (
            ReviewStatus.NEEDS_REVIEW,
            ReviewStatus.FLAGGED_UNREADABLE,
            ReviewStatus.FLAGGED_AMBIGUOUS,
        ):
            issues.append(
                {
                    "category": "unconfirmed_ocr",
                    "severity": "warning" if fld.required_status != RequiredStatus.REQUIRED else "error",
                    "field_id": fld.field_id,
                    "label": fld.original_label,
                    "page_number": fld.page_number,
                    "message": (
                        f"Extracted value for '{fld.original_label}' has not been confirmed "
                        f"(status: {fld.review_status.value.replace('_', ' ')}, confidence: {round(fld.confidence_score * 100)}%)."
                    ),
                    "fix_route": "analysis",
                }
            )

    # Cross-field email consistency check
    unique_emails = {e for _, e in seen_emails_primary}
    if len(unique_emails) > 1:
        first_id = seen_emails_primary[0][0]
        issues.append(
            {
                "category": "inconsistent_answers",
                "severity": "warning",
                "field_id": first_id,
                "label": "Applicant Email Consistency",
                "page_number": 1,
                "message": f"Multiple different applicant email addresses detected: {', '.join(sorted(unique_emails))}.",
                "fix_route": "fill",
            }
        )

    # Cross-document conflict check across uploaded supporting documents
    if supporting_records:
        for conflict in detect_cross_document_conflicts(supporting_records):
            # Only flag if the conflicting field is actually part of this application and not yet confirmed by user
            matched_fld = next(
                (f for f in doc.fields if classify_canonical_field_key(f) == conflict["canonical_key"]),
                None,
            )
            if matched_fld is not None:
                ans_conf = bool(answers_map.get(matched_fld.field_id, {}).get("confirmed", False))
                if not ans_conf:
                    issues.append(
                        {
                            "category": "inconsistent_answers",
                            "severity": "error",
                            "field_id": matched_fld.field_id,
                            "label": matched_fld.original_label,
                            "page_number": matched_fld.page_number,
                            "message": conflict["message"],
                            "fix_route": "fill",
                        }
                    )

    categories = [
        ("missing_required", "Missing required fields"),
        ("invalid_format", "Invalid formats"),
        ("inconsistent_answers", "Inconsistent answers"),
        ("missing_documents", "Missing required signatures & documents"),
        ("unconfirmed_ocr", "Unconfirmed OCR & uncertain fields"),
    ]

    checks_summary = []
    for key, title in categories:
        cat_issues = [i for i in issues if i["category"] == key]
        has_error = any(i["severity"] == "error" for i in cat_issues)
        checks_summary.append(
            {
                "key": key,
                "title": title,
                "status": "fail" if has_error else ("warning" if cat_issues else "pass"),
                "count": len(cat_issues),
            }
        )

    blocking_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    ready = blocking_count == 0

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "ready_for_preview": ready,
        "blocking_count": blocking_count,
        "warning_count": warning_count,
        "checks": checks_summary,
        "issues": issues,
    }


def serialize_application(
    record: ApplicationRecord,
    profile_items: list[SavedProfileItem],
    supporting_records: Optional[list[SupportingDocumentRecord]] = None,
) -> dict[str, Any]:
    """Build the full API payload for an Application including requirements, supporting docs, mappings, and checklist."""
    doc = DocumentResult.model_validate_json(record.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(record.answers_json or "{}")
    verification = json.loads(record.verification_json) if record.verification_json and record.verification_json != "null" else None
    questions = build_smart_questions(doc, answers_map, profile_items)

    sup_recs = supporting_records if supporting_records is not None else list(record.supporting_documents or [])
    profile_keys = {p.field_key for p in profile_items}
    requirements = analyze_application_requirements(doc, profile_keys=profile_keys)
    mapped_suggestions = smart_map_documents_to_application(doc, sup_recs)
    conflicts = detect_cross_document_conflicts(sup_recs)
    checklist = build_live_requirement_checklist(doc, answers_map, mapped_suggestions)

    # Attach masking info to each question so sensitive values can be masked safely in the UI
    for q in questions:
        ckey = requirements["field_canonical_map"].get(q["field_id"], "")
        q["canonical_key"] = ckey
        q["is_sensitive"] = is_sensitive_key_or_label(ckey, q["original_label"])
        q["masked_value"] = mask_sensitive_value(ckey, q["current_value"], q["original_label"])
        q["mapped_suggestion"] = mapped_suggestions.get(q["field_id"])

    answered = sum(1 for q in questions if str(q["current_value"]).strip() != "")
    required_total = sum(1 for q in questions if q["required_status"] == "required")
    required_answered = sum(
        1
        for q in questions
        if q["required_status"] == "required" and str(q["current_value"]).strip() != ""
    )

    return {
        "id": record.id,
        "title": record.title,
        "filename": record.filename,
        "file_type": record.file_type,
        "document_id": record.document_id,
        "status": record.status,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "progress": {
            "total_fields": len(questions),
            "answered_fields": answered,
            "required_total": required_total,
            "required_answered": required_answered,
            "percent": round((answered / len(questions)) * 100) if questions else 0,
        },
        "requirements": requirements,
        "supporting_documents": [serialize_supporting_document(r) for r in sup_recs],
        "mapped_suggestions": mapped_suggestions,
        "conflicts": conflicts,
        "checklist": checklist,
        "document": doc.model_dump(mode="json"),
        "questions": questions,
        "answers": answers_map,
        "verification": verification,
    }


def _find_original_form_path(record: ApplicationRecord) -> Optional[Path]:
    """Locate the original uploaded PDF or image file for an application."""
    ext_clean = (record.file_type or "").lstrip(".").lower()
    candidates: list[Path] = []
    if record.document_id and ext_clean:
        candidates.append(settings.uploads_dir / f"{record.document_id}.{ext_clean}")
    for ext in ("pdf", "png", "jpg", "jpeg"):
        if record.document_id:
            candidates.append(settings.uploads_dir / f"{record.document_id}.{ext}")
    if record.filename:
        safe_name = Path(record.filename).name
        candidates.append(settings.samples_dir / safe_name)

    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def _overlay_answers_on_original_form(
    pdf: fitz.Document,
    doc_result: DocumentResult,
    answers_map: dict[str, dict[str, Any]],
) -> int:
    """Fill native AcroForm widgets and cleanly overlay confirmed answers onto the original form pages."""
    page_meta = {p.page_number: p for p in doc_result.pages}
    fields_by_page: dict[int, list[ExtractedField]] = {}
    for fld in doc_result.fields:
        fields_by_page.setdefault(fld.page_number, []).append(fld)

    filled_count = 0
    ink_color = (0.04, 0.14, 0.44)  # Crisp official dark blue ink

    for page_idx in range(len(pdf)):
        page_num = page_idx + 1
        page = pdf[page_idx]
        page_fields = fields_by_page.get(page_num, [])
        if not page_fields:
            continue

        # 1. Fill native PDF AcroForm widgets first if present
        filled_widget_ids: set[str] = set()
        widgets = list(page.widgets() or [])
        if widgets:
            for fld in page_fields:
                ans = answers_map.get(fld.field_id, {})
                val = str(ans.get("value", fld.extracted_text)).strip()
                if not val:
                    continue
                lbl_norm = re.sub(r"[^a-z0-9]+", "", fld.original_label.lower())
                for w in widgets:
                    w_name = re.sub(r"[^a-z0-9]+", "", (w.field_label or w.field_name or "").lower())
                    if w_name and (w_name == lbl_norm or lbl_norm in w_name or w_name in lbl_norm):
                        try:
                            if fld.field_type == FieldType.CHECKBOX:
                                w.field_value = val.lower() in ("checked", "true", "yes")
                            else:
                                w.field_value = val
                            w.update()
                            filled_widget_ids.add(fld.field_id)
                            filled_count += 1
                            break
                        except Exception as exc:
                            logger.debug("Widget update skipped for %s: %s", fld.field_id, exc)

        # 2. Spatial overlay for non-widget fields with bounding boxes
        p_info = page_meta.get(page_num)
        pw, ph = page.rect.width, page.rect.height
        # Determine scale from OCR processed-image pixel space to PDF page point space
        sx, sy = 1.0, 1.0
        if p_info and p_info.preprocessing:
            proc_w = p_info.preprocessing.processed_width or p_info.preprocessing.original_width
            proc_h = p_info.preprocessing.processed_height or p_info.preprocessing.original_height
            if proc_w > 0 and proc_h > 0 and (abs(proc_w - pw) > 8 or abs(proc_h - ph) > 8):
                sx = pw / float(proc_w)
                sy = ph / float(proc_h)

        for fld in page_fields:
            if fld.field_id in filled_widget_ids or fld.bbox is None:
                continue
            ans = answers_map.get(fld.field_id, {})
            val = str(ans.get("value", fld.extracted_text)).strip()
            if not val:
                continue

            # Apply scaling only if field came from OCR or bbox exceeds PDF page bounds
            use_scale = (
                fld.source == ExtractionSource.OCR
                or fld.bbox.x2 > pw + 5
                or fld.bbox.y2 > ph + 5
            )
            bx1 = fld.bbox.x1 * (sx if use_scale else 1.0)
            by1 = fld.bbox.y1 * (sy if use_scale else 1.0)
            bx2 = fld.bbox.x2 * (sx if use_scale else 1.0)
            by2 = fld.bbox.y2 * (sy if use_scale else 1.0)
            bh = max(12.0, by2 - by1)

            if fld.field_type == FieldType.CHECKBOX:
                is_checked = val.lower() in ("checked", "true", "yes")
                if is_checked:
                    mark_rect = fitz.Rect(max(4, bx1), max(4, by1), min(pw - 4, bx1 + 14), min(ph - 4, by2))
                    page.insert_text((mark_rect.x0 + 2, mark_rect.y1 - 2), "X", fontsize=10, fontname="hebo", color=ink_color)
                    filled_count += 1
                continue

            orig_ext = (fld.extracted_text or "").strip()
            if orig_ext and val == orig_ext:
                # Original PDF already displays this exact value cleanly — no need to double-draw over it
                filled_count += 1
                continue

            # Find the EXACT right edge of the label text on the page so we write directly ON the blank line
            clean_lbl = fld.original_label.strip()
            write_x1: Optional[float] = None
            for query in (f"{clean_lbl}:", clean_lbl):
                if not query:
                    continue
                try:
                    hits = page.search_for(query)
                except Exception:
                    hits = []
                # Pick the hit sitting on the same horizontal row as this field
                row_hits = [r for r in hits if abs(r.y0 - by1) <= max(14.0, bh * 1.2)]
                if row_hits:
                    best_hit = min(row_hits, key=lambda r: abs(r.x0 - bx1))
                    write_x1 = best_hit.x1 + 6.0
                    break

            if write_x1 is None:
                # Scanned/OCR fallback: estimate label width without jumping past the entire blank underline
                est_label_w = min(len(clean_lbl) * 5.6 + 14.0, (pw - bx1) * 0.48)
                write_x1 = bx1 + est_label_w

            write_x1 = min(write_x1, pw - 115.0)
            write_x2 = pw - 28.0
            if write_x2 - write_x1 < 75.0:
                write_x1 = max(28.0, bx1)
                write_x2 = pw - 28.0
                write_y1 = min(ph - 22.0, by2 + 1.0)
                write_y2 = min(ph - 6.0, write_y1 + max(16.0, bh + 4.0))
            else:
                # Sit neatly right on top of the underline baseline
                write_y1 = max(4.0, by1 - 2.5)
                write_y2 = min(ph - 6.0, by2 + 3.5)

            target_rect = fitz.Rect(write_x1, write_y1, write_x2, write_y2)
            # Only paint a white cover patch if replacing previously printed/OCR'd text;
            # on blank underline forms, leave the underline visible neatly underneath the filled answer!
            if orig_ext:
                page.draw_rect(target_rect, color=None, fill=(1, 1, 1), overlay=True)

            fontsize = 10.0 if len(val) <= 48 else 8.5
            rc = page.insert_textbox(
                target_rect,
                val,
                fontsize=fontsize,
                fontname="hebo",
                color=ink_color,
                align=fitz.TEXT_ALIGN_LEFT,
                overlay=True,
            )
            if rc < 0:
                expanded = fitz.Rect(target_rect.x0, target_rect.y0, target_rect.x1, min(ph - 6.0, target_rect.y1 + 16.0))
                if orig_ext:
                    page.draw_rect(expanded, color=None, fill=(1, 1, 1), overlay=True)
                page.insert_textbox(
                    expanded,
                    val,
                    fontsize=8.0,
                    fontname="hebo",
                    color=ink_color,
                    align=fitz.TEXT_ALIGN_LEFT,
                    overlay=True,
                )
            filled_count += 1

    return filled_count


def _append_summary_pages(
    pdf: fitz.Document,
    record: ApplicationRecord,
    doc_result: DocumentResult,
    answers_map: dict[str, dict[str, Any]],
) -> None:
    """Append a clean, structured Completed Application Summary appendix to the PDF."""
    page = pdf.new_page(width=595, height=842)
    margin_x = 48
    y = 54

    def new_page_if_needed(required_height: float = 48) -> None:
        nonlocal page, y
        if y + required_height > 785:
            page = pdf.new_page(width=595, height=842)
            y = 54

    # Official Navy Header Bar
    header_rect = fitz.Rect(0, 0, 595, 68)
    page.draw_rect(header_rect, color=None, fill=(0.043, 0.122, 0.227))
    page.insert_text((margin_x, 30), "FormPilot — Completed Application Summary", fontsize=15, fontname="hebo", color=(1, 1, 1))
    page.insert_text(
        (margin_x, 50),
        f"{record.title}  |  Source: {record.filename}  |  {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        fontsize=8.5,
        fontname="helv",
        color=(0.82, 0.87, 0.94),
    )
    y = 88

    # Notice box
    notice_rect = fitz.Rect(margin_x, y, 547, y + 36)
    page.draw_rect(notice_rect, color=(0.75, 0.84, 0.96), fill=(0.94, 0.97, 1.0), width=0.8)
    page.insert_text(
        (margin_x + 10, y + 15),
        "Review Notice: Please verify every answer below before submitting through the official portal.",
        fontsize=8.8,
        fontname="hebo",
        color=(0.04, 0.23, 0.49),
    )
    page.insert_text(
        (margin_x + 10, y + 28),
        "FormPilot does not automatically submit applications on your behalf where portal submission is unavailable.",
        fontsize=8.3,
        fontname="helv",
        color=(0.20, 0.28, 0.42),
    )
    y += 52

    # Fields grouped by page
    pages_seen: dict[int, list[ExtractedField]] = {}
    for fld in doc_result.fields:
        pages_seen.setdefault(fld.page_number, []).append(fld)

    for page_num in sorted(pages_seen.keys()):
        new_page_if_needed(44)
        page.insert_text(
            (margin_x, y),
            f"Page {page_num} Fields",
            fontsize=11.5,
            fontname="hebo",
            color=(0.04, 0.31, 0.64),
        )
        y += 18

        for fld in pages_seen[page_num]:
            ans_entry = answers_map.get(fld.field_id, {})
            val = str(ans_entry.get("value", fld.extracted_text)).strip()
            display_val = val if val else "(Left blank)"
            req_tag = f"[{fld.required_status.value.upper()}]"

            wrapped_lines = [display_val[i : i + 88] for i in range(0, len(display_val), 88)] or ["(Left blank)"]
            new_page_if_needed(24 + 14 * len(wrapped_lines))

            page.insert_text(
                (margin_x, y),
                f"{fld.original_label}  {req_tag}",
                fontsize=9.5,
                fontname="hebo",
                color=(0.04, 0.12, 0.23),
            )
            y += 14
            for line_chunk in wrapped_lines:
                page.insert_text(
                    (margin_x + 10, y),
                    line_chunk,
                    fontsize=10,
                    fontname="helv",
                    color=(0.05, 0.14, 0.38) if val else (0.55, 0.58, 0.63),
                )
                y += 14
            y += 6

        y += 8


def generate_summary_application_pdf(
    record: ApplicationRecord,
) -> bytes:
    """Explicitly generate a standalone Completed Application Summary PDF (alternative when requested)."""
    doc_result = DocumentResult.model_validate_json(record.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(record.answers_json or "{}")
    pdf = fitz.open()
    _append_summary_pages(pdf, record, doc_result, answers_map)
    pdf_bytes = pdf.tobytes(deflate=True)
    pdf.close()
    return pdf_bytes


def generate_completed_application_pdf(
    record: ApplicationRecord,
) -> bytes:
    """Fill the exact original uploaded PDF/image form while preserving layout, size, and page count."""
    pdf_bytes, report = fill_original_form_pdf(record)
    if pdf_bytes is None:
        raise ValueError(
            report.limitation_message
            or "Original uploaded form could not be filled in place. Use the Summary PDF alternative."
        )
    return pdf_bytes
