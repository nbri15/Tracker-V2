"""Allow audit_logs.user_id to be NULL so the audit trail survives user/school deletion.

Revision ID: 20261208_01
Revises: 20261126_01
"""
from alembic import op
import sqlalchemy as sa

revision = '20261208_01'
down_revision = '20261126_01'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('audit_logs') as batch:
        batch.alter_column('user_id', existing_type=sa.Integer(), nullable=True)


def downgrade():
    with op.batch_alter_table('audit_logs') as batch:
        batch.alter_column('user_id', existing_type=sa.Integer(), nullable=False)
