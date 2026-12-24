"""FastAPI application for FormPilot Phase 1: Intelligent Document Understanding."""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
import uuid
from pathlib import Path
from typing import Any

import anyio
from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from formpilot import __version__
from formpilot.auth import get_optional_user
from formpilot.config import BASE_DIR, configure_logging, settings
from formpilot.db import DATABASE_BACKEND, get_db, init_db
from formpilot.models import ApplicationRecord, User
from formpilot.ocr_engine import ocr_engine
from formpilot.pipeline import ALLOWED_EXTENSIONS, process_document
from formpilot.routes_phase2 import router as phase2_router
from formpilot.schemas import (
    DocumentListItem,
    DocumentResult,
    FieldCorrectionRequest,
    NewFieldRequest,
)
from formpilot.security_middleware import SecurityHeadersMiddleware
from formpilot.storage import document_store

configure_logging()
logger = logging.getLogger(__name__)
init_db()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Pre-warm PaddleOCR mobile models once in the background so first scan is fast
    ocr_engine.warmup_in_background()
    yield


app = FastAPI(
    title="FormPilot — Universal Smart Form-Filling Platform",
    version=__version__,
    lifespan=lifespan,
    description=(
        "Extracts text and structured form fields from digital PDFs and scanned form images, "
        "guides users through dynamic form filling and pre-submission verification, and generates "
        "clean completed application outputs."
    ),
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(phase2_router)

FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
settings.ensure_directories()

if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend_assets")


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def serve_favicon() -> Response:
    svg_path = FRONTEND_DIST / "favicon.svg"
    if svg_path.exists():
        return FileResponse(str(svg_path), media_type="image/svg+xml")
    return Response(status_code=204)


@app.get("/previews/{doc_id}/{filename}", include_in_schema=False)
def serve_protected_preview(
    doc_id: str,
    filename: str,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve rendered page previews with ownership check for authenticated user applications."""
    safe_doc = Path(doc_id).name
    safe_file = Path(filename).name
    target = settings.previews_dir / safe_doc / safe_file
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Preview not found.")

    # Enforce access control whenever this document belongs to a Phase 2 user application
    app_rec = db.query(ApplicationRecord).filter(ApplicationRecord.document_id == safe_doc).first()
    if app_rec is not None:
        if user is None or app_rec.user_id != user.id:
            raise HTTPException(status_code=403, detail="You do not have permission to view this preview.")

    return FileResponse(str(target), media_type="image/png")


@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    spa_index = FRONTEND_DIST / "index.html"
    if spa_index.exists():
        return FileResponse(
            str(spa_index),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    raise HTTPException(status_code=404, detail="Frontend build not found. Run `npm run build` in frontend/.")


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "formpilot",
        "version": __version__,
        "database_backend": DATABASE_BACKEND,
        "ocr_engine": "paddleocr-pretrained",
        "ocr_lang": settings.ocr_lang,
        "interpretation_mode": "llm" if settings.llm_api_key.strip() else "heuristic",
        "max_upload_mb": settings.max_upload_mb,
    }


@app.post("/api/documents/upload", response_model=DocumentResult)
async def upload_document(file: UploadFile = File(...)) -> DocumentResult:
    """Upload a PDF, JPG, or PNG document and run the intelligent extraction pipeline."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Please upload a PDF, JPG, or PNG file.",
        )

    content = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_mb} MB upload limit.",
        )

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    saved_path = settings.uploads_dir / f"{doc_id}{ext}"
    saved_path.write_bytes(content)

    try:
        result = await anyio.to_thread.run_sync(
            lambda: process_document(
                file_path=saved_path,
                original_filename=file.filename,
                document_id=doc_id,
            )
        )
    except ValueError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Document processing failed for %s: %s", file.filename, exc)
        saved_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500,
            detail=f"Document processing failed: {exc}",
        ) from exc

    return document_store.save(result)


@app.get("/api/documents", response_model=list[DocumentListItem])
def list_documents() -> list[DocumentListItem]:
    return document_store.list_all()


@app.get("/api/documents/{document_id}", response_model=DocumentResult)
def get_document(document_id: str) -> DocumentResult:
    doc = document_store.get(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: str) -> dict[str, str]:
    deleted = document_store.delete(document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"status": "deleted", "document_id": document_id}


@app.patch("/api/documents/{document_id}/fields/{field_id}", response_model=DocumentResult)
def correct_field(
    document_id: str,
    field_id: str,
    payload: FieldCorrectionRequest,
) -> DocumentResult:
    """Manually correct or verify an extracted field."""
    try:
        updated = document_store.apply_field_correction(document_id, field_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return updated


@app.post("/api/documents/{document_id}/fields", response_model=DocumentResult)
def add_manual_field(document_id: str, payload: NewFieldRequest) -> DocumentResult:
    """Manually add a field missed by automated extraction."""
    updated = document_store.add_manual_field(document_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return updated


@app.get("/api/documents/{document_id}/export")
def export_document_json(document_id: str) -> JSONResponse:
    """Download the structured extraction result as formatted JSON."""
    doc = document_store.get(document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    safe_name = Path(doc.filename).stem
    return JSONResponse(
        content=doc.model_dump(mode="json"),
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}_extracted.json"'
        },
    )


@app.get("/api/samples")
def list_sample_forms() -> list[dict[str, str]]:
    """List built-in dummy sample forms available for one-click testing."""
    samples: list[dict[str, str]] = []
    if not settings.samples_dir.exists():
        return samples
    for path in sorted(settings.samples_dir.iterdir()):
        if path.is_file() and path.suffix.lower() in ALLOWED_EXTENSIONS:
            samples.append(
                {
                    "name": path.name,
                    "file_type": path.suffix.lstrip(".").lower(),
                    "size_kb": f"{max(1, path.stat().st_size // 1024)} KB",
                }
            )
    return samples


@app.post("/api/samples/{sample_name}/process", response_model=DocumentResult)
def process_sample_form(sample_name: str) -> DocumentResult:
    """Process one of the built-in dummy sample forms."""
    safe_name = Path(sample_name).name
    sample_path = settings.samples_dir / safe_name
    if not sample_path.exists() or sample_path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=404, detail=f"Sample form '{safe_name}' not found.")

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    result = process_document(
        file_path=sample_path,
        original_filename=safe_name,
        document_id=doc_id,
    )
    return document_store.save(result)


@app.get("/api/evaluation/latest")
def get_latest_evaluation() -> dict[str, Any]:
    """Return the latest benchmark evaluation report if it has been generated."""
    report_path = settings.eval_results_dir / "latest_report.json"
    if not report_path.exists():
        return {"available": False, "message": "Run `uv run python -m evaluation.run_eval` to generate evaluation metrics."}
    return {"available": True, "report": json.loads(report_path.read_text(encoding="utf-8"))}


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str) -> FileResponse:
    """Serve the built React SPA for client-side routes while leaving /api and /previews to 404 normally."""
    if full_path.startswith(("api/", "previews/", "assets/")):
        raise HTTPException(status_code=404, detail="Resource not found.")
    spa_index = FRONTEND_DIST / "index.html"
    if spa_index.exists():
        return FileResponse(
            str(spa_index),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
        )
    raise HTTPException(status_code=404, detail="Frontend not built yet.")
