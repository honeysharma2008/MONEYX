"""Backend authorization helpers for group membership, ownership, and group state."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from models.group import Group
from models.group_member import GroupMember
from sqlalchemy import select
from sqlalchemy.orm import Session


def require_group_member(
    db: Session,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    allow_closed: bool = True,
) -> tuple[Group, GroupMember]:
    """Verify the authenticated user is an active member of the group."""
    stmt = (
        select(Group, GroupMember)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(
            Group.id == group_id,
            GroupMember.user_id == user_id,
            GroupMember.status == "active",
        )
    )
    row = db.execute(stmt).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this group.",
        )

    group, member = row
    if not allow_closed and group.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This group is closed and no longer accepts modifications.",
        )
    return group, member


def require_group_owner(
    db: Session,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    allow_closed: bool = False,
) -> tuple[Group, GroupMember]:
    """Verify the authenticated user is the active owner of the group."""
    group, member = require_group_member(db, group_id, user_id, allow_closed=allow_closed)
    if member.role != "owner" or group.owner_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the group owner can perform this action.",
        )
    return group, member
