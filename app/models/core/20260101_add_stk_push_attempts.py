"""add stk_push_attempts

ASSUMPTION A5: Alembic via Flask-Migrate. Replace `down_revision` with the current head
(`flask db heads`) and rename the file/revision per the project convention (EXCERPT B6).
Additive only: creates one new table; touches no existing table.
"""
from alembic import op
import sqlalchemy as sa

revision = "a1f0c0de5701"
down_revision = None  # <-- SET TO CURRENT HEAD
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "stk_push_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("relationship_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("account_reference", sa.String(64), nullable=False),
        sa.Column("phone_last4", sa.String(4), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("checkout_request_id", sa.String(64), nullable=True),
        sa.Column("merchant_request_id", sa.String(64), nullable=True),
        sa.Column("result_code", sa.Integer(), nullable=True),
        sa.Column("result_desc", sa.String(255), nullable=True),
        sa.Column("mpesa_receipt", sa.String(32), nullable=True),
        sa.Column("confirmed_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("posted_payment_id", sa.String(64), nullable=True),
        sa.Column("callback_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("checkout_request_id", name="uq_stk_checkout_request_id"),
        sa.UniqueConstraint("mpesa_receipt", name="uq_stk_mpesa_receipt"),
    )
    op.create_index("ix_stk_push_attempts_relationship_id", "stk_push_attempts", ["relationship_id"])
    op.create_index("ix_stk_push_attempts_customer_id", "stk_push_attempts", ["customer_id"])
    op.create_index("ix_stk_push_attempts_status", "stk_push_attempts", ["status"])


def downgrade():
    op.drop_table("stk_push_attempts")