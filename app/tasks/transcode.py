"""Transcoding task: raw upload -> adaptive-bitrate HLS.

Exponential backoff with jitter on transient failure. A track that exhausts
its retries is marked ``failed`` with a reason rather than left stuck in
``processing``.
"""
from __future__ import annotations

import os
import tempfile
import uuid

from app.db import SyncSessionLocal
from app.logging import bind_context, clear_context, get_logger
from app.models.track import Track, TrackStatus
from app.services import storage_service, transcode_service
from app.services.transcode_service import FFMPEG_PROFILE, TranscodeError
from app.worker import celery_app

log = get_logger(__name__)

MAX_RETRIES = 5


@celery_app.task(
    bind=True,
    autoretry_for=(TranscodeError, OSError),
    retry_backoff=True,      # exponential
    retry_backoff_max=600,
    retry_jitter=True,       # + jitter
    max_retries=MAX_RETRIES,
)
def transcode_track(self, track_id: str) -> None:
    bind_context(track_id=track_id, attempt=self.request.retries + 1)
    try:
        _run(uuid.UUID(track_id))
    except (TranscodeError, OSError) as exc:
        # Final attempt? Mark failed instead of leaving it processing.
        if self.request.retries >= MAX_RETRIES:
            _mark_failed(uuid.UUID(track_id), str(exc))
            log.error("transcode_failed_permanent", error=str(exc))
            return
        log.warning("transcode_retry", error=str(exc))
        raise
    finally:
        clear_context()


def _run(track_id: uuid.UUID) -> None:
    with SyncSessionLocal() as session:
        track = session.get(Track, track_id)
        if track is None or track.raw_object_key is None:
            log.warning("transcode_track_missing")
            return
        track.status = TrackStatus.processing
        track.transcode_attempts += 1
        raw_key = track.raw_object_key
        session.commit()

    version = storage_service.transcode_version_for(raw_key, FFMPEG_PROFILE)

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "source")
        out_dir = os.path.join(tmp, "hls")
        os.makedirs(out_dir)

        storage_service.download_file(raw_key, src)
        duration = transcode_service.probe_duration(src)
        transcode_service.transcode_to_hls(src, out_dir)

        prefix = storage_service.hls_prefix(track_id, version)
        for name in sorted(os.listdir(out_dir)):
            content_type = (
                "application/vnd.apple.mpegurl" if name.endswith(".m3u8")
                else "video/mp2t"
            )
            storage_service.upload_file(
                os.path.join(out_dir, name), f"{prefix}/{name}", content_type
            )

    with SyncSessionLocal() as session:
        track = session.get(Track, track_id)
        if track is None:
            return
        track.transcode_version = version
        track.hls_master_key = storage_service.hls_master_key(track_id, version)
        track.duration_seconds = duration
        track.status = TrackStatus.ready
        track.failure_reason = None
        session.commit()
    log.info("transcode_ready", transcode_version=version)


def _mark_failed(track_id: uuid.UUID, reason: str) -> None:
    with SyncSessionLocal() as session:
        track = session.get(Track, track_id)
        if track is None:
            return
        track.status = TrackStatus.failed
        track.failure_reason = reason[:1000]
        session.commit()
