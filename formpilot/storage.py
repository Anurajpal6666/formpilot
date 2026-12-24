"""Persistent JSON document store with manual correction audit trail.

Designed as a clean repository boundary ready for PostgreSQL integration in Phase 2.
"""

from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from formpilot.config import settings
from formpilot.field_extraction import slugify_field_name
from formpilot.schemas import (
    DocumentListItem,
    DocumentResult,
    ExtractedField,
    ExtractionSource,
    FieldCorrectionRequest,
    ManualCorrectionRecord,
    NewFieldRequest,
    ReviewStatus,
)
from formpilot.validation import compute_document_summary

logger = logging.getLogger(__name__)


class DocumentStore:
    """File-backed JSON repository for processed documents and manual edits."""

    def __init__(self, documents_dir: Path | None = None, previews_dir: Path | None = None) -> None:
        self.documents_dir = documents_dir or settings.documents_dir
        self.previews_dir = previews_dir or settings.previews_dir
        self.documents_dir.mkdir(parents=True, exist_ok=True)

    def _doc_path(self, document_id: str) -> Path:
        safe_id = "".join(ch for ch in document_id if ch.isalnum() or ch in ("_", "-"))
        return self.documents_dir / f"{safe_id}.json"

    def save(self, doc: DocumentResult) -> DocumentResult:
        path = self._doc_path(doc.document_id)
        path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
        return doc

    def get(self, document_id: str) -> Optional[DocumentResult]:
        path = self._doc_path(document_id)
        if not path.exists():
            return None
        return DocumentResult.model_validate_json(path.read_text(encoding="utf-8"))

    def list_all(self) -> list[DocumentListItem]:
        items: list[DocumentListItem] = []
        for path in self.documents_dir.glob("*.json"):
            try:
                doc = DocumentResult.model_validate_json(path.read_text(encoding="utf-8"))
                items.append(
                    DocumentListItem(
                        document_id=doc.document_id,
                        filename=doc.filename,
                        file_type=doc.file_type,
                        created_at=doc.created_at,
                        total_pages=doc.summary.total_pages,
                        total_fields=doc.summary.total_fields,
                        needs_review_count=doc.summary.needs_review_count,
                        flagged_count=doc.summary.flagged_count,
                        avg_confidence=doc.summary.avg_confidence,
                    )
                )
            except Exception as exc:
                logger.warning("Skipping unreadable document record %s: %s", path.name, exc)
        items.sort(key=lambda i: i.created_at, reverse=True)
        return items

    def delete(self, document_id: str) -> bool:
        path = self._doc_path(document_id)
        if not path.exists():
            return False
        path.unlink(missing_ok=True)
        preview_folder = self.previews_dir / document_id
        if preview_folder.exists():
            shutil.rmtree(preview_folder, ignore_errors=True)
        return True

    def apply_field_correction(
        self,
        document_id: str,
        field_id: str,
        payload: FieldCorrectionRequest,
    ) -> Optional[DocumentResult]:
        """Apply a reviewer's manual correction or confirmation to a specific field."""
        doc = self.get(document_id)
        if doc is None:
            return None

        target_idx: Optional[int] = None
        for idx, fld in enumerate(doc.fields):
            if fld.field_id == field_id:
                target_idx = idx
                break
        if target_idx is None:
            raise KeyError(f"Field '{field_id}' not found in document '{document_id}'.")

        old = doc.fields[target_idx]
        new_text = old.extracted_text if payload.extracted_text is None else payload.extracted_text
        new_label = old.original_label if payload.original_label is None else payload.original_label.strip()
        new_name = (
            old.field_name
            if payload.field_name is None
            else slugify_field_name(payload.field_name)
        )
        new_type = old.field_type if payload.field_type is None else payload.field_type
        new_req = old.required_status if payload.required_status is None else payload.required_status

        if payload.review_status is not None:
            new_status = payload.review_status
        else:
            new_status = ReviewStatus.MANUALLY_CORRECTED

        record = ManualCorrectionRecord(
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

        # Clear automated uncertainty flags once a human explicitly corrects or verifies the field
        new_flags = (
            []
            if new_status in (ReviewStatus.MANUALLY_CORRECTED, ReviewStatus.VERIFIED)
            else list(old.flags)
        )

        updated_field = old.model_copy(
            update={
                "original_label": new_label,
                "field_name": new_name,
                "field_type": new_type,
                "required_status": new_req,
                "extracted_text": new_text,
                "review_status": new_status,
                "flags": new_flags,
                "correction_history": old.correction_history + [record],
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
        return self.save(updated_doc)

    def add_manual_field(
        self,
        document_id: str,
        payload: NewFieldRequest,
    ) -> Optional[DocumentResult]:
        """Allow a reviewer to manually add a field that automated extraction missed."""
        doc = self.get(document_id)
        if doc is None:
            return None

        page_num = min(payload.page_number, max(1, doc.summary.total_pages))
        new_field = ExtractedField(
            field_id=f"fld_{uuid.uuid4().hex[:10]}",
            field_name=slugify_field_name(payload.field_name or payload.original_label),
            original_label=payload.original_label.strip(),
            field_type=payload.field_type,
            required_status=payload.required_status,
            extracted_text=payload.extracted_text,
            confidence_score=1.0,
            page_number=page_num,
            review_status=ReviewStatus.MANUALLY_CORRECTED,
            source=ExtractionSource.MANUAL,
            flags=[],
            ai_reasoning=payload.note.strip() or "Added manually by reviewer.",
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
        return self.save(updated_doc)


document_store = DocumentStore()
