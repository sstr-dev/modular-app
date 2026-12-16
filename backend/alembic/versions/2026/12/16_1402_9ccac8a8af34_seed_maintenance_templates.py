"""seed maintenance templates

Revision ID: 9ccac8a8af34
Revises: 34480c53f942
Create Date: 2026-12-16 14:02:39.326330

"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "9ccac8a8af34"
down_revision = "34480c53f942"
branch_labels = None
depends_on = None


def task(name, hours=None, days=None, description=""):
    return {
        "name": name,
        "description": description,
        "interval_hours": hours,
        "interval_days": days,
        "hold_when_due": False,
    }


# Starting points; intervals are rules of thumb, adjust them per printer/asset.
# Fixed ids so the downgrade removes only these.
TEMPLATES = [
    (
        "e0398e71-3531-4366-b56d-c64965375bbe",
        "printer",
        "FDM printer – routine",
        [
            task("Clean build plate (IPA, check coating)", hours=50),
            task("Clean nozzle, check for wear and leaks", hours=200),
            task("Check belt tension", hours=200, days=90),
            task("Clean extruder gears and filament path", hours=300),
            task(
                "Check fans (hotend, part cooling, electronics) for dust and noise",
                hours=300,
                days=90,
            ),
        ],
    ),
    (
        "5d1dc8f3-89fb-4875-bbdd-3ad5e6505f28",
        "printer",
        "FDM printer – service",
        [
            task(
                "Clean and lubricate linear rails, rods and lead screws",
                hours=500,
                days=180,
            ),
            task("Check frame screws, pulleys and eccentric nuts", hours=500, days=180),
            task("Check heater, thermistor and cable connectors", hours=1000, days=365),
            task("Replace nozzle", hours=1000),
            task("Replace PTFE tube (Bowden or hotend liner)", hours=1000, days=365),
            task("Check for firmware updates", days=90),
        ],
    ),
    (
        "277c10f4-309c-4cea-9c2a-5db1a952f5c2",
        "printer",
        "Multi-material unit",
        [
            task("Clean feeders, buffer and filament paths", hours=300, days=90),
            task("Check cutter and filament sensors", hours=300, days=90),
            task("Replace worn PTFE tubes in the feed paths", hours=1000, days=365),
        ],
    ),
    (
        "36296285-742b-426b-b007-37a6666b1b98",
        "printer",
        "Enclosed printer",
        [
            task("Replace activated carbon filter", hours=500, days=180),
            task("Clean chamber and exhaust fans", hours=300, days=90),
        ],
    ),
    (
        "0554d27d-233f-4060-b029-5ac3a7b96bad",
        "asset",
        "Filament dry box",
        [
            task(
                "Check or regenerate desiccant",
                days=30,
                description="Silica gel or desiccant capsules; regenerate or "
                "replace when the indicator changes colour.",
            ),
            task("Check seals and clips", days=180),
            task("Check hygrometer against a reference", days=365),
        ],
    ),
    (
        "e1940c53-5e8f-4f46-bfd6-fca30aad0142",
        "asset",
        "Enclosure / air filter",
        [
            task("Replace carbon filter", days=90),
            task("Replace HEPA filter", days=180),
            task("Clean enclosure fan", days=90),
        ],
    ),
    (
        "d04e82bb-c212-422e-9ead-c97fe1178568",
        "asset",
        "UPS",
        [
            task("Run battery self-test", days=90),
            task("Replace battery", days=1095),
        ],
    ),
    (
        "ea1301fb-36e8-4c51-89de-a87479e9a06b",
        "asset",
        "Server / NAS",
        [
            task("Check disk health (SMART)", days=30),
            task("Install updates", days=30),
            task("Test a backup restore", days=90),
            task("Clean dust filters and fans", days=180),
        ],
    ),
    (
        "ab7feea3-9b4d-4d72-a0ea-58fdfbfedc63",
        "asset",
        "Smoke detector / fire safety",
        [
            task("Test smoke detector", days=90),
            task("Check fire extinguisher (date, pressure)", days=365),
            task("Replace smoke detector", days=3650),
        ],
    ),
]

template = sa.table(
    "maintenance_template",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("name", sa.String()),
    sa.column("tasks", sa.JSON()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def upgrade():
    connection = op.get_bind()
    taken = {
        (kind, name.lower())
        for kind, name in connection.execute(
            sa.select(template.c.kind, template.c.name)
        )
    }
    now = datetime.now(UTC)
    rows = [
        {
            "id": uuid.UUID(template_id),
            "kind": kind,
            "name": name,
            "tasks": tasks,
            "created_at": now,
            "updated_at": now,
        }
        for template_id, kind, name, tasks in TEMPLATES
        # Keep a template of the same name someone already made.
        if (kind, name.lower()) not in taken
    ]
    if rows:
        op.bulk_insert(template, rows)


def downgrade():
    op.execute(
        template.delete().where(
            template.c.id.in_([uuid.UUID(row[0]) for row in TEMPLATES])
        )
    )
