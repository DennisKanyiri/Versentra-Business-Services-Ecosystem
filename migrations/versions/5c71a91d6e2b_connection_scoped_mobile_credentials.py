"""Add revocable mobile credentials scoped to one business connection.

Revision ID: 5c71a91d6e2b
Revises: a4d9e36b10c2
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa


revision = "5c71a91d6e2b"
down_revision = "a4d9e36b10c2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("business_connections") as batch_op:
        batch_op.add_column(sa.Column("mobile_access_token_hash", sa.String(length=64), nullable=True))
        batch_op.create_index(
            "ix_business_connections_mobile_access_token_hash",
            ["mobile_access_token_hash"],
            unique=True,
        )


def downgrade():
    with op.batch_alter_table("business_connections") as batch_op:
        batch_op.drop_index("ix_business_connections_mobile_access_token_hash")
        batch_op.drop_column("mobile_access_token_hash")
