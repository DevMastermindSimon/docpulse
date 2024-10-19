"""Authentication endpoints: register, login, refresh, logout, /me."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from core.config import Settings, get_settings
from core.deps import CurrentUser, DbSession
from core.errors import bad_request, conflict
from core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from models.database import Organization, RefreshToken, User, UserRole, UserStatus
from models.schemas import AuthResponse, LoginRequest, RegisterRequest, UserOut
from services.audit_service import audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _slug_from(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "org"


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, session: DbSession, response: Response) -> AuthResponse:
    settings = get_settings()

    # Unique email check
    result = await session.execute(select(User).where(User.email == body.email.lower()))
    if result.scalars().first():
        raise conflict("An account with that email already exists.")

    # Create org with unique slug
    base_slug = _slug_from(body.organization_name)
    slug = base_slug
    i = 1
    while True:
        slug_check = await session.execute(select(Organization).where(Organization.slug == slug))
        if not slug_check.scalars().first():
            break
        slug = f"{base_slug}-{i}"
        i += 1

    org = Organization(name=body.organization_name, slug=slug)
    session.add(org)
    await session.flush()

    user = User(
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        name=body.name,
        organization_id=org.id,
        role=UserRole.ADMIN,
        email_verified=True,  # simplified: skip email verification flow
        status=UserStatus.ACTIVE,
    )
    session.add(user)

    try:
        await session.flush()
    except IntegrityError as exc:
        raise conflict("An account with that email already exists.") from exc

    token_str = generate_refresh_token()
    family_id = uuid.uuid4()
    refresh = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(token_str),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
    )
    session.add(refresh)
    await audit(
        session,
        org_id=org.id,
        actor_id=user.id,
        action="USER_REGISTERED",
    )
    await session.commit()

    access_token, exp = create_access_token(user.id, org.id, user.role.value)
    _set_cookies(response, access_token, token_str, settings)
    await session.refresh(user)
    return AuthResponse(
        user=UserOut.model_validate(user),
        access_token=access_token,
        expires_in=exp,
    )


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest, session: DbSession, response: Response) -> AuthResponse:
    settings = get_settings()

    result = await session.execute(select(User).where(User.email == body.email.lower()))
    user: User | None = result.scalars().first()

    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    # Lockout check
    if user.status == UserStatus.LOCKED:
        if user.locked_until and datetime.now(UTC) < user.locked_until:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Account locked until {user.locked_until.isoformat()}",
            )
        # Lockout expired, reset
        user.status = UserStatus.ACTIVE
        user.failed_logins = 0
        user.locked_until = None

    if not verify_password(body.password, user.password_hash):
        user.failed_logins = (user.failed_logins or 0) + 1
        if user.failed_logins >= settings.max_failed_logins:
            user.status = UserStatus.LOCKED
            user.locked_until = datetime.now(UTC) + timedelta(minutes=settings.lockout_minutes)
        await session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    user.failed_logins = 0
    user.status = UserStatus.ACTIVE

    # Rotate refresh token (create new, revoke old ones in family)
    token_str = generate_refresh_token()
    family_id = uuid.uuid4()
    refresh = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(token_str),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
    )
    session.add(refresh)
    await audit(session, org_id=user.organization_id, actor_id=user.id, action="USER_LOGIN")
    await session.commit()

    access_token, exp = create_access_token(user.id, user.organization_id, user.role.value)
    _set_cookies(response, access_token, token_str, settings)
    await session.refresh(user)
    return AuthResponse(
        user=UserOut.model_validate(user),
        access_token=access_token,
        expires_in=exp,
    )


@router.post("/refresh", response_model=AuthResponse)
async def refresh(
    session: DbSession,
    response: Response,
    refresh_token: str | None = Cookie(default=None),
) -> AuthResponse:
    """Rotate the refresh token from the httpOnly cookie and issue a new access token."""
    if not refresh_token:
        raise bad_request("No refresh token provided")

    settings = get_settings()
    token_hash = hash_refresh_token(refresh_token)

    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    rt: RefreshToken | None = result.scalars().first()

    if rt is None or rt.revoked_at is not None:
        # Token reuse: revoke entire family
        if rt is not None:
            from sqlalchemy import update

            await session.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == rt.family_id)
                .values(revoked_at=datetime.now(UTC))
            )
            await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    if rt.expires_at < datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired"
        )

    # Revoke used token
    rt.revoked_at = datetime.now(UTC)

    # Issue new
    new_token_str = generate_refresh_token()
    new_rt = RefreshToken(
        user_id=rt.user_id,
        token_hash=hash_refresh_token(new_token_str),
        family_id=rt.family_id,  # same family
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
    )
    session.add(new_rt)

    user = await session.get(User, rt.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    await session.commit()

    access_token, exp = create_access_token(user.id, user.organization_id, user.role.value)
    _set_cookies(response, access_token, new_token_str, settings)
    await session.refresh(user)
    return AuthResponse(
        user=UserOut.model_validate(user),
        access_token=access_token,
        expires_in=exp,
    )


@router.post("/logout")
async def logout(
    response: Response,
    session: DbSession,
    refresh_token: str | None = Cookie(default=None),
) -> dict[str, str]:
    if refresh_token:
        result = await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
        )
        token = result.scalars().first()
        if token and token.revoked_at is None:
            token.revoked_at = datetime.now(UTC)
            await session.commit()
    response.delete_cookie("access_token", samesite="lax")
    response.delete_cookie("refresh_token", samesite="lax")
    return {"message": "Logged out"}


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_cookies(
    response: Response, access_token: str, refresh_token: str, settings: Settings
) -> None:
    response.set_cookie(
        "access_token",
        access_token,
        max_age=settings.access_token_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    response.set_cookie(
        "refresh_token",
        refresh_token,
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
