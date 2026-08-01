from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import current_artist
from app.models.artist import Artist
from app.models.track import Track, TrackStatus
from app.schemas.track import PlaybackResponse, TrackResponse
from app.services import storage_service

router = APIRouter(prefix="/tracks", tags=["tracks"])


def _to_response(track: Track) -> TrackResponse:
    return TrackResponse(
        id=str(track.id),
        title=track.title,
        status=track.status.value,
        duration_seconds=track.duration_seconds,
        play_count=track.play_count,
        failure_reason=track.failure_reason,
    )


@router.get("", response_model=list[TrackResponse])
async def list_tracks(
    artist: Artist = Depends(current_artist), db: AsyncSession = Depends(get_db)
):
    tracks = await db.scalars(select(Track).where(Track.artist_id == artist.id))
    return [_to_response(t) for t in tracks]


@router.get("/{track_id}", response_model=TrackResponse)
async def get_track(
    track_id: str,
    artist: Artist = Depends(current_artist),
    db: AsyncSession = Depends(get_db),
):
    track = await db.get(Track, track_id)
    if track is None or track.artist_id != artist.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "track not found")
    return _to_response(track)


@router.get("/{track_id}/playback", response_model=PlaybackResponse)
async def playback(track_id: str, db: AsyncSession = Depends(get_db)):
    """Public playback. Returns the CDN URL for the HLS master playlist; the
    API never proxies audio bytes. Increments the aggregate play count only —
    no listener identity is recorded."""
    track = await db.get(Track, track_id)
    if track is None or track.status != TrackStatus.ready or not track.hls_master_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "track not available")

    await db.execute(
        update(Track).where(Track.id == track.id).values(play_count=Track.play_count + 1)
    )
    await db.commit()

    return PlaybackResponse(
        track_id=str(track.id),
        playback_url=storage_service.cdn_url(track.hls_master_key),
    )
