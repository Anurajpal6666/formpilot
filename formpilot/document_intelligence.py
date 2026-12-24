"""Intelligent application requirement analysis, supporting document extraction, smart mapping, and live checklist."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

from formpilot.models import SupportingDocumentRecord
from formpilot.pipeline import process_document
from formpilot.schemas import DocumentResult, ExtractedField, FieldType, RequiredStatus, ReviewStatus
from formpilot.security import decrypt_json, is_sensitive_key_or_label, mask_sensitive_value

logger = logging.getLogger(__name__)

# Format regexes for deterministic entity extraction & validation
PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
IFSC_RE = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")
AADHAAR_RE = re.compile(r"\b(\d{4}\s?\d{4}\s?\d{4})\b")
PERCENT_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,2})?)\s*%")
GPA_RE = re.compile(r"\b([0-4]\.\d{1,2})\b")
ACCOUNT_NO_RE = re.compile(r"\b(\d{9,18})\b")

# Role exclusion guards — NEVER confuse guardian/parent/advisor/emergency contact with the applicant
NON_APPLICANT_ROLE_RE = re.compile(
    r"\b(guardian|father|mother|parent|spouse|emergency|advisor|faculty|referee|reference|witness|employer|manager)\b",
    re.IGNORECASE,
)

# Supporting document catalog with clear user-facing descriptions
DOC_CATALOG: dict[str, dict[str, Any]] = {
    "aadhaar": {
        "doc_type": "aadhaar",
        "title": "Aadhaar Card",
        "description": "Helps fill your full name, date of birth, and residential address.",
        "why_required": "This application asks for your identity, date of birth, or residential address.",
        "what_to_upload": "Upload a clear photo or PDF of your Aadhaar card (front and back if address is on the back).",
        "privacy_note": "Aadhaar number is encrypted with AES-256-GCM and masked; only collected if required.",
        "canonical_keys": ["applicant_name", "date_of_birth", "address", "aadhaar_number"],
    },
    "pan": {
        "doc_type": "pan",
        "title": "PAN Card",
        "description": "Helps fill your legal name and Permanent Account Number (PAN).",
        "why_required": "This application asks for your PAN for tax or financial identification.",
        "what_to_upload": "Upload a clear photo or PDF of the front of your PAN card.",
        "privacy_note": "PAN is encrypted at rest and masked in the interface.",
        "canonical_keys": ["applicant_name", "pan_number"],
    },
    "marksheet": {
        "doc_type": "marksheet",
        "title": "Academic Marksheet / Result",
        "description": "Helps fill your institution, examination name, roll number, marks, and percentage or GPA.",
        "why_required": "This application requires your educational qualification or marks to check eligibility.",
        "what_to_upload": "Upload a clear photo or PDF of your latest marksheet, grade card, or passing certificate.",
        "privacy_note": "Used only to extract academic details needed by this application.",
        "canonical_keys": [
            "applicant_name",
            "institution",
            "examination_name",
            "roll_number",
            "marks",
            "academic_percentage",
        ],
    },
    "bank_passbook": {
        "doc_type": "bank_passbook",
        "title": "Bank Passbook / Cancelled Cheque",
        "description": "Helps fill account holder name, bank name, branch, account number, MICR, and IFSC code.",
        "why_required": "This application requires bank details for direct benefit, scholarship, or stipend transfer.",
        "what_to_upload": "Upload a clear photo or PDF of the first page of your bank passbook or a cancelled cheque.",
        "privacy_note": "Bank account number and IFSC are encrypted with AES-256-GCM and masked.",
        "canonical_keys": ["account_holder_name", "bank_name", "bank_branch", "bank_account_number", "ifsc_code", "micr_code"],
    },
    "income_certificate": {
        "doc_type": "income_certificate",
        "title": "Income Certificate",
        "description": "Helps fill annual family income, certificate number, and issuing authority.",
        "why_required": "This application asks for family income details to verify scholarship or scheme eligibility.",
        "what_to_upload": "Upload a clear photo or PDF of your valid government-issued income certificate.",
        "privacy_note": "Income details are encrypted at rest and used only for required eligibility fields.",
        "canonical_keys": ["applicant_name", "father_guardian_name", "annual_income", "certificate_number", "issuing_authority"],
    },
}


def classify_canonical_field_key(field: ExtractedField) -> Optional[str]:
    """Map an application field label to a strict canonical key without confusing roles."""
    label = field.original_label.strip()
    low = label.lower()
    is_other_role = bool(NON_APPLICANT_ROLE_RE.search(low))

    if re.search(r"\b(pin\s*code|postal\s*code|zip\s*code|postal\s*pin)\b", low):
        return "postal_pin_code"
    if re.search(r"\b(city|town)\b", low) and not is_other_role:
        return "city"
    if re.search(r"\b(state\s+to\s+which|state\s*/\s*ut|\bstate\b)\b", low) and not is_other_role:
        return "state"
    if re.search(r"\b(education|qualification|degree)\b", low):
        return "education_details"
    if re.search(r"\b(annual\s+income|family\s+income|total\s+income|yearly\s+income|income\s+certificate|income)\b", low):
        return "annual_income"
    if re.search(r"\b(certificate\s+no|certificate\s+number|cert\s+no)\b", low):
        return "certificate_number"
    if re.search(r"\b(issuing\s+authority|issued\s+by|tehsildar|revenue\s+officer)\b", low):
        return "issuing_authority"
    if re.search(r"\b(aadhaar|aadhar)\b", low):
        return "aadhaar_number"
    if re.search(r"\bpan\b", low) and not re.search(r"\bcompany\b", low):
        return "pan_number"
    if re.search(r"\bifsc\b", low):
        return "ifsc_code"
    if re.search(r"\bmicr\b", low):
        return "micr_code"
    if re.search(r"(?:\bbank\s+account|\baccount\s+number|\baccount\s+no|\bs\.?\s*b\.?\s*a\s*/?\s*c(?:\s*no\.?)?|\ba\s*/\s*c\s*no\.?)", low):
        return "bank_account_number"
    if re.search(r"\b(bank\s+name|name\s+of\s+bank)\b", low):
        return "bank_name"
    if re.search(r"\b(bank\s+branch|^b\)\s*branch$|\bbranch\b)\b", low):
        return "bank_branch"
    if re.search(r"\baccount\s+holder\b", low):
        return "account_holder_name"
    if re.search(r"\b(percentage|cgpa|gpa|grade\s+point|aggregate|score)\b", low):
        return "academic_percentage"
    if re.search(r"\b(marks\s+obtained|total\s+marks|marks)\b", low):
        return "marks"
    if re.search(r"\b(roll\s+no|roll\s+number|seat\s+no|registration\s+no)\b", low):
        return "roll_number"
    if re.search(r"\b(institution|college|university|school\s+name|board)\b", low):
        return "institution"
    if (
        re.search(r"\b(examination|exam\s+name|degree|qualification|nature\s+of\s+course|course\s+name|programme|program\s+name)\b", low)
        and not re.search(r"\b(duration|details|joining|fee|fees)\b", low)
    ):
        return "examination_name"
    if re.search(r"\b(date\s+of\s+birth|dob|birth\s*date)\b", low) and not is_other_role:
        return "date_of_birth"
    if field.field_type == FieldType.EMAIL or re.search(r"\be-?mail\b", low):
        if not is_other_role:
            return "email"
    if field.field_type == FieldType.PHONE or re.search(r"\b(tele\.?\s*no|phone|mobile)\b", low):
        if not is_other_role:
            return "phone"
    if field.field_type == FieldType.ADDRESS or re.search(
        r"\b(home\s+address|residential\s+address|permanent\s+address|mailing\s+address|street\s+address|address)\b",
        low,
    ):
        if not is_other_role:
            return "address"
    if re.search(r"\b(nationality|citizenship)\b", low):
        return "nationality"
    if re.search(r"\b(sub[\-\s]?caste|caste)\b", low):
        return "caste"
    if re.search(r"\b(religion)\b", low):
        return "religion"
    if re.search(r"\b(marital\s+status)\b", low):
        return "marital_status"
    if re.search(r"\b(sex|gender)\b", low):
        return "gender"

    # Strict applicant vs guardian/advisor name separation
    if re.search(r"\b(guardian|father|mother|parent|husband)\b", low) and "name" in low:
        return "father_guardian_name"
    if not is_other_role and re.search(
        r"\b(full\s+name|applicant\s+name|name\s+of\s+applicant|student\s+name|patient\s+name|candidate\s+name)\b",
        low,
    ):
        return "applicant_name"

    return None


def analyze_application_requirements(
    doc: DocumentResult,
    profile_keys: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Identify basic fields, what is already in the user's Profile, and ONLY supporting docs still needed."""
    available_profile_keys = {k.lower() for k in (profile_keys or set())}

    # Map saved profile keys to canonical keys so we know what the user already has
    profile_canonical: set[str] = set()
    profile_aliases = {
        "full_name": "applicant_name",
        "name": "applicant_name",
        "applicant_name": "applicant_name",
        "date_of_birth": "date_of_birth",
        "dob": "date_of_birth",
        "email": "email",
        "email_address": "email",
        "phone": "phone",
        "phone_number": "phone",
        "home_address": "address",
        "address": "address",
        "city": "city",
        "state": "state",
        "postal_pin_code": "postal_pin_code",
        "pin_code": "postal_pin_code",
        "education_details": "education_details",
        "institution": "institution",
        "father_guardian_name": "father_guardian_name",
        "nationality": "nationality",
    }
    for pk in available_profile_keys:
        mapped_c = profile_aliases.get(pk, pk)
        profile_canonical.add(mapped_c)

    basic_field_ids: list[str] = []
    already_in_profile: list[dict[str, str]] = []
    still_needed: list[dict[str, str]] = []
    field_canonical_map: dict[str, str] = {}

    doc_type_matched_fields: dict[str, list[dict[str, str]]] = {k: [] for k in DOC_CATALOG}
    basic_canonical = {
        "applicant_name",
        "date_of_birth",
        "email",
        "phone",
        "address",
        "city",
        "state",
        "postal_pin_code",
        "education_details",
        "father_guardian_name",
    }

    for fld in doc.fields:
        ckey = classify_canonical_field_key(fld)
        if ckey:
            field_canonical_map[fld.field_id] = ckey
            if ckey in basic_canonical:
                basic_field_ids.append(fld.field_id)

            is_covered = ckey in profile_canonical
            entry = {"field_id": fld.field_id, "label": fld.original_label, "canonical_key": ckey}
            if is_covered:
                already_in_profile.append(entry)
            else:
                still_needed.append(entry)

            for dtype, meta in DOC_CATALOG.items():
                if ckey in meta["canonical_keys"]:
                    if ckey == "applicant_name":
                        continue
                    # Only count fields that are NOT already covered by the user's profile
                    if not is_covered:
                        doc_type_matched_fields[dtype].append(entry)
        else:
            still_needed.append({"field_id": fld.field_id, "label": fld.original_label, "canonical_key": ""})

    full_text = " ".join(p.raw_text for p in doc.pages).lower()
    explicit_mentions = {
        "aadhaar": bool(re.search(r"\b(aadhaar|aadhar)\b", full_text)),
        "pan": bool(re.search(r"\b(pan\s+card|pan\s+number|permanent\s+account)\b", full_text)),
        "marksheet": bool(re.search(r"\b(marksheet|mark\s+sheet|transcript|academic\s+record|gpa|percentage)\b", full_text)),
        "bank_passbook": bool(re.search(r"\b(passbook|ifsc|bank\s+account|cancelled\s+cheque|s\.?\s*b\.?\s*a\s*/?\s*c)\b", full_text)),
        "income_certificate": bool(re.search(r"\b(income\s+certificate|annual\s+income|family\s+income)\b", full_text)),
    }

    requested_documents: list[dict[str, Any]] = []
    for dtype, meta in DOC_CATALOG.items():
        matched = doc_type_matched_fields[dtype]
        # Smart Document Request Rule:
        # If the user's profile already covers Name, DOB, and Address, do NOT request Aadhaar unless Aadhaar number itself is explicitly required!
        if dtype == "aadhaar":
            needs_aadhaar_num = any(m["canonical_key"] == "aadhaar_number" for m in matched)
            has_uncovered_dob = any(m["canonical_key"] == "date_of_birth" for m in matched)
            has_uncovered_addr = any(m["canonical_key"] == "address" for m in matched)
            if not (explicit_mentions["aadhaar"] or needs_aadhaar_num or (has_uncovered_dob and has_uncovered_addr)):
                continue
        elif not matched and not explicit_mentions[dtype]:
            continue

        helper_labels = [m["label"] for m in matched]
        requested_documents.append(
            {
                "doc_type": dtype,
                "title": meta["title"],
                "description": meta["description"],
                "why_required": meta.get("why_required", meta["description"]),
                "what_to_upload": meta.get("what_to_upload", f"Upload a clear photo or PDF of your {meta['title']}."),
                "privacy_note": meta["privacy_note"],
                "required": explicit_mentions[dtype]
                or any(
                    any(f.field_id == m["field_id"] and f.required_status == RequiredStatus.REQUIRED for f in doc.fields)
                    for m in matched
                ),
                "helps_fill_fields": helper_labels,
            }
        )

    return {
        "basic_field_ids": basic_field_ids,
        "already_in_profile": already_in_profile,
        "still_needed": still_needed,
        "field_canonical_map": field_canonical_map,
        "requested_documents": requested_documents,
    }


def detect_supporting_document_type(raw_text: str) -> str:
    """Detect the document type of an uploaded supporting document from its extracted text."""
    low = raw_text.lower()
    scores = {
        "aadhaar": 0,
        "pan": 0,
        "marksheet": 0,
        "bank_passbook": 0,
        "income_certificate": 0,
    }
    if re.search(r"\b(aadhaar|aadhar|uidai|unique\s+identification)\b", low):
        scores["aadhaar"] += 4
    if AADHAAR_RE.search(raw_text):
        scores["aadhaar"] += 2

    if re.search(r"\b(income\s+tax|permanent\s+account\s+number|pan\s+card|pan\s*number)\b", low):
        scores["pan"] += 4
    if PAN_RE.search(raw_text.upper()):
        scores["pan"] += 3

    if re.search(r"\b(marksheet|mark\s+sheet|statement\s+of\s+marks|examination|roll\s+no|roll\s+number|university|percentage|cgpa|gpa|grade)\b", low):
        scores["marksheet"] += 4
    if PERCENT_RE.search(raw_text):
        scores["marksheet"] += 1

    if re.search(r"\b(passbook|ifsc|account\s+holder|account\s+number|branch\s+name|bank\s+name|savings\s+account)\b", low):
        scores["bank_passbook"] += 4
    if IFSC_RE.search(raw_text.upper()):
        scores["bank_passbook"] += 3

    if re.search(r"\b(income\s+certificate|annual\s+family\s+income|annual\s+income|issuing\s+authority|tehsildar|revenue\s+department)\b", low):
        scores["income_certificate"] += 5

    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_type if best_score >= 2 else "unknown"


def _normalize_extracted_date(raw: str) -> str:
    """Normalize DD/MM/YYYY or DD-MM-YYYY dates from Indian documents into ISO YYYY-MM-DD."""
    s = raw.strip()
    m = re.fullmatch(r"(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return s


def extract_supporting_document(
    file_path: Path,
    original_filename: str,
    requested_doc_type: str,
) -> dict[str, Any]:
    """Run real PyMuPDF/OpenCV/PaddleOCR on a supporting document and extract structured canonical entities."""
    doc_result = process_document(
        file_path=file_path,
        original_filename=original_filename,
        save_previews=False,
    )
    full_text = "\n".join(p.raw_text for p in doc_result.pages if p.raw_text)
    detected_type = detect_supporting_document_type(full_text)
    warnings: list[str] = list(doc_result.warnings)

    if len(full_text.strip()) < 15:
        warnings.append(
            "This document appears unreadable or blank. Please upload a clearer scan or enter the details manually."
        )
        return {
            "detected_doc_type": "unknown",
            "status": "unreadable",
            "avg_confidence": 0.0,
            "entities": [],
            "warnings": warnings,
        }

    if detected_type != "unknown" and requested_doc_type in DOC_CATALOG and detected_type != requested_doc_type:
        warnings.append(
            f"Expected {DOC_CATALOG[requested_doc_type]['title']}, but the document looks like "
            f"{DOC_CATALOG.get(detected_type, {}).get('title', detected_type)}. Please verify."
        )

    entities: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def add_entity(canonical_key: str, label: str, value: str, confidence: float, page_number: int) -> None:
        cleaned = value.strip()
        if canonical_key == "date_of_birth":
            cleaned = _normalize_extracted_date(cleaned)
        if not cleaned or canonical_key in seen_keys:
            return
        seen_keys.add(canonical_key)
        sensitive = is_sensitive_key_or_label(canonical_key, label)
        entities.append(
            {
                "canonical_key": canonical_key,
                "label": label,
                "value": cleaned,
                "masked_value": mask_sensitive_value(canonical_key, cleaned, label),
                "is_sensitive": sensitive,
                "confidence": round(confidence, 4),
                "page_number": page_number,
            }
        )

    # 1. Extract from structured fields discovered by our Phase 1 extractor
    for fld in doc_result.fields:
        if not fld.extracted_text.strip():
            continue
        ckey = classify_canonical_field_key(fld)
        if not ckey:
            # Handle generic "Name:" on supporting documents (Aadhaar/PAN/Marksheet)
            low = fld.original_label.lower()
            if re.fullmatch(r"(?:name|holder\s+name|student\s+name|candidate\s+name)\s*\*?", low):
                ckey = "account_holder_name" if detected_type == "bank_passbook" else "applicant_name"
        if ckey:
            add_entity(ckey, fld.original_label, fld.extracted_text, fld.confidence_score, fld.page_number)

    # 2. Targeted regex extraction on raw page text for standard identifiers (never invents missing values)
    for page in doc_result.pages:
        txt = page.raw_text
        conf = page.avg_confidence or 0.85
        if detected_type == "pan" or requested_doc_type == "pan":
            m = PAN_RE.search(txt.upper())
            if m:
                add_entity("pan_number", "PAN Number", m.group(1), conf, page.page_number)
        if detected_type == "aadhaar" or requested_doc_type == "aadhaar":
            m = AADHAAR_RE.search(txt)
            if m:
                add_entity("aadhaar_number", "Aadhaar Number", m.group(1), conf, page.page_number)
        if detected_type == "bank_passbook" or requested_doc_type == "bank_passbook":
            m_ifsc = IFSC_RE.search(txt.upper())
            if m_ifsc:
                add_entity("ifsc_code", "IFSC Code", m_ifsc.group(1), conf, page.page_number)
            if "bank_account_number" not in seen_keys:
                m_acc = re.search(r"(?:account\s*(?:no|number)|a/c\s*no)[\s:\.\-]*(\d{9,18})", txt, re.I)
                if m_acc:
                    add_entity("bank_account_number", "Bank Account Number", m_acc.group(1), conf, page.page_number)
        if detected_type == "marksheet" or requested_doc_type == "marksheet":
            if "academic_percentage" not in seen_keys:
                m_pct = PERCENT_RE.search(txt)
                if m_pct:
                    add_entity("academic_percentage", "Academic Percentage", f"{m_pct.group(1)}%", conf, page.page_number)
                else:
                    m_gpa = re.search(r"(?:cgpa|gpa)[\s:\-]*([0-4]\.\d{1,2})", txt, re.I)
                    if m_gpa:
                        add_entity("academic_percentage", "GPA / CGPA", m_gpa.group(1), conf, page.page_number)

    avg_conf = (
        round(sum(e["confidence"] for e in entities) / len(entities), 4)
        if entities
        else doc_result.summary.avg_confidence
    )
    status = "extracted" if entities else "needs_review"
    if not entities:
        warnings.append("No structured fields could be reliably extracted. You can upload a clearer image or enter values manually.")

    return {
        "detected_doc_type": detected_type,
        "status": status,
        "avg_confidence": avg_conf,
        "entities": entities,
        "warnings": warnings,
    }


def serialize_supporting_document(rec: SupportingDocumentRecord) -> dict[str, Any]:
    """Return a safe, masked view of a supporting document (decrypts internally, masks sensitive fields)."""
    raw_entities: list[dict[str, Any]] = decrypt_json(rec.extracted_encrypted) if rec.extracted_encrypted else []
    safe_entities = [
        {
            "canonical_key": e["canonical_key"],
            "label": e["label"],
            "masked_value": e.get("masked_value") or mask_sensitive_value(e["canonical_key"], e["value"], e["label"]),
            "is_sensitive": bool(e.get("is_sensitive", False)),
            "confidence": e["confidence"],
            "page_number": e["page_number"],
        }
        for e in raw_entities
    ]
    return {
        "id": rec.id,
        "requested_doc_type": rec.requested_doc_type,
        "detected_doc_type": rec.detected_doc_type,
        "filename": rec.filename,
        "file_type": rec.file_type,
        "consent_granted": rec.consent_granted,
        "avg_confidence": rec.avg_confidence,
        "status": rec.status,
        "entities": safe_entities,
        "warnings": json.loads(rec.warnings_json or "[]"),
        "created_at": rec.created_at.isoformat(),
    }


def detect_cross_document_conflicts(
    supporting_records: list[SupportingDocumentRecord],
) -> list[dict[str, Any]]:
    """Detect conflicting values for the same canonical field across multiple supporting documents."""
    observations: dict[str, list[dict[str, Any]]] = {}
    for rec in supporting_records:
        if rec.status == "unreadable" or not rec.extracted_encrypted:
            continue
        entities: list[dict[str, Any]] = decrypt_json(rec.extracted_encrypted)
        for ent in entities:
            ckey = ent["canonical_key"]
            observations.setdefault(ckey, []).append(
                {
                    "doc_id": rec.id,
                    "doc_name": rec.filename,
                    "doc_type": rec.detected_doc_type or rec.requested_doc_type,
                    "value": ent["value"].strip(),
                    "masked_value": ent.get("masked_value")
                    or mask_sensitive_value(ckey, ent["value"], ent["label"]),
                    "confidence": ent["confidence"],
                }
            )

    conflicts: list[dict[str, Any]] = []
    for ckey, obs in observations.items():
        if len(obs) < 2:
            continue
        normalized_groups: dict[str, list[dict[str, Any]]] = {}
        for item in obs:
            norm = re.sub(r"[^a-z0-9]", "", item["value"].lower())
            normalized_groups.setdefault(norm, []).append(item)
        if len(normalized_groups) > 1:
            conflicts.append(
                {
                    "canonical_key": ckey,
                    "label": ckey.replace("_", " ").title(),
                    "sources": [
                        {
                            "doc_name": o["doc_name"],
                            "doc_type": o["doc_type"],
                            "masked_value": o["masked_value"],
                            "confidence": o["confidence"],
                        }
                        for o in obs
                    ],
                    "message": (
                        f"Conflicting {ckey.replace('_', ' ')} values across uploaded documents: "
                        + " vs ".join(f"{o['doc_name']} ({o['masked_value']})" for o in obs)
                        + ". Please confirm the correct value."
                    ),
                }
            )
    return conflicts


def smart_map_documents_to_application(
    doc: DocumentResult,
    supporting_records: list[SupportingDocumentRecord],
) -> dict[str, dict[str, Any]]:
    """Map extracted supporting-document entities to application fields with strict role & key matching."""
    # Collect best entity per canonical_key across uploaded supporting documents (highest confidence wins)
    best_by_key: dict[str, dict[str, Any]] = {}
    for rec in supporting_records:
        if rec.status == "unreadable" or not rec.extracted_encrypted:
            continue
        entities: list[dict[str, Any]] = decrypt_json(rec.extracted_encrypted)
        for ent in entities:
            ckey = ent["canonical_key"]
            candidate = {
                "value": ent["value"],
                "masked_value": ent.get("masked_value")
                or mask_sensitive_value(ckey, ent["value"], ent["label"]),
                "is_sensitive": bool(ent.get("is_sensitive", False)),
                "source_doc_id": rec.id,
                "source_doc_name": rec.filename,
                "source_doc_type": rec.detected_doc_type or rec.requested_doc_type,
                "page_number": ent["page_number"],
                "confidence": ent["confidence"],
            }
            prev = best_by_key.get(ckey)
            if prev is None or candidate["confidence"] > prev["confidence"]:
                best_by_key[ckey] = candidate

    mapped: dict[str, dict[str, Any]] = {}
    for fld in doc.fields:
        ckey = classify_canonical_field_key(fld)
        if not ckey:
            continue
        # Strict match on canonical_key (never confuses guardian_name with applicant_name!)
        match = best_by_key.get(ckey)
        # Allow account_holder_name to match applicant_name ONLY if the field itself is account_holder_name
        if match is None and ckey == "account_holder_name":
            match = best_by_key.get("applicant_name")
        if match is not None:
            mapped[fld.field_id] = match

    return mapped


def build_live_requirement_checklist(
    doc: DocumentResult,
    answers_map: dict[str, dict[str, Any]],
    mapped_suggestions: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build a live requirement completion checklist with clear plain-English missing-info prompts."""
    items: list[dict[str, Any]] = []
    missing_labels: list[str] = []

    for fld in doc.fields:
        ans = answers_map.get(fld.field_id, {})
        val = str(ans.get("value", fld.extracted_text)).strip()
        confirmed = bool(
            ans.get(
                "confirmed",
                fld.review_status in (ReviewStatus.VERIFIED, ReviewStatus.MANUALLY_CORRECTED),
            )
        )
        suggestion = mapped_suggestions.get(fld.field_id)
        is_checkbox_unchecked = fld.field_type == FieldType.CHECKBOX and val.lower() not in ("checked", "true", "yes")
        is_blank = (not val) or is_checkbox_unchecked

        if is_blank:
            if suggestion:
                status = "needs_confirmation"
            elif fld.required_status == RequiredStatus.REQUIRED:
                status = "missing"
                missing_labels.append(fld.original_label.replace("*", "").strip())
            else:
                status = "optional_blank"
        elif not confirmed and fld.review_status in (
            ReviewStatus.NEEDS_REVIEW,
            ReviewStatus.FLAGGED_UNREADABLE,
            ReviewStatus.FLAGGED_AMBIGUOUS,
        ):
            status = "needs_confirmation"
        else:
            status = "verified"

        items.append(
            {
                "field_id": fld.field_id,
                "label": fld.original_label,
                "required_status": fld.required_status.value,
                "status": status,
                "has_suggestion": suggestion is not None,
                "source_doc_name": suggestion["source_doc_name"] if suggestion else None,
            }
        )

    verified_count = sum(1 for i in items if i["status"] == "verified")
    missing_count = sum(1 for i in items if i["status"] == "missing")
    needs_conf_count = sum(1 for i in items if i["status"] == "needs_confirmation")

    if missing_labels:
        if len(missing_labels) == 1:
            missing_msg = f"Your application still requires your {missing_labels[0]}. Please upload a supporting document or enter it manually."
        else:
            joined = ", ".join(missing_labels[:-1]) + f" and {missing_labels[-1]}"
            missing_msg = f"Your application still requires: {joined}. Please provide the missing information."
    elif needs_conf_count > 0:
        missing_msg = f"You have {needs_conf_count} extracted field(s) waiting for your confirmation."
    else:
        missing_msg = "All required fields are complete. Proceed to Final Verification."

    return {
        "items": items,
        "verified_count": verified_count,
        "missing_count": missing_count,
        "needs_confirmation_count": needs_conf_count,
        "missing_message": missing_msg,
    }
