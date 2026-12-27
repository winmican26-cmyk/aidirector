"""
Storage backend abstraction — local filesystem (dev) or AWS S3 (production).

Environment variables:
    STORAGE_BACKEND   "local" (default) or "s3"
    AWS_S3_BUCKET     Required when STORAGE_BACKEND=s3
    AWS_REGION        AWS region (default: us-east-1)

S3 dependency (only needed in production):
    pip install boto3

Usage:
    from football_pipeline.storage import get_storage_backend
    storage = get_storage_backend()
    key = storage.save(Path("/tmp/clip.mp4"), "jobs/abc/clips/clip_001.mp4")
    url = storage.url(key)          # local → /api/files/...  |  S3 → presigned URL
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


# ─── Local filesystem (default, zero-config) ─────────────────────────────────

class LocalStorage:
    """Stores files on the local filesystem. No extra dependencies needed."""

    def save(self, src: Path | str, dest_key: str) -> str:
        """Copy src to dest_key (a relative path under workspace). Returns dest_key."""
        dest = Path(dest_key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), dest)
        return str(dest)

    def url(self, key: str) -> str:
        """Return an API path suitable for the frontend to fetch this file."""
        return f"/api/files/{key}"

    def exists(self, key: str) -> bool:
        return Path(key).exists()

    def delete(self, key: str) -> None:
        p = Path(key)
        if p.exists():
            p.unlink()


# ─── AWS S3 (production) ──────────────────────────────────────────────────────

class S3Storage:
    """
    Stores files in AWS S3.
    Requires: pip install boto3
    Env vars: AWS_S3_BUCKET, AWS_REGION (optional, default us-east-1)
    AWS credentials are read from the standard boto3 chain:
      AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY  or  IAM instance role.
    """

    def __init__(self) -> None:
        self.bucket = os.getenv("AWS_S3_BUCKET", "")
        self.region = os.getenv("AWS_REGION", "us-east-1")
        if not self.bucket:
            raise ValueError(
                "AWS_S3_BUCKET env var is required when STORAGE_BACKEND=s3"
            )

    def _client(self):
        try:
            import boto3  # type: ignore[import]
        except ImportError as exc:
            raise ImportError(
                "S3 storage requires boto3. Install with: pip install boto3"
            ) from exc
        return boto3.client("s3", region_name=self.region)

    def save(self, src: Path | str, dest_key: str) -> str:
        """Upload src to S3 at dest_key. Returns dest_key."""
        self._client().upload_file(str(src), self.bucket, dest_key)
        return dest_key

    def url(self, key: str, expires_in: int = 3600) -> str:
        """Return a presigned URL valid for expires_in seconds."""
        return self._client().generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError  # type: ignore[import]
        try:
            self._client().head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def delete(self, key: str) -> None:
        self._client().delete_object(Bucket=self.bucket, Key=key)


# ─── Factory ──────────────────────────────────────────────────────────────────

def get_storage_backend() -> LocalStorage | S3Storage:
    """Return the configured storage backend (reads STORAGE_BACKEND env var)."""
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        return S3Storage()
    return LocalStorage()
