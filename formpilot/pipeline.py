"""End-to-end document understanding pipeline orchestrator for FormPilot Phase 1."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Optional

from formpilot.ai_interpretation import interpret_fields
from formpilot.config import settings
from formpilot.field_extraction import extract_fields_from_page
from formpilot.ocr_engine import PaddleOCREngine, ocr_engine as default_ocr_engine
from formpilot.pdf_analyzer import (
    inspect_pdf_page,
    open_pdf_document,
    render_pdf_page_to_bgr,
    save_page_preview_png,
)
from formpilot.preprocessing import (
    TableRegion,
    detect_table_regions,
    detect_visual_checkboxes,
    load_image_bgr,
    preprocess_for_ocr,
)
from formpilot.schemas import (
    DocumentResult,
    ExtractedField,
    PageAnalysis,
    PageType,
    TextSpan,
)
from formpilot.validation import compute_document_summary, validate_fields

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}


def validate_file_magic(file_path: Path) -> str:
    """Validate file signature (magic bytes) and return normalized file_type ('pdf', 'png', 'jpg')."""
    ext = file_path.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext}'. Allowed formats: PDF, JPG, JPEG, PNG."
        )
    header = file_path.read_bytes()[:12]
    if ext == ".pdf":
        if not header.startswith(b"%PDF"):
            raise ValueError("File has .pdf extension but does not have a valid PDF header.")
        return "pdf"
    if ext == ".png":
        if not header.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File has .png extension but does not have a valid PNG signature.")
        return "png"
    if ext in {".jpg", ".jpeg"}:
        if not header.startswith(b"\xff\xd8\xff"):
            raise ValueError("File has .jpg/.jpeg extension but does not have a valid JPEG signature.")
        return "jpg"
    raise ValueError(f"Unsupported file type '{ext}'.")


def _spans_to_raw_text(spans: list[TextSpan]) -> str:
    return "\n".join(sp.text for sp in spans if sp.text.strip())


def _avg_span_confidence(spans: list[TextSpan]) -> float:
    if not spans:
        return 0.0
    return round(sum(sp.confidence for sp in spans) / len(spans), 4)


def process_document(
    file_path: str | Path,
    original_filename: str | None = None,
    document_id: str | None = None,
    engine: Optional[PaddleOCREngine] = None,
    save_previews: bool = True,
) -> DocumentResult:
    """Run the full FormPilot Phase 1 pipeline on a PDF, JPG, or PNG file."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Document not found: {path}")

    file_type = validate_file_magic(path)
    doc_id = document_id or f"doc_{uuid.uuid4().hex[:12]}"
    filename = original_filename or path.name
    file_size = path.stat().st_size
    active_ocr = engine or default_ocr_engine

    pages: list[PageAnalysis] = []
    all_fields: list[ExtractedField] = []
    doc_warnings: list[str] = []

    preview_dir = settings.previews_dir / doc_id

    if file_type == "pdf":
        pdf_doc = open_pdf_document(path)
        try:
            for idx in range(pdf_doc.page_count):
                page_num = idx + 1
                pdf_page = pdf_doc[idx]
                inspection = inspect_pdf_page(pdf_page, page_num)

                preview_url: Optional[str] = None
                if save_previews:
                    preview_bgr = render_pdf_page_to_bgr(pdf_page, dpi=140)
                    preview_path = preview_dir / f"page_{page_num}.png"
                    save_page_preview_png(preview_bgr, preview_path)
                    preview_url = f"/previews/{doc_id}/page_{page_num}.png"

                if inspection.page_type == PageType.DIGITAL_TEXT:
                    page_fields = extract_fields_from_page(
                        spans=inspection.spans,
                        page_number=page_num,
                        widgets=inspection.widgets,
                    )
                    all_fields.extend(page_fields)
                    pages.append(
                        PageAnalysis(
                            page_number=page_num,
                            page_type=PageType.DIGITAL_TEXT,
                            extraction_method="pymupdf_text"
                            + ("+acroform" if inspection.widgets else ""),
                            char_count=inspection.char_count,
                            avg_confidence=_avg_span_confidence(inspection.spans)
                            if inspection.spans
                            else (0.98 if inspection.widgets else 0.0),
                            raw_text=inspection.raw_text,
                            preprocessing=None,
                            preview_url=preview_url,
                            warnings=inspection.warnings,
                        )
                    )

                elif inspection.page_type in (PageType.SCANNED_IMAGE, PageType.HYBRID):
                    rendered_bgr = render_pdf_page_to_bgr(pdf_page, dpi=settings.ocr_render_dpi)
                    enhanced_bgr, binary_inv, prep_report = preprocess_for_ocr(rendered_bgr)
                    visual_cbs = detect_visual_checkboxes(binary_inv, page_number=page_num)
                    tables = detect_table_regions(binary_inv)

                    ocr_spans = active_ocr.extract_text_spans(enhanced_bgr, page_number=page_num)
                    # For hybrid pages, combine native spans with OCR if native spans were sparse
                    if inspection.page_type == PageType.HYBRID and len(inspection.spans) >= len(ocr_spans):
                        chosen_spans = inspection.spans
                        method = "pymupdf_text+hybrid_check"
                    else:
                        chosen_spans = ocr_spans
                        method = "opencv_preprocess+paddleocr"

                    page_fields = extract_fields_from_page(
                        spans=chosen_spans,
                        page_number=page_num,
                        widgets=inspection.widgets,
                        visual_checkboxes=visual_cbs if method.endswith("paddleocr") else None,
                        tables=tables if method.endswith("paddleocr") else None,
                    )
                    all_fields.extend(page_fields)
                    raw_text = _spans_to_raw_text(chosen_spans)
                    page_warnings = list(inspection.warnings) + list(prep_report.quality_warnings)
                    pages.append(
                        PageAnalysis(
                            page_number=page_num,
                            page_type=inspection.page_type,
                            extraction_method=method,
                            char_count=len("".join(raw_text.split())),
                            avg_confidence=_avg_span_confidence(chosen_spans),
                            raw_text=raw_text,
                            preprocessing=prep_report,
                            preview_url=preview_url,
                            warnings=page_warnings,
                        )
                    )

                else:  # EMPTY page
                    pages.append(
                        PageAnalysis(
                            page_number=page_num,
                            page_type=PageType.EMPTY,
                            extraction_method="none",
                            char_count=0,
                            avg_confidence=0.0,
                            raw_text="",
                            preprocessing=None,
                            preview_url=preview_url,
                            warnings=inspection.warnings,
                        )
                    )
        finally:
            pdf_doc.close()

    else:
        # Image document (JPG / PNG)
        image_bgr = load_image_bgr(path)
        preview_url = None
        if save_previews:
            preview_path = preview_dir / "page_1.png"
            save_page_preview_png(image_bgr, preview_path)
            preview_url = f"/previews/{doc_id}/page_1.png"

        enhanced_bgr, binary_inv, prep_report = preprocess_for_ocr(image_bgr)
        visual_cbs = detect_visual_checkboxes(binary_inv, page_number=1)
        tables = detect_table_regions(binary_inv)
        ocr_spans = active_ocr.extract_text_spans(enhanced_bgr, page_number=1)

        page_fields = extract_fields_from_page(
            spans=ocr_spans,
            page_number=1,
            visual_checkboxes=visual_cbs,
            tables=tables,
        )
        all_fields.extend(page_fields)
        raw_text = _spans_to_raw_text(ocr_spans)
        pages.append(
            PageAnalysis(
                page_number=1,
                page_type=PageType.SCANNED_IMAGE,
                extraction_method="opencv_preprocess+paddleocr",
                char_count=len("".join(raw_text.split())),
                avg_confidence=_avg_span_confidence(ocr_spans),
                raw_text=raw_text,
                preprocessing=prep_report,
                preview_url=preview_url,
                warnings=list(prep_report.quality_warnings),
            )
        )

    # Semantic AI/LLM interpretation (with transparent heuristic fallback)
    full_context = "\n\n".join(p.raw_text for p in pages if p.raw_text)
    interpreted_fields, mode, ai_warnings = interpret_fields(all_fields, document_context=full_context)
    doc_warnings.extend(ai_warnings)

    # Validation & uncertainty flagging
    validated_fields = validate_fields(interpreted_fields, pages)

    if not validated_fields:
        doc_warnings.append(
            "No structured form fields were automatically detected. "
            "Inspect the raw extracted text or add fields manually."
        )

    summary = compute_document_summary(pages, validated_fields)

    result = DocumentResult(
        document_id=doc_id,
        filename=filename,
        file_type=file_type,
        file_size_bytes=file_size,
        interpretation_mode=mode,
        summary=summary,
        pages=pages,
        fields=validated_fields,
        warnings=doc_warnings,
    )
    logger.info(
        "Processed %s (%s): %d pages, %d fields (verified=%d, review=%d, flagged=%d)",
        filename,
        doc_id,
        summary.total_pages,
        summary.total_fields,
        summary.verified_count,
        summary.needs_review_count,
        summary.flagged_count,
    )
    return result
