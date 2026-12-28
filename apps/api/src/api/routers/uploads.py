"""Uploads router — first half of the MVP loop.

POST /api/uploads creates an Upload row and returns the presign payload.
Clients PUT the file to R2 directly using the returned URL, then POST
/api/uploads/{id}/complete to mark it ready.
"""

from __future__ import annotations

import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from api.deps import Claims, DbSession, TenantRow
from api.models import Upload, UploadStatus, User, UsageEventType
from api.rate_limit import limiter
from api.services import r2
from api.services.usage_events import emit_usage_event

router = APIRouter(prefix="/uploads", tags=["uploads"])
_UPLOAD_MIME_TYPES = {
    ".mp4": {"video/mp4"},
    ".mov": {"video/quicktime"},
    ".mkv": {"video/x-matroska", "video/mkv"},
}
_MAX_UPLOAD_BYTES = 2_200_000_000


class PresignRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = "video/mp4"
    size_bytes: int = Field(gt=0, le=_MAX_UPLOAD_BYTES)
    sport: str = "football"

    @field_validator("filename")
    @classmethod
    def filename_must_be_a_basename(cls, value: str) -> str:
        name = PurePosixPath(value.replace("\\", "/")).name
        if not name or name in {".", ".."}:
            raise ValueError("filename must contain a file name")
        return name

    @field_validator("content_type")
    @classmethod
    def content_type_must_be_video(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized.startswith("video/"):
            raise ValueError("content_type must be a supported video MIME type")
        return normalized

    @model_validator(mode="after")
    def filename_and_content_type_must_match(self) -> PresignRequest:
        suffix = PurePosixPath(self.filename).suffix.lower()
        allowed_types = _UPLOAD_MIME_TYPES.get(suffix)
        if allowed_types is None:
            raise ValueError("Unsupported video extension. Use MP4, MOV, or MKV.")
        if "content_type" not in self.model_fields_set:
            self.content_type = sorted(allowed_types)[0]
        if self.content_type not in allowed_types:
            raise ValueError(f"content_type must match the {suffix[1:].upper()} file extension")
        return self


class PresignResponse(BaseModel):
    upload_id: str
    r2_key: str
    url: str
    fields: dict[str, str]


class UploadView(BaseModel):
    id: str
    tenant_id: str
    filename: str
    r2_key: str
    bytes: int | None
    duration_s: float | None
    sport: str
    status: str
    error: str | None = None
    created_at: str


@router.post("/presign", response_model=PresignResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def presign(
    request: Request,
    req: PresignRequest,
    tenant: TenantRow,
    claims: Claims,
    db: DbSession,
) -> PresignResponse:
    """Create Upload row + return presigned R2 URL.

    Persist the upload contract and return a mode-aware presigned URL.
    """
    from api.services.billing import check_match_quota

    plan = getattr(tenant, "plan", "starter") or "starter"
    check_match_quota(db, tenant_id=str(tenant.id), plan=plan)
    if not r2.is_r2_configured():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Upload storage is not configured. Contact support or retry later.",
        )

    upload_id = uuid.uuid4()
    r2_key = f"tenant/{tenant.id}/upload/{upload_id}/{req.filename}"
    try:
        presigned_url = r2.presign_put(r2_key, content_type=req.content_type, expires_s=900)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception("uploads: presign failed for upload %s", upload_id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Could not prepare upload storage. Please retry.",
        ) from exc

    user = db.execute(select(User).where(User.firebase_uid == claims.user_id)).scalar_one_or_none()

    upload = Upload(
        id=upload_id,
        tenant_id=tenant.id,
        user_id=user.id if user else None,
        r2_key=r2_key,
        filename=req.filename,
        bytes=req.size_bytes,
        sport=req.sport,
        status=UploadStatus.PENDING.value,
        upload_metadata={"content_type": req.content_type},
    )
    db.add(upload)

    emit_usage_event(
        db,
        tenant_id=tenant.id,
        upload_id=upload_id,
        event_type=UsageEventType.UPLOAD_CREATED,
        unit="upload",
        metadata={"filename": req.filename, "size_bytes": req.size_bytes},
    )
    db.commit()

    return PresignResponse(
        upload_id=str(upload_id),
        r2_key=r2_key,
        url=presigned_url,
        fields={},
    )


@router.post("/{upload_id}/complete", response_model=UploadView)
def mark_complete(
    upload_id: uuid.UUID,
    tenant: TenantRow,
    db: DbSession,
) -> UploadView:
    """Client calls this after PUT to R2 succeeds.

    Verifies the object actually landed in R2 before marking READY.
    In dev mode (no R2 creds) the head-check is skipped gracefully.
    """
    upload = db.execute(
        select(Upload).where(Upload.id == upload_id, Upload.tenant_id == tenant.id)
    ).scalar_one_or_none()
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found")

    try:
        head = r2.head_object(upload.r2_key)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception(
            "uploads: storage verification failed for upload %s", upload_id
        )
        _mark_upload_failed(upload, "Storage verification failed; please retry completion.")
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Could not verify the uploaded file in storage. Please retry.",
        ) from exc
    if head is None:
        _mark_upload_failed(upload, "The uploaded file was not found in storage.")
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "File not found in storage — upload may not have completed",
        )

    actual_size = int(head.get("ContentLength") or 0)
    expected_size = upload.bytes
    if actual_size <= 0 or (expected_size is not None and actual_size != expected_size):
        _mark_upload_failed(upload, "Uploaded file size does not match the requested size.")
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Uploaded file size does not match the selected file.",
        )

    expected_content_type = str((upload.upload_metadata or {}).get("content_type") or "")
    actual_content_type = str(head.get("ContentType") or "")
    if actual_content_type and actual_content_type.lower() != expected_content_type.lower():
        _mark_upload_failed(upload, "Uploaded file content type does not match the requested type.")
        db.commit()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Uploaded file content type does not match the selected file.",
        )

    upload.status = UploadStatus.READY.value
    upload.bytes = actual_size
    upload.upload_metadata = {
        **(upload.upload_metadata or {}),
        "error": None,
    }
    db.commit()
    return _serialize(upload)


@router.get("", response_model=list[UploadView])
def list_uploads(tenant: TenantRow, db: DbSession) -> list[UploadView]:
    rows = (
        db.execute(
            select(Upload).where(Upload.tenant_id == tenant.id).order_by(Upload.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize(u) for u in rows]


@router.get("/{upload_id}", response_model=UploadView)
def get_upload(upload_id: uuid.UUID, tenant: TenantRow, db: DbSession) -> UploadView:
    upload = db.execute(
        select(Upload).where(Upload.id == upload_id, Upload.tenant_id == tenant.id)
    ).scalar_one_or_none()
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found")
    return _serialize(upload)


def _serialize(upload: Upload) -> UploadView:
    return UploadView(
        id=str(upload.id),
        tenant_id=str(upload.tenant_id),
        filename=upload.filename,
        r2_key=upload.r2_key,
        bytes=upload.bytes,
        duration_s=upload.duration_s,
        sport=upload.sport,
        status=upload.status,
        error=(upload.upload_metadata or {}).get("error"),
        created_at=upload.created_at.isoformat(),
    )


def _mark_upload_failed(upload: Upload, error: str) -> None:
    upload.status = UploadStatus.FAILED.value
    upload.upload_metadata = {**(upload.upload_metadata or {}), "error": error}
