"""AI/LLM semantic field interpretation with strict anti-hallucination guardrails.

Supports any OpenAI-compatible Chat Completions API when FORMPILOT_LLM_API_KEY is
configured, and falls back transparently to a deterministic semantic rule engine
when no API key is set. Never invents missing extracted_text.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from formpilot.config import settings
from formpilot.schemas import ExtractedField, FieldType, RequiredStatus

logger = logging.getLogger(__name__)

# Semantic keyword rules for deterministic fallback classification
FIELD_TYPE_RULES: list[tuple[FieldType, re.Pattern[str]]] = [
    (FieldType.EMAIL, re.compile(r"\b(e-?mail|electronic\s+mail)\b", re.I)),
    (FieldType.PHONE, re.compile(r"\b(phone|telephone|mobile|cell|fax|contact\s+number)\b", re.I)),
    (FieldType.DATE, re.compile(r"\b(date|dob|birth\s*date|born|expir|issued\s+on|mm/dd|dd/mm|yyyy)\b", re.I)),
    (FieldType.SIGNATURE, re.compile(r"\b(signature|signed\s+by|sign\s+here|initials)\b", re.I)),
    (FieldType.ADDRESS, re.compile(r"\b(address|street|city|state|province|zip|postal|country|residence)\b", re.I)),
    (
        FieldType.ID_NUMBER,
        re.compile(
            r"\b(passport|ssn|social\s+security|national\s+id|driver'?s?\s+licen[sc]e|tax\s+id|student\s+id|employee\s+id|account\s+no|id\s+number|license\s+no)\b",
            re.I,
        ),
    ),
    (
        FieldType.NUMBER,
        re.compile(
            r"\b(amount|salary|income|age|gpa|score|years|count|quantity|total|fee|percentage|rate)\b",
            re.I,
        ),
    ),
    (
        FieldType.TEXTAREA,
        re.compile(
            r"\b(statement|comments|notes|description|reason|explain|summary|additional\s+information|remarks)\b",
            re.I,
        ),
    ),
    (
        FieldType.SELECT,
        re.compile(
            r"\b(gender|sex|marital\s+status|citizenship|nationality|program|department|category|plan\s+type|yes/no)\b",
            re.I,
        ),
    ),
]

# Fields that are strongly expected to be optional when unmarked
LIKELY_OPTIONAL_RE = re.compile(
    r"\b(middle\s+name|middle\s+initial|apartment|apt|suite|unit|fax|alternate|secondary|other\s+notes|comments|remarks|referral|preferred\s+name|nickname|website|linkedin)\b",
    re.I,
)

# Fields that are conventionally required on standard forms (only used as weak signal -> still flagged if unmarked)
CONVENTIONALLY_CORE_RE = re.compile(
    r"\b(full\s+name|first\s+name|last\s+name|surname|applicant\s+name|date\s+of\s+birth|dob|signature|email|phone)\b",
    re.I,
)


def _infer_type_heuristic(field: ExtractedField) -> tuple[FieldType, str]:
    if field.field_type != FieldType.UNKNOWN:
        return field.field_type, f"Retained structural type '{field.field_type.value}'."

    label = field.original_label
    val = field.extracted_text.strip()

    for ftype, pattern in FIELD_TYPE_RULES:
        if pattern.search(label):
            return ftype, f"Matched label semantics for '{ftype.value}'."

    # Secondary check on extracted value format (never invents values)
    if val:
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", val):
            return FieldType.EMAIL, "Detected email format in extracted text."
        if re.fullmatch(r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|\d{4}[/\-]\d{1,2}[/\-]\d{1,2}", val):
            return FieldType.DATE, "Detected date format in extracted text."
        if re.fullmatch(r"[\+]?[\d\s\-\(\)]{7,18}", val):
            return FieldType.PHONE, "Detected phone number format in extracted text."

    if label.endswith("?"):
        return FieldType.SELECT, "Detected yes/no or choice form question."

    return FieldType.TEXT, "Defaulted to general text field based on label."


def _interpret_heuristic(fields: list[ExtractedField]) -> tuple[list[ExtractedField], str]:
    """Deterministic, explainable local semantic interpretation when no LLM key is set."""
    updated: list[ExtractedField] = []
    for fld in fields:
        inferred_type, type_reason = _infer_type_heuristic(fld)
        req_status = fld.required_status
        req_reason = ""

        if req_status == RequiredStatus.REQUIRED:
            req_reason = "Explicit required indicator found in label (* / required / mandatory)."
        elif req_status == RequiredStatus.OPTIONAL:
            req_reason = "Explicit optional indicator found in label."
        else:
            # No explicit marker: check if clearly optional; otherwise keep UNCERTAIN (never over-claim!)
            if LIKELY_OPTIONAL_RE.search(fld.original_label):
                req_status = RequiredStatus.OPTIONAL
                req_reason = "No explicit marker; label semantics indicate an optional field."
            elif CONVENTIONALLY_CORE_RE.search(fld.original_label):
                # Keep UNCERTAIN so human confirms rather than silently assuming required
                req_status = RequiredStatus.UNCERTAIN
                req_reason = (
                    "Core identity/contact field without an explicit '*' or 'required' marker; "
                    "marked uncertain for human verification."
                )
            else:
                req_status = RequiredStatus.UNCERTAIN
                req_reason = "No explicit required or optional indicator detected on the form."

        updated.append(
            fld.model_copy(
                update={
                    "field_type": inferred_type,
                    "required_status": req_status,
                    "ai_reasoning": f"{type_reason} {req_reason}".strip(),
                    "interpretation_mode": "heuristic",
                }
            )
        )
    return updated, "heuristic"


def _build_llm_prompt(fields: list[ExtractedField], document_context: str) -> list[dict[str, str]]:
    """Build strict anti-hallucination prompt for LLM field interpretation."""
    compact_fields = [
        {
            "field_id": f.field_id,
            "original_label": f.original_label,
            "extracted_text": f.extracted_text,
            "structural_type_hint": f.field_type.value,
            "explicit_required_hint": f.required_status.value,
            "page_number": f.page_number,
        }
        for f in fields
    ]

    system_msg = (
        "You are a precision document-understanding classifier for FormPilot. "
        "Your job is to classify each extracted form field's semantic field_type and required_status.\n"
        "STRICT RULES:\n"
        "1. NEVER invent, alter, or guess extracted_text.\n"
        "2. Allowed field_type values: text, date, email, phone, number, checkbox, signature, "
        "address, id_number, select, textarea, unknown.\n"
        "3. Allowed required_status values: required, optional, uncertain.\n"
        "4. If the form does NOT provide clear evidence whether a field is required or optional, "
        "return 'uncertain' — NEVER guess 'required' or 'optional' without evidence.\n"
        "5. Return ONLY a JSON object with key 'fields' containing a list of objects with keys: "
        "field_id, field_type, required_status, reasoning."
    )

    user_msg = json.dumps(
        {
            "document_excerpt": document_context[:1500],
            "fields": compact_fields,
        },
        ensure_ascii=False,
    )
    return [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]


def interpret_fields(
    fields: list[ExtractedField],
    document_context: str = "",
) -> tuple[list[ExtractedField], str, list[str]]:
    """Interpret extracted fields using an LLM when configured, or heuristic fallback otherwise.

    Returns:
        (updated_fields, mode, warnings)
    """
    if not fields:
        return [], "heuristic", []

    if not settings.llm_api_key.strip():
        interpreted, mode = _interpret_heuristic(fields)
        return interpreted, mode, []

    warnings: list[str] = []
    try:
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": settings.llm_model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": _build_llm_prompt(fields, document_context),
        }
        headers = {
            "Authorization": f"Bearer {settings.llm_api_key.strip()}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        content = body["choices"][0]["message"]["content"]
        parsed: dict[str, Any] = json.loads(content)
        by_id = {
            item["field_id"]: item
            for item in parsed.get("fields", [])
            if isinstance(item, dict) and "field_id" in item
        }

        valid_types = {t.value for t in FieldType}
        valid_req = {r.value for r in RequiredStatus}

        interpreted: list[ExtractedField] = []
        for fld in fields:
            llm_item = by_id.get(fld.field_id)
            if not llm_item:
                # Fallback per-field if LLM omitted an item
                fallback_one, _ = _interpret_heuristic([fld])
                interpreted.append(fallback_one[0])
                continue

            raw_type = str(llm_item.get("field_type", fld.field_type.value)).lower()
            raw_req = str(llm_item.get("required_status", fld.required_status.value)).lower()
            reasoning = str(llm_item.get("reasoning", "")).strip()

            resolved_type = FieldType(raw_type) if raw_type in valid_types else fld.field_type
            resolved_req = (
                RequiredStatus(raw_req) if raw_req in valid_req else fld.required_status
            )

            # Never let an LLM override an explicit '*' / '(required)' marker into optional
            if fld.required_status == RequiredStatus.REQUIRED and resolved_req == RequiredStatus.OPTIONAL:
                resolved_req = RequiredStatus.UNCERTAIN
                reasoning = (
                    f"{reasoning} (Conflict between explicit form marker and LLM classification; "
                    "kept uncertain for review.)"
                ).strip()

            interpreted.append(
                fld.model_copy(
                    update={
                        "field_type": resolved_type,
                        "required_status": resolved_req,
                        "ai_reasoning": reasoning or "Classified by LLM.",
                        "interpretation_mode": "llm",
                    }
                )
            )
        logger.info("Interpreted %d fields via LLM (%s)", len(interpreted), settings.llm_model)
        return interpreted, "llm", warnings

    except Exception as exc:
        logger.warning("LLM interpretation unavailable (%s); falling back to heuristic mode.", exc)
        warnings.append(
            f"LLM interpretation failed ({type(exc).__name__}); used deterministic local classifier instead."
        )
        interpreted, mode = _interpret_heuristic(fields)
        return interpreted, mode, warnings
