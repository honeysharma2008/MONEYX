"""Individual savings accounts and immutable ledger operations."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import HTTPException, status
from models.group import Group
from models.group_member import GroupMember
from models.savings import SavingsAccount, SavingsTransaction
from models.transaction import Transaction
from models.user import User
from schemas.budget import MemberSavingsSummary
from schemas.savings import (
    GroupSavingsOverviewResponse,
    SavingsTransactionResponse,
)
from security.permissions import require_group_member
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services import record_audit_log


def get_or_create_savings_account(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    lock: bool = False,
) -> SavingsAccount:
    stmt = select(SavingsAccount).where(
        SavingsAccount.group_id == group_id,
        SavingsAccount.user_id == user_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    account = db.scalar(stmt)
    if account is not None:
        return account

    try:
        with db.begin_nested():
            account = SavingsAccount(
                group_id=group_id,
                user_id=user_id,
                balance=Decimal("0.00"),
            )
            db.add(account)
            db.flush()
    except IntegrityError:
        pass

    stmt = select(SavingsAccount).where(
        SavingsAccount.group_id == group_id,
        SavingsAccount.user_id == user_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    account = db.scalar(stmt)
    if account is None:
        raise RuntimeError("Failed to initialize savings account.")
    return account


def apply_savings_credit(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    savings_tx_type: str,
    ledger_tx_type: str,
    description: str,
    actor_id: uuid.UUID | None,
    actor_type: str = "user",
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    audit_action: str | None = None,
    ip_address: str | None = None,
) -> tuple[SavingsAccount, SavingsTransaction]:
    account = get_or_create_savings_account(db, group_id=group_id, user_id=user_id, lock=True)

    if idempotency_key:
        existing_tx = db.scalar(
            select(SavingsTransaction).where(
                SavingsTransaction.savings_account_id == account.id,
                SavingsTransaction.idempotency_key == idempotency_key,
            )
        )
        if existing_tx is not None:
            return account, existing_tx

    before_balance = Decimal(account.balance)
    new_balance = before_balance + amount
    account.balance = new_balance

    stx = SavingsTransaction(
        savings_account_id=account.id,
        group_id=group_id,
        user_id=user_id,
        transaction_type=savings_tx_type,
        direction="credit",
        amount=amount,
        balance_after=new_balance,
        description=description,
        reference_id=reference_id,
        idempotency_key=idempotency_key,
    )
    db.add(stx)
    db.flush()

    db.add(
        Transaction(
            group_id=group_id,
            user_id=user_id,
            savings_account_id=account.id,
            transaction_type=ledger_tx_type,
            amount=amount,
            description=description,
            reference_type=reference_type or "savings_transaction",
            reference_id=reference_id or stx.id,
        )
    )
    if audit_action:
        record_audit_log(
            db,
            action=audit_action,
            entity_type="savings_account",
            entity_id=account.id,
            actor_id=actor_id,
            actor_type=actor_type,
            group_id=group_id,
            before_state={"balance": str(before_balance)},
            after_state={"balance": str(new_balance), "amount": str(amount)},
            ip_address=ip_address,
        )
    return account, stx


def apply_savings_debit(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    savings_tx_type: str,
    ledger_tx_type: str,
    description: str,
    actor_id: uuid.UUID,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    audit_action: str | None = None,
    ip_address: str | None = None,
) -> tuple[SavingsAccount, SavingsTransaction]:
    account = get_or_create_savings_account(db, group_id=group_id, user_id=user_id, lock=True)

    if idempotency_key:
        existing_tx = db.scalar(
            select(SavingsTransaction).where(
                SavingsTransaction.savings_account_id == account.id,
                SavingsTransaction.idempotency_key == idempotency_key,
            )
        )
        if existing_tx is not None:
            return account, existing_tx

    before_balance = Decimal(account.balance)
    if before_balance < amount:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient personal savings balance.",
        )

    new_balance = before_balance - amount
    account.balance = new_balance

    stx = SavingsTransaction(
        savings_account_id=account.id,
        group_id=group_id,
        user_id=user_id,
        transaction_type=savings_tx_type,
        direction="debit",
        amount=amount,
        balance_after=new_balance,
        description=description,
        reference_id=reference_id,
        idempotency_key=idempotency_key,
    )
    db.add(stx)
    db.flush()

    db.add(
        Transaction(
            group_id=group_id,
            user_id=user_id,
            savings_account_id=account.id,
            transaction_type=ledger_tx_type,
            amount=amount,
            description=description,
            reference_type=reference_type or "savings_transaction",
            reference_id=reference_id or stx.id,
        )
    )
    if audit_action:
        record_audit_log(
            db,
            action=audit_action,
            entity_type="savings_account",
            entity_id=account.id,
            actor_id=actor_id,
            group_id=group_id,
            before_state={"balance": str(before_balance)},
            after_state={"balance": str(new_balance), "amount": str(amount)},
            ip_address=ip_address,
        )
    return account, stx


def deposit_to_savings(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    description: str,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
) -> SavingsTransaction:
    require_group_member(db, group_id, user_id, allow_closed=False)
    _, stx = apply_savings_credit(
        db,
        group_id=group_id,
        user_id=user_id,
        amount=amount,
        savings_tx_type="deposit",
        ledger_tx_type="savings_deposit",
        description=description,
        actor_id=user_id,
        idempotency_key=idempotency_key,
        audit_action="savings.deposit",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(stx)
    return stx


def withdraw_from_savings(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    amount: Decimal,
    description: str,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
) -> SavingsTransaction:
    # Even if a member left or group closed, a member retains ownership of their own savings.
    # Verify the user is or was a member of the group (never allow non-members).
    membership = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == user_id,
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have a savings account in this group.",
        )

    _, stx = apply_savings_debit(
        db,
        group_id=group_id,
        user_id=user_id,
        amount=amount,
        savings_tx_type="withdrawal",
        ledger_tx_type="savings_withdrawal",
        description=description,
        actor_id=user_id,
        idempotency_key=idempotency_key,
        audit_action="savings.withdrawal",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(stx)
    return stx


def get_my_savings(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> SavingsAccount:
    membership = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == user_id,
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this group's savings.",
        )
    account = get_or_create_savings_account(db, group_id=group_id, user_id=user_id, lock=False)
    db.commit()
    return account


def get_group_savings_overview(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> GroupSavingsOverviewResponse:
    group, _ = require_group_member(db, group_id, user_id, allow_closed=True)
    return build_group_savings_overview(db, group=group)


def build_group_savings_overview(db: Session, *, group: Group) -> GroupSavingsOverviewResponse:
    rows = db.execute(
        select(GroupMember, User, SavingsAccount)
        .join(User, User.id == GroupMember.user_id)
        .outerjoin(
            SavingsAccount,
            (SavingsAccount.group_id == GroupMember.group_id)
            & (SavingsAccount.user_id == GroupMember.user_id),
        )
        .where(GroupMember.group_id == group.id)
        .order_by(GroupMember.joined_at.asc())
    ).all()

    seen_users: set[uuid.UUID] = set()
    members_summary: list[MemberSavingsSummary] = []
    total = Decimal("0.00")

    for member, user, account in rows:
        if user.id in seen_users:
            continue
        seen_users.add(user.id)
        balance = Decimal(account.balance) if account is not None else Decimal("0.00")
        if member.status != "active" and balance == Decimal("0.00"):
            continue
        total += balance
        members_summary.append(
            MemberSavingsSummary(
                user_id=user.id,
                full_name=user.full_name,
                balance=balance.quantize(Decimal("0.01")),
                member_status=member.status,
            )
        )

    return GroupSavingsOverviewResponse(
        group_id=group.id,
        currency=group.currency,
        total_group_savings=total.quantize(Decimal("0.01")),
        members=members_summary,
    )


def list_savings_transactions(
    db: Session,
    *,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    member_id: uuid.UUID | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[SavingsTransactionResponse]:
    require_group_member(db, group_id, user_id, allow_closed=True)
    stmt = (
        select(SavingsTransaction, User.full_name)
        .join(User, User.id == SavingsTransaction.user_id)
        .where(SavingsTransaction.group_id == group_id)
    )
    if member_id is not None:
        stmt = stmt.where(SavingsTransaction.user_id == member_id)
    stmt = stmt.order_by(SavingsTransaction.created_at.desc())
    if limit is not None:
        stmt = stmt.limit(limit).offset(offset)

    rows = db.execute(stmt).all()
    return [
        SavingsTransactionResponse(
            id=tx.id,
            savings_account_id=tx.savings_account_id,
            group_id=tx.group_id,
            user_id=tx.user_id,
            user_full_name=full_name,
            transaction_type=tx.transaction_type,
            direction=tx.direction,
            amount=tx.amount,
            balance_after=tx.balance_after,
            description=tx.description,
            reference_id=tx.reference_id,
            created_at=tx.created_at,
        )
        for tx, full_name in rows
    ]
