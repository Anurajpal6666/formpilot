# FormPilot — Universal Smart Form-Filling Platform

**FormPilot** is an AI-powered web platform that reads complex PDF and scanned forms, understands what information is needed, and automatically fills the **exact original uploaded form** using the user's saved profile and supporting documents.

Built with an accessible Digital Citizen Portal interface supporting **English**, **Bengali (`বাংলা`)**, and **Hindi (`हिन्दी`)**, **Read-Aloud voice guidance**, and **`A- / A / A+` text sizing**.

---

## Real-Life Problem & How FormPilot Solves It

Many people—especially **elderly citizens**, **students**, and **non-English speakers**—struggle with complicated government, scholarship, college, bank, and job forms filled with confusing English terms and repetitive data entry.

**FormPilot solves this in 5 simple steps:**
1. **Upload any form** (`PDF`, `JPG`, or `PNG`).
2. **Understand requirements**: AI & OCR detect all required/optional fields and check what is already in your saved profile.
3. **Upload only missing documents**: Requests only needed documents (e.g., Aadhaar, PAN, Marksheet, Bank Passbook, Income Certificate) and extracts details automatically with your consent.
4. **Review & verify in one screen**: Highlights missing or uncertain fields for human confirmation—never guesses missing data.
5. **Download the filled original form**: Preserves the **exact original form layout, page count, and design** while filling your verified answers in place.

---

## Programming Languages & Tech Stack

- **Programming Languages**: Python 3.12, TypeScript, HTML5, CSS3, SQL
- **Frontend**: React, Vite, Tailwind CSS, React Router, Web Speech API
- **Backend**: FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0 (PostgreSQL / SQLite WAL)
- **AI, OCR & Computer Vision**: PaddleOCR (`PP-OCRv4`), OpenCV (perspective warp, deskew, stamp suppression, table & checkbox detection), PyMuPDF (text extraction, AcroForm widgets, in-place PDF filling)
- **Security**: Argon2id password hashing, AES-256-GCM field-level encryption, sensitive ID masking, CSRF & rate-limit protection, user-controlled deletion

---

## Quick Start

```powershell
# 1. Install Python dependencies
uv sync

# 2. Build the React frontend
cd frontend
npm install
npm run build
cd ..

# 3. Generate synthetic dummy samples & start the server
.venv\Scripts\python.exe -m evaluation.generate_samples
.venv\Scripts\python.exe main.py
```

Open **http://127.0.0.1:8000** in your browser (click **Continue with Demo Account** to test immediately).

```powershell
# Run all 28 automated tests
.venv\Scripts\pytest.exe -v
```
