"""three_layer_schema

Revision ID: a5eb7bfc1fc2
Revises: 
Create Date: 2026-11-25 14:13:52.249029

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a5eb7bfc1fc2'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Baseline schema initialized via SQLAlchemy Base.metadata.create_all
    pass


def downgrade() -> None:
    pass
