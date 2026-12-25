"""apps a computer user is limited to

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('computer_users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('apps_only', sa.Boolean(), server_default=sa.text('0'), nullable=False))
        batch_op.add_column(sa.Column('apps', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('computer_users', schema=None) as batch_op:
        batch_op.drop_column('apps')
        batch_op.drop_column('apps_only')
