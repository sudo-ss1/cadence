from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.deps import current_artist
from app.models.artist import Artist
from app.models.track import Track, TrackStatus
from app.schemas.track import CreateUploadRequest, CreateUploadResponse
from app.services import storage_service
from app.tasks.transcode import transcode_track

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("", response_model=CreateUploadResponse, status_code=201)
async def create_upload(
    body: CreateUploadRequest,
    artist: Artist = Depends(current_artist),
    db: AsyncSession = Depends(get_db),
):
    if body.content_type not in settings.allowed_content_types:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"unsupported content_type: {body.content_type}",
        )

    track = Track(
        artist_id=artist.id,
        title=body.title,
        status=TrackStatus.uploading,
        raw_content_type=body.content_type,
    )
    db.add(track)
    await db.flush()

    key = storage_service.raw_object_key(track.id, body.content_type)
    track.raw_object_key = key
    await db.commit()

    upload_url = storage_service.presign_upload(key, body.content_type)
    return CreateUploadResponse(
        track_id=str(track.id), upload_url=upload_url, object_key=key
    )


@router.post("/{track_id}/complete", status_code=202)
async def complete_upload(
    track_id: str,
    artist: Artist = Depends(current_artist),
    db: AsyncSession = Depends(get_db),
):
    """Client calls this after the direct-to-storage PUT succeeds; enqueues
    transcoding."""
    track = await db.get(Track, track_id)
    if track is None or track.artist_id != artist.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "track not found")
    transcode_track.delay(str(track.id))
    return {"track_id": str(track.id), "status": "queued"}
