"""Allow guest mobile identities without login contact fields.

Revision ID: a4d9e36b10c2
Revises: f989493ebd19
Create Date: 2026-12-16
"""
from alembic import op
import sqlalchemy as sa

revision = "a4d9e36b10c2"
down_revision = "f989493ebd19"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("mobile_users") as batch_op:
        batch_op.alter_column(
            "email", existing_type=sa.String(length=120), nullable=True
        )
        batch_op.alter_column(
            "phone", existing_type=sa.String(length=20), nullable=True
        )


def downgrade():
    bind = op.get_bind()
    has_guest_profiles = bind.execute(sa.text(
        "SELECT 1 FROM mobile_users WHERE email IS NULL OR phone IS NULL LIMIT 1"
    )).first()
    if has_guest_profiles:
        raise RuntimeError(
            "Cannot make guest contact fields required while guest mobile profiles exist."
        )
    with op.batch_alter_table("mobile_users") as batch_op:
        batch_op.alter_column(
            "email", existing_type=sa.String(length=120), nullable=False
        )
        batch_op.alter_column(
            "phone", existing_type=sa.String(length=20), nullable=False
        )
