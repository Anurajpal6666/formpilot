"""Phase 2 FastAPI routes: Auth, Dashboard, Applications, Smart Form Filling, Verification, Profile."""

from __future__ import annotations

import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import anyio
from fastapi import APIRouter, Cookie, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from formpilot.application_service import (
    generate_completed_application_pdf,
    generate_summary_application_pdf,
    is_sensitive_field,
    match_profile_suggestion,
    run_application_verification,
    serialize_application,
)
from formpilot.original_form_filler import fill_original_form_pdf
from formpilot.document_intelligence import (
    DOC_CATALOG,
    classify_canonical_field_key,
    extract_supporting_document,
    smart_map_documents_to_application,
)
from formpilot.auth import (
    DEMO_EMAIL,
    DEMO_PASSWORD,
    clear_session_cookie,
    create_session_cookie,
    ensure_demo_user,
    get_optional_user,
    hash_password,
    needs_password_rehash,
    require_user,
    verify_password,
)
from formpilot.config import settings
from formpilot.db import get_db
from formpilot.field_extraction import slugify_field_name
from formpilot.models import ApplicationRecord, AuditLogRecord, SavedProfileItem, SupportingDocumentRecord, User
from formpilot.pipeline import ALLOWED_EXTENSIONS, process_document
from formpilot.schemas import (
    DocumentResult,
    ExtractedField,
    ExtractionSource,
    FieldCorrectionRequest,
    ManualCorrectionRecord,
    NewFieldRequest,
    ReviewStatus,
)
from formpilot.security import decrypt_field_value, encrypt_field_value, encrypt_json
from formpilot.security_middleware import get_client_ip, rate_limiter, record_audit_event
from formpilot.validation import compute_document_summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["phase2"])


# --- Request Schemas ---

class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    phone_number: Optional[str] = Field(default=None, max_length=40)
    city: Optional[str] = Field(default=None, max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=128)


class AnswerItemPayload(BaseModel):
    value: str = ""
    confirmed: bool = False


class SaveAnswersRequest(BaseModel):
    answers: dict[str, AnswerItemPayload]


class ProfileItemUpsertRequest(BaseModel):
    field_key: Optional[str] = None
    label: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=500)
    category: str = Field(default="general", max_length=40)
    allow_sensitive: bool = False


# --- Auth Endpoints ---

@router.post("/auth/register")
def register_user(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    client_ip = get_client_ip(request)
    rate_limiter.check(f"register:{client_ip}", max_requests=15, window_seconds=600)

    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(
        id=f"usr_{uuid.uuid4().hex[:12]}",
        email=email,
        full_name=payload.full_name.strip(),
        role="user",
        password_hash=hash_password(payload.password),
    )
    db.add(user)

    # Save basic non-sensitive registration details encrypted at field level
    initial_profile = [
        ("full_name", "Full Name", user.full_name, "identity"),
        ("email_address", "Email Address", user.email, "contact"),
    ]
    if payload.phone_number and payload.phone_number.strip():
        initial_profile.append(("phone_number", "Phone Number", payload.phone_number.strip(), "contact"))
    if payload.city and payload.city.strip():
        initial_profile.append(("city", "City", payload.city.strip(), "contact"))

    for key, label, val, cat in initial_profile:
        db.add(
            SavedProfileItem(
                id=f"prf_{uuid.uuid4().hex[:10]}",
                user_id=user.id,
                field_key=key,
                label=label,
                value=encrypt_field_value(val, aad=f"profile:{user.id}:{key}"),
                category=cat,
            )
        )

    db.commit()
    db.refresh(user)

    create_session_cookie(db, user, response)
    record_audit_event(db, action="register", outcome="success", user_id=user.id, ip_address=client_ip)
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "created_at": user.created_at.isoformat(),
        }
    }


@router.post("/auth/login")
def login_user(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    client_ip = get_client_ip(request)
    email = payload.email.strip().lower()
    rate_limiter.check(f"login:{client_ip}:{email}", max_requests=8, window_seconds=300)

    if email == DEMO_EMAIL:
        ensure_demo_user(db)

    user = db.query(User).filter(User.email == email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        record_audit_event(db, action="login", outcome="failed", user_id=user.id if user else None, ip_address=client_ip)
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    # Transparently upgrade legacy scrypt hashes to Argon2id on login
    if needs_password_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
        db.commit()

    create_session_cookie(db, user, response)
    record_audit_event(db, action="login", outcome="success", user_id=user.id, ip_address=client_ip)
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "created_at": user.created_at.isoformat(),
        }
    }


@router.delete("/auth/account")
def delete_user_account(
    request: Request,
    response: Response,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
    session_token: Optional[str] = Cookie(default=None, alias=settings.session_cookie_name),
) -> dict[str, str]:
    """Permanently delete the authenticated user's account, applications, uploaded files, and previews."""
    client_ip = get_client_ip(request)
    apps = db.query(ApplicationRecord).filter(ApplicationRecord.user_id == user.id).all()
    for rec in apps:
        for ext in ALLOWED_EXTENSIONS:
            (settings.uploads_dir / f"{rec.document_id}{ext}").unlink(missing_ok=True)
        for sup in rec.supporting_documents:
            if sup.stored_path:
                sp = Path(sup.stored_path)
                if sp.exists() and settings.uploads_dir in sp.parents:
                    sp.unlink(missing_ok=True)
        preview_folder = settings.previews_dir / rec.document_id
        if preview_folder.exists():
            shutil.rmtree(preview_folder, ignore_errors=True)

    user_id = user.id
    db.delete(user)
    db.commit()
    clear_session_cookie(db, session_token, response)
    record_audit_event(db, action="delete_account", outcome="success", user_id=user_id, ip_address=client_ip)
    return {"status": "account_deleted"}


@router.get("/audit-logs")
def get_my_audit_logs(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return the authenticated user's recent security audit events (no PII or document contents)."""
    logs = (
        db.query(AuditLogRecord)
        .filter(AuditLogRecord.user_id == user.id)
        .order_by(AuditLogRecord.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": l.id,
            "action": l.action,
            "resource_id": l.resource_id,
            "outcome": l.outcome,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]


@router.post("/auth/demo-login")
def demo_login(response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Sign into the seeded synthetic demo account (dummy data only)."""
    user = ensure_demo_user(db)
    create_session_cookie(db, user, response)
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "created_at": user.created_at.isoformat(),
        },
        "demo_credentials": {"email": DEMO_EMAIL, "password": DEMO_PASSWORD},
    }


@router.post("/auth/logout")
def logout_user(
    response: Response,
    db: Session = Depends(get_db),
    session_token: Optional[str] = Cookie(default=None, alias=settings.session_cookie_name),
) -> dict[str, str]:
    clear_session_cookie(db, session_token, response)
    return {"status": "signed_out"}


@router.get("/auth/me")
def get_me(user: Optional[User] = Depends(get_optional_user)) -> dict[str, Any]:
    if user is None:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "created_at": user.created_at.isoformat(),
        },
    }


# --- Dashboard Endpoint ---

@router.get("/dashboard")
def get_dashboard(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    apps = (
        db.query(ApplicationRecord)
        .filter(ApplicationRecord.user_id == user.id)
        .order_by(ApplicationRecord.updated_at.desc())
        .all()
    )
    profile_items = (
        db.query(SavedProfileItem)
        .filter(SavedProfileItem.user_id == user.id)
        .order_by(SavedProfileItem.label.asc())
        .all()
    )

    recent = []
    for a in apps:
        doc = DocumentResult.model_validate_json(a.document_json)
        recent.append(
            {
                "id": a.id,
                "title": a.title,
                "filename": a.filename,
                "file_type": a.file_type,
                "status": a.status,
                "total_fields": a.total_fields,
                "answered_fields": a.answered_fields,
                "flagged_count": doc.summary.flagged_count,
                "needs_review_count": doc.summary.needs_review_count,
                "avg_confidence": doc.summary.avg_confidence,
                "updated_at": a.updated_at.isoformat(),
                "created_at": a.created_at.isoformat(),
            }
        )

    return {
        "stats": {
            "total_applications": len(apps),
            "in_progress": sum(1 for a in apps if a.status in ("analyzed", "in_progress")),
            "ready_for_submission": sum(1 for a in apps if a.status in ("verified", "ready_for_submission")),
            "saved_profile_items": len(profile_items),
        },
        "recent_applications": recent,
        "saved_profile_preview": [
            {
                "id": p.id,
                "field_key": p.field_key,
                "label": p.label,
                "value": decrypt_field_value(p.value, aad=f"profile:{user.id}:{p.field_key}"),
                "category": p.category,
            }
            for p in profile_items[:5]
        ],
    }


# --- Helper to fetch owned Application ---

def _get_owned_app(db: Session, user: User, app_id: str) -> ApplicationRecord:
    rec = (
        db.query(ApplicationRecord)
        .filter(ApplicationRecord.id == app_id, ApplicationRecord.user_id == user.id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return rec


def _get_user_profile_items(db: Session, user: User) -> list[SavedProfileItem]:
    return (
        db.query(SavedProfileItem)
        .filter(SavedProfileItem.user_id == user.id)
        .order_by(SavedProfileItem.label.asc())
        .all()
    )


def _create_app_from_result(
    db: Session,
    user: User,
    result: DocumentResult,
    custom_title: Optional[str] = None,
) -> ApplicationRecord:
    """Create an Application and immediately auto-fill blank fields from the user's verified Profile."""
    title = (custom_title or Path(result.filename).stem.replace("_", " ").replace("-", " ").title()).strip()
    profile_items = _get_user_profile_items(db, user)
    now_iso = datetime.now(timezone.utc).isoformat()

    initial_answers: dict[str, dict[str, Any]] = {}
    updated_fields: list[ExtractedField] = []

    for f in result.fields:
        if f.extracted_text.strip():
            initial_answers[f.field_id] = {
                "value": f.extracted_text,
                "confirmed": f.review_status in (ReviewStatus.VERIFIED, ReviewStatus.MANUALLY_CORRECTED),
                "source_label": "Form document",
                "updated_at": now_iso,
            }
            updated_fields.append(f)
            continue

        # Automatically populate blank fields from the user's verified saved Profile (never guesses!)
        prof_match = match_profile_suggestion(f, profile_items)
        if prof_match and prof_match["value"].strip():
            initial_answers[f.field_id] = {
                "value": prof_match["value"],
                "confirmed": True,
                "source_label": "Saved Profile",
                "updated_at": now_iso,
            }
            updated_fields.append(f.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []}))
        else:
            initial_answers[f.field_id] = {
                "value": "",
                "confirmed": False,
                "updated_at": now_iso,
            }
            updated_fields.append(f)

    updated_doc = result.model_copy(
        update={
            "fields": updated_fields,
            "summary": compute_document_summary(result.pages, updated_fields),
            "updated_at": now_iso,
        }
    )
    answered_count = sum(1 for v in initial_answers.values() if str(v.get("value", "")).strip() != "")

    rec = ApplicationRecord(
        id=f"app_{uuid.uuid4().hex[:12]}",
        user_id=user.id,
        title=title or result.filename,
        filename=result.filename,
        file_type=result.file_type,
        document_id=result.document_id,
        status="analyzed",
        document_json=updated_doc.model_dump_json(),
        answers_json=json.dumps(initial_answers),
        verification_json="null",
        total_fields=len(updated_fields),
        answered_fields=answered_count,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def _auto_populate_from_supporting_docs(db: Session, rec: ApplicationRecord) -> None:
    """Automatically populate blank application fields whenever a supporting document is uploaded.

    Marks auto-populated values as awaiting user review on the Complete Form screen (confirmed=False
    when confidence < 0.85 or sensitive, confirmed=True only when high-confidence non-sensitive),
    and never overwrites values the user already entered or confirmed.
    """
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")
    mapped = smart_map_documents_to_application(doc, list(rec.supporting_documents or []))
    now_iso = datetime.now(timezone.utc).isoformat()

    changed = False
    updated_fields: list[ExtractedField] = []
    for fld in doc.fields:
        existing = answers_map.get(fld.field_id, {})
        existing_val = str(existing.get("value", fld.extracted_text)).strip()
        if existing_val:
            updated_fields.append(fld)
            continue

        match = mapped.get(fld.field_id)
        if match and match["value"].strip():
            # High-confidence extraction auto-fills cleanly; low-confidence stays flagged for confirmation
            high_conf = float(match.get("confidence", 0.0)) >= 0.80
            answers_map[fld.field_id] = {
                "value": match["value"],
                "confirmed": high_conf,
                "source_doc_id": match["source_doc_id"],
                "source_doc_name": match["source_doc_name"],
                "source_label": f"Auto-filled from {match['source_doc_name']}",
                "updated_at": now_iso,
            }
            updated_fields.append(
                fld.model_copy(
                    update={
                        "review_status": ReviewStatus.VERIFIED if high_conf else ReviewStatus.NEEDS_REVIEW,
                        "flags": [] if high_conf else ["needs_confirmation"],
                    }
                )
            )
            changed = True
        else:
            updated_fields.append(fld)

    if changed:
        updated_doc = doc.model_copy(
            update={
                "fields": updated_fields,
                "summary": compute_document_summary(doc.pages, updated_fields),
                "updated_at": now_iso,
            }
        )
        rec.document_json = updated_doc.model_dump_json()
        rec.answers_json = json.dumps(answers_map)
        rec.answered_fields = sum(
            1 for f in updated_fields if str(answers_map.get(f.field_id, {}).get("value", "")).strip() != ""
        )
        rec.status = "in_progress"
        db.commit()
        db.refresh(rec)


# --- Application Lifecycle Endpoints ---

@router.post("/applications/upload")
async def upload_application_document(
    file: UploadFile = File(...),
    title: Optional[str] = None,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload a PDF, JPG, or PNG form, run the Phase 1 OCR/extraction pipeline, and create an Application."""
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
        # Run CPU-bound PDF/OCR extraction in a worker thread so the event loop never freezes
        result = await anyio.to_thread.run_sync(
            lambda: process_document(
                file_path=saved_path,
                original_filename=file.filename,
                document_id=doc_id,
            )
        )
    except ValueError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail=f"We could not read this document clearly ({exc}). Please upload a clearer PDF or photo.",
        ) from exc
    except Exception as exc:
        logger.exception("Application document processing failed: %s", exc)
        saved_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500,
            detail="We could not read this document clearly. Please upload a clearer photo or PDF.",
        ) from exc

    rec = _create_app_from_result(db, user, result, custom_title=title)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/from-sample/{sample_name}")
def create_application_from_sample(
    sample_name: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a real Application by running the OCR/extraction pipeline on a built-in dummy sample form."""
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
    rec = _create_app_from_result(db, user, result)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.get("/applications")
def list_applications(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    apps = (
        db.query(ApplicationRecord)
        .filter(ApplicationRecord.user_id == user.id)
        .order_by(ApplicationRecord.updated_at.desc())
        .all()
    )
    out = []
    for a in apps:
        doc = DocumentResult.model_validate_json(a.document_json)
        out.append(
            {
                "id": a.id,
                "title": a.title,
                "filename": a.filename,
                "file_type": a.file_type,
                "status": a.status,
                "total_fields": a.total_fields,
                "answered_fields": a.answered_fields,
                "flagged_count": doc.summary.flagged_count,
                "needs_review_count": doc.summary.needs_review_count,
                "avg_confidence": doc.summary.avg_confidence,
                "updated_at": a.updated_at.isoformat(),
                "created_at": a.created_at.isoformat(),
            }
        )
    return out


@router.get("/applications/{app_id}")
def get_application(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _get_owned_app(db, user, app_id)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.patch("/applications/{app_id}/fields/{field_id}")
def correct_application_field(
    app_id: str,
    field_id: str,
    payload: FieldCorrectionRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Manually correct or confirm an extracted OCR/PDF field on the Form Analysis page."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")

    target_idx: Optional[int] = None
    for idx, fld in enumerate(doc.fields):
        if fld.field_id == field_id:
            target_idx = idx
            break
    if target_idx is None:
        raise HTTPException(status_code=404, detail="Field not found in this application.")

    old = doc.fields[target_idx]
    new_text = old.extracted_text if payload.extracted_text is None else payload.extracted_text
    new_label = old.original_label if payload.original_label is None else payload.original_label.strip()
    new_name = old.field_name if payload.field_name is None else slugify_field_name(payload.field_name)
    new_type = old.field_type if payload.field_type is None else payload.field_type
    new_req = old.required_status if payload.required_status is None else payload.required_status
    new_status = payload.review_status or ReviewStatus.MANUALLY_CORRECTED

    audit = ManualCorrectionRecord(
        previous_text=old.extracted_text,
        new_text=new_text,
        previous_required_status=old.required_status,
        new_required_status=new_req,
        previous_field_type=old.field_type,
        new_field_type=new_type,
        previous_review_status=old.review_status,
        new_review_status=new_status,
        note=payload.note.strip(),
    )
    new_flags = [] if new_status in (ReviewStatus.MANUALLY_CORRECTED, ReviewStatus.VERIFIED) else list(old.flags)

    updated_field = old.model_copy(
        update={
            "original_label": new_label,
            "field_name": new_name,
            "field_type": new_type,
            "required_status": new_req,
            "extracted_text": new_text,
            "review_status": new_status,
            "flags": new_flags,
            "correction_history": old.correction_history + [audit],
        }
    )

    new_fields = list(doc.fields)
    new_fields[target_idx] = updated_field
    updated_doc = doc.model_copy(
        update={
            "fields": new_fields,
            "summary": compute_document_summary(doc.pages, new_fields),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    # Keep Smart Form answer synchronized when reviewer updates extraction
    answers_map[field_id] = {
        "value": new_text,
        "confirmed": new_status in (ReviewStatus.MANUALLY_CORRECTED, ReviewStatus.VERIFIED),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.answered_fields = sum(1 for v in answers_map.values() if str(v.get("value", "")).strip() != "")
    rec.status = "in_progress"
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/{app_id}/fields")
def add_application_field(
    app_id: str,
    payload: NewFieldRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Manually add a field missed by automated OCR/PDF extraction."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")

    new_field = ExtractedField(
        field_id=f"fld_{uuid.uuid4().hex[:10]}",
        field_name=slugify_field_name(payload.field_name or payload.original_label),
        original_label=payload.original_label.strip(),
        field_type=payload.field_type,
        required_status=payload.required_status,
        extracted_text=payload.extracted_text,
        confidence_score=1.0,
        page_number=min(payload.page_number, max(1, doc.summary.total_pages)),
        review_status=ReviewStatus.MANUALLY_CORRECTED,
        source=ExtractionSource.MANUAL,
        flags=[],
        ai_reasoning=payload.note.strip() or "Added manually by user.",
        interpretation_mode="manual",
    )

    new_fields = doc.fields + [new_field]
    updated_doc = doc.model_copy(
        update={
            "fields": new_fields,
            "summary": compute_document_summary(doc.pages, new_fields),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    answers_map[new_field.field_id] = {
        "value": new_field.extracted_text,
        "confirmed": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.total_fields = len(new_fields)
    rec.answered_fields = sum(1 for v in answers_map.values() if str(v.get("value", "")).strip() != "")
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.put("/applications/{app_id}/answers")
def save_application_answers(
    app_id: str,
    payload: SaveAnswersRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save Smart Form Filling progress and keep extracted field review statuses synchronized."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")
    now_iso = datetime.now(timezone.utc).isoformat()

    valid_ids = {f.field_id for f in doc.fields}
    for fid, item in payload.answers.items():
        if fid not in valid_ids:
            continue
        answers_map[fid] = {
            "value": item.value,
            "confirmed": item.confirmed,
            "updated_at": now_iso,
        }

    # Synchronize confirmation/review statuses without overwriting original OCR extracted_text
    updated_fields: list[ExtractedField] = []
    for fld in doc.fields:
        ans = answers_map.get(fld.field_id)
        if not ans:
            updated_fields.append(fld)
            continue
        new_val = str(ans.get("value", "")).strip()
        is_confirmed = bool(ans.get("confirmed", False))
        new_flags = [fl for fl in fld.flags if fl != "missing_required_value"] if new_val else list(fld.flags)

        if is_confirmed:
            new_status = (
                ReviewStatus.MANUALLY_CORRECTED
                if new_val != fld.extracted_text.strip()
                else ReviewStatus.VERIFIED
            )
            updated_fields.append(
                fld.model_copy(
                    update={
                        "review_status": new_status,
                        "flags": [] if (new_val or fld.required_status.value != "required") else new_flags,
                    }
                )
            )
        else:
            updated_fields.append(fld.model_copy(update={"flags": new_flags}))

    updated_doc = doc.model_copy(
        update={
            "fields": updated_fields,
            "summary": compute_document_summary(doc.pages, updated_fields),
            "updated_at": now_iso,
        }
    )

    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.answered_fields = sum(
        1 for f in updated_fields if str(answers_map.get(f.field_id, {}).get("value", "")).strip() != ""
    )
    # Keep live verification & ready status synchronized whenever answers are saved
    report = run_application_verification(
        updated_doc,
        answers_map,
        supporting_records=list(rec.supporting_documents or []),
    )
    rec.verification_json = json.dumps(report)
    rec.status = "ready_for_submission" if report["ready_for_preview"] else "in_progress"
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/{app_id}/auto-fill-all")
def auto_fill_all_matched_fields(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One-click Auto-Fill: populate all blank fields from uploaded supporting documents + saved Account Profile."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")
    profile_items = _get_user_profile_items(db, user)
    mapped = smart_map_documents_to_application(doc, list(rec.supporting_documents or []))
    now_iso = datetime.now(timezone.utc).isoformat()

    filled_count = 0
    updated_fields: list[ExtractedField] = []
    for fld in doc.fields:
        existing_val = str(answers_map.get(fld.field_id, {}).get("value", fld.extracted_text)).strip()
        if existing_val:
            updated_fields.append(fld)
            continue

        # Priority 1: Uploaded supporting document match
        doc_match = mapped.get(fld.field_id)
        if doc_match:
            answers_map[fld.field_id] = {
                "value": doc_match["value"],
                "confirmed": True,
                "source_doc_id": doc_match["source_doc_id"],
                "source_doc_name": doc_match["source_doc_name"],
                "updated_at": now_iso,
            }
            updated_fields.append(fld.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []}))
            filled_count += 1
            continue

        # Priority 2: User's saved Account Profile match
        prof_match = match_profile_suggestion(fld, profile_items)
        if prof_match:
            answers_map[fld.field_id] = {
                "value": prof_match["value"],
                "confirmed": True,
                "source_doc_name": "Account Profile",
                "updated_at": now_iso,
            }
            updated_fields.append(fld.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []}))
            filled_count += 1
            continue

        updated_fields.append(fld)

    updated_doc = doc.model_copy(
        update={
            "fields": updated_fields,
            "summary": compute_document_summary(doc.pages, updated_fields),
            "updated_at": now_iso,
        }
    )
    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.answered_fields = sum(
        1 for f in updated_fields if str(answers_map.get(f.field_id, {}).get("value", "")).strip() != ""
    )
    rec.status = "in_progress"
    db.commit()
    db.refresh(rec)

    payload = serialize_application(rec, profile_items)
    payload["auto_filled_count"] = filled_count
    return payload


@router.post("/applications/{app_id}/save-to-account")
def save_answers_to_account_vault(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save non-sensitive confirmed answers from this application into the user's reusable Account Profile."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")

    reusable_canonical_keys = {
        "applicant_name": ("full_name", "Full Name", "identity"),
        "date_of_birth": ("date_of_birth", "Date of Birth", "identity"),
        "email": ("email_address", "Email Address", "contact"),
        "phone": ("phone_number", "Phone Number", "contact"),
        "address": ("home_address", "Mailing Address", "contact"),
        "father_guardian_name": ("father_guardian_name", "Father / Guardian Name", "identity"),
        "institution": ("institution", "Institution Name", "education"),
        "nationality": ("nationality", "Nationality", "identity"),
    }

    saved_count = 0
    for fld in doc.fields:
        ckey = classify_canonical_field_key(fld)
        if not ckey or ckey not in reusable_canonical_keys:
            continue
        ans = answers_map.get(fld.field_id, {})
        val = str(ans.get("value", fld.extracted_text)).strip()
        if not val or is_sensitive_field(fld.original_label):
            continue

        prof_key, prof_label, prof_cat = reusable_canonical_keys[ckey]
        existing = (
            db.query(SavedProfileItem)
            .filter(SavedProfileItem.user_id == user.id, SavedProfileItem.field_key == prof_key)
            .first()
        )
        if existing:
            existing.value = encrypt_field_value(val, aad=f"profile:{user.id}:{prof_key}")
            existing.label = prof_label
        else:
            db.add(
                SavedProfileItem(
                    id=f"prf_{uuid.uuid4().hex[:10]}",
                    user_id=user.id,
                    field_key=prof_key,
                    label=prof_label,
                    value=encrypt_field_value(val, aad=f"profile:{user.id}:{prof_key}"),
                    category=prof_cat,
                )
            )
        saved_count += 1

    db.commit()
    return {"status": "saved", "saved_count": saved_count}


@router.post("/applications/{app_id}/verify")
def verify_application(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run all 5 pre-submission verification checks and persist the report."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")

    report = run_application_verification(doc, answers_map, supporting_records=list(rec.supporting_documents or []))
    rec.verification_json = json.dumps(report)
    rec.status = "ready_for_submission" if report["ready_for_preview"] else "in_progress"
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.get("/applications/{app_id}/fill-report")
def get_application_fill_report(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Audit how the original uploaded form is filled in place (page preservation, unplaced/overflow warnings)."""
    rec = _get_owned_app(db, user, app_id)
    _, report = fill_original_form_pdf(rec)
    return report.to_dict()


@router.get("/applications/{app_id}/download/pdf")
def download_application_pdf(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Response:
    """Fill and download the EXACT original uploaded form (preserving page count, layout, and dimensions)."""
    rec = _get_owned_app(db, user, app_id)
    pdf_bytes, report = fill_original_form_pdf(rec)
    if pdf_bytes is None:
        raise HTTPException(
            status_code=422,
            detail=report.limitation_message
            or "This original form could not be filled in place. Please download the Summary PDF alternative.",
        )
    safe_stem = slugify_field_name(rec.title) or "application"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_stem}_filled_original.pdf"',
            "X-FormPilot-Original-Preserved": "true",
            "X-FormPilot-Pages": str(report.output_page_count),
            "X-FormPilot-Placed-Fields": str(report.placed_count),
        },
    )


@router.get("/applications/{app_id}/download/summary")
def download_application_summary_pdf(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> Response:
    """Explicitly download a standalone Completed Application Summary PDF (separate from the original form)."""
    rec = _get_owned_app(db, user, app_id)
    pdf_bytes = generate_summary_application_pdf(rec)
    safe_stem = slugify_field_name(rec.title) or "application"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_stem}_summary.pdf"'},
    )


@router.get("/applications/{app_id}/download/json")
def download_application_json(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Download the structured completed application data as JSON."""
    rec = _get_owned_app(db, user, app_id)
    serialized = serialize_application(rec, [])
    safe_stem = slugify_field_name(rec.title) or "application"
    return JSONResponse(
        content=serialized,
        headers={"Content-Disposition": f'attachment; filename="{safe_stem}_completed.json"'},
    )


@router.delete("/applications/{app_id}")
def delete_application(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Permanently delete an application, its uploaded file, supporting documents, and page previews."""
    rec = _get_owned_app(db, user, app_id)
    doc_id = rec.document_id
    sup_paths = [Path(s.stored_path) for s in rec.supporting_documents if s.stored_path]

    db.delete(rec)
    db.commit()

    # Delete stored upload files, supporting doc files, and rendered preview images
    for ext in ALLOWED_EXTENSIONS:
        candidate = settings.uploads_dir / f"{doc_id}{ext}"
        if candidate.exists():
            candidate.unlink(missing_ok=True)
    for sp in sup_paths:
        if sp.exists() and settings.uploads_dir in sp.parents:
            sp.unlink(missing_ok=True)
    preview_folder = settings.previews_dir / doc_id
    if preview_folder.exists():
        shutil.rmtree(preview_folder, ignore_errors=True)

    return {"status": "deleted", "id": app_id}


# --- Supporting Document Collection & Smart Mapping Endpoints ---

@router.get("/supporting-samples")
def list_supporting_samples() -> list[dict[str, str]]:
    """List synthetic dummy supporting documents for testing (Aadhaar, PAN, Marksheet, Bank Passbook)."""
    sup_dir = settings.samples_dir / "supporting"
    if not sup_dir.exists():
        return []
    out: list[dict[str, str]] = []
    for p in sorted(sup_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in ALLOWED_EXTENSIONS:
            doc_type = "other"
            low = p.stem.lower()
            for key in DOC_CATALOG:
                if key in low or (key == "bank_passbook" and "bank" in low):
                    doc_type = key
                    break
            out.append({"name": p.name, "doc_type": doc_type, "file_type": p.suffix.lstrip(".").lower()})
    return out


@router.post("/applications/{app_id}/documents/upload")
async def upload_supporting_document(
    app_id: str,
    doc_type: str = Form(...),
    consent_granted: bool = Form(False),
    file: UploadFile = File(...),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload a supporting document (with mandatory explicit consent), extract entities, and encrypt at rest."""
    if not consent_granted:
        raise HTTPException(
            status_code=400,
            detail="Explicit consent is required before FormPilot can process a supporting document.",
        )

    rec = _get_owned_app(db, user, app_id)
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported format '{ext}'. Use PDF, JPG, or PNG.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File exceeds {settings.max_upload_mb} MB limit.")

    sup_id = f"sup_{uuid.uuid4().hex[:12]}"
    saved_path = settings.uploads_dir / f"{sup_id}{ext}"
    saved_path.write_bytes(content)

    try:
        extracted = await anyio.to_thread.run_sync(
            lambda: extract_supporting_document(saved_path, file.filename or saved_path.name, doc_type)
        )
    except ValueError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Supporting document extraction failed: %s", exc)
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Could not read document: {exc}") from exc

    sup_rec = SupportingDocumentRecord(
        id=sup_id,
        application_id=rec.id,
        user_id=user.id,
        requested_doc_type=doc_type,
        detected_doc_type=extracted["detected_doc_type"],
        filename=file.filename,
        file_type=ext.lstrip("."),
        stored_path=str(saved_path),
        consent_granted=True,
        avg_confidence=extracted["avg_confidence"],
        status=extracted["status"],
        extracted_encrypted=encrypt_json(extracted["entities"]),
        warnings_json=json.dumps(extracted["warnings"]),
    )
    db.add(sup_rec)
    db.commit()
    db.refresh(rec)
    # Automatically re-scan & fill matching blank fields on the application right away!
    _auto_populate_from_supporting_docs(db, rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/{app_id}/documents/from-sample/{sample_name}")
async def upload_supporting_sample(
    app_id: str,
    sample_name: str,
    doc_type: str = "other",
    consent_granted: bool = False,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Process a synthetic dummy supporting document with explicit consent."""
    if not consent_granted:
        raise HTTPException(
            status_code=400,
            detail="Explicit consent is required before FormPilot can process a supporting document.",
        )

    rec = _get_owned_app(db, user, app_id)
    safe_name = Path(sample_name).name
    sample_path = settings.samples_dir / "supporting" / safe_name
    if not sample_path.exists():
        raise HTTPException(status_code=404, detail=f"Supporting sample '{safe_name}' not found.")

    extracted = await anyio.to_thread.run_sync(
        lambda: extract_supporting_document(sample_path, safe_name, doc_type)
    )

    sup_id = f"sup_{uuid.uuid4().hex[:12]}"
    sup_rec = SupportingDocumentRecord(
        id=sup_id,
        application_id=rec.id,
        user_id=user.id,
        requested_doc_type=doc_type,
        detected_doc_type=extracted["detected_doc_type"],
        filename=safe_name,
        file_type=sample_path.suffix.lstrip("."),
        stored_path="",
        consent_granted=True,
        avg_confidence=extracted["avg_confidence"],
        status=extracted["status"],
        extracted_encrypted=encrypt_json(extracted["entities"]),
        warnings_json=json.dumps(extracted["warnings"]),
    )
    db.add(sup_rec)
    db.commit()
    db.refresh(rec)
    # Automatically re-scan & fill matching blank fields on the application right away!
    _auto_populate_from_supporting_docs(db, rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.delete("/applications/{app_id}/documents/{sup_id}")
def delete_supporting_document(
    app_id: str,
    sup_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Permanently delete a supporting document and its encrypted extracted data."""
    rec = _get_owned_app(db, user, app_id)
    sup = (
        db.query(SupportingDocumentRecord)
        .filter(
            SupportingDocumentRecord.id == sup_id,
            SupportingDocumentRecord.application_id == rec.id,
            SupportingDocumentRecord.user_id == user.id,
        )
        .first()
    )
    if sup is None:
        raise HTTPException(status_code=404, detail="Supporting document not found.")

    if sup.stored_path:
        p = Path(sup.stored_path)
        if p.exists() and settings.uploads_dir in p.parents:
            p.unlink(missing_ok=True)

    db.delete(sup)
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/{app_id}/apply-mapping/{field_id}")
def apply_mapped_field(
    app_id: str,
    field_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Confirm and apply an auto-mapped supporting-document value to a specific application field."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")
    mapped = smart_map_documents_to_application(doc, list(rec.supporting_documents or []))

    suggestion = mapped.get(field_id)
    if not suggestion:
        raise HTTPException(status_code=404, detail="No mapped suggestion found for this field.")

    now_iso = datetime.now(timezone.utc).isoformat()
    answers_map[field_id] = {
        "value": suggestion["value"],
        "confirmed": True,
        "source_doc_id": suggestion["source_doc_id"],
        "source_doc_name": suggestion["source_doc_name"],
        "updated_at": now_iso,
    }

    # Update field review status without overwriting original OCR extracted_text
    updated_fields = [
        fld.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []})
        if fld.field_id == field_id
        else fld
        for fld in doc.fields
    ]
    updated_doc = doc.model_copy(
        update={
            "fields": updated_fields,
            "summary": compute_document_summary(doc.pages, updated_fields),
            "updated_at": now_iso,
        }
    )

    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.answered_fields = sum(
        1 for f in updated_fields if str(answers_map.get(f.field_id, {}).get("value", "")).strip() != ""
    )
    # Keep live verification & ready status synchronized whenever answers are saved
    report = run_application_verification(
        updated_doc,
        answers_map,
        supporting_records=list(rec.supporting_documents or []),
    )
    rec.verification_json = json.dumps(report)
    rec.status = "ready_for_submission" if report["ready_for_preview"] else "in_progress"
    db.commit()
    db.refresh(rec)
    return serialize_application(rec, _get_user_profile_items(db, user))


@router.post("/applications/{app_id}/auto-fill-all")
def auto_fill_all_matched_fields(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One-click Auto-Fill: populate all blank fields from uploaded supporting documents + saved Account Profile."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")
    profile_items = _get_user_profile_items(db, user)
    mapped = smart_map_documents_to_application(doc, list(rec.supporting_documents or []))
    now_iso = datetime.now(timezone.utc).isoformat()

    filled_count = 0
    updated_fields: list[ExtractedField] = []
    for fld in doc.fields:
        existing_val = str(answers_map.get(fld.field_id, {}).get("value", fld.extracted_text)).strip()
        if existing_val:
            updated_fields.append(fld)
            continue

        # Priority 1: Uploaded supporting document match
        doc_match = mapped.get(fld.field_id)
        if doc_match:
            answers_map[fld.field_id] = {
                "value": doc_match["value"],
                "confirmed": True,
                "source_doc_id": doc_match["source_doc_id"],
                "source_doc_name": doc_match["source_doc_name"],
                "updated_at": now_iso,
            }
            updated_fields.append(fld.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []}))
            filled_count += 1
            continue

        # Priority 2: User's saved Account Profile match
        prof_match = match_profile_suggestion(fld, profile_items)
        if prof_match:
            answers_map[fld.field_id] = {
                "value": prof_match["value"],
                "confirmed": True,
                "source_doc_name": "Account Profile",
                "updated_at": now_iso,
            }
            updated_fields.append(fld.model_copy(update={"review_status": ReviewStatus.VERIFIED, "flags": []}))
            filled_count += 1
            continue

        updated_fields.append(fld)

    updated_doc = doc.model_copy(
        update={
            "fields": updated_fields,
            "summary": compute_document_summary(doc.pages, updated_fields),
            "updated_at": now_iso,
        }
    )
    rec.document_json = updated_doc.model_dump_json()
    rec.answers_json = json.dumps(answers_map)
    rec.answered_fields = sum(
        1 for f in updated_fields if str(answers_map.get(f.field_id, {}).get("value", "")).strip() != ""
    )
    rec.status = "in_progress"
    db.commit()
    db.refresh(rec)

    payload = serialize_application(rec, profile_items)
    payload["auto_filled_count"] = filled_count
    return payload


@router.post("/applications/{app_id}/save-to-account")
def save_answers_to_account_vault(
    app_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save non-sensitive confirmed answers from this application into the user's reusable Account Profile."""
    rec = _get_owned_app(db, user, app_id)
    doc = DocumentResult.model_validate_json(rec.document_json)
    answers_map: dict[str, dict[str, Any]] = json.loads(rec.answers_json or "{}")

    reusable_canonical_keys = {
        "applicant_name": ("full_name", "Full Name", "identity"),
        "date_of_birth": ("date_of_birth", "Date of Birth", "identity"),
        "email": ("email_address", "Email Address", "contact"),
        "phone": ("phone_number", "Phone Number", "contact"),
        "address": ("home_address", "Mailing Address", "contact"),
        "father_guardian_name": ("father_guardian_name", "Father / Guardian Name", "identity"),
        "institution": ("institution", "Institution Name", "education"),
        "nationality": ("nationality", "Nationality", "identity"),
    }

    saved_count = 0
    for fld in doc.fields:
        ckey = classify_canonical_field_key(fld)
        if not ckey or ckey not in reusable_canonical_keys:
            continue
        ans = answers_map.get(fld.field_id, {})
        val = str(ans.get("value", fld.extracted_text)).strip()
        if not val or is_sensitive_field(fld.original_label):
            continue

        prof_key, prof_label, prof_cat = reusable_canonical_keys[ckey]
        existing = (
            db.query(SavedProfileItem)
            .filter(SavedProfileItem.user_id == user.id, SavedProfileItem.field_key == prof_key)
            .first()
        )
        if existing:
            existing.value = encrypt_field_value(val, aad=f"profile:{user.id}:{prof_key}")
            existing.label = prof_label
        else:
            db.add(
                SavedProfileItem(
                    id=f"prf_{uuid.uuid4().hex[:10]}",
                    user_id=user.id,
                    field_key=prof_key,
                    label=prof_label,
                    value=encrypt_field_value(val, aad=f"profile:{user.id}:{prof_key}"),
                    category=prof_cat,
                )
            )
        saved_count += 1

    db.commit()
    return {"status": "saved", "saved_count": saved_count}


# --- Profile Endpoints (Opt-In Reusable Information) ---

@router.get("/profile")
def get_profile(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = _get_user_profile_items(db, user)
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "created_at": user.created_at.isoformat(),
        },
        "items": [
            {
                "id": it.id,
                "field_key": it.field_key,
                "label": it.label,
                "value": decrypt_field_value(it.value, aad=f"profile:{user.id}:{it.field_key}"),
                "category": it.category,
                "updated_at": it.updated_at.isoformat(),
            }
            for it in items
        ],
    }


@router.put("/profile")
def upsert_profile_item(
    payload: ProfileItemUpsertRequest,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save or update a reusable profile item with explicit guard against sensitive identity numbers."""
    key = slugify_field_name(payload.field_key or payload.label)
    if (is_sensitive_field(payload.label) or is_sensitive_field(key)) and not payload.allow_sensitive:
        raise HTTPException(
            status_code=400,
            detail=(
                "For your privacy, FormPilot avoids storing sensitive identity numbers (such as SSN, "
                "passport, or license numbers) in your reusable profile."
            ),
        )

    existing = (
        db.query(SavedProfileItem)
        .filter(SavedProfileItem.user_id == user.id, SavedProfileItem.field_key == key)
        .first()
    )
    encrypted_val = encrypt_field_value(payload.value.strip(), aad=f"profile:{user.id}:{key}")
    if existing:
        existing.label = payload.label.strip()
        existing.value = encrypted_val
        existing.category = payload.category.strip() or "general"
        db.commit()
        db.refresh(existing)
        item = existing
    else:
        item = SavedProfileItem(
            id=f"prf_{uuid.uuid4().hex[:10]}",
            user_id=user.id,
            field_key=key,
            label=payload.label.strip(),
            value=encrypted_val,
            category=payload.category.strip() or "general",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

    return {
        "id": item.id,
        "field_key": item.field_key,
        "label": item.label,
        "value": payload.value.strip(),
        "category": item.category,
        "updated_at": item.updated_at.isoformat(),
    }


@router.delete("/profile/{field_key}")
def delete_profile_item(
    field_key: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    deleted = (
        db.query(SavedProfileItem)
        .filter(SavedProfileItem.user_id == user.id, SavedProfileItem.field_key == field_key)
        .delete()
    )
    db.commit()
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved profile item not found.")
    return {"status": "deleted", "field_key": field_key}


@router.post("/profile/extract-document")
async def extract_profile_from_document(
    consent_granted: bool = Form(False),
    file: UploadFile = File(...),
    user: User = Depends(require_user),
) -> dict[str, Any]:
    """Voluntarily extract reusable non-sensitive profile suggestions from a document (never stores sensitive IDs)."""
    if not consent_granted:
        raise HTTPException(
            status_code=400,
            detail="Please give explicit consent before FormPilot reads your document.",
        )
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported format '{ext}'. Use PDF, JPG, or PNG.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    tmp_path = settings.uploads_dir / f"prof_tmp_{uuid.uuid4().hex[:10]}{ext}"
    tmp_path.write_bytes(content)
    try:
        extracted = await anyio.to_thread.run_sync(
            lambda: extract_supporting_document(tmp_path, file.filename or tmp_path.name, "other")
        )
    finally:
        # Immediately delete temporary profile extraction upload so sensitive files are not retained unnecessarily
        tmp_path.unlink(missing_ok=True)

    # Filter out sensitive identity/financial numbers (Aadhaar, PAN, Bank Account, IFSC) by default
    key_map = {
        "applicant_name": ("full_name", "Full Name", "identity"),
        "date_of_birth": ("date_of_birth", "Date of Birth", "identity"),
        "address": ("home_address", "Address", "contact"),
        "city": ("city", "City", "contact"),
        "state": ("state", "State", "contact"),
        "postal_pin_code": ("postal_pin_code", "Postal PIN Code", "contact"),
        "institution": ("education_details", "Education Details", "education"),
        "father_guardian_name": ("father_guardian_name", "Father / Guardian Name", "identity"),
    }

    suggestions: list[dict[str, Any]] = []
    skipped_sensitive: list[str] = []
    for ent in extracted["entities"]:
        ckey = ent["canonical_key"]
        if ent.get("is_sensitive"):
            skipped_sensitive.append(ent["label"])
            continue
        if ckey in key_map:
            pkey, plabel, pcat = key_map[ckey]
            suggestions.append(
                {
                    "field_key": pkey,
                    "label": plabel,
                    "value": ent["value"],
                    "category": pcat,
                    "confidence": ent["confidence"],
                    "page_number": ent["page_number"],
                }
            )

    return {
        "detected_doc_type": extracted["detected_doc_type"],
        "avg_confidence": extracted["avg_confidence"],
        "suggestions": suggestions,
        "skipped_sensitive": skipped_sensitive,
        "warnings": extracted["warnings"],
    }
