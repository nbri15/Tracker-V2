"""Remember which Foundation subjects each class teaches in each half term.

Adds one new table. No existing table or record is changed.

Revision ID: 20261214_01
Revises: 20261126_01
"""
from alembic import op
import sqlalchemy as sa

revision = '20261214_01'
down_revision = '20261126_01'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if 'foundation_subject_plans' in inspector.get_table_names():
        return
    op.create_table(
        'foundation_subject_plans',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('school_id', sa.Integer(), sa.ForeignKey('schools.id'), nullable=False),
        sa.Column('class_id', sa.Integer(), sa.ForeignKey('school_classes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('academic_year', sa.String(length=20), nullable=False),
        sa.Column('half_term', sa.String(length=20), nullable=False),
        sa.Column('subjects', sa.Text(), nullable=False, server_default=''),
        sa.Column('updated_by_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('school_id', 'class_id', 'academic_year', 'half_term', name='uq_foundation_subject_plan_scope'),
    )
    op.create_index('ix_foundation_subject_plans_school_id', 'foundation_subject_plans', ['school_id'])
    op.create_index('ix_foundation_subject_plans_class_id', 'foundation_subject_plans', ['class_id'])


def downgrade():
    op.drop_index('ix_foundation_subject_plans_class_id', table_name='foundation_subject_plans')
    op.drop_index('ix_foundation_subject_plans_school_id', table_name='foundation_subject_plans')
    op.drop_table('foundation_subject_plans')
