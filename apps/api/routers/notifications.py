"""In-app notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, status
from sqlalchemy import select, update

from core.deps import CurrentUser, DbSession
from models.database import Notification
from models.schemas import NotificationList, NotificationOut

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationList)
async def list_notifications(
    session: DbSession,
    user: CurrentUser,
) -> NotificationList:
    result = await session.execute(
        select(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.organization_id == user.organization_id,
        )
        .order_by(Notification.created_at.desc())
        .limit(50)
    )
    items = list(result.scalars())
    unread = sum(1 for n in items if n.read_at is None)
    return NotificationList(
        items=[NotificationOut.model_validate(n) for n in items],
        unread=unread,
    )


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_read(
    notification_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
) -> None:
    await session.execute(
        update(Notification)
        .where(
            Notification.id == notification_id,
            Notification.user_id == user.id,
        )
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(session: DbSession, user: CurrentUser) -> None:
    await session.execute(
        update(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
