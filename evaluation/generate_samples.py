"""Generate realistic dummy forms (digital PDF, scanned PNG, mixed 2-page PDF) and ground-truth JSONs.

All personal information is strictly synthetic dummy data.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import pymupdf as fitz  # PyMuPDF
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from formpilot.config import settings


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf"]
        if bold
        else ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf"]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _create_digital_patient_intake_pdf(out_path: Path) -> dict:
    """Sample 1: Clean digital PDF with embedded text, required/optional cues, blank required field, checkboxes."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    page.insert_text((50, 58), "NORTHGATE COMMUNITY CLINIC", fontsize=15, fontname="helv")
    page.insert_text((50, 78), "Patient Intake & Consent Form (Dummy Sample)", fontsize=11, fontname="helv")
    page.insert_text((50, 100), "Fields marked with * are mandatory.", fontsize=9, fontname="helv")
    page.draw_line((50, 108), (545, 108), color=(0.7, 0.7, 0.7), width=0.8)

    lines = [
        ("SECTION 1: PATIENT DETAILS", True),
        ("Full Name *: Jordan M. Ellis", False),
        ("Date of Birth *: 1991-04-18", False),
        ("Email Address *: jordan.ellis@example.org", False),
        ("Phone Number *: (555) 014-8821", False),
        ("Middle Name (Optional): Morgan", False),
        ("Home Address *: 412 Oakridge Ave, Portland, OR 97205", False),
        ("Insurance Group Number: GRP-440219", False),
        ("Emergency Contact Phone *: ________________________", False),
        ("SECTION 2: MEDICAL QUESTIONS & CONSENT", True),
        ("Do you have known drug allergies? None", False),
        ("[x] Consent to clinical treatment *", False),
        ("[ ] Subscribe to clinic newsletter (Optional)", False),
        ("Patient Signature *: Jordan M. Ellis", False),
    ]

    y = 135
    for text, is_header in lines:
        if is_header:
            y += 10
            page.insert_text((50, y), text, fontsize=11, fontname="hebo")
            y += 22
        else:
            page.insert_text((50, y), text, fontsize=10.5, fontname="helv")
            y += 26

    doc.save(str(out_path))
    doc.close()

    return {
        "sample_name": out_path.name,
        "document_category": "digital_pdf",
        "expected_fields": [
            {"label": "Full Name *", "extracted_text": "Jordan M. Ellis", "required_status": "required", "field_type": "text"},
            {"label": "Date of Birth *", "extracted_text": "1991-04-18", "required_status": "required", "field_type": "date"},
            {"label": "Email Address *", "extracted_text": "jordan.ellis@example.org", "required_status": "required", "field_type": "email"},
            {"label": "Phone Number *", "extracted_text": "(555) 014-8821", "required_status": "required", "field_type": "phone"},
            {"label": "Middle Name (Optional)", "extracted_text": "Morgan", "required_status": "optional", "field_type": "text"},
            {"label": "Home Address *", "extracted_text": "412 Oakridge Ave, Portland, OR 97205", "required_status": "required", "field_type": "address"},
            {"label": "Insurance Group Number", "extracted_text": "GRP-440219", "required_status": "uncertain", "field_type": "text"},
            {"label": "Emergency Contact Phone *", "extracted_text": "", "required_status": "required", "field_type": "phone"},
            {"label": "Do you have known drug allergies?", "extracted_text": "None", "required_status": "uncertain", "field_type": "select"},
            {"label": "Consent to clinical treatment *", "extracted_text": "Checked", "required_status": "required", "field_type": "checkbox"},
            {"label": "Subscribe to clinic newsletter (Optional)", "extracted_text": "Unchecked", "required_status": "optional", "field_type": "checkbox"},
            {"label": "Patient Signature *", "extracted_text": "Jordan M. Ellis", "required_status": "required", "field_type": "signature"},
        ],
    }


def _apply_scan_degradation(img_bgr: np.ndarray, angle_deg: float = 1.4, noise_std: float = 5.0) -> np.ndarray:
    """Apply subtle, realistic flatbed-scanner tilt and grain."""
    h, w = img_bgr.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
    rotated = cv2.warpAffine(
        img_bgr,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(248, 248, 246),
    )
    rng = np.random.default_rng(42)
    noise = rng.normal(0, noise_std, rotated.shape).astype(np.float32)
    noisy = np.clip(rotated.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return noisy


def _create_scanned_employment_png(out_path: Path) -> dict:
    """Sample 2: Realistic scanned PNG image with slight skew, noise, and drawn visual checkboxes."""
    width, height = 1400, 1750
    pil_img = Image.new("RGB", (width, height), (250, 249, 246))
    draw = ImageDraw.Draw(pil_img)

    f_title = _load_font(36, bold=True)
    f_sub = _load_font(24, bold=False)
    f_sec = _load_font(26, bold=True)
    f_body = _load_font(26, bold=False)

    draw.text((90, 80), "HARBORVIEW LOGISTICS", fill=(25, 25, 25), font=f_title)
    draw.text((90, 132), "Employment Intake Form (Scanned Dummy Sample)", fill=(70, 70, 70), font=f_sub)
    draw.line([(90, 180), (1310, 180)], fill=(150, 150, 150), width=2)

    draw.text((90, 215), "SECTION 1: APPLICANT INFORMATION", fill=(25, 25, 25), font=f_sec)

    rows = [
        "Applicant Name *: Avery Chen",
        "Email Address *: avery.chen@example.net",
        "Phone Number *: 555-019-3340",
        "Available Start Date *: 2026-06-01",
        "Preferred Department: Operations",
        "LinkedIn Profile (Optional): linkedin.com/in/avery-chen-demo",
        "Applicant Signature *: ______________________",
    ]

    y = 285
    for line in rows:
        draw.text((90, y), line, fill=(20, 20, 20), font=f_body)
        y += 88

    draw.text((90, y + 18), "SECTION 2: ELIGIBILITY", fill=(25, 25, 25), font=f_sec)
    y += 90

    # Drawn Checkbox 1 (Checked)
    box1 = (95, y + 2, 127, y + 34)
    draw.rectangle(box1, outline=(20, 20, 20), width=3)
    draw.line([(100, y + 8), (122, y + 29)], fill=(20, 20, 20), width=4)
    draw.line([(122, y + 8), (100, y + 29)], fill=(20, 20, 20), width=4)
    draw.text((150, y), "Eligible to work in country *", fill=(20, 20, 20), font=f_body)

    y += 85
    # Drawn Checkbox 2 (Unchecked)
    box2 = (95, y + 2, 127, y + 34)
    draw.rectangle(box2, outline=(20, 20, 20), width=3)
    draw.text((150, y), "Require relocation assistance (Optional)", fill=(20, 20, 20), font=f_body)

    bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    scanned = _apply_scan_degradation(bgr, angle_deg=1.3, noise_std=4.5)
    ok, buf = cv2.imencode(".png", scanned)
    if not ok:
        raise RuntimeError("Failed to encode scanned PNG sample.")
    out_path.write_bytes(buf.tobytes())

    return {
        "sample_name": out_path.name,
        "document_category": "scanned_png",
        "expected_fields": [
            {"label": "Applicant Name *", "extracted_text": "Avery Chen", "required_status": "required", "field_type": "text"},
            {"label": "Email Address *", "extracted_text": "avery.chen@example.net", "required_status": "required", "field_type": "email"},
            {"label": "Phone Number *", "extracted_text": "555-019-3340", "required_status": "required", "field_type": "phone"},
            {"label": "Available Start Date *", "extracted_text": "2026-06-01", "required_status": "required", "field_type": "date"},
            {"label": "Preferred Department", "extracted_text": "Operations", "required_status": "uncertain", "field_type": "select"},
            {"label": "LinkedIn Profile (Optional)", "extracted_text": "linkedin.com/in/avery-chen-demo", "required_status": "optional", "field_type": "text"},
            {"label": "Applicant Signature *", "extracted_text": "", "required_status": "required", "field_type": "signature"},
            {"label": "Eligible to work in country *", "extracted_text": "Checked", "required_status": "required", "field_type": "checkbox"},
            {"label": "Require relocation assistance (Optional)", "extracted_text": "Unchecked", "required_status": "optional", "field_type": "checkbox"},
        ],
    }


def _create_mixed_scholarship_pdf(out_path: Path) -> dict:
    """Sample 3: 2-page PDF — Page 1 is digital embedded text, Page 2 is a rasterized scanned page."""
    doc = fitz.open()

    # Page 1: Digital embedded text
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 58), "MERIDIAN FOUNDATION SCHOLARSHIP", fontsize=14, fontname="helv")
    p1.insert_text((50, 78), "Application Form — Mixed Digital & Scanned Pages (Dummy)", fontsize=10.5, fontname="helv")
    p1.draw_line((50, 94), (545, 94), color=(0.7, 0.7, 0.7), width=0.8)

    p1_lines = [
        "Full Name *: Samira Patel",
        "Student ID *: STU-88412",
        "Email Address *: samira.patel@example.edu",
        "Current GPA *: 3.85",
        "Additional Notes (Optional): First-generation applicant",
    ]
    y = 130
    for line in p1_lines:
        p1.insert_text((50, y), line, fontsize=11, fontname="helv")
        y += 30

    # Page 2: Render a scanned raster image and embed it into page 2 (no embedded text layer!)
    pil_p2 = Image.new("RGB", (1400, 1750), (251, 250, 247))
    draw = ImageDraw.Draw(pil_p2)
    f_sec = _load_font(28, bold=True)
    f_body = _load_font(27, bold=False)

    draw.text((90, 100), "SECTION 2: FACULTY ENDORSEMENT (SCANNED PAGE)", fill=(25, 25, 25), font=f_sec)
    p2_lines = [
        "Faculty Advisor Name *: Dr. Martin Brooks",
        "Faculty Advisor Email *: ________________________",
        "Department Name: Computer Science",
        "Endorsement Date *: 2026-05-12",
    ]
    y2 = 210
    for line in p2_lines:
        draw.text((90, y2), line, fill=(20, 20, 20), font=f_body)
        y2 += 95

    bgr_p2 = cv2.cvtColor(np.array(pil_p2), cv2.COLOR_RGB2BGR)
    scanned_p2 = _apply_scan_degradation(bgr_p2, angle_deg=-1.1, noise_std=4.0)
    ok, png_bytes = cv2.imencode(".png", scanned_p2)
    if not ok:
        raise RuntimeError("Failed to encode page 2 scan.")

    p2 = doc.new_page(width=595, height=842)
    p2.insert_image(p2.rect, stream=png_bytes.tobytes())

    doc.save(str(out_path))
    doc.close()

    return {
        "sample_name": out_path.name,
        "document_category": "mixed_pdf",
        "expected_fields": [
            {"label": "Full Name *", "extracted_text": "Samira Patel", "required_status": "required", "field_type": "text"},
            {"label": "Student ID *", "extracted_text": "STU-88412", "required_status": "required", "field_type": "id_number"},
            {"label": "Email Address *", "extracted_text": "samira.patel@example.edu", "required_status": "required", "field_type": "email"},
            {"label": "Current GPA *", "extracted_text": "3.85", "required_status": "required", "field_type": "number"},
            {"label": "Additional Notes (Optional)", "extracted_text": "First-generation applicant", "required_status": "optional", "field_type": "textarea"},
            {"label": "Faculty Advisor Name *", "extracted_text": "Dr. Martin Brooks", "required_status": "required", "field_type": "text"},
            {"label": "Faculty Advisor Email *", "extracted_text": "", "required_status": "required", "field_type": "email"},
            {"label": "Department Name", "extracted_text": "Computer Science", "required_status": "uncertain", "field_type": "select"},
            {"label": "Endorsement Date *", "extracted_text": "2026-05-12", "required_status": "required", "field_type": "date"},
        ],
    }


def _create_camera_perspective_scan_png(out_path: Path) -> dict:
    """Sample 5: Camera-captured document with perspective skew on a dark desk background."""
    doc_w, doc_h = 1100, 1400
    pil_doc = Image.new("RGB", (doc_w, doc_h), (252, 251, 248))
    draw = ImageDraw.Draw(pil_doc)
    f_title = _load_font(34, bold=True)
    f_body = _load_font(26, bold=False)

    draw.text((70, 70), "REGIONAL LIBRARY MEMBERSHIP FORM", fill=(20, 20, 20), font=f_title)
    draw.line([(70, 125), (1030, 125)], fill=(120, 120, 120), width=2)
    lines = [
        "Full Name *: Priya Nair",
        "Date of Birth *: 1995-11-03",
        "Email Address *: priya.nair@example.org",
        "Phone Number *: 555-018-4420",
        "Home Address *: 18 Lakeview Terrace, Austin, TX 78701",
        "Alternate Phone (Optional): ______________________",
    ]
    y = 180
    for line in lines:
        draw.text((70, y), line, fill=(20, 20, 20), font=f_body)
        y += 95

    doc_bgr = cv2.cvtColor(np.array(pil_doc), cv2.COLOR_RGB2BGR)

    # Warp onto a larger dark-desk canvas with realistic trapezoid perspective
    canvas_w, canvas_h = 1480, 1760
    desk = np.full((canvas_h, canvas_w, 3), (48, 44, 40), dtype=np.uint8)
    src = np.array([[0, 0], [doc_w - 1, 0], [doc_w - 1, doc_h - 1], [0, doc_h - 1]], dtype=np.float32)
    dst = np.array(
        [[210, 170], [1260, 130], [1340, 1610], [140, 1580]],
        dtype=np.float32,
    )
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(doc_bgr, M, (canvas_w, canvas_h), flags=cv2.INTER_CUBIC)
    mask = cv2.warpPerspective(np.full((doc_h, doc_w), 255, dtype=np.uint8), M, (canvas_w, canvas_h))
    desk[mask > 0] = warped[mask > 0]

    ok, buf = cv2.imencode(".png", desk)
    if not ok:
        raise RuntimeError("Failed to encode perspective camera scan.")
    out_path.write_bytes(buf.tobytes())

    return {
        "sample_name": out_path.name,
        "document_category": "camera_perspective_png",
        "expected_fields": [
            {"label": "Full Name *", "extracted_text": "Priya Nair", "required_status": "required", "field_type": "text"},
            {"label": "Date of Birth *", "extracted_text": "1995-11-03", "required_status": "required", "field_type": "date"},
            {"label": "Email Address *", "extracted_text": "priya.nair@example.org", "required_status": "required", "field_type": "email"},
            {"label": "Phone Number *", "extracted_text": "555-018-4420", "required_status": "required", "field_type": "phone"},
            {"label": "Home Address *", "extracted_text": "18 Lakeview Terrace, Austin, TX 78701", "required_status": "required", "field_type": "address"},
            {"label": "Alternate Phone (Optional)", "extracted_text": "", "required_status": "optional", "field_type": "phone"},
        ],
    }


def _create_scholarship_stipend_application_pdf(out_path: Path) -> dict:
    """Sample 4: Realistic synthetic Scholarship & Stipend Application requiring Marksheet, Bank Passbook, Aadhaar & PAN."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 56), "NATIONAL MERIT SCHOLARSHIP & STIPEND APPLICATION", fontsize=13.5, fontname="hebo")
    page.insert_text((50, 76), "Synthetic Demo Form — Requires Academic & Bank Supporting Documents", fontsize=10, fontname="helv")
    page.draw_line((50, 90), (545, 90), color=(0.7, 0.7, 0.7), width=0.8)

    lines = [
        "Applicant Name *: ____________________________",
        "Guardian Name *: ____________________________",
        "Date of Birth *: ____________________________",
        "Email Address *: ____________________________",
        "Phone Number *: ____________________________",
        "Permanent Address *: ____________________________",
        "PAN Number (Optional): ____________________________",
        "Institution Name *: ____________________________",
        "Roll Number *: ____________________________",
        "Academic Percentage *: ____________________________",
        "Bank Name *: ____________________________",
        "Bank Account Number *: ____________________________",
        "IFSC Code *: ____________________________",
    ]
    y = 122
    for line in lines:
        page.insert_text((50, y), line, fontsize=10.5, fontname="helv")
        y += 32

    doc.save(str(out_path))
    doc.close()
    return {"sample_name": out_path.name, "document_category": "scholarship_full_demo"}


def generate_synthetic_supporting_documents(output_dir: Path | None = None) -> list[str]:
    """Generate synthetic dummy Aadhaar, PAN, Academic Marksheet, and Bank Passbook PDFs (strictly dummy data)."""
    sup_dir = (output_dir or settings.samples_dir) / "supporting"
    sup_dir.mkdir(parents=True, exist_ok=True)

    specs = [
        (
            "dummy_aadhaar.pdf",
            "SYNTHETIC DEMO AADHAAR (DUMMY DATA ONLY)",
            [
                "Unique Identification Authority — Synthetic Test Document",
                "Applicant Name: Aarav Sharma",
                "Father Name: Rajesh Sharma",
                "Date of Birth: 2002-08-15",
                "Permanent Address: 24 Green Park Road, Pune, MH 411001",
                "Aadhaar Number: 9000 0000 4321",
            ],
        ),
        (
            "dummy_pan.pdf",
            "SYNTHETIC DEMO PAN CARD (DUMMY DATA ONLY)",
            [
                "Income Tax Department — Synthetic Test Document",
                "Applicant Name: Aarav Sharma",
                "Father Name: Rajesh Sharma",
                "Date of Birth: 2002-08-15",
                "Permanent Account Number (PAN): ABCDE1234F",
            ],
        ),
        (
            "dummy_marksheet.pdf",
            "SYNTHETIC DEMO ACADEMIC MARKSHEET (DUMMY DATA ONLY)",
            [
                "Statement of Marks — Synthetic Test Document",
                "Student Name: Aarav Sharma",
                "Institution Name: Western Institute of Technology",
                "Examination Name: B.Tech Computer Science Final",
                "Roll Number: WIT2026CS042",
                "Marks Obtained: 457 / 500",
                "Academic Percentage: 91.4%",
            ],
        ),
        (
            "dummy_bank_passbook.pdf",
            "SYNTHETIC DEMO BANK PASSBOOK (DUMMY DATA ONLY)",
            [
                "Savings Account Passbook — Synthetic Test Document",
                "Account Holder Name: Aarav Sharma",
                "Bank Name: State Bank of Demo",
                "Branch Name: Pune Main Branch",
                "Bank Account Number: 400012345678",
                "IFSC Code: SBIN0001234",
            ],
        ),
        (
            "dummy_income_certificate.pdf",
            "SYNTHETIC DEMO INCOME CERTIFICATE (DUMMY DATA ONLY)",
            [
                "Revenue Department — Income Certificate (Synthetic Test)",
                "Applicant Name: Aarav Sharma",
                "Father Name: Rajesh Sharma",
                "Certificate Number: INC-2026-88421",
                "Annual Family Income: 240000",
                "Issuing Authority: Office of the Tehsildar, Pune",
            ],
        ),
    ]

    created: list[str] = []
    for fname, header, lines in specs:
        doc = fitz.open()
        page = doc.new_page(width=595, height=460)
        page.insert_text((45, 52), header, fontsize=12.5, fontname="hebo")
        page.draw_line((45, 66), (550, 66), color=(0.75, 0.75, 0.75), width=0.8)
        y = 98
        for line in lines:
            page.insert_text((45, y), line, fontsize=11, fontname="helv")
            y += 30
        doc.save(str(sup_dir / fname))
        doc.close()
        created.append(fname)
    return created


def generate_all_samples(output_dir: Path | None = None) -> list[dict]:
    """Generate all dummy sample documents, synthetic supporting docs, and ground-truth JSON manifest."""
    target = output_dir or settings.samples_dir
    target.mkdir(parents=True, exist_ok=True)

    manifests = [
        _create_digital_patient_intake_pdf(target / "01_patient_intake_digital.pdf"),
        _create_scanned_employment_png(target / "02_employment_application_scanned.png"),
        _create_mixed_scholarship_pdf(target / "03_scholarship_mixed_2page.pdf"),
        _create_camera_perspective_scan_png(target / "05_camera_perspective_scan.png"),
    ]
    _create_scholarship_stipend_application_pdf(target / "04_national_scholarship_application.pdf")
    generate_synthetic_supporting_documents(target)

    gt_path = target / "ground_truth.json"
    gt_path.write_text(json.dumps(manifests, indent=2), encoding="utf-8")
    return manifests


if __name__ == "__main__":
    generated = generate_all_samples()
    print(f"Generated {len(generated)} dummy sample forms and ground_truth.json in {settings.samples_dir}")
