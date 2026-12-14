import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import ConfigDict, EmailStr, Field, model_validator

from app.core.schemas import Schema
from app.integrations.contracts import VulnerabilitySummary
from app.modules.assets.fields import FieldDefinition
from app.modules.assets.lifecycle import AssetStatus

LocationKind = Literal[
    "site", "building", "room", "rack", "shelf", "datacenter", "other"
]
CompanyRole = Literal["manufacturer", "supplier", "service_provider"]
TypeCategory = Literal[
    "computer", "virtual", "peripheral", "network", "iot", "enclosure", "other"
]
Ownership = Literal["owned", "leased", "rented", "cloud"]
FieldSetEntity = Literal[
    "company", "person", "location", "license", "consumable_item", "contract",
    "service",
]  # fmt: skip
EventKind = Literal["created", "status", "updated", "note", "maintenance"]
EventSource = Literal["user", "agent", "wazuh", "netbox", "import", "internal"]

Name = Field(min_length=1, max_length=128)


class Input(Schema):
    """Write schema: unknown fields are rejected, strings trimmed, '' is None."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def trim(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {
            key: (value.strip() or None) if isinstance(value, str) else value
            for key, value in data.items()
        }


# Locations


class LocationFields(Input):
    name: str = Name
    parent_id: uuid.UUID | None = None
    kind: LocationKind = "other"
    description: str | None = Field(default=None, max_length=10000)
    company_id: uuid.UUID | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)


class LocationPublic(Schema):
    id: uuid.UUID
    name: str
    parent_id: uuid.UUID | None
    kind: str
    description: str | None
    company_id: uuid.UUID | None
    netbox_ref: dict[str, Any] | None
    extra_fields: dict[str, Any]
    asset_count: int = 0
    created_at: datetime
    updated_at: datetime


class LocationsPublic(Schema):
    data: list[LocationPublic]
    count: int


# Companies


class CompanyFields(Input):
    name: str = Name
    roles: list[CompanyRole] = Field(default_factory=list)
    website: str | None = Field(default=None, max_length=255)
    support_url: str | None = Field(default=None, max_length=255)
    support_email: EmailStr | None = None
    support_phone: str | None = Field(default=None, max_length=64)
    customer_number: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=10000)
    active: bool = True


class CompanyPublic(Schema):
    id: uuid.UUID
    name: str
    roles: list[str]
    website: str | None
    support_url: str | None
    support_email: str | None
    support_phone: str | None
    customer_number: str | None
    has_logo: bool = False
    extra_fields: dict[str, Any]
    notes: str | None
    active: bool
    created_at: datetime
    updated_at: datetime


class CompaniesPublic(Schema):
    data: list[CompanyPublic]
    count: int


# People


class PersonFields(Input):
    display_name: str = Field(min_length=1, max_length=255)
    user_id: uuid.UUID | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    company_id: uuid.UUID | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class PersonPublic(Schema):
    id: uuid.UUID
    display_name: str
    user_id: uuid.UUID | None
    email: str | None
    phone: str | None
    department: str | None
    company_id: uuid.UUID | None
    extra_fields: dict[str, Any]
    active: bool
    created_at: datetime
    updated_at: datetime


class PeoplePublic(Schema):
    data: list[PersonPublic]
    count: int


class UserCandidate(Schema):
    id: uuid.UUID
    email: str
    full_name: str | None
    active: bool
    person_id: uuid.UUID | None = Field(
        description="Person this user is already linked to, if any."
    )


class UserCandidatesPublic(Schema):
    data: list[UserCandidate]


# Custom field sets


class FieldSetUpdate(Input):
    field_definitions: list[FieldDefinition] = Field(max_length=100)


class FieldSetPublic(Schema):
    entity: FieldSetEntity
    field_definitions: list[FieldDefinition]


# Asset types and models


class AssetTypeFields(Input):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Name
    category: TypeCategory = "other"
    icon: str | None = Field(default=None, max_length=64)
    field_definitions: list[FieldDefinition] = Field(default_factory=list)
    inventory_capable: bool = False


class AssetTypePublic(Schema):
    id: uuid.UUID
    key: str
    name: str
    category: str
    icon: str | None
    field_definitions: list[FieldDefinition]
    inventory_capable: bool
    asset_count: int = 0
    created_at: datetime
    updated_at: datetime


class AssetTypesPublic(Schema):
    data: list[AssetTypePublic]
    count: int


class AssetModelFields(Input):
    name: str = Name
    type_id: uuid.UUID
    manufacturer_id: uuid.UUID | None = None
    part_number: str | None = Field(default=None, max_length=128)
    default_extra_fields: dict[str, Any] = Field(default_factory=dict)


class AssetModelPublic(Schema):
    id: uuid.UUID
    name: str
    type_id: uuid.UUID
    manufacturer_id: uuid.UUID | None
    manufacturer_name: str | None = None
    part_number: str | None
    default_extra_fields: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class AssetModelsPublic(Schema):
    data: list[AssetModelPublic]
    count: int


# Assets


class AssetFields(Input):
    name: str = Name
    type_id: uuid.UUID
    model_id: uuid.UUID | None = None
    asset_tag: str | None = Field(default=None, max_length=64)
    serial_number: str | None = Field(default=None, max_length=128)
    hostname: str | None = Field(default=None, max_length=255)
    ownership: Ownership = "owned"
    location_id: uuid.UUID | None = None
    person_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    manufacturer_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    purchase_date: date | None = None
    purchase_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    order_number: str | None = Field(default=None, max_length=64)
    warranty_end_date: date | None = None
    in_service_date: date | None = None
    retired_date: date | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=10000)


class AssetCreate(AssetFields):
    status: AssetStatus = AssetStatus.IN_STOCK


class AssetUpdate(AssetFields):
    """Full update; the status changes through its own endpoint."""


class AssetPublic(Schema):
    id: uuid.UUID
    name: str
    type_id: uuid.UUID
    type_name: str = ""
    type_icon: str | None = None
    model_id: uuid.UUID | None
    model_name: str | None = None
    manufacturer_id: uuid.UUID | None
    manufacturer_name: str | None = Field(
        default=None,
        description="The asset's own manufacturer, else its model's.",
    )
    asset_tag: str | None
    serial_number: str | None
    hostname: str | None
    status: AssetStatus
    ownership: Ownership
    location_id: uuid.UUID | None
    location_name: str | None = None
    person_id: uuid.UUID | None
    person_name: str | None = None
    parent_id: uuid.UUID | None
    parent_name: str | None = None
    image_id: uuid.UUID | None = Field(
        default=None,
        description="Primary image of the asset, else of its model (thumbnail).",
    )
    supplier_id: uuid.UUID | None
    purchase_date: date | None
    purchase_price: float | None
    currency: str | None
    order_number: str | None
    warranty_end_date: date | None
    in_service_date: date | None
    retired_date: date | None
    extra_fields: dict[str, Any]
    notes: str | None
    created_at: datetime
    updated_at: datetime


class AssetsPublic(Schema):
    data: list[AssetPublic]
    count: int


AssetSort = Literal[
    "name", "-name", "status", "-status", "updated_at", "-updated_at",
    "warranty_end_date", "-warranty_end_date",
]  # fmt: skip


class AssetNode(Schema):
    id: uuid.UUID
    name: str
    status: AssetStatus
    type_name: str
    location_id: uuid.UUID | None
    parent_id: uuid.UUID | None


class AssetTree(Schema):
    data: list[AssetNode]
    truncated: bool = Field(description="More assets exist than were returned.")


class StatusChange(Input):
    status: AssetStatus
    note: str | None = Field(default=None, max_length=2000)


class NoteCreate(Input):
    note: str = Field(min_length=1, max_length=10000)


class AssetEventPublic(Schema):
    id: uuid.UUID
    asset_id: uuid.UUID
    kind: EventKind
    changes: dict[str, Any]
    source: EventSource
    actor_id: uuid.UUID | None
    actor_name: str | None = None
    note: str | None
    occurred_at: datetime


class AssetEventsPublic(Schema):
    data: list[AssetEventPublic]
    count: int


# Images and documents

ImageTarget = Literal["asset", "model"]
AttachmentTarget = Literal[
    "asset", "model", "license", "contract", "consumable", "service"
]
DocumentType = Literal["invoice", "warranty", "manual", "license", "contract", "other"]


class ImagePublic(Schema):
    id: uuid.UUID
    asset_id: uuid.UUID | None
    model_id: uuid.UUID | None
    filename: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    caption: str | None
    is_primary: bool
    sort_order: int
    has_thumbnail: bool
    inherited: bool = Field(
        default=False, description="Image of the asset's model, not of the asset."
    )
    created_at: datetime


class ImagesPublic(Schema):
    data: list[ImagePublic]


class ImageUpdate(Input):
    caption: str | None = Field(default=None, max_length=255)
    is_primary: bool = False
    sort_order: int = Field(default=0, ge=0, le=10000)


class DocumentPublic(Schema):
    id: uuid.UUID
    storage: Literal["local", "link", "paperless"]
    paperless_document_id: int | None = None
    filename: str | None
    content_type: str | None
    size_bytes: int | None
    url: str | None
    title: str
    document_type: DocumentType | None
    document_date: date | None
    link_count: int = Field(
        default=1, description="Assets and models it is attached to."
    )
    inherited: bool = Field(
        default=False, description="Document of the asset's model, not of the asset."
    )
    created_at: datetime


class DocumentsPublic(Schema):
    data: list[DocumentPublic]
    count: int


class PaperlessDocument(Schema):
    """A document found in Paperless-ngx."""

    id: int
    title: str
    created: date | None
    filename: str | None
    url: str = Field(description="Opens the document in Paperless.")
    attached_document_id: uuid.UUID | None = Field(
        default=None, description="Already attached somewhere in this app."
    )


class PaperlessDocuments(Schema):
    data: list[PaperlessDocument]


class PaperlessAttach(Input):
    paperless_document_id: int = Field(gt=0)
    document_type: DocumentType | None = None


class DocumentUpdate(Input):
    title: str = Field(min_length=1, max_length=255)
    document_type: DocumentType | None = None
    document_date: date | None = None


# Export and import

ExportFormat = Literal["csv", "xlsx"]


class AssetImportField(Schema):
    """A target an import column can be mapped to."""

    key: str
    label: str
    required: bool = False


class AssetImportInspection(Schema):
    filename: str
    sheets: list[str]
    sheet: str | None
    columns: list[str]
    sample: list[list[str]] = Field(description="First rows, for the preview.")
    row_count: int
    fields: list[AssetImportField] = Field(description="Targets for the chosen type.")
    suggested: dict[str, str] = Field(
        description="Column → field guessed from the headers."
    )


class AssetImportOptions(Input):
    """How rows are matched and written (stored with import profiles)."""

    # Existing assets are found by the first of these fields with a value;
    # `extra.<key>` matches a custom field (e.g. a Zigbee IEEE address).
    match_on: list[str] = Field(
        default_factory=lambda: ["asset_tag", "serial_number"], max_length=5
    )
    on_duplicate: Literal["update", "skip"] = "update"
    # Create unknown models, manufacturers, suppliers, locations and people.
    create_missing: bool = True
    default_status: AssetStatus = AssetStatus.IN_STOCK
    sheet: str | None = Field(default=None, max_length=128)


class AssetImportSettings(AssetImportOptions):
    type_id: uuid.UUID
    # {column header: field key}; unmapped columns are ignored.
    mapping: dict[str, str] = Field(max_length=200)
    dry_run: bool = True
    profile_id: uuid.UUID | None = None


class AssetImportRowError(Schema):
    row: int = Field(description="Row number in the file (header = 1).")
    message: str


class AssetImportResult(Schema):
    id: uuid.UUID
    dry_run: bool
    total_rows: int
    created_count: int
    updated_count: int
    skipped_count: int
    error_count: int
    errors: list[AssetImportRowError]


class AssetImportProfileFields(Input):
    name: str = Field(min_length=1, max_length=128)
    type_id: uuid.UUID | None = None
    mapping: dict[str, str] = Field(default_factory=dict, max_length=200)
    options: AssetImportOptions = Field(default_factory=AssetImportOptions)


class AssetImportProfilePublic(Schema):
    id: uuid.UUID
    name: str
    type_id: uuid.UUID | None
    mapping: dict[str, str]
    options: AssetImportOptions
    updated_at: datetime


class AssetImportProfilesPublic(Schema):
    data: list[AssetImportProfilePublic]


class AssetImportRunPublic(Schema):
    id: uuid.UUID
    profile_id: uuid.UUID | None
    filename: str | None
    dry_run: bool
    total_rows: int
    created_count: int
    updated_count: int
    skipped_count: int
    error_count: int
    started_at: datetime
    finished_at: datetime | None


class AssetImportRunsPublic(Schema):
    data: list[AssetImportRunPublic]


# Phase 2: software products and licenses

LicenseType = Literal["perpetual", "subscription", "oem", "volume", "free"]


class SoftwareProductFields(Input):
    name: str = Field(min_length=1, max_length=255)
    manufacturer_id: uuid.UUID | None = None
    match_patterns: list[str] = Field(default_factory=list, max_length=50)
    ignored: bool = False
    notes: str | None = Field(default=None, max_length=10000)


class SoftwareProductPublic(Schema):
    id: uuid.UUID
    name: str
    manufacturer_id: uuid.UUID | None
    manufacturer_name: str | None = None
    match_patterns: list[str]
    ignored: bool
    notes: str | None
    license_count: int = 0


class SoftwareProductsPublic(Schema):
    data: list[SoftwareProductPublic]
    count: int


class LicenseFields(Input):
    name: str = Field(min_length=1, max_length=255)
    product_id: uuid.UUID | None = None
    license_type: LicenseType = "perpetual"
    seats: int | None = Field(default=None, ge=1, le=1_000_000)
    valid_from_date: date | None = None
    expires_date: date | None = None
    purchase_date: date | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    supplier_id: uuid.UUID | None = None
    order_number: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=10000)


class LicenseCreate(LicenseFields):
    license_key: str | None = Field(default=None, max_length=10000)


class LicenseUpdate(LicenseFields):
    # Omitted keeps the stored key; `remove_key` deletes it.
    license_key: str | None = Field(default=None, max_length=10000)
    remove_key: bool = False


class LicensePublic(Schema):
    id: uuid.UUID
    name: str
    product_id: uuid.UUID | None
    product_name: str | None = None
    license_type: LicenseType
    seats: int | None
    used_seats: int = 0
    has_key: bool = False
    valid_from_date: date | None
    expires_date: date | None
    purchase_date: date | None
    cost: float | None
    currency: str | None
    supplier_id: uuid.UUID | None
    order_number: str | None
    extra_fields: dict[str, Any]
    notes: str | None
    created_at: datetime
    updated_at: datetime


class LicensesPublic(Schema):
    data: list[LicensePublic]
    count: int


class LicenseKey(Schema):
    license_key: str | None


class AssignmentCreate(Input):
    asset_id: uuid.UUID | None = None
    person_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def one_target(self) -> AssignmentCreate:
        if (self.asset_id is None) == (self.person_id is None):
            raise ValueError("Assign to exactly one asset or person")
        return self


class AssignmentPublic(Schema):
    id: uuid.UUID
    license_id: uuid.UUID
    license_name: str = ""
    asset_id: uuid.UUID | None
    asset_name: str | None = None
    person_id: uuid.UUID | None
    person_name: str | None = None
    note: str | None
    assigned_at: datetime


class AssignmentsPublic(Schema):
    data: list[AssignmentPublic]


# Consumables

MovementKind = Literal["receipt", "issue", "adjust", "transfer"]


class ConsumableFields(Input):
    name: str = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=64)
    manufacturer_id: uuid.UUID | None = None
    part_number: str | None = Field(default=None, max_length=128)
    unit: str = Field(default="pcs", min_length=1, max_length=16)
    min_stock: int | None = Field(default=None, ge=0, le=10_000_000)
    compatible_model_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    supplier_id: uuid.UUID | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=10000)


class StockPublic(Schema):
    location_id: uuid.UUID
    location_name: str
    quantity: int


class ConsumablePublic(Schema):
    id: uuid.UUID
    name: str
    category: str | None
    manufacturer_id: uuid.UUID | None
    manufacturer_name: str | None = None
    part_number: str | None
    unit: str
    min_stock: int | None
    compatible_model_ids: list[uuid.UUID]
    unit_price: float | None
    currency: str | None
    supplier_id: uuid.UUID | None
    extra_fields: dict[str, Any]
    notes: str | None
    total: int = 0
    low: bool = False
    stock: list[StockPublic] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ConsumablesPublic(Schema):
    data: list[ConsumablePublic]
    count: int


class MovementCreate(Input):
    kind: MovementKind
    location_id: uuid.UUID
    # receipt/issue/transfer: amount moved; adjust: counted stock at location.
    quantity: int = Field(ge=0, le=10_000_000)
    to_location_id: uuid.UUID | None = None
    person_id: uuid.UUID | None = None
    asset_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)


class MovementPublic(Schema):
    id: uuid.UUID
    item_id: uuid.UUID
    kind: MovementKind
    location_id: uuid.UUID | None
    location_name: str | None = None
    to_location_id: uuid.UUID | None
    to_location_name: str | None = None
    quantity_delta: int
    person_id: uuid.UUID | None
    person_name: str | None = None
    asset_id: uuid.UUID | None
    asset_name: str | None = None
    actor_name: str | None = None
    note: str | None
    occurred_at: datetime


class MovementsPublic(Schema):
    data: list[MovementPublic]
    count: int


# Contracts

ContractKind = Literal[
    "maintenance", "support", "warranty_extension", "leasing", "rental",
    "subscription", "hosting", "service", "other",
]  # fmt: skip
ContractStatus = Literal["draft", "active", "terminated", "expired"]
BillingPeriod = Literal["once", "monthly", "quarterly", "yearly", "usage"]
ItemKind = Literal[
    "base", "addon", "ip", "storage", "traffic", "license", "support", "setup",
    "other",
]  # fmt: skip


class ContractFields(Input):
    name: str = Field(min_length=1, max_length=255)
    contract_number: str | None = Field(default=None, max_length=64)
    kind: ContractKind = "other"
    company_id: uuid.UUID | None = None
    contact_person_id: uuid.UUID | None = None
    owner_person_id: uuid.UUID | None = None
    status: ContractStatus = "active"
    start_date: date | None = None
    end_date: date | None = None
    notice_period_days: int | None = Field(default=None, ge=0, le=3650)
    auto_renew: bool = False
    renewal_months: int | None = Field(default=None, ge=1, le=120)
    terminated_date: date | None = None
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    customer_reference: str | None = Field(default=None, max_length=64)
    service_level: str | None = Field(default=None, max_length=10000)
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=10000)


class ContractItemFields(Input):
    name: str = Field(min_length=1, max_length=255)
    kind: ItemKind = "base"
    quantity: Decimal = Field(default=Decimal(1), ge=0, max_digits=12, decimal_places=3)
    unit: str | None = Field(default=None, max_length=16)
    unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=4
    )
    billing_period: BillingPeriod = "monthly"
    start_date: date | None = None
    end_date: date | None = None
    capacity: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=3
    )
    external_id: str | None = Field(default=None, max_length=128)
    asset_id: uuid.UUID | None = None
    license_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0, ge=0, le=10000)

    @model_validator(mode="after")
    def one_target(self) -> ContractItemFields:
        if sum(bool(x) for x in (self.asset_id, self.license_id, self.service_id)) > 1:
            raise ValueError("A line covers one asset, license or service")
        return self


class ContractItemPublic(Schema):
    id: uuid.UUID
    contract_id: uuid.UUID
    name: str
    kind: ItemKind
    quantity: float
    unit: str | None
    unit_price: float | None
    billing_period: BillingPeriod
    start_date: date | None
    end_date: date | None
    capacity: float | None
    external_id: str | None
    asset_id: uuid.UUID | None
    asset_name: str | None = None
    license_id: uuid.UUID | None
    license_name: str | None = None
    service_id: uuid.UUID | None = None
    service_name: str | None = None
    note: str | None
    sort_order: int
    active: bool = True
    monthly_cost: float | None = None


class ContractPublic(Schema):
    id: uuid.UUID
    name: str
    contract_number: str | None
    kind: ContractKind
    company_id: uuid.UUID | None
    company_name: str | None = None
    contact_person_id: uuid.UUID | None
    owner_person_id: uuid.UUID | None
    status: ContractStatus
    start_date: date | None
    end_date: date | None
    notice_period_days: int | None
    auto_renew: bool
    renewal_months: int | None
    terminated_date: date | None
    currency: str
    customer_reference: str | None
    service_level: str | None
    extra_fields: dict[str, Any]
    notes: str | None
    current_end_date: date | None = Field(
        default=None, description="End of the running term (auto-renewal applied)."
    )
    notice_date: date | None = Field(
        default=None, description="Last day to give notice for the running term."
    )
    monthly_cost: float = 0
    yearly_cost: float = 0
    one_time_cost: float = 0
    items: list[ContractItemPublic] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ContractsPublic(Schema):
    data: list[ContractPublic]
    count: int


# Services and relations (CMDB)

ServiceKind = Literal["business", "application", "technical"]
Environment = Literal["prod", "staging", "test", "dev"]
ServiceStatus = Literal["planned", "active", "deprecated", "retired"]
Criticality = Literal["low", "medium", "high", "critical"]
Deployment = Literal["container", "kubernetes", "vm", "bare_metal", "saas"]
RelationKind = Literal[
    "runs_on", "depends_on", "connected_to", "routes_through", "backed_up_by",
    "powered_by", "part_of", "member_of",
]  # fmt: skip
CiType = Literal["asset", "service"]
Url = Field(default=None, max_length=512, pattern=r"^https?://\S+$")


class ServiceFields(Input):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    name: str = Field(min_length=1, max_length=255)
    kind: ServiceKind = "application"
    environment: Environment = "prod"
    status: ServiceStatus = "active"
    criticality: Criticality = "medium"
    description: str | None = Field(default=None, max_length=10000)
    owner_person_id: uuid.UUID | None = None
    software_product_id: uuid.UUID | None = None
    version: str | None = Field(default=None, max_length=64)
    deployment: Deployment | None = None
    container_image: str | None = Field(default=None, max_length=255)
    container_name: str | None = Field(default=None, max_length=128)
    url: str | None = Url
    documentation_url: str | None = Url
    catalog_visible: bool = False
    catalog_category: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def container_only(self) -> ServiceFields:
        if self.deployment != "container":
            self.container_image = self.container_name = None
        return self


class ServicePublic(Schema):
    id: uuid.UUID
    key: str
    name: str
    kind: ServiceKind
    environment: Environment
    status: ServiceStatus
    criticality: Criticality
    description: str | None
    owner_person_id: uuid.UUID | None
    owner_name: str | None = None
    software_product_id: uuid.UUID | None
    product_name: str | None = None
    version: str | None
    deployment: Deployment | None
    container_image: str | None
    container_name: str | None
    url: str | None
    documentation_url: str | None
    catalog_visible: bool
    catalog_category: str | None
    extra_fields: dict[str, Any]
    relation_count: int = 0
    created_at: datetime
    updated_at: datetime


class ServicesPublic(Schema):
    data: list[ServicePublic]
    count: int


class CatalogEntry(Schema):
    """What any signed-in user may see of a catalog service."""

    id: uuid.UUID
    name: str
    description: str | None
    status: ServiceStatus
    catalog_category: str | None
    url: str | None
    documentation_url: str | None
    owner_name: str | None = None
    owner_email: str | None = None


class CatalogPublic(Schema):
    data: list[CatalogEntry]
    count: int


class RelationFields(Input):
    kind: RelationKind
    required: bool | None = Field(
        default=None, description="Hard dependency; empty uses the kind's default."
    )
    note: str | None = Field(default=None, max_length=255)


class RelationCreate(RelationFields):
    source_asset_id: uuid.UUID | None = None
    source_service_id: uuid.UUID | None = None
    target_asset_id: uuid.UUID | None = None
    target_service_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_per_end(self) -> RelationCreate:
        if (self.source_asset_id is None) == (self.source_service_id is None):
            raise ValueError("Give exactly one source (asset or service)")
        if (self.target_asset_id is None) == (self.target_service_id is None):
            raise ValueError("Give exactly one target (asset or service)")
        return self


class CiRef(Schema):
    """One end of a relation or a node in a graph."""

    id: uuid.UUID
    type: CiType
    name: str
    detail: str | None = Field(default=None, description="Asset type or service kind.")
    status: str


class RelationPublic(Schema):
    id: uuid.UUID
    kind: RelationKind
    source: CiRef
    target: CiRef
    required: bool
    note: str | None
    origin: str = Field(description="manual, suggested, netbox or import.")
    dependent_id: uuid.UUID = Field(
        description="The end that is affected when the other one fails."
    )
    created_at: datetime


class RelationsPublic(Schema):
    data: list[RelationPublic]
    count: int


class CiNode(CiRef):
    criticality: str | None = None
    environment: str | None = Field(
        default=None, description="Services only: prod, staging, test or dev."
    )
    depth: int | None = Field(
        default=None, description="Steps from the focused item (impact views)."
    )
    hard: bool | None = Field(
        default=None,
        description="Reached only through required relations (impact views).",
    )


class CiGraph(Schema):
    nodes: list[CiNode]
    relations: list[RelationPublic]
    truncated: bool = False


# Links to printers, stations and agents (phase 3b)

LinkedObjectType = Literal["printer", "device", "agent"]


class LinkDetails(Schema):
    """Last state read from the source object."""

    name: str
    detail: str | None = Field(default=None, description="Provider, kind or type.")
    model: str | None = None
    version: str | None = Field(default=None, description="Firmware or version.")
    active: bool = True
    last_seen_at: datetime | None = None
    address: str | None = Field(default=None, description="Last known IP.")
    print_hours: float | None = None
    print_jobs: int | None = None
    # From external inventories (NetBox, …)
    manufacturer: str | None = None
    serial: str | None = None
    asset_tag: str | None = None
    status: str | None = None
    location: str | None = Field(default=None, description="Site, rack or cluster.")
    platform: str | None = None
    hostname: str | None = None


class ExternalLinkPublic(Schema):
    id: uuid.UUID
    asset_id: uuid.UUID | None
    service_id: uuid.UUID | None
    target_name: str = Field(description="Name of the linked asset or service.")
    system: str
    object_type: str
    external_id: str
    name: str = Field(description="Name of the source object (last known).")
    label: str = Field(description='Source and object type, e.g. "NetBox device".')
    host_inventory: bool = Field(
        default=False,
        description="The source offers installed software, ports and "
        "vulnerabilities of this host (Wazuh).",
    )
    url: str | None
    missing: bool = Field(description="The source object was deleted.")
    details: LinkDetails | None = Field(
        default=None,
        description="Only with read access to the source module.",
    )
    last_synced_at: datetime | None


class ExternalLinksPublic(Schema):
    data: list[ExternalLinkPublic]
    count: int


class InventoryObjectType(Schema):
    key: str
    label: str


class InventorySourcePublic(Schema):
    """A configured external inventory (integration) objects can be linked from."""

    system: str
    label: str
    object_types: list[InventoryObjectType]
    master_data: bool = Field(
        default=False,
        description="Offers locations and manufacturers to import (NetBox).",
    )


class InventoryObject(Schema):
    """A device or VM in an external inventory, with its link here if any."""

    system: str
    object_type: str
    external_id: str
    name: str
    detail: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    serial: str | None = None
    asset_tag: str | None = None
    status: str | None = None
    active: bool = True
    location: str | None = None
    address: str | None = None
    url: str | None = None
    platform: str | None = Field(default=None, description="e.g. Proxmox LXC.")
    hostname: str | None = None
    version: str | None = Field(default=None, description="Agent version.")
    last_seen_at: datetime | None = None
    link_id: uuid.UUID | None = None
    linked_to: str | None = Field(
        default=None, description="Name of the asset or service it is linked to."
    )
    same_serial: str | None = Field(
        default=None,
        description="Name of an asset with the same serial number (not linked "
        "yet: link to it instead of creating another).",
    )


class InventoryObjects(Schema):
    data: list[InventoryObject]


class InventoryLinkCreate(Input):
    system: str = Field(min_length=1, max_length=16)
    object_type: str = Field(min_length=1, max_length=32)
    external_id: str = Field(min_length=1, max_length=128)
    asset_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_target(self) -> InventoryLinkCreate:
        if (self.asset_id is None) == (self.service_id is None):
            raise ValueError("Give an asset or a service")
        return self


class InventoryRecordItem(Input):
    external_id: str = Field(min_length=1, max_length=128)
    type_id: uuid.UUID | None = Field(
        default=None, description="Asset type; required except for services."
    )


class InventoryLinkRecord(Input):
    """Create assets (devices, VMs) or services from external objects and
    link them. Location, manufacturer and model are taken from the object
    unless `location_id` is given; services run on their linked host."""

    system: str = Field(min_length=1, max_length=16)
    object_type: str = Field(min_length=1, max_length=32)
    items: list[InventoryRecordItem] = Field(min_length=1, max_length=100)
    location_id: uuid.UUID | None = None


class InventoryMasterLocation(Schema):
    path: str = Field(description='e.g. "Home / Office / Rack A".')
    kind: str = Field(description="site, location or rack.")
    devices: int | None = Field(description="Devices there, with nested ones.")
    exists: bool = Field(description="A location with this path exists here.")


class InventoryMasterManufacturer(Schema):
    name: str
    devices: int
    components: int = Field(description="Installed modules and inventory items.")
    types: int = Field(description="Device and module types (catalog).")
    platforms: int
    exists: bool = Field(description="A company with this name exists here.")
    is_manufacturer: bool = Field(description="It has the manufacturer role.")


class InventoryMasterPreview(Schema):
    locations: list[InventoryMasterLocation]
    manufacturers: list[InventoryMasterManufacturer]


class InventoryMasterImport(Input):
    system: str = Field(min_length=1, max_length=16)
    locations: list[str] = Field(
        default_factory=list, max_length=5000, description="Paths to import."
    )
    manufacturers: list[str] = Field(default_factory=list, max_length=5000)
    dry_run: bool = True


class InventoryRecordIssue(Schema):
    external_id: str
    name: str | None = None
    message: str


class InventoryRecordResult(Schema):
    created: list[ExternalLinkPublic]
    errors: list[InventoryRecordIssue]
    notes: list[str] = Field(
        default_factory=list, description="E.g. services whose host is not linked."
    )


class LinkCandidate(Schema):
    object_type: LinkedObjectType
    external_id: str
    name: str
    detail: str | None = None
    model: str | None = None


class LinkCandidatesPublic(Schema):
    data: list[LinkCandidate]
    count: int


class LinkCreate(Input):
    object_type: LinkedObjectType
    external_id: str = Field(min_length=1, max_length=128)
    asset_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_target(self) -> LinkCreate:
        if (self.asset_id is None) == (self.service_id is None):
            raise ValueError("Give an asset or a service")
        return self


class LinkRecord(Input):
    """Create the asset (printer, station) or service (agent) and link it."""

    object_type: LinkedObjectType
    external_id: str = Field(min_length=1, max_length=128)
    type_id: uuid.UUID | None = Field(
        default=None, description="Asset type; required for printers and stations."
    )
    location_id: uuid.UUID | None = None


# Structured imports (types/models as YAML or JSON, master data)


class ImportItem(Schema):
    kind: str = Field(description="type, model, location, company or person.")
    name: str
    action: Literal["created", "updated", "unchanged"]


class ImportIssue(Schema):
    item: str
    message: str


class StructuredImportResult(Schema):
    dry_run: bool
    created: int
    updated: int
    unchanged: int
    error_count: int
    items: list[ImportItem] = Field(description="At most 1000 entries.")
    errors: list[ImportIssue] = Field(description="At most 200 entries.")


class ImageFetch(Input):
    url: str = Field(min_length=1, max_length=2048)


class HostInventoryOverview(Schema):
    lists: list[InventoryObjectType]
    summary: VulnerabilitySummary


class AssetVulnerabilitySummary(Schema):
    asset_id: uuid.UUID
    summary: VulnerabilitySummary


class LinkFillResult(Schema):
    filled: list[str] = Field(description='Fields filled in, e.g. "serial number".')


class InventorySync(Input):
    """Fill in empty fields of linked assets from their inventories."""

    system: str | None = Field(
        default=None, max_length=16, description="One inventory; all when empty."
    )
    dry_run: bool = True


class LinkTarget(Schema):
    """The asset or service a printer, station or agent is linked to."""

    external_id: str
    asset_id: uuid.UUID | None
    service_id: uuid.UUID | None
    target_name: str
