"""Layout-aware extraction of form fields, labels, questions, checkboxes, and required indicators."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from formpilot.pdf_analyzer import PdfWidgetField
from formpilot.schemas import (
    BoundingBox,
    CheckboxCandidate,
    ExtractedField,
    ExtractionSource,
    FieldType,
    RequiredStatus,
    ReviewStatus,
    TextSpan,
)

logger = logging.getLogger(__name__)

# Patterns for required / optional indicators in labels
REQUIRED_PATTERNS = [
    re.compile(r"\*"),
    re.compile(r"\(\s*required\s*\)", re.IGNORECASE),
    re.compile(r"\[\s*required\s*\]", re.IGNORECASE),
    re.compile(r"\brequired\b", re.IGNORECASE),
    re.compile(r"\bmandatory\b", re.IGNORECASE),
    re.compile(r"\bmust\s+be\s+(?:completed|provided|filled)\b", re.IGNORECASE),
]

OPTIONAL_PATTERNS = [
    re.compile(r"\(\s*optional\s*\)", re.IGNORECASE),
    re.compile(r"\[\s*optional\s*\]", re.IGNORECASE),
    re.compile(r"\boptional\b", re.IGNORECASE),
    re.compile(r"\bif\s+applicable\b", re.IGNORECASE),
    re.compile(r"\bif\s+any\b", re.IGNORECASE),
]

# Text-encoded checkbox patterns: [x] Label, [ ] Label, ☑ Label, ☐ Label
CHECKBOX_INLINE_RE = re.compile(
    r"^\s*(?:(?P<box>\[\s*[xX✓✔]?\s*\])|(?P<uni>[☐☑☒✓✔]))\s*(?P<rest>.+)$"
)

# Section header / banner patterns to exclude from being treated as form fields
SECTION_HEADER_RE = re.compile(
    r"^(?:section|part|step)\s+[0-9a-zA-Z]+(?:\s*[:.\-]\s*.*)?$",
    re.IGNORECASE,
)

# Blank placeholder characters (underlines, dots, dashes used as write-in lines)
BLANK_PLACEHOLDER_RE = re.compile(r"^[\s_\-\.\u2014\u2013/\\|]+$")

# Form template hints / option prompts / neighboring-field bleed that must NEVER be saved as a user's filled value
TEMPLATE_HINT_PATTERNS = [
    re.compile(r"^(?:mr\.?\s*/\s*mrs\.?(?:\s*/\s*miss)?|ms\.?\s*/\s*mr\.?)$", re.IGNORECASE),
    re.compile(r"^(?:yes\s*/\s*no|no\s*/\s*yes|male\s*/\s*female|m\s*/\s*f)$", re.IGNORECASE),
    re.compile(r"^\(?\s*(?:sc\s*/\s*st\s*/\s*obc|gen\s*/\s*sc\s*/\s*st|if\s+any|optional|required)\s*\)?$", re.IGNORECASE),
    re.compile(r"^(?:p\.?\s*o\.?|pin\s*:?|dist\.?\s*:?|state\s*:?|tel\.?\s*no\.?)$", re.IGNORECASE),
    re.compile(r"\b(?:strike\s+out|pasted\s+here|duly\s+attested|photo\s+signature|self[\s\-]*attested|charged\s+by|mentioning\s+state)\b", re.IGNORECASE),
    re.compile(r"^(?:degree\s*/\s*diploma|full\s*time\s*/\s*part\s*time|amount\s+actually\s+payable)", re.IGNORECASE),
    # Value actually starts with the NEXT numbered or lettered field label (e.g. "4. Marital status:", "a) Bank Name", "aBank Name")
    re.compile(r"^\s*(?:\d{1,2}\s*[\.\)]\s*[A-Za-z]|[a-g]\s*\)\s*[A-Za-z]|[a-g][A-Z][a-z]+\s+[A-Z][a-z]+)"),
    # Value is itself a colon-terminated label prompt (e.g. "e) MICR Code:", "b) Sub-Caste:")
    re.compile(r"^.{2,55}:\s*$"),
]

# Boilerplate from adjacent photo/attestation boxes on scanned govt forms that should be stripped from labels
LABEL_NOISE_RE = re.compile(
    r"\s*(?:photo\s+signature.*|two\s+attestation.*|pasted\s+here.*|duly\s+attested.*|strike\s+out.*|self[\s\-]*attested.*)$",
    re.IGNORECASE,
)

# Pattern to split multiple inline numbered/lettered fields on one visual line
# e.g., "c) S.B A/C No d) IFSC Code" or "7. Religion: 5. Tele.No.(if any):"
INLINE_MULTI_FIELD_SPLIT_RE = re.compile(
    r"(?<!^)(?=\s+(?:[b-g]\s*\)\s*[A-Za-z]|\d{1,2}\s*\.\s*[A-Z][a-z]))"
)

# Common form instruction lines that should not be parsed as fields
INSTRUCTION_PREFIXES = (
    "please ",
    "instructions",
    "note:",
    "all fields marked",
    "fields marked with",
    "complete this form",
    "return this form",
    "confidential",
    "page ",
    "form ",
)


@dataclass
class RawFieldCandidate:
    """Intermediate extracted field prior to semantic AI interpretation and validation."""

    original_label: str
    extracted_text: str
    confidence: float
    page_number: int
    source: ExtractionSource
    bbox: Optional[BoundingBox] = None
    explicit_required: Optional[RequiredStatus] = None
    hint_type: Optional[FieldType] = None
    is_ambiguous_layout: bool = False
    extra_flags: tuple[str, ...] = ()


def slugify_field_name(label: str) -> str:
    """Convert a human label into a clean snake_case field identifier."""
    cleaned = re.sub(r"\(\s*(?:required|optional|if applicable|if any)\s*\)", "", label, flags=re.I)
    cleaned = cleaned.replace("*", " ")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", cleaned).strip("_").lower()
    if not cleaned:
        return "unnamed_field"
    # Keep field names concise (max 48 chars)
    if len(cleaned) > 48:
        parts = cleaned.split("_")
        acc: list[str] = []
        total = 0
        for part in parts:
            if total + len(part) + (1 if acc else 0) > 48:
                break
            acc.append(part)
            total += len(part) + (1 if len(acc) > 1 else 0)
        cleaned = "_".join(acc) or cleaned[:48]
    return cleaned


def detect_required_indicator(label: str) -> tuple[Optional[RequiredStatus], bool]:
    """Detect explicit required/optional cues in a label.

    Returns (status_or_none, has_conflict).
    """
    has_req = any(p.search(label) for p in REQUIRED_PATTERNS)
    has_opt = any(p.search(label) for p in OPTIONAL_PATTERNS)
    if has_req and has_opt:
        return RequiredStatus.UNCERTAIN, True
    if has_req:
        return RequiredStatus.REQUIRED, False
    if has_opt:
        return RequiredStatus.OPTIONAL, False
    return None, False


def clean_extracted_value(value: str) -> str:
    """Strip blank write-in lines and form template hints without ever inventing missing text."""
    text = value.strip()
    if not text or BLANK_PLACEHOLDER_RE.match(text):
        return ""
    # Strip trailing/leading pure-underline padding around a real value
    text = re.sub(r"^_{2,}\s*", "", text)
    text = re.sub(r"\s*_{2,}$", "", text)
    text = text.strip()
    if not text:
        return ""
    # Never treat blank-form template prompts or adjacent field labels as a user's filled answer
    for pat in TEMPLATE_HINT_PATTERNS:
        if pat.search(text):
            return ""
    return text


def _is_non_field_line(text: str) -> bool:
    """Filter out document titles, section headers, and instructional prose."""
    stripped = text.strip()
    if len(stripped) < 2:
        return True
    if SECTION_HEADER_RE.match(stripped):
        return True
    lower = stripped.lower()
    if any(lower.startswith(prefix) for prefix in INSTRUCTION_PREFIXES):
        return True
    # Purely uppercase multi-word banner without colon or question mark or checkbox
    if (
        stripped.isupper()
        and ":" not in stripped
        and "?" not in stripped
        and "*" not in stripped
        and len(stripped.split()) >= 2
        and len(stripped) <= 65
    ):
        return True
    return False


def _group_spans_into_rows(spans: list[TextSpan]) -> list[list[TextSpan]]:
    """Group TextSpans that sit on the same visual horizontal line."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s.bbox.y1, s.bbox.x1))
    rows: list[list[TextSpan]] = []
    for sp in ordered:
        height = max(8.0, sp.bbox.y2 - sp.bbox.y1)
        cy = (sp.bbox.y1 + sp.bbox.y2) / 2.0
        placed = False
        for row in reversed(rows[-4:]):
            row_cy = sum((r.bbox.y1 + r.bbox.y2) / 2.0 for r in row) / len(row)
            row_h = max(max(8.0, r.bbox.y2 - r.bbox.y1) for r in row)
            tolerance = max(height, row_h) * 0.55
            if abs(cy - row_cy) <= tolerance:
                row.append(sp)
                placed = True
                break
        if not placed:
            rows.append([sp])
    for row in rows:
        row.sort(key=lambda s: s.bbox.x1)
    rows.sort(key=lambda r: min(s.bbox.y1 for s in r))
    return rows


def _merge_bbox(boxes: list[BoundingBox]) -> Optional[BoundingBox]:
    if not boxes:
        return None
    return BoundingBox(
        x1=min(b.x1 for b in boxes),
        y1=min(b.y1 for b in boxes),
        x2=max(b.x2 for b in boxes),
        y2=max(b.y2 for b in boxes),
    )


def _extract_from_widgets(widgets: list[PdfWidgetField]) -> list[RawFieldCandidate]:
    """Convert native PDF AcroForm widgets into RawFieldCandidates."""
    candidates: list[RawFieldCandidate] = []
    type_map = {
        "CheckBox": FieldType.CHECKBOX,
        "RadioButton": FieldType.SELECT,
        "ComboBox": FieldType.SELECT,
        "ListBox": FieldType.SELECT,
        "Signature": FieldType.SIGNATURE,
    }
    for w in widgets:
        hint = type_map.get(w.field_type_string, FieldType.TEXT)
        req = RequiredStatus.REQUIRED if w.is_required else None
        if req is None:
            req, _ = detect_required_indicator(w.field_label)
        val = w.field_value
        if hint == FieldType.CHECKBOX:
            lower = val.lower()
            if lower in {"yes", "on", "true", "1", "checked"}:
                val = "Checked"
            elif lower in {"", "off", "no", "false", "0", "unchecked"}:
                val = "Unchecked"
        candidates.append(
            RawFieldCandidate(
                original_label=w.field_label,
                extracted_text=val,
                confidence=0.98,
                page_number=w.page_number,
                source=ExtractionSource.PDF_WIDGET,
                bbox=w.bbox,
                explicit_required=req,
                hint_type=hint,
            )
        )
    return candidates


def _extract_checkbox_from_text(
    text: str,
    confidence: float,
    page_number: int,
    source: ExtractionSource,
    bbox: Optional[BoundingBox],
) -> Optional[RawFieldCandidate]:
    match = CHECKBOX_INLINE_RE.match(text)
    if not match:
        return None
    box_tok = (match.group("box") or "").strip()
    uni_tok = (match.group("uni") or "").strip()
    label = match.group("rest").strip()
    if not label:
        return None

    checked = False
    if box_tok:
        checked = any(ch in box_tok for ch in ("x", "X", "✓", "✔"))
    elif uni_tok:
        checked = uni_tok in {"☑", "☒", "✓", "✔"}

    req, conflict = detect_required_indicator(label)
    flags = ("conflicting_required_indicators",) if conflict else ()
    return RawFieldCandidate(
        original_label=label,
        extracted_text="Checked" if checked else "Unchecked",
        confidence=confidence,
        page_number=page_number,
        source=source,
        bbox=bbox,
        explicit_required=req,
        hint_type=FieldType.CHECKBOX,
        extra_flags=flags,
    )


def _match_visual_checkboxes(
    visual_checkboxes: list[CheckboxCandidate],
    spans: list[TextSpan],
) -> tuple[list[RawFieldCandidate], set[int]]:
    """Pair OpenCV-detected visual checkboxes with their adjacent text label spans."""
    candidates: list[RawFieldCandidate] = []
    consumed_span_indices: set[int] = set()

    for cb in visual_checkboxes:
        if cb.bbox is None:
            continue
        cb_cy = (cb.bbox.y1 + cb.bbox.y2) / 2.0
        cb_h = max(12.0, cb.bbox.y2 - cb.bbox.y1)
        best_idx: Optional[int] = None
        best_dist = float("inf")

        for idx, sp in enumerate(spans):
            if idx in consumed_span_indices:
                continue
            sp_cy = (sp.bbox.y1 + sp.bbox.y2) / 2.0
            if abs(sp_cy - cb_cy) > max(cb_h * 1.1, 24.0):
                continue
            # Prefer label immediately to the right of the checkbox
            dx = sp.bbox.x1 - cb.bbox.x2
            if -10.0 <= dx <= 180.0 and dx < best_dist:
                best_dist = dx
                best_idx = idx

        if best_idx is None:
            continue

        sp = spans[best_idx]
        label = sp.text.strip()
        if not label or _is_non_field_line(label):
            continue
        # Skip if the span itself already starts with a text checkbox symbol (avoid double count)
        if CHECKBOX_INLINE_RE.match(label):
            continue

        consumed_span_indices.add(best_idx)
        req, conflict = detect_required_indicator(label)
        flags: list[str] = []
        if conflict:
            flags.append("conflicting_required_indicators")

        if cb.checked is True:
            val = "Checked"
        elif cb.checked is False:
            val = "Unchecked"
        else:
            val = ""
            flags.append("ambiguous_checkbox_state")

        combined_conf = round(min(cb.confidence, sp.confidence), 4)
        candidates.append(
            RawFieldCandidate(
                original_label=label,
                extracted_text=val,
                confidence=combined_conf,
                page_number=cb.page_number,
                source=ExtractionSource.OCR,
                bbox=_merge_bbox([cb.bbox, sp.bbox]),
                explicit_required=req,
                hint_type=FieldType.CHECKBOX,
                is_ambiguous_layout=(cb.checked is None),
                extra_flags=tuple(flags),
            )
        )

    return candidates, consumed_span_indices


def _parse_row_into_candidates(row: list[TextSpan]) -> list[RawFieldCandidate]:
    """Parse one visual horizontal row of TextSpans into one or more field candidates."""
    if not row:
        return []

    page_num = row[0].page_number
    source = row[0].source

    # 1. Check if individual spans on this row are inline checkboxes (e.g. "[x] Full-time   [ ] Part-time")
    checkbox_hits: list[RawFieldCandidate] = []
    remaining_spans: list[TextSpan] = []
    for sp in row:
        cb = _extract_checkbox_from_text(sp.text, sp.confidence, page_num, sp.source, sp.bbox)
        if cb is not None:
            checkbox_hits.append(cb)
        else:
            remaining_spans.append(sp)

    if checkbox_hits and not remaining_spans:
        return checkbox_hits

    # 2. If a single row has multiple "Label: Value" spans separated horizontally (2-column form),
    # parse each independently when each span contains ":"
    colon_spans = [sp for sp in remaining_spans if ":" in sp.text and not _is_non_field_line(sp.text)]
    if len(colon_spans) >= 2 and len(colon_spans) == len(remaining_spans):
        results = list(checkbox_hits)
        for sp in colon_spans:
            cand = _split_colon_label_value(sp.text, sp.confidence, page_num, sp.source, sp.bbox)
            if cand:
                results.append(cand)
        return results

    # 3. Two-span or multi-span row where the left span ends with ":" or "?" and right span(s) hold the value
    if len(remaining_spans) >= 2:
        first = remaining_spans[0]
        first_txt = first.text.strip()
        if (first_txt.endswith(":") or first_txt.endswith("?")) and not _is_non_field_line(first_txt):
            label = first_txt.rstrip(":").strip()
            value_spans = remaining_spans[1:]
            raw_val = " ".join(s.text.strip() for s in value_spans).strip()
            val = clean_extracted_value(raw_val)
            avg_conf = round(
                sum(s.confidence for s in remaining_spans) / len(remaining_spans), 4
            )
            req, conflict = detect_required_indicator(label)
            flags = ("conflicting_required_indicators",) if conflict else ()
            return checkbox_hits + [
                RawFieldCandidate(
                    original_label=label,
                    extracted_text=val,
                    confidence=avg_conf,
                    page_number=page_num,
                    source=source,
                    bbox=_merge_bbox([s.bbox for s in remaining_spans]),
                    explicit_required=req,
                    extra_flags=flags,
                )
            ]

    # 4. Combine remaining spans on the row and analyze as a single logical line
    combined_text = " ".join(s.text.strip() for s in remaining_spans).strip()
    if not combined_text or _is_non_field_line(combined_text):
        return checkbox_hits

    avg_conf = round(sum(s.confidence for s in remaining_spans) / len(remaining_spans), 4)
    merged_box = _merge_bbox([s.bbox for s in remaining_spans])

    # Check inline checkbox on combined line
    cb = _extract_checkbox_from_text(combined_text, avg_conf, page_num, source, merged_box)
    if cb is not None:
        return checkbox_hits + [cb]

    # Split multi-field lines (e.g. "c) S.B A/C No d) IFSC Code" or "8. a) Caste (SC/ST/OBC) b) Sub-Caste:")
    segments = [seg.strip() for seg in INLINE_MULTI_FIELD_SPLIT_RE.split(combined_text) if seg.strip()]
    if len(segments) >= 2:
        multi_results: list[RawFieldCandidate] = list(checkbox_hits)
        for seg in segments:
            seg = LABEL_NOISE_RE.sub("", seg).strip()
            if not seg:
                continue
            if ":" in seg:
                cand = _split_colon_label_value(seg, avg_conf, page_num, source, merged_box)
                if cand:
                    multi_results.append(cand)
                    continue
            seg_clean = re.sub(r"\s*\((?:sc/st/obc|if any|mentioning[^)]*)\)\s*", " ", seg, flags=re.I).strip(" :")
            if seg_clean and len(seg_clean) >= 3 and not _is_non_field_line(seg_clean):
                req, conflict = detect_required_indicator(seg_clean)
                flags = ("conflicting_required_indicators",) if conflict else ()
                multi_results.append(
                    RawFieldCandidate(
                        original_label=seg_clean,
                        extracted_text="",
                        confidence=avg_conf,
                        page_number=page_num,
                        source=source,
                        bbox=merged_box,
                        explicit_required=req,
                        extra_flags=flags,
                    )
                )
        if multi_results:
            return multi_results

    # Check "Label: Value" pattern
    if ":" in combined_text:
        cand = _split_colon_label_value(combined_text, avg_conf, page_num, source, merged_box)
        if cand is not None:
            return checkbox_hits + [cand]

    # Check question pattern: "Do you require visa sponsorship? Yes" or blank question
    if "?" in combined_text:
        q_idx = combined_text.index("?")
        question = combined_text[: q_idx + 1].strip()
        answer = clean_extracted_value(combined_text[q_idx + 1 :])
        if len(question) >= 6:
            req, conflict = detect_required_indicator(question)
            flags = ("conflicting_required_indicators",) if conflict else ()
            return checkbox_hits + [
                RawFieldCandidate(
                    original_label=question,
                    extracted_text=answer,
                    confidence=avg_conf,
                    page_number=page_num,
                    source=source,
                    bbox=merged_box,
                    explicit_required=req,
                    extra_flags=flags,
                )
            ]

    # Check underline blank field without colon: "Applicant Signature ____________"
    underline_match = re.match(r"^(.+?)\s+([_\-\.]{4,})\s*$", combined_text)
    if underline_match:
        label = underline_match.group(1).strip()
        if not _is_non_field_line(label) and len(label) <= 80:
            req, conflict = detect_required_indicator(label)
            flags = ("conflicting_required_indicators",) if conflict else ()
            return checkbox_hits + [
                RawFieldCandidate(
                    original_label=label,
                    extracted_text="",
                    confidence=avg_conf,
                    page_number=page_num,
                    source=source,
                    bbox=merged_box,
                    explicit_required=req,
                    extra_flags=flags,
                )
            ]

    # Check explicit required/optional standalone label (e.g. "Date of Birth *" with blank box next/below)
    req, conflict = detect_required_indicator(combined_text)
    if req is not None and len(combined_text) <= 70:
        flags = ("conflicting_required_indicators",) if conflict else ()
        return checkbox_hits + [
            RawFieldCandidate(
                original_label=combined_text,
                extracted_text="",
                confidence=avg_conf,
                page_number=page_num,
                source=source,
                bbox=merged_box,
                explicit_required=req,
                extra_flags=flags,
            )
        ]

    return checkbox_hits


def _split_colon_label_value(
    text: str,
    confidence: float,
    page_number: int,
    source: ExtractionSource,
    bbox: Optional[BoundingBox],
) -> Optional[RawFieldCandidate]:
    """Split 'Label: Value' safely, avoiding false splits on timestamps or URLs."""
    # Avoid splitting URLs like https://...
    if re.match(r"^https?://", text.strip(), re.IGNORECASE):
        return None
    idx = text.find(":")
    if idx <= 0:
        return None
    label = LABEL_NOISE_RE.sub("", text[:idx]).strip()
    raw_val = text[idx + 1 :].strip()

    if not label or len(label) > 95 or _is_non_field_line(label):
        return None
    # Guard against splitting a time like "10:30 AM"
    if re.fullmatch(r"\d{1,2}", label):
        return None

    val = clean_extracted_value(raw_val)
    req, conflict = detect_required_indicator(label)
    flags = ("conflicting_required_indicators",) if conflict else ()
    return RawFieldCandidate(
        original_label=label,
        extracted_text=val,
        confidence=confidence,
        page_number=page_number,
        source=source,
        bbox=bbox,
        explicit_required=req,
        extra_flags=flags,
    )


# Known semantic form field label keywords (used for stacked / boxed government & enterprise forms without colons)
KNOWN_FIELD_LABEL_RE = re.compile(
    r"\b("
    r"name|surname|date\s+of\s+birth|dob|birth\s*date|date\s+of\s+entry|effective\s+date|date|"
    r"email|e-mail|phone|telephone|mobile|address|city|state|zip|postal|country|"
    r"service\s+number|social\s+security|ssn|passport|student\s+id|employee\s+id|account\s+no|id\s+number|"
    r"pay\s+grade|rank|grade|rate|department|branch|organization|employer|title|occupation|"
    r"character\s+of\s+service|type\s+of\s+separation|reason\s+and\s+authority|reenlistment\s+code|"
    r"home\s+of\s+record|place\s+of\s+entry|last\s+duty|decorations|medals|awards|education|training|"
    r"signature|signed|initials|citizenship|nationality|marital\s+status|gender|sex|age|gpa|salary|income|amount"
    r")\b",
    re.IGNORECASE,
)

# Numbered boxed form label pattern (e.g. "1. LAST NAME", "12a. DATE OF ENTRY", "3) PHONE")
NUMBERED_LABEL_RE = re.compile(r"^\s*\d{1,2}[a-zA-Z]?[\.\)]\s+([A-Za-z][A-Za-z0-9\s/\-&,'()]{2,65})\s*$")


def _extract_stacked_boxed_fields(
    spans: list[TextSpan],
    already_extracted_labels: set[str],
    page_number: int,
) -> list[RawFieldCandidate]:
    """Extract label-above-value fields from boxed/grid forms (e.g., government & tax forms without colons)."""
    if len(spans) < 2:
        return []

    ordered = sorted(spans, key=lambda s: (s.bbox.y1, s.bbox.x1))
    label_indices: set[int] = set()
    for idx, sp in enumerate(ordered):
        txt = sp.text.strip()
        if len(txt) < 3 or len(txt) > 75:
            continue
        if ":" in txt or "?" in txt:
            continue
        if SECTION_HEADER_RE.match(txt):
            continue
        lower = txt.lower()
        if any(lower.startswith(p) for p in INSTRUCTION_PREFIXES):
            continue
        if NUMBERED_LABEL_RE.match(txt) or (KNOWN_FIELD_LABEL_RE.search(txt) and len(txt.split()) <= 8):
            label_indices.add(idx)

    candidates: list[RawFieldCandidate] = []
    consumed_values: set[int] = set()

    for idx in sorted(label_indices):
        lbl_sp = ordered[idx]
        lbl_text = lbl_sp.text.strip()
        norm_key = re.sub(r"\s+", " ", lbl_text.lower())
        if norm_key in already_extracted_labels:
            continue

        lbl_h = max(10.0, lbl_sp.bbox.y2 - lbl_sp.bbox.y1)
        lbl_w = max(20.0, lbl_sp.bbox.x2 - lbl_sp.bbox.x1)

        # Look for a value span directly below this label with overlapping horizontal band
        best_val_idx: Optional[int] = None
        best_dy = float("inf")
        for j, cand_sp in enumerate(ordered):
            if j == idx or j in label_indices or j in consumed_values:
                continue
            dy = cand_sp.bbox.y1 - lbl_sp.bbox.y2
            if dy < -4.0 or dy > max(lbl_h * 3.0, 52.0):
                continue
            # Check horizontal overlap or close left alignment
            overlap_x = min(lbl_sp.bbox.x2, cand_sp.bbox.x2) - max(lbl_sp.bbox.x1, cand_sp.bbox.x1)
            left_close = abs(cand_sp.bbox.x1 - lbl_sp.bbox.x1) <= max(lbl_w * 0.6, 45.0)
            if overlap_x > -12.0 or left_close:
                if dy < best_dy:
                    best_dy = dy
                    best_val_idx = j

        req, conflict = detect_required_indicator(lbl_text)
        flags = ("conflicting_required_indicators",) if conflict else ()

        if best_val_idx is not None:
            val_sp = ordered[best_val_idx]
            consumed_values.add(best_val_idx)
            val_clean = clean_extracted_value(val_sp.text)
            conf = round((lbl_sp.confidence + val_sp.confidence) / 2.0, 4)
            bbox = _merge_bbox([lbl_sp.bbox, val_sp.bbox])
        else:
            val_clean = ""
            conf = round(lbl_sp.confidence, 4)
            bbox = lbl_sp.bbox

        candidates.append(
            RawFieldCandidate(
                original_label=lbl_text,
                extracted_text=val_clean,
                confidence=conf,
                page_number=page_number,
                source=lbl_sp.source,
                bbox=bbox,
                explicit_required=req,
                extra_flags=flags,
            )
        )

    return candidates


def _extract_table_kv_fields(
    spans: list[TextSpan],
    tables: list[Any],
    page_number: int,
) -> tuple[list[RawFieldCandidate], set[int]]:
    """Extract structured 2-column Key | Value rows from OpenCV-detected table grids."""
    candidates: list[RawFieldCandidate] = []
    consumed: set[int] = set()
    if not tables:
        return candidates, consumed

    for tbl in tables:
        tb = tbl.bbox
        in_table_indices = [
            i
            for i, sp in enumerate(spans)
            if i not in consumed
            and sp.bbox.x1 >= tb.x1 - 15
            and sp.bbox.x2 <= tb.x2 + 15
            and sp.bbox.y1 >= tb.y1 - 15
            and sp.bbox.y2 <= tb.y2 + 15
        ]
        if len(in_table_indices) < 2:
            continue

        # Group spans inside this table into visual rows
        in_table_spans = [(i, spans[i]) for i in in_table_indices]
        in_table_spans.sort(key=lambda pair: (pair[1].bbox.y1, pair[1].bbox.x1))

        rows: list[list[tuple[int, TextSpan]]] = []
        for idx, sp in in_table_spans:
            cy = (sp.bbox.y1 + sp.bbox.y2) / 2.0
            placed = False
            for r in reversed(rows[-3:]):
                rcy = sum((x[1].bbox.y1 + x[1].bbox.y2) / 2.0 for x in r) / len(r)
                rh = max(10.0, max(x[1].bbox.y2 - x[1].bbox.y1 for x in r))
                if abs(cy - rcy) <= rh * 0.75:
                    r.append((idx, sp))
                    placed = True
                    break
            if not placed:
                rows.append([(idx, sp)])

        mid_x = (tb.x1 + tb.x2) / 2.0
        for r in rows:
            r.sort(key=lambda pair: pair[1].bbox.x1)
            if len(r) < 2:
                continue
            # Split into left cell(s) (label) and right cell(s) (value)
            left = [pair for pair in r if (pair[1].bbox.x1 + pair[1].bbox.x2) / 2.0 < mid_x]
            right = [pair for pair in r if (pair[1].bbox.x1 + pair[1].bbox.x2) / 2.0 >= mid_x]
            if not left or not right:
                left = [r[0]]
                right = r[1:]

            label_text = " ".join(p[1].text.strip() for p in left).rstrip(":").strip()
            val_text = clean_extracted_value(" ".join(p[1].text.strip() for p in right))
            if not label_text or _is_non_field_line(label_text):
                continue
            # Skip table header rows like "Field | Value" or "Subject | Marks"
            if label_text.lower() in {"field", "label", "parameter", "item", "particulars", "subject", "description"} and val_text.lower() in {"value", "details", "marks", "score", "grade", "status"}:
                for p in r:
                    consumed.add(p[0])
                continue

            for p in r:
                consumed.add(p[0])
            avg_conf = round(sum(p[1].confidence for p in r) / len(r), 4)
            req, conflict = detect_required_indicator(label_text)
            flags = ("conflicting_required_indicators",) if conflict else ()
            candidates.append(
                RawFieldCandidate(
                    original_label=label_text,
                    extracted_text=val_text,
                    confidence=avg_conf,
                    page_number=page_number,
                    source=r[0][1].source,
                    bbox=_merge_bbox([p[1].bbox for p in r]),
                    explicit_required=req,
                    extra_flags=flags,
                )
            )

    return candidates, consumed


def extract_fields_from_page(
    spans: list[TextSpan],
    page_number: int,
    widgets: Optional[list[PdfWidgetField]] = None,
    visual_checkboxes: Optional[list[CheckboxCandidate]] = None,
    tables: Optional[list[Any]] = None,
) -> list[ExtractedField]:
    """Extract structured form field candidates from a single page's spans, widgets, checkboxes, and tables."""
    raw_candidates: list[RawFieldCandidate] = []

    # 1. Native PDF AcroForm widgets (highest structural fidelity)
    if widgets:
        raw_candidates.extend(_extract_from_widgets(widgets))

    # 2. Visual OpenCV checkboxes paired with nearby OCR text labels
    consumed_indices: set[int] = set()
    if visual_checkboxes:
        cb_candidates, consumed_indices = _match_visual_checkboxes(visual_checkboxes, spans)
        raw_candidates.extend(cb_candidates)

    # 3. Structured 2-column table extraction when OpenCV detects a table grid
    if tables:
        tbl_candidates, tbl_consumed = _extract_table_kv_fields(spans, tables, page_number)
        raw_candidates.extend(tbl_candidates)
        consumed_indices |= tbl_consumed

    # 4. Remaining text spans grouped into visual rows (colon, question, inline checkbox, underline)
    remaining_spans = [sp for i, sp in enumerate(spans) if i not in consumed_indices]
    rows = _group_spans_into_rows(remaining_spans)
    unmatched_row_spans: list[TextSpan] = []
    for row in rows:
        row_cands = _parse_row_into_candidates(row)
        if row_cands:
            raw_candidates.extend(row_cands)
        else:
            unmatched_row_spans.extend(row)

    # 5. Fallback for boxed / grid / stacked forms (e.g. government forms without colons)
    if unmatched_row_spans and len(raw_candidates) < 3:
        already = {re.sub(r"\s+", " ", c.original_label.strip().lower()) for c in raw_candidates}
        stacked = _extract_stacked_boxed_fields(unmatched_row_spans, already, page_number)
        raw_candidates.extend(stacked)

    # Deduplicate by normalized label + page while preserving order
    fields: list[ExtractedField] = []
    used_names: dict[str, int] = {}
    seen_labels: set[str] = set()

    for cand in raw_candidates:
        label_key = re.sub(r"\s+", " ", cand.original_label.strip().lower())
        if label_key in seen_labels and cand.source != ExtractionSource.PDF_WIDGET:
            continue
        seen_labels.add(label_key)

        base_name = slugify_field_name(cand.original_label)
        count = used_names.get(base_name, 0) + 1
        used_names[base_name] = count
        field_name = base_name if count == 1 else f"{base_name}_{count}"

        flags = list(cand.extra_flags)
        if cand.is_ambiguous_layout:
            flags.append("ambiguous_layout")

        fields.append(
            ExtractedField(
                field_id=f"fld_{uuid.uuid4().hex[:10]}",
                field_name=field_name,
                original_label=cand.original_label,
                field_type=cand.hint_type or FieldType.UNKNOWN,
                required_status=cand.explicit_required or RequiredStatus.UNCERTAIN,
                extracted_text=cand.extracted_text,
                confidence_score=round(max(0.0, min(1.0, cand.confidence)), 4),
                page_number=page_number,
                review_status=ReviewStatus.NEEDS_REVIEW,
                source=cand.source,
                bbox=cand.bbox,
                flags=flags,
            )
        )

    logger.info("Extracted %d field candidates on page %d", len(fields), page_number)
    return fields
