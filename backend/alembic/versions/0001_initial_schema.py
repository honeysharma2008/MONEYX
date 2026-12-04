"""Initial MoneyX schema with financial constraints and idempotency indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-04 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("email_verified", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(full_name)) >= 2", name=op.f("ck_users_user_full_name_nonempty")),
        sa.CheckConstraint("length(trim(email)) >= 5", name=op.f("ck_users_user_email_nonempty")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "auth_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_type", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "token_type IN ('email_verification', 'password_reset')",
            name=op.f("ck_auth_tokens_auth_token_type_valid"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_auth_tokens_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_tokens")),
    )
    op.create_index(op.f("ix_auth_tokens_token_hash"), "auth_tokens", ["token_hash"], unique=True)
    op.create_index("ix_auth_tokens_user_type", "auth_tokens", ["user_id", "token_type"], unique=False)

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_user_sessions_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_sessions")),
    )
    op.create_index(op.f("ix_user_sessions_session_token_hash"), "user_sessions", ["session_token_hash"], unique=True)
    op.create_index("ix_user_sessions_user_active", "user_sessions", ["user_id", "revoked_at", "expires_at"], unique=False)

    op.create_table(
        "groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(name)) >= 2", name=op.f("ck_groups_group_name_nonempty")),
        sa.CheckConstraint("length(currency) = 3", name=op.f("ck_groups_group_currency_iso3")),
        sa.CheckConstraint("status IN ('active', 'closed')", name=op.f("ck_groups_group_status_valid")),
        sa.ForeignKeyConstraint(["closed_by"], ["users.id"], name=op.f("fk_groups_closed_by_users"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name=op.f("fk_groups_owner_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_groups")),
    )
    op.create_index(op.f("ix_groups_owner_id"), "groups", ["owner_id"], unique=False)

    op.create_table(
        "group_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('owner', 'member')", name=op.f("ck_group_members_group_member_role_valid")),
        sa.CheckConstraint("status IN ('active', 'left')", name=op.f("ck_group_members_group_member_status_valid")),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_group_members_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_group_members_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_members")),
    )
    op.create_index(op.f("ix_group_members_group_id"), "group_members", ["group_id"], unique=False)
    op.create_index(op.f("ix_group_members_user_id"), "group_members", ["user_id"], unique=False)
    op.create_index("ix_group_members_user_status", "group_members", ["user_id", "status"], unique=False)
    op.create_index(
        "uq_group_members_active_membership",
        "group_members",
        ["group_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=False),
        sa.Column("invited_email", sa.String(length=255), nullable=True),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("use_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'revoked', 'expired')", name=op.f("ck_invitations_invitation_status_valid")),
        sa.CheckConstraint("max_uses >= 1", name=op.f("ck_invitations_invitation_max_uses_positive")),
        sa.CheckConstraint("use_count >= 0 AND use_count <= max_uses", name=op.f("ck_invitations_invitation_use_count_range")),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_invitations_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], name=op.f("fk_invitations_invited_by_users"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.id"], name=op.f("fk_invitations_revoked_by_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
    )
    op.create_index(op.f("ix_invitations_code_hash"), "invitations", ["code_hash"], unique=True)
    op.create_index("ix_invitations_group_status", "invitations", ["group_id", "status"], unique=False)

    op.create_table(
        "monthly_budgets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("total_contributions", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_expenses", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_settled_exit", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("remaining_balance", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("rollover_processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("year >= 2000 AND year <= 2100", name=op.f("ck_monthly_budgets_monthly_budget_year_range")),
        sa.CheckConstraint("month >= 1 AND month <= 12", name=op.f("ck_monthly_budgets_monthly_budget_month_range")),
        sa.CheckConstraint("total_contributions >= 0", name=op.f("ck_monthly_budgets_monthly_budget_contrib_nonneg")),
        sa.CheckConstraint("total_expenses >= 0", name=op.f("ck_monthly_budgets_monthly_budget_expenses_nonneg")),
        sa.CheckConstraint("total_settled_exit >= 0", name=op.f("ck_monthly_budgets_monthly_budget_settled_nonneg")),
        sa.CheckConstraint("remaining_balance >= 0", name=op.f("ck_monthly_budgets_monthly_budget_remaining_nonneg")),
        sa.CheckConstraint(
            "remaining_balance = total_contributions - total_expenses - total_settled_exit",
            name=op.f("ck_monthly_budgets_monthly_budget_balance_equation"),
        ),
        sa.CheckConstraint("status IN ('open', 'locked', 'rolled_over', 'closed')", name=op.f("ck_monthly_budgets_monthly_budget_status_valid")),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_monthly_budgets_group_id_groups"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monthly_budgets")),
        sa.UniqueConstraint("group_id", "year", "month", name="uq_monthly_budgets_group_year_month"),
    )
    op.create_index(op.f("ix_monthly_budgets_group_id"), "monthly_budgets", ["group_id"], unique=False)
    op.create_index("ix_monthly_budgets_status_period", "monthly_budgets", ["status", "year", "month"], unique=False)

    op.create_table(
        "monthly_rollovers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("total_contributions", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_expenses", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("distributed_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("summary_data", json_type, nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("distributed_amount >= 0", name=op.f("ck_monthly_rollovers_monthly_rollover_distributed_nonneg")),
        sa.CheckConstraint("status IN ('completed')", name=op.f("ck_monthly_rollovers_monthly_rollover_status_valid")),
        sa.ForeignKeyConstraint(["budget_id"], ["monthly_budgets.id"], name=op.f("fk_monthly_rollovers_budget_id_monthly_budgets"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_monthly_rollovers_group_id_groups"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monthly_rollovers")),
        sa.UniqueConstraint("budget_id", name="uq_monthly_rollovers_budget_id"),
        sa.UniqueConstraint("group_id", "year", "month", name="uq_monthly_rollovers_group_year_month"),
    )

    op.create_table(
        "contributions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.Column("settled_on_exit", sa.Boolean(), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("contributed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_contributions_contribution_amount_positive")),
        sa.ForeignKeyConstraint(["budget_id"], ["monthly_budgets.id"], name=op.f("fk_contributions_budget_id_monthly_budgets"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_contributions_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_contributions_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contributions")),
    )
    op.create_index("ix_contributions_budget_user", "contributions", ["budget_id", "user_id"], unique=False)
    op.create_index(op.f("ix_contributions_group_id"), "contributions", ["group_id"], unique=False)
    op.create_index(op.f("ix_contributions_user_id"), "contributions", ["user_id"], unique=False)
    op.create_index(
        "uq_contributions_idempotency",
        "contributions",
        ["group_id", "user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "expenses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("payment_source", sa.String(length=32), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reversed_by_id", sa.Uuid(), nullable=True),
        sa.Column("reversal_reason", sa.String(length=255), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_expenses_expense_amount_positive")),
        sa.CheckConstraint("length(trim(description)) > 0", name=op.f("ck_expenses_expense_description_nonempty")),
        sa.CheckConstraint("length(trim(category)) > 0", name=op.f("ck_expenses_expense_category_nonempty")),
        sa.CheckConstraint("payment_source IN ('monthly_budget', 'personal_savings')", name=op.f("ck_expenses_expense_payment_source_valid")),
        sa.CheckConstraint("status IN ('posted', 'reversed')", name=op.f("ck_expenses_expense_status_valid")),
        sa.ForeignKeyConstraint(["budget_id"], ["monthly_budgets.id"], name=op.f("fk_expenses_budget_id_monthly_budgets"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_expenses_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reversed_by_id"], ["users.id"], name=op.f("fk_expenses_reversed_by_id_users"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_expenses_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expenses")),
    )
    op.create_index("ix_expenses_budget_status", "expenses", ["budget_id", "status"], unique=False)
    op.create_index("ix_expenses_group_category", "expenses", ["group_id", "category"], unique=False)
    op.create_index("ix_expenses_group_date", "expenses", ["group_id", "expense_date"], unique=False)
    op.create_index(op.f("ix_expenses_group_id"), "expenses", ["group_id"], unique=False)
    op.create_index(op.f("ix_expenses_user_id"), "expenses", ["user_id"], unique=False)
    op.create_index(
        "uq_expenses_idempotency",
        "expenses",
        ["group_id", "user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "savings_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("balance", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("balance >= 0", name=op.f("ck_savings_accounts_savings_account_balance_nonneg")),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_savings_accounts_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_savings_accounts_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_savings_accounts")),
        sa.UniqueConstraint("group_id", "user_id", name="uq_savings_accounts_group_user"),
    )
    op.create_index(op.f("ix_savings_accounts_group_id"), "savings_accounts", ["group_id"], unique=False)
    op.create_index(op.f("ix_savings_accounts_user_id"), "savings_accounts", ["user_id"], unique=False)

    op.create_table(
        "savings_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("savings_account_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_type", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_savings_transactions_savings_tx_amount_positive")),
        sa.CheckConstraint("balance_after >= 0", name=op.f("ck_savings_transactions_savings_tx_balance_after_nonneg")),
        sa.CheckConstraint("direction IN ('credit', 'debit')", name=op.f("ck_savings_transactions_savings_tx_direction_valid")),
        sa.CheckConstraint(
            "transaction_type IN ('deposit', 'withdrawal', 'personal_expense', "
            "'personal_expense_reversal', 'monthly_rollover', 'exit_settlement', "
            "'group_closure_settlement')",
            name=op.f("ck_savings_transactions_savings_tx_type_valid"),
        ),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_savings_transactions_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["savings_account_id"], ["savings_accounts.id"], name=op.f("fk_savings_transactions_savings_account_id_savings_accounts"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_savings_transactions_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_savings_transactions")),
    )
    op.create_index("ix_savings_tx_group_user_created", "savings_transactions", ["group_id", "user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_savings_transactions_savings_account_id"), "savings_transactions", ["savings_account_id"], unique=False)
    op.create_index(
        "uq_savings_tx_idempotency",
        "savings_transactions",
        ["savings_account_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=True),
        sa.Column("savings_account_id", sa.Uuid(), nullable=True),
        sa.Column("transaction_type", sa.String(length=40), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("reference_type", sa.String(length=40), nullable=True),
        sa.Column("reference_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_transactions_transaction_amount_nonneg")),
        sa.CheckConstraint(
            "transaction_type IN ('contribution', 'budget_expense', 'budget_expense_reversal', "
            "'savings_deposit', 'savings_withdrawal', 'savings_expense', "
            "'savings_expense_reversal', 'rollover_transfer', 'exit_settlement', "
            "'closure_settlement')",
            name=op.f("ck_transactions_transaction_type_valid"),
        ),
        sa.ForeignKeyConstraint(["budget_id"], ["monthly_budgets.id"], name=op.f("fk_transactions_budget_id_monthly_budgets"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_transactions_group_id_groups"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["savings_account_id"], ["savings_accounts.id"], name=op.f("fk_transactions_savings_account_id_savings_accounts"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_transactions_user_id_users"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
    )
    op.create_index("ix_transactions_group_created", "transactions", ["group_id", "created_at"], unique=False)
    op.create_index("ix_transactions_user_created", "transactions", ["user_id", "created_at"], unique=False)

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_type", sa.String(length=20), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("before_state", json_type, nullable=True),
        sa.Column("after_state", json_type, nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("actor_type IN ('user', 'system')", name=op.f("ck_audit_logs_audit_actor_type_valid")),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name=op.f("fk_audit_logs_actor_id_users"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], name=op.f("fk_audit_logs_group_id_groups"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index("ix_audit_logs_action_created", "audit_logs", ["action", "created_at"], unique=False)
    op.create_index("ix_audit_logs_actor_created", "audit_logs", ["actor_id", "created_at"], unique=False)
    op.create_index("ix_audit_logs_group_created", "audit_logs", ["group_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_logs_group_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_created", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action_created", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index("ix_transactions_user_created", table_name="transactions")
    op.drop_index("ix_transactions_group_created", table_name="transactions")
    op.drop_table("transactions")
    op.drop_index("uq_savings_tx_idempotency", table_name="savings_transactions")
    op.drop_index(op.f("ix_savings_transactions_savings_account_id"), table_name="savings_transactions")
    op.drop_index("ix_savings_tx_group_user_created", table_name="savings_transactions")
    op.drop_table("savings_transactions")
    op.drop_index(op.f("ix_savings_accounts_user_id"), table_name="savings_accounts")
    op.drop_index(op.f("ix_savings_accounts_group_id"), table_name="savings_accounts")
    op.drop_table("savings_accounts")
    op.drop_index("uq_expenses_idempotency", table_name="expenses")
    op.drop_index(op.f("ix_expenses_user_id"), table_name="expenses")
    op.drop_index(op.f("ix_expenses_group_id"), table_name="expenses")
    op.drop_index("ix_expenses_group_date", table_name="expenses")
    op.drop_index("ix_expenses_group_category", table_name="expenses")
    op.drop_index("ix_expenses_budget_status", table_name="expenses")
    op.drop_table("expenses")
    op.drop_index("uq_contributions_idempotency", table_name="contributions")
    op.drop_index(op.f("ix_contributions_user_id"), table_name="contributions")
    op.drop_index(op.f("ix_contributions_group_id"), table_name="contributions")
    op.drop_index("ix_contributions_budget_user", table_name="contributions")
    op.drop_table("contributions")
    op.drop_table("monthly_rollovers")
    op.drop_index("ix_monthly_budgets_status_period", table_name="monthly_budgets")
    op.drop_index(op.f("ix_monthly_budgets_group_id"), table_name="monthly_budgets")
    op.drop_table("monthly_budgets")
    op.drop_index("ix_invitations_group_status", table_name="invitations")
    op.drop_index(op.f("ix_invitations_code_hash"), table_name="invitations")
    op.drop_table("invitations")
    op.drop_index("uq_group_members_active_membership", table_name="group_members")
    op.drop_index("ix_group_members_user_status", table_name="group_members")
    op.drop_index(op.f("ix_group_members_user_id"), table_name="group_members")
    op.drop_index(op.f("ix_group_members_group_id"), table_name="group_members")
    op.drop_table("group_members")
    op.drop_index(op.f("ix_groups_owner_id"), table_name="groups")
    op.drop_table("groups")
    op.drop_index("ix_user_sessions_user_active", table_name="user_sessions")
    op.drop_index(op.f("ix_user_sessions_session_token_hash"), table_name="user_sessions")
    op.drop_table("user_sessions")
    op.drop_index("ix_auth_tokens_user_type", table_name="auth_tokens")
    op.drop_index(op.f("ix_auth_tokens_token_hash"), table_name="auth_tokens")
    op.drop_table("auth_tokens")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
