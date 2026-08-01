"""Artist registration and login."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.artist import Artist
from app.security import create_access_token, hash_password, verify_password


class AuthError(Exception):
    pass


async def register_artist(
    db: AsyncSession, email: str, password: str, display_name: str
) -> Artist:
    existing = await db.scalar(select(Artist).where(Artist.email == email))
    if existing is not None:
        raise AuthError("email already registered")

    artist = Artist(
        email=email,
        password_hash=hash_password(password),
        display_name=display_name,
    )
    db.add(artist)
    await db.commit()
    await db.refresh(artist)
    return artist


async def authenticate(db: AsyncSession, email: str, password: str) -> str:
    artist = await db.scalar(select(Artist).where(Artist.email == email))
    if artist is None or not verify_password(password, artist.password_hash):
        raise AuthError("invalid credentials")
    return create_access_token(subject=str(artist.id))
