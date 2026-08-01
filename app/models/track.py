from __future__ import annotations

import enum
import uuid

from sqlalchemy import BigInteger, Enum, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class TrackStatus(str, enum.Enum):
    uploading = "uploading"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class Track(Base, TimestampMixin):
    __tablename__ = "tracks"

    id: Mapped[uuid.UUID] = uuid_pk()
    artist_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("artists.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[TrackStatus] = mapped_column(
        Enum(TrackStatus, name="track_status"),
        nullable=False,
        server_default=TrackStatus.uploading.value,
    )

    # Raw upload.
    raw_object_key: Mapped[str | None] = mapped_column(String, nullable=True)
    raw_content_type: Mapped[str | None] = mapped_column(String, nullable=True)

    # Transcoded (content-addressed) output.
    transcode_version: Mapped[str | None] = mapped_column(String, nullable=True)
    hls_master_key: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Aggregate only — deliberately NOT attributed to individual listeners.
    play_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )

    transcode_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    failure_reason: Mapped[str | None] = mapped_column(String, nullable=True)
