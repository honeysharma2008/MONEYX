"""Group creation, invitation management, member exit settlement, and group closure."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from models.contribution import Contribution
from models.group import Group
from models.group_member import GroupMember
from models.invitation import Invitation
from models.monthly_budget import MonthlyBudget
from models.user import User
from schemas.group import (
    CloseGroupResponse,
    GroupDetailResponse,
    GroupMemberResponse,
    GroupSummaryResponse,
    LeaveGroupResponse,
)
from schemas.invitation import InvitationCreatedResponse, InvitationSummaryResponse
from security.password import generate_invite_code, hash_token
from security.permissions import require_group_member, require_group_owner
from services import get_current_period, record_audit_log
from services.rollover_service import (
    calculate_proportional_allocations,
    ensure_monthly_budget_exists,
    get_unsettled_member_contributions,
)
from services.savings_service import apply_savings_credit, get_or_create_savings_account


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_group(
    db: Session,
    *,
    owner_id: uuid.UUID,
    name: str,
    description: str | None,
    currency: str,
    ip_address: str | None = None,
) -> GroupSummaryResponse:
    group = Group(
        name=name,
        description=description,
        currency=currency,
        owner_id=owner_id,
        status="active",
    )
    db.add(group)
    db.flush()

    membership = GroupMember(
        group_id=group.id,
        user_id=owner_id,
        role="owner",
        status="active",
    )
    db.add(membership)
    get_or_create_savings_account(db, group_id=group.id, user_id=owner_id, lock=False)

    year, month = get_current_period()
    ensure_monthly_budget_exists(db, group_id=group.id, year=year, month=month)

    record_audit_log(
        db,
        action="group.created",
        entity_type="group",
        entity_id=group.id,
        actor_id=owner_id,
        group_id=group.id,
        after_state={"name": group.name, "currency": group.currency},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(group)

    return GroupSummaryResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        currency=group.currency,
        owner_id=group.owner_id,
        status=group.status,
        created_at=group.created_at,
        closed_at=group.closed_at,
        my_role="owner",
    )


def list_user_groups(db: Session, *, user_id: uuid.UUID) -> list[GroupSummaryResponse]:
    rows = db.execute(
        select(Group, GroupMember.role)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(
            GroupMember.user_id == user_id,
            GroupMember.status == "active",
        )
        .order_by(Group.created_at.desc())
    ).all()
    return [
        GroupSummaryResponse(
            id=group.id,
            name=group.name,
            description=group.description,
            currency=group.currency,
            owner_id=group.owner_id,
            status=group.status,
            created_at=group.created_at,
            closed_at=group.closed_at,
            my_role=role,
        )
        for group, role in rows
    ]


def get_group_detail(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> GroupDetailResponse:
    group, my_membership = require_group_member(db, group_id, user_id, allow_closed=True)
    member_rows = db.execute(
        select(GroupMember, User)
        .join(User, User.id == GroupMember.user_id)
        .where(GroupMember.group_id == group.id)
        .order_by(GroupMember.joined_at.asc())
    ).all()

    members = [
        GroupMemberResponse(
            user_id=u.id,
            full_name=u.full_name,
            email=u.email,
            role=gm.role,
            status=gm.status,
            joined_at=gm.joined_at,
            left_at=gm.left_at,
        )
        for gm, u in member_rows
    ]
    return GroupDetailResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        currency=group.currency,
        owner_id=group.owner_id,
        status=group.status,
        created_at=group.created_at,
        closed_at=group.closed_at,
        my_role=my_membership.role,
        members=members,
    )


def create_invitation(
    db: Session,
    *,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    invited_email: str | None,
    max_uses: int,
    expires_in_hours: int,
    ip_address: str | None = None,
) -> InvitationCreatedResponse:
    require_group_owner(db, group_id, actor_id, allow_closed=False)

    now = datetime.now(timezone.utc)
    raw_code = generate_invite_code()
    invitation = Invitation(
        group_id=group_id,
        invited_by=actor_id,
        invited_email=invited_email,
        code_hash=hash_token(raw_code),
        status="pending",
        max_uses=max_uses,
        use_count=0,
        expires_at=now + timedelta(hours=expires_in_hours),
    )
    db.add(invitation)
    db.flush()

    record_audit_log(
        db,
        action="invitation.created",
        entity_type="invitation",
        entity_id=invitation.id,
        actor_id=actor_id,
        group_id=group_id,
        after_state={
            "invited_email": invited_email,
            "max_uses": max_uses,
            "expires_at": invitation.expires_at.isoformat(),
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(invitation)

    return InvitationCreatedResponse(
        id=invitation.id,
        group_id=invitation.group_id,
        invited_email=invitation.invited_email,
        invite_code=raw_code,
        status=invitation.status,
        max_uses=invitation.max_uses,
        use_count=invitation.use_count,
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
    )


def list_invitations(
    db: Session,
    *,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> list[InvitationSummaryResponse]:
    require_group_owner(db, group_id, actor_id, allow_closed=True)
    rows = list(
        db.scalars(
            select(Invitation)
            .where(Invitation.group_id == group_id)
            .order_by(Invitation.created_at.desc())
        ).all()
    )
    return [InvitationSummaryResponse.model_validate(inv) for inv in rows]


def join_by_invitation(
    db: Session,
    *,
    invite_code: str,
    user: User,
    ip_address: str | None = None,
) -> GroupSummaryResponse:
    code_hash_val = hash_token(invite_code)
    invitation = db.scalar(
        select(Invitation)
        .where(Invitation.code_hash == code_hash_val)
        .with_for_update()
    )
    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid invitation code.",
        )

    now = datetime.now(timezone.utc)
    if invitation.status == "revoked":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has been revoked.",
        )
    if _ensure_utc(invitation.expires_at) <= now:
        if invitation.status == "pending":
            invitation.status = "expired"
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has expired.",
        )
    if invitation.status != "pending" or invitation.use_count >= invitation.max_uses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation is no longer valid.",
        )

    if invitation.invited_email and invitation.invited_email.lower() != user.email.lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation was issued for a different email address.",
        )

    group = db.scalar(
        select(Group).where(Group.id == invitation.group_id).with_for_update()
    )
    if group is None or group.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This group is closed and cannot accept new members.",
        )

    existing_active = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group.id,
            GroupMember.user_id == user.id,
            GroupMember.status == "active",
        )
    )
    if existing_active is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already an active member of this group.",
        )

    membership = GroupMember(
        group_id=group.id,
        user_id=user.id,
        role="member",
        status="active",
    )
    db.add(membership)
    get_or_create_savings_account(db, group_id=group.id, user_id=user.id, lock=False)

    invitation.use_count += 1
    if invitation.use_count >= invitation.max_uses:
        invitation.status = "accepted"

    record_audit_log(
        db,
        action="group.member_joined",
        entity_type="group_member",
        entity_id=group.id,
        actor_id=user.id,
        group_id=group.id,
        after_state={"user_id": str(user.id), "invitation_id": str(invitation.id)},
        ip_address=ip_address,
    )
    db.commit()

    return GroupSummaryResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        currency=group.currency,
        owner_id=group.owner_id,
        status=group.status,
        created_at=group.created_at,
        closed_at=group.closed_at,
        my_role="member",
    )


def revoke_invitation(
    db: Session,
    *,
    invitation_id: uuid.UUID,
    actor_id: uuid.UUID,
    ip_address: str | None = None,
) -> InvitationSummaryResponse:
    invitation = db.scalar(
        select(Invitation).where(Invitation.id == invitation_id).with_for_update()
    )
    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found.",
        )

    require_group_owner(db, invitation.group_id, actor_id, allow_closed=False)

    if invitation.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only pending invitations can be revoked.",
        )

    now = datetime.now(timezone.utc)
    invitation.status = "revoked"
    invitation.revoked_at = now
    invitation.revoked_by = actor_id

    record_audit_log(
        db,
        action="invitation.revoked",
        entity_type="invitation",
        entity_id=invitation.id,
        actor_id=actor_id,
        group_id=invitation.group_id,
        before_state={"status": "pending"},
        after_state={"status": "revoked"},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(invitation)
    return InvitationSummaryResponse.model_validate(invitation)


def leave_group(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    ip_address: str | None = None,
) -> LeaveGroupResponse:
    group, membership = require_group_member(db, group_id, user_id, allow_closed=False)

    # Lock group and membership row to serialize concurrent exits/contributions/expenses.
    group = db.scalar(select(Group).where(Group.id == group_id).with_for_update())
    membership = db.scalar(
        select(GroupMember).where(GroupMember.id == membership.id).with_for_update()
    )

    if membership.role == "owner":
        other_active = db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id != user_id,
                GroupMember.status == "active",
            )
        )
        if other_active is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Group owner cannot leave while other active members exist. Close the group instead.",
            )
        closure = close_group(
            db, group_id=group_id, actor_id=user_id, ip_address=ip_address, _already_locked=True
        )
        return LeaveGroupResponse(
            group_id=group_id,
            settled_amount=closure.allocations.get(str(user_id), Decimal("0.00")),
            message="Sole owner left; group closed and remaining balance settled to savings.",
        )

    now = datetime.now(timezone.utc)
    year, month = get_current_period(now)
    budget = db.scalar(
        select(MonthlyBudget)
        .where(
            MonthlyBudget.group_id == group_id,
            MonthlyBudget.year == year,
            MonthlyBudget.month == month,
            MonthlyBudget.status == "open",
        )
        .with_for_update()
    )

    settled_amount = Decimal("0.00")
    if budget is not None:
        remaining = Decimal(budget.remaining_balance).quantize(Decimal("0.01"))
        unsettled_contribs = get_unsettled_member_contributions(db, budget_id=budget.id)
        if remaining > Decimal("0.00") and user_id in unsettled_contribs:
            allocations = calculate_proportional_allocations(remaining, unsettled_contribs)
            settled_amount = allocations.get(user_id, Decimal("0.00"))
            if settled_amount > Decimal("0.00"):
                apply_savings_credit(
                    db,
                    group_id=group_id,
                    user_id=user_id,
                    amount=settled_amount,
                    savings_tx_type="exit_settlement",
                    ledger_tx_type="exit_settlement",
                    description=f"Unused contribution settlement on leaving group ({year:04d}-{month:02d})",
                    actor_id=user_id,
                    reference_type="monthly_budget",
                    reference_id=budget.id,
                    idempotency_key=f"exit:{membership.id}:{budget.id}",
                    audit_action="savings.exit_settlement",
                    ip_address=ip_address,
                )
                budget.total_settled_exit = Decimal(budget.total_settled_exit) + settled_amount
                budget.remaining_balance = Decimal(budget.remaining_balance) - settled_amount

        db.execute(
            update(Contribution)
            .where(
                Contribution.budget_id == budget.id,
                Contribution.user_id == user_id,
                Contribution.settled_on_exit.is_(False),
            )
            .values(settled_on_exit=True, settled_at=now)
        )

    membership.status = "left"
    membership.left_at = now

    record_audit_log(
        db,
        action="group.member_left",
        entity_type="group_member",
        entity_id=membership.id,
        actor_id=user_id,
        group_id=group_id,
        before_state={"status": "active"},
        after_state={"status": "left", "settled_amount": str(settled_amount)},
        ip_address=ip_address,
    )
    db.commit()

    return LeaveGroupResponse(
        group_id=group_id,
        settled_amount=settled_amount,
        message="Left group successfully. Unused contribution has been settled to your savings.",
    )


def close_group(
    db: Session,
    *,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    ip_address: str | None = None,
    _already_locked: bool = False,
) -> CloseGroupResponse:
    if not _already_locked:
        require_group_owner(db, group_id, actor_id, allow_closed=False)

    group = db.scalar(select(Group).where(Group.id == group_id).with_for_update())
    if group is None or group.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Group is already closed.",
        )

    now = datetime.now(timezone.utc)
    open_budgets = list(
        db.scalars(
            select(MonthlyBudget)
            .where(
                MonthlyBudget.group_id == group_id,
                MonthlyBudget.status.in_(["open", "locked"]),
            )
            .order_by(MonthlyBudget.year.asc(), MonthlyBudget.month.asc())
            .with_for_update()
        ).all()
    )

    total_distributed = Decimal("0.00")
    aggregate_allocations: dict[str, Decimal] = {}

    for budget in open_budgets:
        remaining = Decimal(budget.remaining_balance).quantize(Decimal("0.01"))
        if remaining > Decimal("0.00"):
            unsettled_contribs = get_unsettled_member_contributions(db, budget_id=budget.id)
            allocations = calculate_proportional_allocations(remaining, unsettled_contribs)
            for uid, alloc_amt in allocations.items():
                if alloc_amt <= Decimal("0.00"):
                    continue
                apply_savings_credit(
                    db,
                    group_id=group_id,
                    user_id=uid,
                    amount=alloc_amt,
                    savings_tx_type="group_closure_settlement",
                    ledger_tx_type="closure_settlement",
                    description=f"Group closure settlement for {budget.year:04d}-{budget.month:02d}",
                    actor_id=actor_id,
                    reference_type="monthly_budget",
                    reference_id=budget.id,
                    idempotency_key=f"closure:{budget.id}:{uid}",
                    audit_action="savings.closure_settlement",
                    ip_address=ip_address,
                )
                uid_str = str(uid)
                aggregate_allocations[uid_str] = (
                    aggregate_allocations.get(uid_str, Decimal("0.00")) + alloc_amt
                )
            budget.total_settled_exit = Decimal(budget.total_settled_exit) + remaining
            budget.remaining_balance = Decimal("0.00")
            total_distributed += remaining

        budget.status = "closed"

    db.execute(
        update(Invitation)
        .where(Invitation.group_id == group_id, Invitation.status == "pending")
        .values(status="revoked", revoked_at=now, revoked_by=actor_id)
    )

    group.status = "closed"
    group.closed_at = now
    group.closed_by = actor_id

    record_audit_log(
        db,
        action="group.closed",
        entity_type="group",
        entity_id=group.id,
        actor_id=actor_id,
        group_id=group.id,
        before_state={"status": "active"},
        after_state={
            "status": "closed",
            "distributed_amount": str(total_distributed),
            "allocations": {k: str(v) for k, v in aggregate_allocations.items()},
        },
        ip_address=ip_address,
    )
    db.commit()

    return CloseGroupResponse(
        group_id=group.id,
        status=group.status,
        distributed_amount=total_distributed,
        allocations=aggregate_allocations,
        message="Group closed and archived. Remaining budget balances settled to member savings.",
    )
