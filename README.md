# FormPilot — Universal Smart Form-Filling Platform

**FormPilot** is an intelligent, accessible, citizen-friendly web platform that reads complex PDF and scanned application forms, understands what information is required, automatically fills the **exact original uploaded form** using the user's saved profile and supporting documents, verifies every field, and lets the user download the completed original form cleanly.

Built with an official Digital Citizen Portal interface, full **English**, **Bengali (`বাংলা`)**, and **Hindi (`हिन्दी`)** language switching (including dynamic form field labels and document instructions), **Read-Aloud voice guidance**, and **elderly-friendly text scaling (`A-` / `A` / `A+`)**.

---

## The Real-Life Problem FormPilot Solves

Every day, millions of people—especially **elderly citizens**, **people with limited digital literacy**, **students**, and **people who struggle with English paperwork**—have to fill out complicated government, scholarship, college admission, bank/KYC, and job application forms.

Common real-world barriers:
1. **Complex English jargon & dense layouts**: Forms contain confusing labels (`IFSC`, `MICR`, `S.B A/C No`, `Duly attested`, `Guardian particulars`) that non-technical users struggle to understand.
2. **Repetitive manual data entry**: Citizens have to copy the same Name, Date of Birth, Address, Marks, and Bank details over and over across different forms, often making typos that lead to rejection.
3. **Unclear document requirements**: Users don't know which supporting documents are actually required for a given form.
4. **Fear of mistakes or broken layouts**: Re-typing forms into generic templates gets applications rejected because official portals and offices require the **original form layout** to be preserved.

### How FormPilot Fixes This in Real Life

1. **Upload Any Form (`PDF`, `JPG`, `PNG`)**: FormPilot reads digital PDFs directly via PyMuPDF and runs Computer Vision + OCR on scanned/photographed forms.
2. **Smart Requirement Understanding**: Automatically detects every required and optional field, checks the user's encrypted reusable profile, and identifies **only what is still missing**.
3. **Intelligent Document Requests (No Unnecessary Uploads)**: If the user's profile already covers Name, Date of Birth, and Address, FormPilot skips asking for Aadhaar and asks *only* for genuinely needed documents (such as a Marksheet, Bank Passbook, PAN Card, or Income Certificate) with plain-language explanations.
4. **Automatic Information Extraction & Role-Safe Mapping**: Extracts details from uploaded supporting documents (with explicit user consent), normalizes Indian dates (`DD/MM/YYYY` → `YYYY-MM-DD`), strictly separates Applicant vs. Guardian/Father fields, and detects cross-document conflicts.
5. **One Complete Review Screen (Not One Field at a Time)**: Displays the entire filled form in one organized screen with missing fields highlighted in red and uncertain OCR values highlighted in amber for human confirmation. FormPilot **never invents missing values** and **never silently verifies uncertain extractions**.
6. **Preserves the Exact Original Form**: Downloads the **exact original uploaded PDF/image filled in place**—retaining original page count, page dimensions, logos, borders, tables, and headings (filling native AcroForm widgets when present or writing neatly onto the original blank lines).
7. **Built for Everyone**: Full **English / বাংলা / हिन्दी** switching across all pages and form field labels, optional browser **Read-Aloud** audio guidance, and **A- / A / A+** text sizing.

---

## Programming Languages & Technology Stack

### Programming Languages Used
| Language | Where It Is Used |
| --- | --- |
| **Python 3.12** | Backend REST API, AI/OCR/Computer Vision pipeline, layout-aware PDF filling, authentication, encryption, validation, and automated tests |
| **TypeScript** | Complete React frontend application, type-safe API client, and 3-language (`EN` / `বাংলা` / `हिन्दी`) translation engine |
| **HTML5 & CSS3** | Accessible semantic markup and Tailwind CSS citizen-portal styling |
| **SQL** | Relational data persistence via SQLAlchemy 2.0 (PostgreSQL + local SQLite WAL fallback) |

### Frameworks, AI / Computer Vision & Security Libraries
| Layer | Technologies |
| --- | --- |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2, AnyIO (non-blocking worker threads for OCR) |
| **Frontend UI** | React 19, Vite, TypeScript, Tailwind CSS, React Router, Lucide Icons, Web Speech API |
| **Computer Vision (OpenCV)** | 4-point perspective boundary warp, 90° coarse rotation & fine deskew, shadow/illumination normalization, colored rubber stamp/watermark suppression (HSV), bilateral denoising, conditional CLAHE, morphological table grid & visual checkbox detection |
| **OCR & PDF Engine** | Pretrained **PaddleOCR (`PP-OCRv4`)** with automatic GPU detection, bounded concurrency, and adaptive high-contrast retry on degraded scans; **PyMuPDF (`pymupdf`)** for digital text extraction, AcroForm widgets, and exact in-place original PDF form filling |
| **AI & Document Intelligence** | Deterministic semantic field classification, optional OpenAI-compatible LLM interpretation, Aadhaar / PAN / Marksheet / Bank Passbook / Income Certificate detection & extraction, cross-document conflict detection, and 5-category pre-submission verification |
| **Database** | SQLAlchemy 2.0 — **PostgreSQL** (`psycopg`) for production with automatic **SQLite WAL** fallback for zero-setup local development |
| **Security & Privacy** | **Argon2id** password hashing (`argon2-cffi`), **AES-256-GCM** envelope encryption (`cryptography`) with KMS-ready `KeyManager` and field-level AAD binding, `HttpOnly`/`SameSite=Lax` sessions, RBAC, Origin CSRF protection, sliding-window brute-force rate limiting, strict per-user isolation, sensitive ID masking, PII-free audit logs, and one-click full account/document deletion |

> **Honest Encryption Note**: Server-side OCR and AI document extraction require temporary, tightly controlled server-side access to uploaded files during processing. FormPilot encrypts stored sensitive fields and extracted entities at rest with AES-256-GCM and allows users to delete uploaded documents and account data anytime—it does not falsely advertise end-to-end encryption where server-side OCR is active.

---

## Project Architecture

```text
FormPilot/
├── formpilot/
│   ├── api.py                     # FastAPI app, protected previews, SPA serving
│   ├── routes_phase2.py           # Auth, Dashboard, Upload, Supporting Docs, Smart Form, Verify, Download
│   ├── original_form_filler.py    # Exact original PDF/image form filler & FillPlacementReport validator
│   ├── application_service.py     # Smart questions, 5-category verification, summary PDF alternative
│   ├── document_intelligence.py   # Profile-aware doc requests, entity extraction, role-safe mapping, conflicts
│   ├── preprocessing.py           # OpenCV perspective warp, deskew, stamp suppression, tables & checkboxes
│   ├── pdf_analyzer.py            # PyMuPDF digital-vs-scanned detection & AcroForm widget extraction
│   ├── ocr_engine.py              # Pretrained PaddleOCR wrapper with adaptive retry & concurrency control
│   ├── field_extraction.py        # Layout-aware field/label/value/checkbox extraction & hint filtering
│   ├── ai_interpretation.py       # Optional LLM + deterministic local semantic classifier
│   ├── validation.py              # Conservative flagging (missing, unreadable, ambiguous, needs review)
│   ├── pipeline.py                # End-to-end document processing orchestrator
│   ├── auth.py                    # Argon2id password hashing, sessions, RBAC
│   ├── security.py                # AES-256-GCM envelope encryption, key manager, sensitive masking
│   ├── security_middleware.py     # CSP/security headers, Origin CSRF guard, rate limiter, audit logging
│   ├── models.py & db.py          # SQLAlchemy 2.0 models (PostgreSQL / SQLite WAL)
│   └── backup.py                  # AES-256-GCM encrypted database backup utility
├── frontend/
│   └── src/
│       ├── i18n.tsx               # Full EN / বাংলা / हिन्दी dictionary + dynamic tField/tDoc/tCheck
│       ├── api.ts                 # Type-safe API client with 401 session recovery & upload progress
│       ├── components/            # Official citizen-portal Layout, WorkflowStepper, StatusBadge, ReadAloud
│       └── pages/                 # Landing, Login, Dashboard, Upload, Analysis, Documents, SmartForm, Verify, Preview, Profile
├── evaluation/
│   ├── generate_samples.py        # Generates synthetic dummy forms & supporting documents (no real PII)
│   ├── compare_models.py          # Benchmarks pretrained OCR models (CER, Precision, Recall, F1, latency)
│   └── run_eval.py                # Evaluation pipeline & fine-tuning decision report
├── tests/                         # 28 automated pytest tests (pipeline, CV/AI, security, original PDF preservation)
├── main.py                        # Uvicorn entry point
├── pyproject.toml                 # Python 3.12 dependencies (uv)
└── requirements.txt               # Pip-compatible dependencies
```

---

## Measured OCR Benchmark (Synthetic Evaluation Suite)

Evaluated using `evaluation/compare_models.py` on manually verified synthetic dummy forms:

| Model | Mean CER | Field Precision | Field Recall | F1 Score | Required Accuracy | Avg Speed (CPU) |
| --- | --- | --- | --- | --- | --- | --- |
| **PaddleOCR `PP-OCRv4` (mobile — default)** | `0.44%` | `100.0%` | `100.0%` | `100.0%` | `97.2%` | `5.9s / doc` |
| **PaddleOCR `PP-OCRv6` (medium)** | `0.00%` | `100.0%` | `100.0%` | `100.0%` | `100.0%` | `17.7s / doc` |

---

## Setup & Running Locally

### 1. Backend Setup (Python 3.12)

```powershell
# Using uv (recommended)
uv sync

# Or using pip
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Optional PostgreSQL configuration in `.env` (leave blank to use local SQLite WAL automatically):

```env
FORMPILOT_DATABASE_URL=postgresql+psycopg://postgres:your_password@localhost:5432/formpilot
```

### 2. Frontend Build (React + TypeScript)

```powershell
cd frontend
npm install
npm run build
cd ..
```

### 3. Generate Synthetic Test Samples & Start Server

```powershell
# Generate dummy sample forms (synthetic data only)
.venv\Scripts\python.exe -m evaluation.generate_samples

# Run all 28 automated tests
.venv\Scripts\pytest.exe -v

# Start FormPilot (serves both FastAPI API and built React portal)
.venv\Scripts\python.exe main.py
```

Open **http://127.0.0.1:8000** in your browser. You can sign up for a new account or click **Continue with Demo Account (Dummy Data)** to test the complete workflow immediately.

---

## License

Built for educational and citizen-assistance purposes. Never use real personal identity documents during development or automated testing.
