"""asset document paperless

Revision ID: 46b7f0433bf4
Revises: 509732730463
Create Date: 2026-11-27 16:06:38.962335

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "46b7f0433bf4"
down_revision = "509732730463"
branch_labels = None
depends_on = None

OLD = (
    "(storage = 'local' AND sha256 IS NOT NULL)"
    " OR (storage = 'link' AND url IS NOT NULL)"
)
NEW = OLD + " OR (storage = 'paperless' AND paperless_document_id IS NOT NULL)"


def upgrade():
    with op.batch_alter_table("asset_document", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("paperless_document_id", sa.Integer(), nullable=True)
        )
        batch_op.create_index(
            batch_op.f("ix_asset_document_paperless_document_id"),
            ["paperless_document_id"],
            unique=False,
        )
        batch_op.drop_constraint("ck_asset_document_storage", type_="check")
        batch_op.create_check_constraint("ck_asset_document_storage", NEW)


def downgrade():
    op.execute("DELETE FROM asset_document WHERE storage = 'paperless'")
    with op.batch_alter_table("asset_document", schema=None) as batch_op:
        batch_op.drop_constraint("ck_asset_document_storage", type_="check")
        batch_op.create_check_constraint("ck_asset_document_storage", OLD)
        batch_op.drop_index(batch_op.f("ix_asset_document_paperless_document_id"))
        batch_op.drop_column("paperless_document_id")
