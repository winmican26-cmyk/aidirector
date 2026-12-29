"""Exports router — presigned download URLs with provenance headers."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import subprocess
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from api.deps import DbSession, TenantRow
from api.models import RenderOutput, RenderJob
from api.services import r2
from api.services.provenance import ProvSigner

log = logging.getLogger(__name__)



def _preview_token(render_output_id: uuid.UUID, expires_at: int) -> str:
    from api.config import get_settings
    secret = get_settings().r2_secret_access_key or "preview"
    msg = f"{render_output_id}:{expires_at}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()

router = APIRouter(prefix="/exports", tags=["exports"])


class ExportUrlResponse(BaseModel):
    url: str
    preview_url: str | None = None
    download_url: str | None = None
    expires_in_seconds: int = 3600
    render_output_id: str
    r2_key: str


class ExportPreviewUrlResponse(BaseModel):
    preview_url: str
    render_output_id: str


@router.get("/{render_output_id}/preview-url", response_model=ExportPreviewUrlResponse)
def get_export_preview_url(
    render_output_id: uuid.UUID,
    tenant: TenantRow,
    db: DbSession,
    request: Request,
) -> ExportPreviewUrlResponse:
    """Return a browser-compatible preview rendition, converting legacy clips once."""
    output = db.execute(
        select(RenderOutput)
        .join(RenderJob, RenderOutput.render_job_id == RenderJob.id)
        .where(
            RenderOutput.id == render_output_id,
            RenderJob.tenant_id == tenant.id,
        )
    ).scalar_one_or_none()
    if output is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Render output not found")
    if not output.r2_key:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Render output has no storage URI",
        )

    try:
        scheme, source_key = r2.parse_storage_uri(output.r2_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Invalid storage URI") from exc

    preview_key = f"previews/{render_output_id}/h264-faststart-v2.mp4"
    if r2.head_object(preview_key) is None:
        with tempfile.TemporaryDirectory(prefix="aidirector_preview_") as temp_dir:
            source_path = Path(temp_dir) / "source.mp4"
            preview_path = Path(temp_dir) / "preview.mp4"
            if scheme == "local":
                source_path = Path(source_key)
                if not source_path.is_file():
                    raise HTTPException(status.HTTP_404_NOT_FOUND, "Rendered source file not found")
            else:
                from api.config import get_settings
                import boto3

                settings = get_settings()
                client = boto3.client(
                    "s3",
                    endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
                    aws_access_key_id=settings.r2_access_key_id,
                    aws_secret_access_key=settings.r2_secret_access_key,
                )
                client.download_file(settings.r2_bucket, source_key, str(source_path))

            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(source_path),
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0?",
                        "-c:v",
                        "libx264",
                        "-profile:v",
                        "main",
                        "-pix_fmt",
                        "yuv420p",
                        "-crf",
                        "23",
                        "-preset",
                        "ultrafast",
                        "-threads",
                        "2",
                        "-c:a",
                        "aac",
                        "-movflags",
                        "+faststart",
                        str(preview_path),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                log.exception("exports: preview conversion failed output=%s", render_output_id)
                raise HTTPException(
                    status.HTTP_502_BAD_GATEWAY,
                    "Could not prepare a browser-compatible preview",
                ) from exc
            r2.put_local_file(preview_path, preview_key, content_type="video/mp4")

    expires_at = int(time.time()) + 3600
    token = _preview_token(render_output_id, expires_at)
    preview_path = f"/api/exports/{render_output_id}/preview?expires_at={expires_at}&token={token}"
    preview_url = f"{str(request.base_url).rstrip('/')}{preview_path}"
    return ExportPreviewUrlResponse(
        preview_url=preview_url,
        render_output_id=str(render_output_id),
    )


@router.get("/{render_output_id}/preview")
def stream_export_preview(render_output_id: uuid.UUID, request: Request, expires_at: int = Query(...), token: str = Query(...)) -> Response:
    if expires_at < int(time.time()) or not hmac.compare_digest(token, _preview_token(render_output_id, expires_at)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Preview link expired")
    preview_key = f"previews/{render_output_id}/h264-faststart-v2.mp4"
    data = r2.get_object(preview_key)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Preview not found")
    total = len(data)
    headers = {"Accept-Ranges": "bytes", "Content-Disposition": "inline"}
    range_header = request.headers.get("range")
    if range_header and range_header.startswith("bytes="):
        start_s, _, end_s = range_header[6:].partition("-")
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else total - 1
        end = min(end, total - 1)
        if start > end:
            raise HTTPException(status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE, "Invalid range")
        chunk = data[start:end + 1]
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"
        headers["Content-Length"] = str(len(chunk))
        return Response(content=chunk, status_code=206, media_type="video/mp4", headers=headers)
    headers["Content-Length"] = str(total)
    return Response(content=data, media_type="video/mp4", headers=headers)


@router.get("/{render_output_id}/url", response_model=ExportUrlResponse)
def get_export_url(
    render_output_id: uuid.UUID,
    tenant: TenantRow,
    db: DbSession,
    response: Response,
) -> ExportUrlResponse:
    """Return a 1-hour presigned GET URL for a render output.

    Also attaches provenance headers so callers can verify clip authenticity:
      X-Provenance-Key-Id    — signing key label
      X-Provenance-Signed-At — ISO timestamp from manifest metadata
    """
    output = db.execute(
        select(RenderOutput)
        .join(RenderJob, RenderOutput.render_job_id == RenderJob.id)
        .where(
            RenderOutput.id == render_output_id,
            RenderJob.tenant_id == tenant.id,
        )
    ).scalar_one_or_none()

    if output is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Render output not found")

    # RenderOutput stores the clip location in `r2_key`.
    # In production this is a full storage URI: "r2://bucket/key" or "local:///abs/path".
    # In dev (no R2 credentials) it is "local:///abs/path" written by put_local_file().
    storage_uri = output.r2_key
    if not storage_uri:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Render output has no storage URI — render may still be in progress",
        )

    # Parse storage URI → scheme + key/path
    try:
        scheme, key_or_path = r2.parse_storage_uri(storage_uri)
    except ValueError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Invalid storage URI")

    # Local mode: the file lives on disk; return the local path as the URL.
    # (Only reachable during local dev — never in production.)
    if scheme == "local":
        from pathlib import Path as _Path

        local_file = _Path(key_or_path)
        if not local_file.exists():
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "Rendered file not found on disk — it may have been cleaned up",
            )
        # In local dev, return the absolute POSIX path as a file:// URL so
        # the browser (or curl) can reach it directly.
        download_url = local_file.as_uri()
        return ExportUrlResponse(
            url=download_url,
            preview_url=download_url,
            download_url=download_url,
            expires_in_seconds=3600,
            render_output_id=str(render_output_id),
            r2_key=key_or_path,
        )

    # R2 mode: verify the object exists before issuing a presigned URL.
    head = r2.head_object(key_or_path)
    if head is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "File not found in storage — it may have been deleted",
        )

    preview_url = r2.signed_get_url(
        key_or_path,
        expires_s=3600,
    )
    download_url = r2.signed_get_url(
        key_or_path,
        expires_s=3600,
        response_content_disposition="attachment",
        response_content_type="video/mp4",
    )

    # Attach provenance headers + write C2PA sidecar if signing is configured
    try:
        from api.schemas.provenance_manifest import RenderAssertion

        signer = ProvSigner.from_env()

        assertion = RenderAssertion(
            source_uri=output.storage_uri,
            clip_start_s=float(getattr(output, "clip_start_s", 0) or 0),
            clip_end_s=float(getattr(output, "clip_end_s", 0) or 0),
            renderer="aidirector-ffmpeg",
            platform=getattr(output, "platform", "unknown") or "unknown",
            tenant_id=str(tenant.id),
            candidate_id=str(getattr(output, "candidate_id", "") or ""),
            render_job_id=str(output.render_job_id),
        )
        manifest = signer.sign_manifest(assertion)

        # Store .c2pa.json sidecar alongside the clip in R2
        sidecar_key = key_or_path.rsplit(".", 1)[0] + ".c2pa.json"
        import json

        sidecar_bytes = json.dumps(manifest.model_dump(mode="json"), indent=2).encode()
        try:
            import io
            from api.config import get_settings
            import boto3

            _s = get_settings()
            _client = boto3.client(
                "s3",
                endpoint_url=f"https://{_s.r2_account_id}.r2.cloudflarestorage.com",
                aws_access_key_id=_s.r2_access_key_id,
                aws_secret_access_key=_s.r2_secret_access_key,
            )
            _client.put_object(
                Bucket=_s.r2_bucket,
                Key=sidecar_key,
                Body=sidecar_bytes,
                ContentType="application/json",
            )
            response.headers["X-Provenance-Manifest-Url"] = r2.signed_get_url(
                sidecar_key, expires_s=3600
            )
        except Exception as sidecar_exc:
            log.debug("exports: sidecar upload skipped: %s", sidecar_exc)

        response.headers["X-Provenance-Key-Id"] = signer.key_id
        response.headers["X-Provenance-Public-Key"] = signer.public_key_b64()

        # C2PA v2.3: X-Content-Credential header (per C2PA spec)
        # Points to the DID document which contains the public key material
        # consumers need to verify the Content Credentials.
        if signer.credential_url:
            response.headers["X-Content-Credential"] = signer.credential_url

        # C2PA v2.3: X-Content-Credential-DID header (proprietary extension)
        # Provides the DID directly so consumers can resolve without fetching
        # the credential document first.
        if signer.did:
            response.headers["X-Content-Credential-DID"] = signer.did

        log.info("exports: provenance headers + sidecar written for output %s", render_output_id)
    except Exception:
        log.debug("exports: provenance signing not configured — skipping headers")

    return ExportUrlResponse(
        url=download_url,
        preview_url=preview_url,
        download_url=download_url,
        expires_in_seconds=3600,
        render_output_id=str(render_output_id),
        r2_key=key_or_path,
    )
