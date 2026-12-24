"""Original-document-preserving PDF form filler with layout-aware placement and overflow validation.

Preserves the exact original uploaded form:
- Exact page count and ordering (zero extra pages appended)
- Exact page dimensions, logos, borders, tables, headings, and instructions
- Fills native AcroForm widgets when present
- Dynamically computes safe write-in rectangles for inline, 2-column, table, boxed, and scanned forms
- Auto-fits font size and reports any unplaced or overflowing fields honestly (never silently redesigns the form)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pymupdf as fitz

from formpilot.config import settings
from formpilot.models import ApplicationRecord
from formpilot.schemas import DocumentResult, ExtractedField, ExtractionSource, FieldType

logger = logging.getLogger(__name__)


@dataclass
class FillPlacementReport:
    """Audit report describing how safely and completely the original form was filled."""

    original_preserved: bool
    source_file: str
    original_page_count: int
    output_page_count: int
    page_dimensions_preserved: bool
    placed_count: int = 0
    widget_count: int = 0
    unchanged_count: int = 0
    unplaced_fields: list[dict[str, Any]] = field(default_factory=list)
    overflow_warnings: list[dict[str, Any]] = field(default_factory=list)
    limitation_message: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_preserved": self.original_preserved,
            "source_file": self.source_file,
            "original_page_count": self.original_page_count,
            "output_page_count": self.output_page_count,
            "page_dimensions_preserved": self.page_dimensions_preserved,
            "placed_count": self.placed_count,
            "widget_count": self.widget_count,
            "unchanged_count": self.unchanged_count,
            "unplaced_fields": self.unplaced_fields,
            "overflow_warnings": self.overflow_warnings,
            "limitation_message": self.limitation_message,
        }


def find_original_form_path(record: ApplicationRecord) -> Optional[Path]:
    """Locate the exact original uploaded PDF or image file for an application."""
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


def _get_page_scale(
    page: fitz.Page,
    doc_result: DocumentResult,
    page_num: int,
) -> tuple[float, float]:
    """Compute (sx, sy) from OCR processed-image pixels to PDF page points."""
    pw, ph = page.rect.width, page.rect.height
    p_info = next((p for p in doc_result.pages if p.page_number == page_num), None)
    if p_info and p_info.preprocessing:
        proc_w = p_info.preprocessing.processed_width or p_info.preprocessing.original_width
        proc_h = p_info.preprocessing.processed_height or p_info.preprocessing.original_height
        if proc_w > 0 and proc_h > 0 and (abs(proc_w - pw) > 8 or abs(proc_h - ph) > 8):
            return pw / float(proc_w), ph / float(proc_h)
    return 1.0, 1.0


def _field_bbox_in_pdf_points(
    fld: ExtractedField,
    page: fitz.Page,
    sx: float,
    sy: float,
) -> Optional[tuple[float, float, float, float]]:
    """Return (x1, y1, x2, y2) in PDF page point coordinates."""
    if fld.bbox is None:
        return None
    pw, ph = page.rect.width, page.rect.height
    use_scale = (
        fld.source == ExtractionSource.OCR
        or fld.bbox.x2 > pw + 5
        or fld.bbox.y2 > ph + 5
    )
    fx = sx if use_scale else 1.0
    fy = sy if use_scale else 1.0
    return (
        fld.bbox.x1 * fx,
        fld.bbox.y1 * fy,
        fld.bbox.x2 * fx,
        fld.bbox.y2 * fy,
    )


def _find_next_field_x_on_row(
    current_field: ExtractedField,
    current_rect: tuple[float, float, float, float],
    all_page_rects: list[tuple[ExtractedField, tuple[float, float, float, float]]],
) -> Optional[float]:
    """Find the left edge of the nearest field to the right on the same horizontal row (for 2-col forms)."""
    cx1, cy1, _, cy2 = current_rect
    ch = max(12.0, cy2 - cy1)
    c_mid_y = (cy1 + cy2) / 2.0
    best_x: Optional[float] = None
    for other_fld, (ox1, oy1, _, oy2) in all_page_rects:
        if other_fld.field_id == current_field.field_id:
            continue
        o_mid_y = (oy1 + oy2) / 2.0
        if abs(o_mid_y - c_mid_y) <= max(14.0, ch * 0.9) and ox1 > cx1 + 40.0:
            if best_x is None or ox1 < best_x:
                best_x = ox1
    return best_x


def _fit_and_insert_text(
    page: fitz.Page,
    rect: fitz.Rect,
    text: str,
    ink_color: tuple[float, float, float],
    cover_existing: bool,
    page_height: float,
) -> bool:
    """Insert text into rect with automatic font-size fitting; returns True if it fit without overflow."""
    candidate_sizes = [10.0, 9.0, 8.2, 7.4] if len(text) <= 45 else [9.0, 8.2, 7.4, 6.8]

    # Measure fit without drawing first using insert_textbox on a copy? PyMuPDF's insert_textbox
    # returns remaining height >= 0 when text fits, or < 0 when it overflows (and draws nothing when rc < 0).
    for fs in candidate_sizes:
        if cover_existing:
            page.draw_rect(rect, color=None, fill=(1, 1, 1), overlay=True)
        rc = page.insert_textbox(
            rect,
            text,
            fontsize=fs,
            fontname="hebo",
            color=ink_color,
            align=fitz.TEXT_ALIGN_LEFT,
            overlay=True,
        )
        if rc >= 0:
            return True

    # Try expanding vertically by 1 line (e.g. long residential address) if there is space
    expanded = fitz.Rect(rect.x0, rect.y0, rect.x1, min(page_height - 8.0, rect.y1 + 16.0))
    if cover_existing:
        page.draw_rect(expanded, color=None, fill=(1, 1, 1), overlay=True)
    rc = page.insert_textbox(
        expanded,
        text,
        fontsize=7.2,
        fontname="hebo",
        color=ink_color,
        align=fitz.TEXT_ALIGN_LEFT,
        overlay=True,
    )
    if rc >= 0:
        return True

    # Final fallback: single-line clipped insert so text is still visible, and flag overflow warning
    page.insert_text(
        (rect.x0 + 1, min(page_height - 10.0, rect.y0 + 9.0)),
        text[:72],
        fontsize=7.0,
        fontname="hebo",
        color=ink_color,
        overlay=True,
    )
    return False


def fill_original_form_pdf(
    record: ApplicationRecord,
) -> tuple[Optional[bytes], FillPlacementReport]:
    """Fill the exact original uploaded PDF or image form while preserving its layout, size, and page count.

    Returns (pdf_bytes_or_none, FillPlacementReport).
    Never silently replaces the original form with a redesigned template.
    """
    doc_result = DocumentResult.model_validate_json(record.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(record.answers_json or "{}")
    source_path = find_original_form_path(record)

    if source_path is None:
        return None, FillPlacementReport(
            original_preserved=False,
            source_file=record.filename,
            original_page_count=len(doc_result.pages),
            output_page_count=0,
            page_dimensions_preserved=False,
            limitation_message=(
                "The original uploaded file is no longer available on disk, so FormPilot cannot fill it in place. "
                "You can download the Completed Application Summary PDF instead."
            ),
        )

    ext = source_path.suffix.lower()
    pdf: Optional[fitz.Document] = None
    orig_dims: list[tuple[float, float]] = []

    try:
        if ext == ".pdf":
            pdf = fitz.open(str(source_path))
            orig_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in pdf]
        elif ext in (".png", ".jpg", ".jpeg"):
            pdf = fitz.open()
            with fitz.open(str(source_path)) as img_doc:
                img_rect = img_doc[0].rect
                # Preserve exact aspect ratio of scanned form image on a standard 595pt-wide page
                scale = 595.0 / max(1.0, img_rect.width)
                page = pdf.new_page(width=595.0, height=round(img_rect.height * scale, 2))
                page.insert_image(page.rect, filename=str(source_path))
                orig_dims = [(round(page.rect.width, 1), round(page.rect.height, 1))]
        else:
            return None, FillPlacementReport(
                original_preserved=False,
                source_file=record.filename,
                original_page_count=len(doc_result.pages),
                output_page_count=0,
                page_dimensions_preserved=False,
                limitation_message=f"Unsupported source format '{ext}' for in-place original form filling.",
            )
    except Exception as exc:
        logger.warning("Could not open original form %s: %s", source_path, exc)
        if pdf is not None:
            pdf.close()
        return None, FillPlacementReport(
            original_preserved=False,
            source_file=record.filename,
            original_page_count=len(doc_result.pages),
            output_page_count=0,
            page_dimensions_preserved=False,
            limitation_message=f"Could not open the original form for filling ({exc}). Use the Summary PDF alternative.",
        )

    orig_page_count = len(pdf)
    report = FillPlacementReport(
        original_preserved=True,
        source_file=record.filename,
        original_page_count=orig_page_count,
        output_page_count=orig_page_count,
        page_dimensions_preserved=True,
    )

    fields_by_page: dict[int, list[ExtractedField]] = {}
    for fld in doc_result.fields:
        fields_by_page.setdefault(fld.page_number, []).append(fld)

    ink_color = (0.04, 0.14, 0.44)  # Crisp official dark blue ink

    for page_idx in range(len(pdf)):
        page_num = page_idx + 1
        page = pdf[page_idx]
        page_fields = fields_by_page.get(page_num, [])
        if not page_fields:
            continue

        pw, ph = page.rect.width, page.rect.height
        sx, sy = _get_page_scale(page, doc_result, page_num)

        # Precompute PDF-point rects for every field on this page (for multi-column boundary checks)
        page_rects: list[tuple[ExtractedField, tuple[float, float, float, float]]] = []
        for fld in page_fields:
            rect_tuple = _field_bbox_in_pdf_points(fld, page, sx, sy)
            if rect_tuple is not None:
                page_rects.append((fld, rect_tuple))

        # 1. Fill native PDF AcroForm widgets first (preserves interactive PDF form structure!)
        filled_widget_ids: set[str] = set()
        widgets = list(page.widgets() or [])
        if widgets:
            for fld in page_fields:
                ans = answers_map.get(fld.field_id, {})
                val = str(ans.get("value", fld.extracted_text)).strip()
                if not val:
                    continue
                lbl_norm = re.sub(r"[^a-z0-9]+", "", fld.original_label.lower())
                fld_rect = _field_bbox_in_pdf_points(fld, page, sx, sy)
                matched_widget = None
                for w in widgets:
                    w_name = re.sub(r"[^a-z0-9]+", "", (w.field_label or w.field_name or "").lower())
                    if w_name and (w_name == lbl_norm or lbl_norm in w_name or w_name in lbl_norm):
                        matched_widget = w
                        break
                    if fld_rect is not None and w.rect is not None:
                        if abs(w.rect.y0 - fld_rect[1]) <= 12 and abs(w.rect.x0 - fld_rect[0]) <= 20:
                            matched_widget = w
                            break
                if matched_widget is not None:
                    try:
                        if fld.field_type == FieldType.CHECKBOX:
                            matched_widget.field_value = val.lower() in ("checked", "true", "yes")
                        else:
                            matched_widget.field_value = val
                        matched_widget.update()
                        filled_widget_ids.add(fld.field_id)
                        report.widget_count += 1
                        report.placed_count += 1
                    except Exception as exc:
                        logger.debug("Widget update skipped for %s: %s", fld.field_id, exc)

        # 2. Layout-aware spatial placement for all non-widget fields
        for fld in page_fields:
            if fld.field_id in filled_widget_ids:
                continue
            ans = answers_map.get(fld.field_id, {})
            val = str(ans.get("value", fld.extracted_text)).strip()
            if not val:
                continue

            rect_tuple = _field_bbox_in_pdf_points(fld, page, sx, sy)
            if rect_tuple is None:
                # Never guess a random coordinate if the field has no detected location
                report.unplaced_fields.append(
                    {
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": page_num,
                        "reason": "No field coordinates detected on the original page (manual or unlocated field).",
                    }
                )
                continue

            bx1, by1, bx2, by2 = rect_tuple
            bh = max(12.0, by2 - by1)

            # Checkboxes: draw crisp X inside checkbox box
            if fld.field_type == FieldType.CHECKBOX:
                is_checked = val.lower() in ("checked", "true", "yes")
                if is_checked and fld.extracted_text.strip().lower() not in ("checked", "true", "yes"):
                    mark_x = max(4.0, bx1 + 2.0)
                    mark_y = min(ph - 6.0, by2 - 2.0)
                    page.insert_text((mark_x, mark_y), "X", fontsize=10, fontname="hebo", color=ink_color, overlay=True)
                    report.placed_count += 1
                else:
                    report.unchanged_count += 1
                continue

            orig_ext = (fld.extracted_text or "").strip()
            if orig_ext and val == orig_ext:
                # Already cleanly printed on the original form — preserve as-is without double-drawing
                report.unchanged_count += 1
                continue

            # Determine exact write-in x1 (right edge of label text)
            clean_lbl = fld.original_label.strip()
            write_x1: Optional[float] = None
            for query in (f"{clean_lbl}:", clean_lbl):
                if not query:
                    continue
                try:
                    hits = page.search_for(query)
                except Exception:
                    hits = []
                row_hits = [r for r in hits if abs(r.y0 - by1) <= max(14.0, bh * 1.2)]
                if row_hits:
                    best_hit = min(row_hits, key=lambda r: abs(r.x0 - bx1))
                    write_x1 = best_hit.x1 + 6.0
                    break

            if write_x1 is None:
                est_label_w = min(len(clean_lbl) * 5.6 + 14.0, (pw - bx1) * 0.48)
                write_x1 = bx1 + est_label_w

            # Respect adjacent field on the same horizontal row (multi-column / table layouts)
            next_x = _find_next_field_x_on_row(fld, rect_tuple, page_rects)
            max_right = (next_x - 8.0) if next_x is not None else (pw - 28.0)
            write_x2 = min(pw - 28.0, max_right)

            if write_x2 - write_x1 < 70.0:
                # Stacked / boxed field layout: write cleanly right below the label inside the column width
                write_x1 = max(24.0, bx1)
                write_x2 = max(write_x1 + 95.0, min(pw - 24.0, max_right))
                write_y1 = min(ph - 22.0, by2 + 1.5)
                write_y2 = min(ph - 6.0, write_y1 + max(16.0, bh + 4.0))
            else:
                write_y1 = max(4.0, by1 - 2.5)
                write_y2 = min(ph - 6.0, by2 + 3.5)

            target_rect = fitz.Rect(write_x1, write_y1, write_x2, write_y2)
            fit_ok = _fit_and_insert_text(
                page=page,
                rect=target_rect,
                text=val,
                ink_color=ink_color,
                cover_existing=bool(orig_ext),
                page_height=ph,
            )
            if not fit_ok:
                report.overflow_warnings.append(
                    {
                        "field_id": fld.field_id,
                        "label": fld.original_label,
                        "page_number": page_num,
                        "reason": "Answer text was long for the original form's field box; scaled to minimum font size.",
                    }
                )
            report.placed_count += 1

    # Final integrity validation: confirm exact page count & page dimensions were preserved
    out_dims = [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in pdf]
    report.output_page_count = len(pdf)
    report.page_dimensions_preserved = (orig_dims == out_dims)

    pdf_bytes = pdf.tobytes(deflate=True)
    pdf.close()
    return pdf_bytes, report
