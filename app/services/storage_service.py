"""S3-compatible object storage: presigned uploads, HLS key building, uploads.

Two credential paths meet here:
  * ``presign_upload`` issues a short-lived, single-key, content-type-scoped
    PUT URL for the *client* to upload a raw file directly.
  * ``upload_file`` / ``upload_bytes`` use the server-side credentials the
    transcoding worker holds to write HLS output back under the ``hls/`` prefix.
"""
from __future__ import annotations

import hashlib
import uuid

import boto3
from botocore.config import Config

from app.config import settings


def _client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url or None,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4"),
    )


def raw_object_key(track_id: uuid.UUID, content_type: str) -> str:
    ext = {
        "audio/mpeg": "mp3",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/flac": "flac",
    }.get(content_type, "bin")
    return f"raw/{track_id}/original.{ext}"


def hls_prefix(track_id: uuid.UUID, transcode_version: str) -> str:
    return f"hls/{track_id}/{transcode_version}"


def hls_master_key(track_id: uuid.UUID, transcode_version: str) -> str:
    return f"{hls_prefix(track_id, transcode_version)}/master.m3u8"


def transcode_version_for(raw_key: str, ffmpeg_profile: str) -> str:
    """Content-addressed version segment.

    Hashing the source key together with the ffmpeg parameter set means any
    change to either yields a new immutable output path — the CDN can cache
    segments forever and a re-transcode never overwrites an old rendition.
    """
    digest = hashlib.sha256(f"{raw_key}|{ffmpeg_profile}".encode()).hexdigest()
    return digest[:16]


def presign_upload(key: str, content_type: str) -> str:
    """Presigned PUT scoped to a single key, content type, and short expiry."""
    return _client().generate_presigned_url(
        ClientMethod="put_object",
        Params={
            "Bucket": settings.s3_bucket,
            "Key": key,
            "ContentType": content_type,
        },
        ExpiresIn=settings.presign_expiry_seconds,
    )


def download_file(key: str, dest_path: str) -> None:
    _client().download_file(settings.s3_bucket, key, dest_path)


def upload_file(local_path: str, key: str, content_type: str) -> None:
    _client().upload_file(
        local_path,
        settings.s3_bucket,
        key,
        ExtraArgs={"ContentType": content_type},
    )


def cdn_url(key: str) -> str:
    return f"{settings.cdn_base_url.rstrip('/')}/{key}"
