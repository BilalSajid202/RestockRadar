"""vision traceability columns

Adds per-detection review fields, snapshot inference/comparison metadata,
and alert dismissal. Idempotent: columns that already exist (for example on a
database created by `Base.metadata.create_all`) are skipped.

Revision ID: b7c1d2e3f4a5
Revises: a5eb7bfc1fc2
Create Date: 2026-12-07 00:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1d2e3f4a5"
down_revision: Union[str, None] = "a5eb7bfc1fc2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_COLUMNS = {
    "detections": [
        sa.Column("crop_reason", sa.Text(), nullable=True),
        sa.Column("raw_classifier_class", sa.String(120), nullable=True),
        sa.Column("unknown_reason", sa.Text(), nullable=True),
        sa.Column("top_k_json", sa.JSON(), nullable=True),
    ],
    "shelf_snapshots": [
        sa.Column("source_type", sa.String(50), nullable=True),
        sa.Column("inference_json", sa.JSON(), nullable=True),
        sa.Column("comparison_json", sa.JSON(), nullable=True),
    ],
    "alerts": [
        sa.Column("dismissed", sa.Boolean(), nullable=True, server_default=sa.false()),
    ],
}


def _existing_columns(table: str) -> set:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table, columns in _NEW_COLUMNS.items():
        if table not in tables:
            continue
        existing = _existing_columns(table)
        for col in columns:
            if col.name not in existing:
                op.add_column(table, col)


def downgrade() -> None:
    for table, columns in _NEW_COLUMNS.items():
        existing = _existing_columns(table)
        for col in columns:
            if col.name in existing:
                op.drop_column(table, col.name)
