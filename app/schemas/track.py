from __future__ import annotations

from pydantic import BaseModel, Field


class CreateUploadRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content_type: str


class CreateUploadResponse(BaseModel):
    track_id: str
    upload_url: str
    object_key: str


class TrackResponse(BaseModel):
    id: str
    title: str
    status: str
    duration_seconds: int | None = None
    play_count: int
    failure_reason: str | None = None


class PlaybackResponse(BaseModel):
    track_id: str
    playback_url: str
