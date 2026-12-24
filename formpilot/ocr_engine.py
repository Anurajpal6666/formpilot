"""Pretrained PaddleOCR wrapper with normalized output and lazy initialization."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

import numpy as np

from formpilot.config import settings
from formpilot.schemas import BoundingBox, ExtractionSource, TextSpan

logger = logging.getLogger(__name__)

# Reduce noisy PaddleX / Paddle connectivity checks and disable buggy OneDNN PIR pass on Windows CPU
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
os.environ.setdefault("FLAGS_use_mkldnn", "0")


class PaddleOCREngine:
    """Thread-safe lazy singleton wrapper around pretrained PaddleOCR models with automatic GPU detection."""

    def __init__(self, lang: str | None = None, ocr_version: str = "PP-OCRv4") -> None:
        self.lang = lang or settings.ocr_lang
        self.ocr_version = ocr_version
        self._ocr: Any = None
        self._lock = threading.Lock()
        # Bound concurrent CPU-heavy OCR inferences so high upload load queues cleanly without thrashing
        self._infer_semaphore = threading.Semaphore(2)
        self._init_error: str | None = None
        self.device_used: str = "cpu"

    def _detect_device(self) -> str:
        try:
            import paddle

            if paddle.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
                return "gpu:0"
        except Exception:
            pass
        return "cpu"

    def _initialize(self) -> Any:
        if self._ocr is not None:
            return self._ocr
        with self._lock:
            if self._ocr is not None:
                return self._ocr
            try:
                from paddleocr import PaddleOCR

                self.device_used = self._detect_device()
                threads = max(2, min(8, os.cpu_count() or 4))
                logger.info(
                    "Initializing pretrained PaddleOCR (%s, lang=%s, device=%s, threads=%d)...",
                    self.ocr_version,
                    self.lang,
                    self.device_used,
                    threads,
                )
                kwargs: dict[str, Any] = {
                    "lang": self.lang,
                    "use_doc_orientation_classify": False,
                    "use_doc_unwarping": False,
                    "use_textline_orientation": False,
                    "enable_mkldnn": False,
                    "device": self.device_used,
                    "cpu_threads": threads,
                }
                if self.ocr_version and self.ocr_version != "default":
                    kwargs["ocr_version"] = self.ocr_version

                try:
                    self._ocr = PaddleOCR(**kwargs)
                except TypeError:
                    self._ocr = PaddleOCR(
                        use_angle_cls=False,
                        lang=self.lang,
                        enable_mkldnn=False,
                        show_log=False,
                    )
                logger.info("PaddleOCR (%s) ready on %s.", self.ocr_version, self.device_used)
            except Exception as exc:
                self._init_error = str(exc)
                logger.exception("Failed to initialize PaddleOCR: %s", exc)
                raise RuntimeError(f"PaddleOCR initialization failed: {exc}") from exc
        return self._ocr

    def warmup_in_background(self) -> None:
        """Warm up pretrained PaddleOCR models once on a background daemon thread."""
        if self._ocr is not None:
            return
        thread = threading.Thread(target=self._safe_warmup, name="paddleocr-warmup", daemon=True)
        thread.start()

    def _safe_warmup(self) -> None:
        try:
            self._initialize()
        except Exception as exc:
            logger.warning("Background PaddleOCR warmup skipped: %s", exc)

    def _run_single_pass(self, ocr: Any, image_bgr: np.ndarray, page_number: int) -> list[TextSpan]:
        if hasattr(ocr, "predict"):
            raw_results = ocr.predict(image_bgr)
            return self._parse_v3_results(raw_results, page_number)
        raw_results = ocr.ocr(image_bgr, cls=True)
        return self._parse_v2_results(raw_results, page_number)

    def extract_text_spans(self, image_bgr: np.ndarray, page_number: int = 1) -> list[TextSpan]:
        """Run pretrained PaddleOCR with bounded concurrency and adaptive high-contrast retry on degraded scans."""
        ocr = self._initialize()

        with self._infer_semaphore:
            spans = self._run_single_pass(ocr, image_bgr, page_number)
            avg_conf = (sum(s.confidence for s in spans) / len(spans)) if spans else 0.0

            # Adaptive second-pass retry ONLY when first pass indicates a faded/degraded scan
            if len(spans) < 3 or avg_conf < 0.62:
                try:
                    import cv2

                    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
                    clahe = cv2.createCLAHE(clipLimit=2.8, tileGridSize=(8, 8)).apply(gray)
                    _, otsu = cv2.threshold(clahe, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                    retry_bgr = cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR)
                    retry_spans = self._run_single_pass(ocr, retry_bgr, page_number)
                    retry_conf = (sum(s.confidence for s in retry_spans) / len(retry_spans)) if retry_spans else 0.0
                    if len(retry_spans) > len(spans) or (len(retry_spans) == len(spans) and retry_conf > avg_conf + 0.05):
                        logger.info(
                            "Adaptive OCR retry improved page %d (%d->%d spans, conf %.2f->%.2f)",
                            page_number,
                            len(spans),
                            len(retry_spans),
                            avg_conf,
                            retry_conf,
                        )
                        spans = retry_spans
                except Exception as exc:
                    logger.debug("Adaptive OCR retry skipped on page %d: %s", page_number, exc)

        spans.sort(key=lambda s: (round(s.bbox.y1 / 14.0), s.bbox.x1))
        logger.info("PaddleOCR extracted %d text spans on page %d", len(spans), page_number)
        return spans

    def _parse_v3_results(self, raw_results: Any, page_number: int) -> list[TextSpan]:
        """Parse PaddleOCR 3.x / PaddleX OCRResult objects."""
        spans: list[TextSpan] = []
        if not raw_results:
            return spans

        for item in raw_results:
            data = item if isinstance(item, dict) else getattr(item, "res", item)
            if hasattr(data, "get"):
                texts = data.get("rec_texts") or []
                scores = data.get("rec_scores") or []
                polys = data.get("dt_polys") or data.get("rec_polys") or []
                boxes = data.get("rec_boxes")
            else:
                continue

            for idx, text in enumerate(texts):
                cleaned = str(text).strip()
                if not cleaned:
                    continue
                score = float(scores[idx]) if idx < len(scores) else 0.0
                score = max(0.0, min(1.0, score))

                bbox = self._bbox_from_poly_or_box(
                    polys[idx] if idx < len(polys) else None,
                    boxes[idx] if boxes is not None and idx < len(boxes) else None,
                )
                spans.append(
                    TextSpan(
                        text=cleaned,
                        confidence=round(score, 4),
                        bbox=bbox,
                        page_number=page_number,
                        source=ExtractionSource.OCR,
                    )
                )
        return spans

    def _parse_v2_results(self, raw_results: Any, page_number: int) -> list[TextSpan]:
        """Parse PaddleOCR 2.x nested list output: [[[[x,y],...], (text, conf)], ...]."""
        spans: list[TextSpan] = []
        if not raw_results:
            return spans

        lines = raw_results[0] if isinstance(raw_results, list) and raw_results else []
        if not lines:
            return spans

        for entry in lines:
            if not entry or len(entry) < 2:
                continue
            poly, rec = entry[0], entry[1]
            if not rec or len(rec) < 2:
                continue
            cleaned = str(rec[0]).strip()
            if not cleaned:
                continue
            score = max(0.0, min(1.0, float(rec[1])))
            bbox = self._bbox_from_poly_or_box(poly, None)
            spans.append(
                TextSpan(
                    text=cleaned,
                    confidence=round(score, 4),
                    bbox=bbox,
                    page_number=page_number,
                    source=ExtractionSource.OCR,
                )
            )
        return spans

    @staticmethod
    def _bbox_from_poly_or_box(poly: Any, box: Any) -> BoundingBox:
        if box is not None and len(box) == 4:
            return BoundingBox(
                x1=round(float(box[0]), 2),
                y1=round(float(box[1]), 2),
                x2=round(float(box[2]), 2),
                y2=round(float(box[3]), 2),
            )
        if poly is not None and len(poly) >= 2:
            xs = [float(pt[0]) for pt in poly]
            ys = [float(pt[1]) for pt in poly]
            return BoundingBox(
                x1=round(min(xs), 2),
                y1=round(min(ys), 2),
                x2=round(max(xs), 2),
                y2=round(max(ys), 2),
            )
        return BoundingBox(x1=0.0, y1=0.0, x2=0.0, y2=0.0)


# Shared module-level engine instance
ocr_engine = PaddleOCREngine()
