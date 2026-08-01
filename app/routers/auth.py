from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import current_artist
from app.models.artist import Artist
from app.schemas.auth import (
    ArtistResponse,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
)
from app.services import auth_service
from app.services.auth_service import AuthError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=ArtistResponse, status_code=201)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    try:
        artist = await auth_service.register_artist(
            db, body.email, body.password, body.display_name
        )
    except AuthError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return ArtistResponse(
        id=str(artist.id),
        email=artist.email,
        display_name=artist.display_name,
        payouts_enabled=artist.payouts_enabled,
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    try:
        token = await auth_service.authenticate(db, body.email, body.password)
    except AuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    return TokenResponse(access_token=token)


@router.get("/me", response_model=ArtistResponse)
async def me(artist: Artist = Depends(current_artist)):
    return ArtistResponse(
        id=str(artist.id),
        email=artist.email,
        display_name=artist.display_name,
        payouts_enabled=artist.payouts_enabled,
    )
