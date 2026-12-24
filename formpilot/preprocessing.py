"""Production OpenCV computer vision: boundary & perspective correction, orientation, denoising, layout & table detection."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Tuple

import cv2
import numpy as np

from formpilot.schemas import BoundingBox, CheckboxCandidate, ExtractionSource, PreprocessingReport

logger = logging.getLogger(__name__)


@dataclass
class TableRegion:
    """Detected table bounding box with internal grid line coordinates."""

    bbox: BoundingBox
    row_lines: list[int] = field(default_factory=list)
    col_lines: list[int] = field(default_factory=list)


def load_image_bgr(image_path: str | Path) -> np.ndarray:
    """Load an image file safely into a BGR numpy array (supports Unicode paths on Windows)."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image file not found: {path}")
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Could not decode image file: {path.name}")
    return image


def compute_quality_metrics(gray: np.ndarray) -> Tuple[float, float]:
    """Return (blur_score via Laplacian variance, contrast_score via luminance std)."""
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_score = float(np.std(gray))
    return round(blur_score, 2), round(contrast_score, 2)


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Order 4 corner points consistently as (top-left, top-right, bottom-right, bottom-left)."""
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def detect_and_warp_document_boundary(image_bgr: np.ndarray) -> Tuple[np.ndarray, bool]:
    """Detect a document quadrilateral on a contrasting background and apply 4-point perspective warp.

    Safely returns the original image unchanged if the scan is already full-bleed / flatbed.
    """
    h, w = image_bgr.shape[:2]
    img_area = float(h * w)
    if img_area <= 0:
        return image_bgr, False

    # Only attempt boundary warp if the outer border looks noticeably darker than the document interior
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    border_strip = np.concatenate([gray[0:10, :].ravel(), gray[-10:, :].ravel(), gray[:, 0:10].ravel(), gray[:, -10:].ravel()])
    center_crop = gray[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]
    if float(np.mean(center_crop)) - float(np.mean(border_strip)) < 25.0:
        return image_bgr, False

    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

    for cnt in contours:
        area = cv2.contourArea(cnt)
        # Must cover between 20% and 94% of the frame (avoid warping full-bleed flatbed scans)
        if not (0.20 * img_area <= area <= 0.94 * img_area):
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.025 * peri, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue

        pts = _order_quad_points(approx.reshape(4, 2).astype(np.float32))
        (tl, tr, br, bl) = pts
        width_top = float(np.linalg.norm(tr - tl))
        width_bot = float(np.linalg.norm(br - bl))
        height_left = float(np.linalg.norm(bl - tl))
        height_right = float(np.linalg.norm(br - tr))

        dst_w = int(max(width_top, width_bot))
        dst_h = int(max(height_left, height_right))
        if dst_w < 300 or dst_h < 300:
            continue

        dst = np.array(
            [[0, 0], [dst_w - 1, 0], [dst_w - 1, dst_h - 1], [0, dst_h - 1]],
            dtype=np.float32,
        )
        matrix = cv2.getPerspectiveTransform(pts, dst)
        warped = cv2.warpPerspective(
            image_bgr,
            matrix,
            (dst_w, dst_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )
        logger.info("Applied 4-point perspective boundary warp (%dx%d -> %dx%d)", w, h, dst_w, dst_h)
        return warped, True

    return image_bgr, False


def detect_coarse_90deg_rotation(gray: np.ndarray) -> int:
    """Detect whether a page is rotated sideways (90 deg) using horizontal vs vertical text projection variance."""
    _, inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Remove very long border lines before measuring text projection
    h, w = inv.shape[:2]
    h_proj = np.sum(inv > 0, axis=1).astype(np.float32)
    v_proj = np.sum(inv > 0, axis=0).astype(np.float32)

    h_var = float(np.var(h_proj)) / max(1.0, float(w * w))
    v_var = float(np.var(v_proj)) / max(1.0, float(h * h))

    # Upright text has strong horizontal line periodicity (high h_var); sideways text has dominant v_var
    if v_var > h_var * 2.2 and w > h * 1.15:
        return 90
    return 0


def estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate fine document skew angle in degrees using foreground text lines."""
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
    dilated = cv2.dilate(thresh, kernel, iterations=1)

    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles: list[float] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 400:
            continue
        rect = cv2.minAreaRect(cnt)
        (w, h) = rect[1]
        if w == 0 or h == 0:
            continue
        aspect = max(w, h) / max(1.0, min(w, h))
        if aspect < 2.5:
            continue
        angle = rect[2]
        if w < h:
            angle = angle - 90.0
        while angle < -45.0:
            angle += 90.0
        while angle > 45.0:
            angle -= 90.0
        if abs(angle) <= 15.0:
            angles.append(angle)

    if not angles:
        return 0.0
    return float(np.median(angles))


def rotate_image(image: np.ndarray, angle_deg: float) -> np.ndarray:
    """Rotate image around its center with white border fill."""
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos_a = abs(matrix[0, 0])
    sin_a = abs(matrix[0, 1])
    new_w = int((h * sin_a) + (w * cos_a))
    new_h = int((h * cos_a) + (w * sin_a))
    matrix[0, 2] += (new_w / 2.0) - center[0]
    matrix[1, 2] += (new_h / 2.0) - center[1]
    return cv2.warpAffine(
        image,
        matrix,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def suppress_colored_stamps(image_bgr: np.ndarray) -> Tuple[np.ndarray, bool]:
    """Suppress bright red/green/cyan rubber stamps and colored watermarks while preserving dark text."""
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    # Saturated colored ink (red: H<15 or H>165, green/cyan: 35<H<95) with medium-high brightness
    red_mask = ((h < 15) | (h > 165)) & (s > 85) & (v > 75)
    green_mask = (h > 35) & (h < 95) & (s > 85) & (v > 75)
    stamp_mask = (red_mask | green_mask)
    ratio = float(np.mean(stamp_mask))
    # Only apply if there is a real stamp region (between 0.15% and 18% of pixels)
    if not (0.0015 <= ratio <= 0.18):
        return image_bgr, False
    cleaned = image_bgr.copy()
    cleaned[stamp_mask] = (248, 248, 248)
    return cleaned, True


def normalize_uneven_illumination(gray: np.ndarray) -> Tuple[np.ndarray, bool]:
    """Remove camera shadows / uneven page illumination when quadrant brightness differs significantly."""
    h, w = gray.shape[:2]
    quads = [
        float(np.mean(gray[: h // 2, : w // 2])),
        float(np.mean(gray[: h // 2, w // 2 :])),
        float(np.mean(gray[h // 2 :, : w // 2])),
        float(np.mean(gray[h // 2 :, w // 2 :])),
    ]
    if max(quads) - min(quads) < 22.0:
        return gray, False

    dilated = cv2.dilate(gray, np.ones((15, 15), np.uint8))
    bg = cv2.medianBlur(dilated, 31)
    diff = 255 - cv2.absdiff(gray, bg)
    norm = cv2.normalize(diff, None, alpha=0, beta=255, norm_type=cv2.NORM_MINMAX)
    return norm, True


def preprocess_for_ocr(
    image: np.ndarray,
    target_min_width: int = 1100,
    target_max_width: int = 1500,
) -> Tuple[np.ndarray, np.ndarray, PreprocessingReport]:
    """Full CV preprocessing pipeline: boundary warp, resolution normalization, rotation, illumination, denoise."""
    orig_h, orig_w = image.shape[:2]
    applied_steps: list[str] = []
    warnings: list[str] = []

    # 1. Document boundary detection & 4-point perspective correction (for camera captures)
    working, warped = detect_and_warp_document_boundary(image)
    if warped:
        applied_steps.append("perspective_boundary_warp")

    cur_h, cur_w = working.shape[:2]

    # 2. Resolution normalization
    if cur_w < target_min_width:
        scale = min(2.2, target_min_width / max(1, cur_w))
        working = cv2.resize(
            working,
            (int(cur_w * scale), int(cur_h * scale)),
            interpolation=cv2.INTER_CUBIC,
        )
        applied_steps.append(f"upscale_{scale:.2f}x")
        if orig_w < 700:
            warnings.append(
                f"Low source resolution ({orig_w}x{orig_h}px); upscaled for OCR, verify small text."
            )
    elif cur_w > target_max_width:
        scale = target_max_width / float(cur_w)
        working = cv2.resize(
            working,
            (int(cur_w * scale), int(cur_h * scale)),
            interpolation=cv2.INTER_AREA,
        )
        applied_steps.append(f"downscale_{scale:.2f}x")

    # 2b. Colored rubber stamp / watermark suppression (common on Indian govt forms & marksheets)
    working, stamp_cleaned = suppress_colored_stamps(working)
    if stamp_cleaned:
        applied_steps.append("stamp_suppression")

    gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)

    # 3. Coarse 90-degree orientation correction if sideways
    coarse_rot = detect_coarse_90deg_rotation(gray)
    if coarse_rot == 90:
        working = cv2.rotate(working, cv2.ROTATE_90_CLOCKWISE)
        gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
        applied_steps.append("rotate_90deg")

    blur_score, contrast_score = compute_quality_metrics(gray)
    if blur_score < 60.0:
        warnings.append(
            f"Image appears blurry (Laplacian variance={blur_score:.1f}); OCR accuracy may degrade."
        )
    if contrast_score < 28.0:
        warnings.append(
            f"Low image contrast detected (std={contrast_score:.1f}); applied contrast enhancement."
        )

    # 4. Fine deskew
    skew_angle = estimate_skew_angle(gray)
    if 0.4 <= abs(skew_angle) <= 12.0:
        working = rotate_image(working, skew_angle)
        gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
        applied_steps.append(f"deskew_{skew_angle:+.2f}deg")

    # 5. Shadow / uneven illumination normalization
    gray, shadow_fixed = normalize_uneven_illumination(gray)
    if shadow_fixed:
        applied_steps.append("shadow_normalization")

    # 6. Gentle bilateral denoising
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=30, sigmaSpace=30)
    applied_steps.append("bilateral_denoise")

    # 7. Conditional CLAHE only when contrast is genuinely low
    if contrast_score < 48.0:
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        enhanced_gray = clahe.apply(denoised)
        applied_steps.append("clahe_contrast")
    else:
        enhanced_gray = denoised

    # 8. Mild sharpening only on sharp/high-res scans
    if orig_w >= 900 and blur_score >= 60.0:
        gaussian = cv2.GaussianBlur(enhanced_gray, (0, 0), sigmaX=1.0)
        sharpened = cv2.addWeighted(enhanced_gray, 1.2, gaussian, -0.2, 0)
        applied_steps.append("mild_unsharp")
    else:
        sharpened = enhanced_gray

    enhanced_bgr = cv2.cvtColor(sharpened, cv2.COLOR_GRAY2BGR)

    # 9. Adaptive binary map for visual checkbox & table grid detection
    binary = cv2.adaptiveThreshold(
        sharpened,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        21,
        10,
    )
    applied_steps.append("adaptive_binary_map")

    proc_h, proc_w = enhanced_bgr.shape[:2]
    report = PreprocessingReport(
        applied_steps=applied_steps,
        original_width=orig_w,
        original_height=orig_h,
        processed_width=proc_w,
        processed_height=proc_h,
        skew_angle_deg=round(skew_angle, 2),
        blur_score=blur_score,
        contrast_score=contrast_score,
        quality_warnings=warnings,
    )
    return enhanced_bgr, binary, report


def detect_table_regions(binary_inv: np.ndarray) -> list[TableRegion]:
    """Detect structured table regions using horizontal and vertical morphological line extraction."""
    h, w = binary_inv.shape[:2]
    if h < 100 or w < 100:
        return []

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, w // 18), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(25, h // 18)))

    h_lines = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, v_kernel)

    table_mask = cv2.add(h_lines, v_lines)
    intersections = cv2.bitwise_and(h_lines, v_lines)
    if int(np.count_nonzero(intersections)) < 4:
        return []

    dilated = cv2.dilate(table_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)), iterations=1)
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    tables: list[TableRegion] = []
    for cnt in contours:
        x, y, tw, th = cv2.boundingRect(cnt)
        if tw < w * 0.25 or th < 60:
            continue
        roi_inter = intersections[y : y + th, x : x + tw]
        if int(np.count_nonzero(roi_inter)) < 4:
            continue

        # Collect row & column line coordinates inside this table
        roi_h = h_lines[y : y + th, x : x + tw]
        roi_v = v_lines[y : y + th, x : x + tw]
        row_ys = [int(y + idx) for idx in np.where(np.sum(roi_h > 0, axis=1) > tw * 0.35)[0]]
        col_xs = [int(x + idx) for idx in np.where(np.sum(roi_v > 0, axis=0) > th * 0.35)[0]]

        def _cluster(coords: list[int], gap: int = 12) -> list[int]:
            if not coords:
                return []
            clustered = [coords[0]]
            for c in coords[1:]:
                if c - clustered[-1] > gap:
                    clustered.append(c)
            return clustered

        tables.append(
            TableRegion(
                bbox=BoundingBox(x1=float(x), y1=float(y), x2=float(x + tw), y2=float(y + th)),
                row_lines=_cluster(row_ys),
                col_lines=_cluster(col_xs),
            )
        )

    tables.sort(key=lambda t: t.bbox.y1)
    return tables


def detect_visual_checkboxes(
    binary_inv: np.ndarray,
    page_number: int,
) -> list[CheckboxCandidate]:
    """Detect square checkbox contours in a preprocessed binary-inverted image."""
    h_img, w_img = binary_inv.shape[:2]
    min_side = max(14, int(min(h_img, w_img) * 0.008))
    max_side = max(48, int(min(h_img, w_img) * 0.032))

    contours, _ = cv2.findContours(binary_inv, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[CheckboxCandidate] = []
    seen_centers: list[Tuple[float, float]] = []

    for cnt in contours:
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.04 * peri, True)
        if len(approx) != 4:
            continue
        x, y, w, h = cv2.boundingRect(approx)
        if not (min_side <= w <= max_side and min_side <= h <= max_side):
            continue
        aspect = w / float(h)
        if not (0.78 <= aspect <= 1.28):
            continue

        cx, cy = x + w / 2.0, y + h / 2.0
        if any(abs(cx - sx) < w * 0.7 and abs(cy - sy) < h * 0.7 for sx, sy in seen_centers):
            continue

        pad = max(3, int(min(w, h) * 0.22))
        if w <= 2 * pad or h <= 2 * pad:
            continue
        interior = binary_inv[y + pad : y + h - pad, x + pad : x + w - pad]
        fill_ratio = float(np.count_nonzero(interior)) / float(interior.size)

        border_roi = binary_inv[y : y + h, x : x + w]
        border_ratio = float(np.count_nonzero(border_roi)) / float(border_roi.size)
        if border_ratio < 0.12:
            continue

        seen_centers.append((cx, cy))
        if fill_ratio >= 0.20:
            checked: bool | None = True
            conf = min(0.95, 0.72 + fill_ratio * 0.5)
        elif fill_ratio <= 0.06:
            checked = False
            conf = 0.88
        else:
            checked = None
            conf = 0.50

        candidates.append(
            CheckboxCandidate(
                bbox=BoundingBox(x1=float(x), y1=float(y), x2=float(x + w), y2=float(y + h)),
                checked=checked,
                confidence=round(conf, 3),
                page_number=page_number,
                label="",
                source=ExtractionSource.OCR,
            )
        )

    candidates.sort(key=lambda c: (c.bbox.y1 if c.bbox else 0.0, c.bbox.x1 if c.bbox else 0.0))
    return candidates
