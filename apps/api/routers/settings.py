"""Team management and settings endpoints."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, status
from sqlalchemy import select

from core.deps import AdminUser, CurrentUser, DbSession
from core.errors import bad_request, conflict, not_found
from core.security import hash_password
from models.database import User, UserRole, UserStatus
from models.schemas import (
    TeamMemberCreate,
    TeamMemberCreated,
    TeamMemberOut,
    TeamMemberUpdate,
)
from services.audit_service import audit

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/team", response_model=list[TeamMemberOut])
async def list_team(session: DbSession, user: CurrentUser) -> list[TeamMemberOut]:
    result = await session.execute(
        select(User).where(User.organization_id == user.organization_id).order_by(User.created_at)
    )
    return [TeamMemberOut.model_validate(m) for m in result.scalars()]


@router.post("/team", response_model=TeamMemberCreated, status_code=status.HTTP_201_CREATED)
async def create_team_member(
    body: TeamMemberCreate, session: DbSession, user: AdminUser
) -> TeamMemberCreated:
    existing = await session.execute(select(User).where(User.email == body.email.lower()))
    if existing.scalars().first():
        raise conflict("An account with that email already exists.")

    temp_pw = body.password or secrets.token_urlsafe(12)
    member = User(
        email=body.email.lower(),
        password_hash=hash_password(temp_pw),
        name=body.name,
        organization_id=user.organization_id,
        role=body.role,
        email_verified=True,
        status=UserStatus.ACTIVE,
    )
    session.add(member)
    await audit(
        session,
        org_id=user.organization_id,
        actor_id=user.id,
        action="USER_INVITED",
        metadata={"email": body.email, "role": body.role.value},
    )
    await session.commit()
    await session.refresh(member)
    return TeamMemberCreated(
        member=TeamMemberOut.model_validate(member),
        temporary_password=None if body.password else temp_pw,
    )


@router.patch("/team/{member_id}", response_model=TeamMemberOut)
async def update_team_member(
    member_id: uuid.UUID,
    body: TeamMemberUpdate,
    session: DbSession,
    user: AdminUser,
) -> TeamMemberOut:
    member = await session.get(User, member_id)
    if member is None or member.organization_id != user.organization_id:
        raise not_found("Team member", member_id)
    if member.id == user.id and body.role == UserRole.OPERATOR:
        raise bad_request("Cannot demote yourself.")

    if body.role is not None:
        member.role = body.role
    if body.unlock:
        member.status = UserStatus.ACTIVE
        member.failed_logins = 0
        member.locked_until = None

    await session.commit()
    await session.refresh(member)
    return TeamMemberOut.model_validate(member)


@router.delete("/team/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_team_member(
    member_id: uuid.UUID,
    session: DbSession,
    user: AdminUser,
) -> None:
    member = await session.get(User, member_id)
    if member is None or member.organization_id != user.organization_id:
        raise not_found("Team member", member_id)
    if member.id == user.id:
        raise bad_request("Cannot remove yourself.")
    await session.delete(member)
    await session.commit()
