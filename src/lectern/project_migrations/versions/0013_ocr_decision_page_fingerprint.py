"""An answer to a shaky or picture-symbol question (#226) keeps a fingerprint of the page it
was given on, so assembling the Document again applies it only while that page is unchanged
(review.answer_page): two questions on "the" can share a page, an id and their text. Answers to
other questions, and every answer given before, have none and match as they did, but never a
shaky or symbol question.

Revision ID: p0013
Revises: p0012
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "p0013"
down_revision = "p0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ocr_decisions") as batch:
        batch.add_column(sa.Column("page_fingerprint", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ocr_decisions") as batch:
        batch.drop_column("page_fingerprint")
