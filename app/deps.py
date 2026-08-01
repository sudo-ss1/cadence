"""FastAPI dependencies."""
from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.artist import Artist
from app.security import decode_access_token

_bearer = HTTPBearer(auto_error=True)


async def current_artist(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> Artist:
    """Resolve the authenticated artist from the bearer token.

    Nothing is inferred from a client-supplied ID — identity comes only from a
    valid signed token mapped to a real artist record.
    """
    payload = decode_access_token(credentials.credentials)
    if payload is None or "sub" not in payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")
    try:
        artist_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid token subject"
        ) from exc

    artist = await db.get(Artist, artist_id)
    if artist is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown artist")
    return artist
