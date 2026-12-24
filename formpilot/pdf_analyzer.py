"""PyMuPDF-based PDF inspection, digital text extraction, AcroForm reading, and rendering."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import pymupdf as fitz  # PyMuPDF
import numpy as np

from formpilot.config import settings
from formpilot.schemas import BoundingBox, ExtractionSource, PageType, TextSpan

logger = logging.getLogger(__name__)


@dataclass
class PdfWidgetField:
    """Native interactive PDF AcroForm widget metadata."""

    field_name: str
    field_label: str
    field_type_string: str
    field_value: str
    is_required: bool
    page_number: int
    bbox: BoundingBox


@dataclass
class PdfPageInspection:
    """Result of inspecting a single PDF page with PyMuPDF."""

    page_number: int
    page_type: PageType
    char_count: int
    word_count: int
    image_coverage_ratio: float
    spans: list[TextSpan] = field(default_factory=list)
    widgets: list[PdfWidgetField] = field(default_factory=list)
    raw_text: str = ""
    warnings: list[str] = field(default_factory=list)


def open_pdf_document(pdf_path: str | Path) -> fitz.Document:
    """Open a PDF document and validate that it is readable and unencrypted."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise ValueError(f"Unable to open PDF '{path.name}': {exc}") from exc

    if doc.needs_pass:
        doc.close()
        raise ValueError(f"PDF '{path.name}' is password-protected and cannot be read.")
    if doc.page_count == 0:
        doc.close()
        raise ValueError(f"PDF '{path.name}' contains no pages.")
    return doc


def _estimate_image_coverage(page: fitz.Page) -> float:
    """Estimate fraction of page area covered by embedded raster images."""
    page_area = float(page.rect.width * page.rect.height)
    if page_area <= 0:
        return 0.0
    covered = 0.0
    for img_info in page.get_image_info(xrefs=False):
        bbox = img_info.get("bbox")
        if not bbox:
            continue
        rect = fitz.Rect(bbox) & page.rect
        if not rect.is_empty:
            covered += float(rect.width * rect.height)
    return min(1.0, covered / page_area)


def _extract_widgets(page: fitz.Page, page_number: int) -> list[PdfWidgetField]:
    """Extract native AcroForm widgets from a PDF page if present."""
    widgets: list[PdfWidgetField] = []
    try:
        raw_widgets = list(page.widgets() or [])
    except Exception:
        return widgets

    for w in raw_widgets:
        name = (w.field_name or "").strip()
        label = (w.field_label or name).strip()
        if not name and not label:
            continue
        val = "" if w.field_value is None else str(w.field_value).strip()
        # PDF field flag bit 2 (value 2) indicates Required in PDF spec
        flags = getattr(w, "field_flags", 0) or 0
        is_required = bool(flags & 2)
        rect = w.rect
        widgets.append(
            PdfWidgetField(
                field_name=name or label,
                field_label=label or name,
                field_type_string=(w.field_type_string or "Text").strip(),
                field_value=val,
                is_required=is_required,
                page_number=page_number,
                bbox=BoundingBox(
                    x1=round(float(rect.x0), 2),
                    y1=round(float(rect.y0), 2),
                    x2=round(float(rect.x1), 2),
                    y2=round(float(rect.y1), 2),
                ),
            )
        )
    return widgets


def _extract_text_spans(page: fitz.Page, page_number: int) -> list[TextSpan]:
    """Extract structured line-level TextSpans with coordinates from embedded PDF text."""
    spans_out: list[TextSpan] = []
    text_dict = page.get_text("dict")
    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_spans = line.get("spans", [])
            if not line_spans:
                continue
            pieces: list[str] = []
            max_font = 0.0
            is_bold = False
            for sp in line_spans:
                txt = sp.get("text", "")
                if txt:
                    pieces.append(txt)
                size = float(sp.get("size", 0.0) or 0.0)
                if size > max_font:
                    max_font = size
                flags = int(sp.get("flags", 0) or 0)
                font_name = str(sp.get("font", "")).lower()
                if (flags & 16) or "bold" in font_name:
                    is_bold = True

            combined = "".join(pieces).strip()
            if not combined:
                continue
            bbox = line.get("bbox", [0, 0, 0, 0])
            spans_out.append(
                TextSpan(
                    text=combined,
                    confidence=0.99,  # Embedded PDF text is deterministic
                    bbox=BoundingBox(
                        x1=round(float(bbox[0]), 2),
                        y1=round(float(bbox[1]), 2),
                        x2=round(float(bbox[2]), 2),
                        y2=round(float(bbox[3]), 2),
                    ),
                    page_number=page_number,
                    source=ExtractionSource.PDF_TEXT,
                    is_bold=is_bold,
                    font_size=round(max_font, 2) if max_font > 0 else None,
                )
            )
    spans_out.sort(key=lambda s: (round(s.bbox.y1 / 6.0), s.bbox.x1))
    return spans_out


def inspect_pdf_page(page: fitz.Page, page_number: int) -> PdfPageInspection:
    """Determine whether a PDF page has readable embedded text or requires OCR."""
    raw_text = (page.get_text("text") or "").strip()
    non_ws_chars = len("".join(raw_text.split()))
    words = raw_text.split()
    word_count = len(words)
    image_coverage = _estimate_image_coverage(page)
    widgets = _extract_widgets(page, page_number)
    warnings: list[str] = []

    has_meaningful_text = (
        non_ws_chars >= settings.pdf_min_chars_for_digital
        and word_count >= settings.pdf_min_words_for_digital
    )

    if has_meaningful_text and image_coverage > 0.65:
        page_type = PageType.HYBRID
        spans = _extract_text_spans(page, page_number)
        warnings.append(
            "Page contains both embedded text and large embedded images; verify scanned regions."
        )
    elif has_meaningful_text or widgets:
        page_type = PageType.DIGITAL_TEXT
        spans = _extract_text_spans(page, page_number)
    elif image_coverage > 0.08 or len(page.get_images()) > 0:
        page_type = PageType.SCANNED_IMAGE
        spans = []
        # Check embedded scan resolution and warn honestly if very low-DPI
        for img_info in page.get_image_info(xrefs=False):
            iw = int(img_info.get("width", 0) or 0)
            ih = int(img_info.get("height", 0) or 0)
            if iw > 0 and ih > 0 and max(iw, ih) < 1000:
                warnings.append(
                    f"Low-resolution scanned image ({iw}x{ih}px) detected; tiny labels may be uncertain and should be reviewed."
                )
                break
    else:
        # Either nearly blank or vector-drawn text; treat as scanned if drawings exist
        drawings = page.get_drawings()
        if drawings:
            page_type = PageType.SCANNED_IMAGE
            spans = []
            warnings.append("Page has vector graphics without extractable text; routing to OCR.")
        else:
            page_type = PageType.EMPTY
            spans = []
            warnings.append("Page appears blank or contains no readable content.")

    logger.info(
        "PDF page %d classified as %s (chars=%d, words=%d, img_cov=%.2f, widgets=%d)",
        page_number,
        page_type.value,
        non_ws_chars,
        word_count,
        image_coverage,
        len(widgets),
    )

    return PdfPageInspection(
        page_number=page_number,
        page_type=page_type,
        char_count=non_ws_chars,
        word_count=word_count,
        image_coverage_ratio=round(image_coverage, 3),
        spans=spans,
        widgets=widgets,
        raw_text=raw_text,
        warnings=warnings,
    )


def render_pdf_page_to_bgr(page: fitz.Page, dpi: int | None = None) -> np.ndarray:
    """Render a PyMuPDF page to an OpenCV BGR numpy array at the requested DPI."""
    target_dpi = dpi or settings.ocr_render_dpi
    zoom = target_dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)


def save_page_preview_png(bgr_image: np.ndarray, output_path: Path, max_width: int = 1100) -> Path:
    """Save a crisp web-friendly PNG preview of a document page."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    h, w = bgr_image.shape[:2]
    if w > max_width:
        scale = max_width / float(w)
        resized = cv2.resize(
            bgr_image,
            (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_AREA,
        )
    else:
        resized = bgr_image
    ok, buf = cv2.imencode(".png", resized)
    if not ok:
        raise RuntimeError(f"Failed to encode preview PNG: {output_path}")
    output_path.write_bytes(buf.tobytes())
    return output_path
