"""Several cameras per printer: `camera` (object) becomes `cameras` (list).

Revision ID: a6c3e8f1d2b7
Revises: f4a9c2e7b1d3
Create Date: 2026-11-15 21:00:00.000000
"""

import json
import uuid

import sqlalchemy as sa

from alembic import op

revision = "a6c3e8f1d2b7"
down_revision = "f4a9c2e7b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer") as batch_op:
        batch_op.add_column(
            sa.Column("cameras", sa.JSON(), nullable=False, server_default="[]")
        )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, camera FROM printer WHERE camera IS NOT NULL")
    ).all()
    for printer_id, camera in rows:
        value = json.loads(camera) if isinstance(camera, str) else camera
        if not isinstance(value, dict):
            continue
        cameras = [{"id": uuid.uuid4().hex[:12], "name": "Camera", **value}]
        bind.execute(
            sa.text("UPDATE printer SET cameras = :cameras WHERE id = :id"),
            {"cameras": json.dumps(cameras), "id": printer_id},
        )
    with op.batch_alter_table("printer") as batch_op:
        batch_op.drop_column("camera")


def downgrade() -> None:
    with op.batch_alter_table("printer") as batch_op:
        batch_op.add_column(sa.Column("camera", sa.JSON(), nullable=True))
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, cameras FROM printer")).all()
    for printer_id, cameras in rows:
        value = json.loads(cameras) if isinstance(cameras, str) else cameras
        if not value:
            continue
        first = {k: v for k, v in value[0].items() if k not in ("id", "name")}
        bind.execute(
            sa.text("UPDATE printer SET camera = :camera WHERE id = :id"),
            {"camera": json.dumps(first), "id": printer_id},
        )
    with op.batch_alter_table("printer") as batch_op:
        batch_op.drop_column("cameras")
