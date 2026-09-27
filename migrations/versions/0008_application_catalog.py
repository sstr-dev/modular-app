"""Move application catalog and release state into SQL and reference apps from menus."""

import sqlalchemy as sa
from alembic import op

revision: str = "0008_application_catalog"
down_revision: str | None = "0007_menu_icons"
branch_labels: str | None = None
depends_on: str | None = None

# Frozen defaults. Operator-specific data is imported by migrate_catalog after upgrade.
SEEDS = [
    {
        "id": "espconnect",
        "name": "ESPConnect",
        "description": "ESP32 and ESP8266 browser control center.",
        "category": "Electronics",
        "url": "",
        "homepage": "",
        "embedded": True,
        "install_method": "github-release-zip",
        "repository": "thelastoutpostworkshop/ESPConnect",
        "asset_pattern": "dist.zip",
        "strip_directory": "dist",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "fluidd",
        "name": "Fluidd",
        "description": "Static printer interface for an existing compatible backend.",
        "category": "3D printing",
        "url": "",
        "homepage": "https://docs.fluidd.xyz/",
        "embedded": True,
        "install_method": "github-release-zip",
        "repository": "fluidd-core/fluidd",
        "asset_pattern": "fluidd.zip",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "cyberchef",
        "name": "CyberChef",
        "description": "Local browser tools for encoding, decoding and analyzing data.",
        "category": "Tools",
        "url": "",
        "homepage": "",
        "embedded": True,
        "install_method": "github-release-zip",
        "repository": "gchq/CyberChef",
        "asset_pattern": "CyberChef_*.zip",
        "strip_directory": "",
        "entry_pattern": "CyberChef_*.html",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "esppinout",
        "name": "ESP Pinout Explorer",
        "description": "Interactive ESP pinout reference.",
        "category": "Electronics",
        "url": "https://thelastoutpostworkshop.github.io/esp-pinout-explorer/",
        "homepage": "https://github.com/thelastoutpostworkshop/esp-pinout-explorer/tree/main",
        "embedded": True,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "kiri-moto",
        "name": "Kiri:Moto",
        "description": "Online browser slicer.",
        "category": "3D printing",
        "url": "https://grid.space/kiri/",
        "homepage": "https://docs.grid.space/",
        "embedded": True,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "mainsail",
        "name": "Mainsail",
        "description": "Link to an existing printer interface.",
        "category": "3D printing",
        "url": "",
        "homepage": "https://docs.mainsail.xyz/",
        "embedded": True,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "octoprint",
        "name": "OctoPrint",
        "description": "Link to an existing printer server.",
        "category": "3D printing",
        "url": "",
        "homepage": "https://octoprint.org/",
        "embedded": True,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "esphome",
        "name": "ESPHome",
        "description": "Link to an existing device dashboard.",
        "category": "Electronics",
        "url": "",
        "homepage": "https://esphome.io/",
        "embedded": True,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
    {
        "id": "home-assistant",
        "name": "Home Assistant",
        "description": "Link to an existing home automation service.",
        "category": "Smart home",
        "url": "",
        "homepage": "https://www.home-assistant.io/",
        "embedded": False,
        "install_method": "link",
        "repository": "",
        "asset_pattern": "",
        "strip_directory": "",
        "entry_pattern": "",
        "check_interval": 86400.0,
        "revision": 0,
    },
]


def upgrade() -> None:
    table = op.create_table(
        "applications",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(2000), nullable=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("homepage", sa.String(2048), nullable=False),
        sa.Column("embedded", sa.Boolean(), nullable=False),
        sa.Column("install_method", sa.String(32), nullable=False),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("asset_pattern", sa.String(200), nullable=False),
        sa.Column("strip_directory", sa.String(200), nullable=False),
        sa.Column("entry_pattern", sa.String(200), nullable=False),
        sa.Column("check_interval", sa.Float(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("current_generation", sa.String(32), nullable=True),
        sa.Column("previous_generation", sa.String(32), nullable=True),
        sa.Column("version", sa.String(255), nullable=True),
        sa.Column("backup_version", sa.String(255), nullable=True),
        sa.Column("latest_version", sa.String(255), nullable=True),
        sa.Column("last_check", sa.Float(), nullable=True),
        sa.Column("last_update", sa.Float(), nullable=True),
        sa.Column("error", sa.String(2000), nullable=True),
    )
    op.bulk_insert(table, SEEDS)
    with op.batch_alter_table("menu_links") as batch:
        batch.add_column(sa.Column("application_id", sa.String(64), nullable=True))
        batch.create_foreign_key(
            "fk_menu_links_application_id_applications",
            "applications",
            ["application_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index("ix_menu_links_application_id", ["application_id"])


def downgrade() -> None:
    # Preserve usable destinations when removing application references.
    connection = op.get_bind()
    apps = connection.execute(
        sa.text("SELECT id, url, install_method FROM applications")
    ).mappings()
    for app in apps:
        url = app["url"] if app["install_method"] == "link" else f"/apps/{app['id']}/"
        connection.execute(
            sa.text("UPDATE menu_links SET url=:url WHERE application_id=:id"),
            {"url": url, "id": app["id"]},
        )
    with op.batch_alter_table("menu_links") as batch:
        batch.drop_index("ix_menu_links_application_id")
        batch.drop_constraint("fk_menu_links_application_id_applications", type_="foreignkey")
        batch.drop_column("application_id")
    op.drop_table("applications")
