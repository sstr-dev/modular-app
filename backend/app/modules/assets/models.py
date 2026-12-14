"""Asset management: locations, people, companies, types, models and assets.

Plan: `.local/plans/asset-management.md` (phase 1). Lifecycle statuses and the
allowed transitions live in `lifecycle.py`; per-type custom fields are JSON
definitions validated in `fields.py`.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


def _timestamp() -> Column[datetime]:
    return Column(DateTime(timezone=True), nullable=False)


def _fk(target: str, *, ondelete: str, index: bool = False) -> Column[uuid.UUID]:
    return Column(Uuid(), ForeignKey(target, ondelete=ondelete), index=index)


def _json(default: Any = None) -> Column[Any]:
    return Column(JSON, nullable=False, default=default)


class Location(ORMModel, table=True):
    """Site, building, room, rack or shelf; a tree through `parent_id`."""

    __tablename__ = "asset_location"
    __table_args__ = (
        UniqueConstraint("parent_id", "name", name="uq_asset_location_parent_name"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    parent_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("asset_location.id", ondelete="RESTRICT", index=True),
    )
    name: str = Field(max_length=128)
    kind: str = Field(default="other", max_length=32)
    description: str | None = Field(default=None, sa_column=Column(Text))
    company_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    netbox_ref: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class Company(ORMModel, table=True):
    """Manufacturer, supplier or service provider."""

    __tablename__ = "asset_company"
    __table_args__ = (UniqueConstraint("name", name="uq_asset_company_name"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=128)
    roles: list[str] = Field(default_factory=list, sa_column=_json([]))
    website: str | None = Field(default=None, max_length=255)
    support_url: str | None = Field(default=None, max_length=255)
    support_email: str | None = Field(default=None, max_length=255)
    support_phone: str | None = Field(default=None, max_length=64)
    customer_number: str | None = Field(default=None, max_length=64)
    logo_sha256: str | None = Field(default=None, max_length=64)
    logo_content_type: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    notes: str | None = Field(default=None, sa_column=Column(Text))
    active: bool = True
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class Person(ORMModel, table=True):
    """Someone assets are assigned to: an app user, or a person without login."""

    __tablename__ = "asset_person"
    __table_args__ = (UniqueConstraint("user_id", name="uq_asset_person_user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("user.id", ondelete="SET NULL"),
    )
    display_name: str = Field(max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    company_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    active: bool = True
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class CustomFieldSet(ORMModel, table=True):
    """Custom field definitions for entities other than assets."""

    __tablename__ = "custom_field_set"
    __table_args__ = (UniqueConstraint("entity", name="uq_custom_field_set_entity"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    entity: str = Field(max_length=32)
    field_definitions: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=_json([])
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetType(ORMModel, table=True):
    __tablename__ = "asset_type"
    __table_args__ = (UniqueConstraint("key", name="uq_asset_type_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    key: str = Field(max_length=64)
    name: str = Field(max_length=128)
    category: str = Field(default="other", max_length=32)
    icon: str | None = Field(default=None, max_length=64)
    field_definitions: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=_json([])
    )
    inventory_capable: bool = False
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetModel(ORMModel, table=True):
    """Manufacturer model, e.g. a specific monitor."""

    __tablename__ = "asset_model"
    __table_args__ = (
        UniqueConstraint(
            "manufacturer_id", "name", name="uq_asset_model_manufacturer_name"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    type_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("asset_type.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    manufacturer_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    name: str = Field(max_length=128)
    part_number: str | None = Field(default=None, max_length=128)
    default_extra_fields: dict[str, Any] = Field(
        default_factory=dict, sa_column=_json({})
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class Asset(ORMModel, table=True):
    __tablename__ = "asset"
    __table_args__ = (UniqueConstraint("asset_tag", name="uq_asset_asset_tag"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    type_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("asset_type.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    model_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_model.id", ondelete="SET NULL")
    )
    name: str = Field(max_length=128)
    asset_tag: str | None = Field(default=None, max_length=64)
    serial_number: str | None = Field(default=None, max_length=128, index=True)
    hostname: str | None = Field(default=None, max_length=255, index=True)
    status: str = Field(default="in_stock", max_length=32, index=True)
    ownership: str = Field(default="owned", max_length=16)
    location_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("asset_location.id", ondelete="SET NULL", index=True),
    )
    person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="SET NULL", index=True)
    )
    parent_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="SET NULL", index=True)
    )
    # Own manufacturer, for assets without a model; otherwise the model's
    # manufacturer applies unless this overrides it.
    manufacturer_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("asset_company.id", ondelete="SET NULL", index=True),
    )
    supplier_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    purchase_date: date | None = Field(default=None, sa_column=Column(Date))
    purchase_price: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(12, 2))
    )
    currency: str | None = Field(default=None, max_length=3)
    order_number: str | None = Field(default=None, max_length=64)
    warranty_end_date: date | None = Field(default=None, sa_column=Column(Date))
    in_service_date: date | None = Field(default=None, sa_column=Column(Date))
    retired_date: date | None = Field(default=None, sa_column=Column(Date))
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    notes: str | None = Field(default=None, sa_column=Column(Text))
    # Warranty end the reminder was sent for (restart-safe, once per date).
    warranty_notified_date: date | None = Field(default=None, sa_column=Column(Date))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetEvent(ORMModel, table=True):
    """Business timeline of one asset (the audit log stays the security record)."""

    __tablename__ = "asset_event"
    __table_args__ = (
        Index("ix_asset_event_asset_id_occurred_at", "asset_id", "occurred_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    asset_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("asset.id", ondelete="CASCADE"), nullable=False
        )
    )
    # created | status | updated | note | maintenance
    kind: str = Field(max_length=32)
    changes: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    # user | agent | wazuh | netbox | import
    source: str = Field(default="user", max_length=16)
    actor_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    note: str | None = Field(default=None, sa_column=Column(Text))
    occurred_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


# Exactly one of asset_id / model_id is set (portable boolean comparison).
_ONE_TARGET = "(asset_id IS NULL) <> (model_id IS NULL)"


class AssetImage(ORMModel, table=True):
    """Photo of one asset, or of a model (shown for all its assets)."""

    __tablename__ = "asset_image"
    __table_args__ = (CheckConstraint(_ONE_TARGET, name="ck_asset_image_target"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    model_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_model.id", ondelete="CASCADE", index=True)
    )
    # Blobs in the `asset-images` namespace.
    sha256: str = Field(max_length=64, index=True)
    thumbnail_sha256: str | None = Field(default=None, max_length=64, index=True)
    filename: str = Field(max_length=255)
    content_type: str = Field(max_length=64)
    size_bytes: int
    width: int | None = None
    height: int | None = None
    caption: str | None = Field(default=None, max_length=255)
    is_primary: bool = False
    sort_order: int = 0
    uploaded_by_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetDocument(ORMModel, table=True):
    """Stored file (`local`) or external link; attached through links."""

    __tablename__ = "asset_document"
    __table_args__ = (
        CheckConstraint(
            "(storage = 'local' AND sha256 IS NOT NULL)"
            " OR (storage = 'link' AND url IS NOT NULL)"
            " OR (storage = 'paperless' AND paperless_document_id IS NOT NULL)",
            name="ck_asset_document_storage",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # local | link | paperless (stays in Paperless; `url` opens it there)
    storage: str = Field(max_length=16)
    # Blob in the `asset-documents` namespace for `local`.
    sha256: str | None = Field(default=None, max_length=64, index=True)
    filename: str | None = Field(default=None, max_length=255)
    content_type: str | None = Field(default=None, max_length=128)
    size_bytes: int | None = None
    url: str | None = Field(default=None, max_length=1024)
    paperless_document_id: int | None = Field(default=None, index=True)
    title: str = Field(max_length=255)
    # invoice | warranty | manual | license | contract | other
    document_type: str | None = Field(default=None, max_length=64)
    document_date: date | None = Field(default=None, sa_column=Column(Date))
    uploaded_by_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


_LINK_TARGETS = (
    "asset_id",
    "model_id",
    "license_id",
    "contract_id",
    "consumable_item_id",
    "service_id",
)


class AssetDocumentLink(ORMModel, table=True):
    """Attaches one document to one target (one invoice, many assets)."""

    __tablename__ = "asset_document_link"
    __table_args__ = (
        CheckConstraint(
            " + ".join(
                f"(CASE WHEN {column} IS NULL THEN 0 ELSE 1 END)"
                for column in _LINK_TARGETS
            )
            + " = 1",
            name="ck_asset_document_link_target",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    document_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("asset_document.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    model_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_model.id", ondelete="CASCADE", index=True)
    )
    license_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("software_license.id", ondelete="CASCADE", index=True),
    )
    contract_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("contract.id", ondelete="CASCADE", index=True)
    )
    consumable_item_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("consumable_item.id", ondelete="CASCADE", index=True),
    )
    service_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("service.id", ondelete="CASCADE", index=True)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetImportProfile(ORMModel, table=True):
    """Saved column mapping for repeated imports of the same spreadsheet."""

    __tablename__ = "asset_import_profile"
    __table_args__ = (UniqueConstraint("name", name="uq_asset_import_profile_name"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=128)
    type_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_type.id", ondelete="SET NULL")
    )
    # {column header: target field}, e.g. {"IEEE": "extra.ieee"}
    mapping: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    # sheet, match_on, on_duplicate, create_missing, default_status
    options: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetImportRun(ORMModel, table=True):
    """Record of one import (the file itself is not kept)."""

    __tablename__ = "asset_import_run"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    profile_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_import_profile.id", ondelete="SET NULL")
    )
    filename: str | None = Field(default=None, max_length=255)
    dry_run: bool = False
    total_rows: int = 0
    created_count: int = 0
    updated_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    # [{row, message}], at most 200 entries
    errors: list[dict[str, Any]] = Field(default_factory=list, sa_column=_json([]))
    created_by_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    started_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


# Phase 2: software, licenses, consumables, contracts


class SoftwareProduct(ORMModel, table=True):
    """Software title; licenses refer to it (inventory matching comes later)."""

    __tablename__ = "software_product"
    __table_args__ = (
        UniqueConstraint(
            "manufacturer_id", "name", name="uq_software_product_manufacturer_name"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    manufacturer_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    name: str = Field(max_length=255)
    # Name patterns of reported packages that belong to this product.
    match_patterns: list[str] = Field(default_factory=list, sa_column=_json([]))
    ignored: bool = False
    notes: str | None = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class SoftwareLicense(ORMModel, table=True):
    __tablename__ = "software_license"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("software_product.id", ondelete="SET NULL", index=True),
    )
    name: str = Field(max_length=255)
    # perpetual | subscription | oem | volume | free
    license_type: str = Field(default="perpetual", max_length=32)
    # None = unlimited
    seats: int | None = None
    # Encrypted with DB_ENC_KEY; never returned in lists or logged.
    license_key: str | None = Field(default=None, sa_column=Column(Text))
    valid_from_date: date | None = Field(default=None, sa_column=Column(Date))
    expires_date: date | None = Field(default=None, sa_column=Column(Date, index=True))
    purchase_date: date | None = Field(default=None, sa_column=Column(Date))
    cost: Decimal | None = Field(default=None, sa_column=Column(Numeric(12, 2)))
    currency: str | None = Field(default=None, max_length=3)
    supplier_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    order_number: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    notes: str | None = Field(default=None, sa_column=Column(Text))
    expiry_notified_date: date | None = Field(default=None, sa_column=Column(Date))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class LicenseAssignment(ORMModel, table=True):
    """One seat of a license, used by an asset or a person."""

    __tablename__ = "license_assignment"
    __table_args__ = (
        CheckConstraint(
            "(asset_id IS NULL) <> (person_id IS NULL)",
            name="ck_license_assignment_target",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    license_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("software_license.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="CASCADE", index=True)
    )
    note: str | None = Field(default=None, max_length=255)
    assigned_by_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    assigned_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class ConsumableItem(ORMModel, table=True):
    """Stock article, e.g. a toner or a cable type."""

    __tablename__ = "consumable_item"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=255)
    category: str | None = Field(default=None, max_length=64, index=True)
    manufacturer_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    part_number: str | None = Field(default=None, max_length=128)
    unit: str = Field(default="pcs", max_length=16)
    # Warn when the total over all locations drops below this.
    min_stock: int | None = None
    compatible_model_ids: list[str] = Field(default_factory=list, sa_column=_json([]))
    unit_price: Decimal | None = Field(default=None, sa_column=Column(Numeric(12, 2)))
    currency: str | None = Field(default=None, max_length=3)
    supplier_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL")
    )
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    notes: str | None = Field(default=None, sa_column=Column(Text))
    # Set when the low-stock notice went out; cleared once stock recovers.
    low_notified: bool = False
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class ConsumableStock(ORMModel, table=True):
    __tablename__ = "consumable_stock"
    __table_args__ = (
        UniqueConstraint(
            "item_id", "location_id", name="uq_consumable_stock_item_location"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    item_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("consumable_item.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    location_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("asset_location.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    quantity: int = 0


class ConsumableMovement(ORMModel, table=True):
    """Receipt, issue, count correction or transfer; stock follows in one go."""

    __tablename__ = "consumable_movement"
    __table_args__ = (
        Index("ix_consumable_movement_item_id_occurred_at", "item_id", "occurred_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    item_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("consumable_item.id", ondelete="CASCADE"), nullable=False
        )
    )
    # receipt | issue | adjust | transfer
    kind: str = Field(max_length=16)
    location_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_location.id", ondelete="SET NULL")
    )
    # Destination of a transfer.
    to_location_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_location.id", ondelete="SET NULL")
    )
    quantity_delta: int
    person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="SET NULL")
    )
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="SET NULL")
    )
    actor_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("user.id", ondelete="SET NULL")
    )
    note: str | None = Field(default=None, max_length=255)
    occurred_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class Contract(ORMModel, table=True):
    __tablename__ = "contract"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=255)
    contract_number: str | None = Field(default=None, max_length=64)
    # maintenance | support | warranty_extension | leasing | rental |
    # subscription | hosting | service | other
    kind: str = Field(default="other", max_length=32)
    company_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_company.id", ondelete="SET NULL", index=True)
    )
    contact_person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="SET NULL")
    )
    owner_person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="SET NULL")
    )
    # draft | active | terminated | expired
    status: str = Field(default="active", max_length=16, index=True)
    start_date: date | None = Field(default=None, sa_column=Column(Date))
    end_date: date | None = Field(default=None, sa_column=Column(Date, index=True))
    notice_period_days: int | None = None
    auto_renew: bool = False
    renewal_months: int | None = None
    terminated_date: date | None = Field(default=None, sa_column=Column(Date))
    currency: str = Field(default="EUR", max_length=3)
    customer_reference: str | None = Field(default=None, max_length=64)
    service_level: str | None = Field(default=None, sa_column=Column(Text))
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    notes: str | None = Field(default=None, sa_column=Column(Text))
    # Deadlines the reminders went out for (restart-safe, once per date).
    notice_notified_date: date | None = Field(default=None, sa_column=Column(Date))
    end_notified_date: date | None = Field(default=None, sa_column=Column(Date))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class ContractItem(ORMModel, table=True):
    """Line of a contract as on the invoice, optionally covering one target."""

    __tablename__ = "contract_item"
    __table_args__ = (
        CheckConstraint(
            "(CASE WHEN asset_id IS NULL THEN 0 ELSE 1 END)"
            " + (CASE WHEN license_id IS NULL THEN 0 ELSE 1 END)"
            " + (CASE WHEN service_id IS NULL THEN 0 ELSE 1 END) <= 1",
            name="ck_contract_item_target",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    contract_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("contract.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(max_length=255)
    # base | addon | ip | storage | traffic | license | support | setup | other
    kind: str = Field(default="base", max_length=32)
    quantity: Decimal = Field(
        default=Decimal(1), sa_column=Column(Numeric(12, 3), nullable=False)
    )
    unit: str | None = Field(default=None, max_length=16)
    unit_price: Decimal | None = Field(default=None, sa_column=Column(Numeric(12, 4)))
    # once | monthly | quarterly | yearly | usage
    billing_period: str = Field(default="monthly", max_length=16)
    start_date: date | None = Field(default=None, sa_column=Column(Date))
    end_date: date | None = Field(default=None, sa_column=Column(Date))
    capacity: Decimal | None = Field(default=None, sa_column=Column(Numeric(12, 3)))
    external_id: str | None = Field(default=None, max_length=128)
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="SET NULL", index=True)
    )
    license_id: uuid.UUID | None = Field(
        default=None,
        sa_column=_fk("software_license.id", ondelete="SET NULL", index=True),
    )
    service_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("service.id", ondelete="SET NULL", index=True)
    )
    note: str | None = Field(default=None, max_length=255)
    sort_order: int = 0


# Services and relations (CMDB, phase 3)


class Service(ORMModel, table=True):
    """Business service, application or technical service (also containers)."""

    __tablename__ = "service"
    __table_args__ = (
        UniqueConstraint("key", "environment", name="uq_service_key_environment"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    key: str = Field(max_length=64)
    name: str = Field(max_length=255)
    # business | application | technical
    kind: str = Field(default="application", max_length=32)
    # prod | staging | test | dev
    environment: str = Field(default="prod", max_length=16)
    # planned | active | deprecated | retired
    status: str = Field(default="active", max_length=16, index=True)
    # low | medium | high | critical
    criticality: str = Field(default="medium", max_length=16)
    description: str | None = Field(default=None, sa_column=Column(Text))
    owner_person_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset_person.id", ondelete="SET NULL", index=True)
    )
    software_product_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("software_product.id", ondelete="SET NULL")
    )
    version: str | None = Field(default=None, max_length=64)
    # container | kubernetes | vm | bare_metal | saas
    deployment: str | None = Field(default=None, max_length=16)
    container_image: str | None = Field(default=None, max_length=255)
    container_name: str | None = Field(default=None, max_length=128)
    url: str | None = Field(default=None, max_length=512)
    documentation_url: str | None = Field(default=None, max_length=512)
    catalog_visible: bool = False
    catalog_category: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict, sa_column=_json({}))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class CiRelation(ORMModel, table=True):
    """Directed relation between two configuration items (asset or service).

    Read as "source <kind> target", e.g. "app runs_on server". Which end
    depends on the other is decided per kind (`cmdb.KINDS`).
    """

    __tablename__ = "ci_relation"
    __table_args__ = (
        CheckConstraint(
            "(source_asset_id IS NULL) <> (source_service_id IS NULL)",
            name="ck_ci_relation_source",
        ),
        CheckConstraint(
            "(target_asset_id IS NULL) <> (target_service_id IS NULL)",
            name="ck_ci_relation_target",
        ),
        # Asset and service ids never collide (UUIDs), so COALESCE is the node.
        Index(
            "uq_ci_relation_edge",
            "kind",
            text("coalesce(source_asset_id, source_service_id)"),
            text("coalesce(target_asset_id, target_service_id)"),
            unique=True,
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # runs_on | depends_on | connected_to | routes_through | backed_up_by |
    # powered_by | part_of | member_of
    kind: str = Field(max_length=32)
    source_asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    source_service_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("service.id", ondelete="CASCADE", index=True)
    )
    target_asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    target_service_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("service.id", ondelete="CASCADE", index=True)
    )
    # Hard dependency (failure of the dependency means failure) or soft.
    required: bool = True
    note: str | None = Field(default=None, max_length=255)
    # manual | suggested | internal | netbox | import
    source: str = Field(default="manual", max_length=16)
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )


class AssetExternalRef(ORMModel, table=True):
    """Link of an asset or service to an object in another module or system.

    `system="internal"` points to this app's printers, stations (devices) and
    agents; NetBox, Wazuh and the inventory agent use other systems later.
    `data` is the last state read from the source (shown when it is gone).
    """

    __tablename__ = "asset_external_ref"
    __table_args__ = (
        UniqueConstraint(
            "system",
            "object_type",
            "external_id",
            name="uq_asset_external_ref_system_object",
        ),
        CheckConstraint(
            "(asset_id IS NULL) <> (service_id IS NULL)",
            name="ck_asset_external_ref_target",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    asset_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("asset.id", ondelete="CASCADE", index=True)
    )
    service_id: uuid.UUID | None = Field(
        default=None, sa_column=_fk("service.id", ondelete="CASCADE", index=True)
    )
    system: str = Field(max_length=16)
    object_type: str = Field(max_length=32)
    external_id: str = Field(max_length=128)
    url: str | None = Field(default=None, max_length=512)
    data: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    last_synced_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    # Set when the source object was found deleted (the link is kept).
    missing_since: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_column=_timestamp()
    )
