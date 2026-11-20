"""Filament tag formats behind one interface (OpenPrintTag, OpenSpool, ...).

A format maps a filament profile to the payload of one NDEF record and back.
FilaMan tags name a spool instead (`FILAMAN`, written for a spool, not part of
the profile formats in `FORMATS`).
Containers (Type 2 / Type 5 memory, TLVs, records) are handled by `ndef`, so
a new format only implements `matches`, `decode`, `image` and `preview` and is
added to `FORMATS`. Reading tries every format on the tag's NDEF message;
profiles are matched by material UUID, then brand and name, then (for formats
without a product name) brand, material and color.
"""

import re
import uuid
from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import ConfigDict, JsonValue
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.schemas import STRICT_RESPONSE_SCHEMA, Schema
from app.modules.printers.inventory.base import Spool
from app.modules.printers.materials.colors import color_hex
from app.modules.printers.materials.profiles import list_profiles
from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import filaman_tag, ndef, openspool
from app.modules.printers.nfc import openprinttag as opt
from app.modules.printers.nfc.ndef import ContainerKind, TagError
from app.modules.printers.nfc.openprinttag_spec import ENUMS


class TagFormatKey(StrEnum):
    OPENPRINTTAG = "openprinttag"
    OPENSPOOL = "openspool"
    FILAMAN = "filaman"


class TagSize(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    value: int
    label: str


class TagFormatInfo(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    key: TagFormatKey
    label: str
    description: str
    # Tag memory layouts the format can be written to.
    containers: list[ContainerKind]
    sizes: list[TagSize]
    default_capacity: int
    download_extension: str


class TagPreview(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    format: TagFormatKey
    capacity: int
    fields: dict[str, JsonValue]
    # Bytes used by the data and available for it on the tag.
    used_bytes: int
    room_bytes: int
    material_uuid: str | None = None
    missing: list[str]


class TagRegion(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    offset: int
    size: int
    used: int


class TagReading(Schema):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    format: TagFormatKey
    container: ContainerKind
    # Data area of the tag in bytes.
    capacity: int
    regions: dict[str, TagRegion]
    main: dict[str, JsonValue]
    aux: dict[str, JsonValue] | None = None
    # Keys the format does not define, per section (hex for bytes).
    unknown: dict[str, dict[str, JsonValue]]
    uris: list[str]
    uuids: dict[str, str]
    remaining_weight_g: float | None = None
    # Profile with the same material UUID (or brand and name / material, color).
    profile_id: uuid.UUID | None = None
    suggested_profile: dict[str, JsonValue]
    # FilaMan tags: the spool or storage location they name, and the spool
    # itself when FilaMan is the inventory in use.
    spool_id: int | None = None
    location_id: int | None = None
    spool: Spool | None = None


def json_value(value: Any) -> JsonValue:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_value(item) for item in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def material_type(material: str) -> str | None:
    """Specification abbreviation of a library material, e.g. 'PLA+' -> 'PLA'."""
    known = {name.lower(): name for name in ENUMS["material_type"].values()}
    if material.lower() in known:
        return known[material.lower()]
    for token in re.findall(r"[A-Za-z0-9]+", material):
        if token.lower() in known:
            return known[token.lower()]
    return None


def material_name(profile: FilamentProfile) -> str:
    """Product name incl. color, like manufacturers write it ('PLA ... Black')."""
    name = profile.name
    if profile.color_name and profile.color_name.lower() not in name.lower():
        name = f"{name} {profile.color_name}"
    return name.encode()[:63].decode(errors="ignore").strip()


def file_name(profile: FilamentProfile) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", material_name(profile)).strip("-")
    return name or "filament"


def _missing(profile: FilamentProfile, names: tuple[str, ...]) -> list[str]:
    return [name for name in names if getattr(profile, name) is None]


class TagFormat(ABC):
    key: ClassVar[TagFormatKey]
    label: ClassVar[str]
    description: ClassVar[str]
    containers: ClassVar[tuple[ContainerKind, ...]]
    # Preview/download layout and its sizes (bytes the image may use).
    preview_container: ClassVar[ContainerKind]
    sizes: ClassVar[tuple[tuple[int, str], ...]]
    default_capacity: ClassVar[int]
    download_extension: ClassVar[str]
    download_media_type: ClassVar[str] = "application/octet-stream"
    # The tag names the product (match by brand and name, not by color).
    names_product: ClassVar[bool]

    def info(self) -> TagFormatInfo:
        return TagFormatInfo(
            key=self.key,
            label=self.label,
            description=self.description,
            containers=list(self.containers),
            sizes=[TagSize(value=value, label=label) for value, label in self.sizes],
            default_capacity=self.default_capacity,
            download_extension=self.download_extension,
        )

    @abstractmethod
    def matches(self, record: ndef.Record) -> bool:
        """Whether the record holds this format."""

    @abstractmethod
    def decode(self, records: list[ndef.Record], area: ndef.Container) -> TagReading:
        """Reading of the message (profile_id is filled in by the caller)."""

    @abstractmethod
    def image(
        self, profile: FilamentProfile, kind: ContainerKind, capacity: int
    ) -> bytes:
        """Bytes written from the start of the layout: block 0 with the CC on
        Type 5, the data area (page 4) on Type 2; at most `capacity` bytes."""

    @abstractmethod
    def preview(self, profile: FilamentProfile, capacity: int) -> TagPreview:
        """Fields written and whether they fit a tag of `capacity` bytes."""

    def download(self, profile: FilamentProfile, capacity: int) -> bytes:
        return self.image(profile, self.preview_container, capacity)


# OpenPrintTag ---------------------------------------------------------------

# Profile fields mapped 1:1 to main-section fields.
PLAIN = {
    "density": "density",
    "diameter_mm": "filament_diameter",
    "nozzle_temp_min": "min_print_temperature",
    "nozzle_temp_max": "max_print_temperature",
    "bed_temp_min": "min_bed_temperature",
    "bed_temp_max": "max_bed_temperature",
    "chamber_temp": "chamber_temperature",
    "drying_temp": "drying_temperature",
    "filament_weight_g": "nominal_netto_full_weight",
    "spool_weight_g": "empty_container_weight",
    "sku": "brand_specific_package_id",
}


def profile_main(profile: FilamentProfile) -> dict[str, Any]:
    main: dict[str, Any] = {
        "material_class": "FFF",
        "material_type": material_type(profile.material),
        "material_name": material_name(profile),
        "brand_name": (profile.manufacturer or "").encode()[:31].decode(errors="ignore")
        or None,
        "primary_color": profile.color_hex,
        "drying_time": round(profile.drying_hours * 60)
        if profile.drying_hours is not None
        else None,
    }
    for field, target in PLAIN.items():
        value = getattr(profile, field)
        if field == "sku" and value:
            value = str(value).encode()[:16].decode(errors="ignore")
        main[target] = value
    return {key: value for key, value in main.items() if value is not None}


def main_to_profile(main: dict[str, Any]) -> dict[str, Any]:
    """Profile values suggested by a tag's main section."""
    values: dict[str, Any] = {
        "name": main.get("material_name") or "Unnamed filament",
        "manufacturer": main.get("brand_name"),
        "material": main.get("material_type")
        if isinstance(main.get("material_type"), str)
        else "Other",
        "color_hex": (main.get("primary_color") or "")[:7] or None,
        "diameter_mm": main.get("filament_diameter") or 1.75,
    }
    for field, source in PLAIN.items():
        if field != "diameter_mm" and main.get(source) is not None:
            values[field] = main[source]
    if isinstance(main.get("drying_time"), int | float):
        values["drying_hours"] = round(main["drying_time"] / 60, 2)
    return values


def profile_uuid(profile: FilamentProfile) -> str | None:
    return opt.uuids(profile_main(profile)).get("material_uuid")


class OpenPrintTag(TagFormat):
    """Prusa's open standard: CBOR on NFC-V; matched by material UUID."""

    key = TagFormatKey.OPENPRINTTAG
    label = "OpenPrintTag"
    description = (
        "Open standard (CBOR) for NFC-V tags such as ICODE SLIX2. Fan, flow "
        "ratio, pressure advance and price are not part of the specification; "
        "the tag is matched to the profile by brand and material name."
    )
    containers = ("type5",)
    preview_container = "type5"
    sizes = (
        (312, "ICODE SLIX2 (312 bytes)"),
        (104, "ICODE SLIX (104 bytes)"),
        (2040, "Large NFC-V tag (2040 bytes)"),
    )
    default_capacity = opt.DEFAULT_CAPACITY
    download_extension = "bin"
    names_product = True
    # Shown as missing when empty; printers use them for checks and presets.
    recommended = (
        "manufacturer",
        "color_hex",
        "density",
        "nozzle_temp_min",
        "nozzle_temp_max",
        "bed_temp_min",
        "bed_temp_max",
        "filament_weight_g",
        "spool_weight_g",
    )

    def matches(self, record: ndef.Record) -> bool:
        return opt.find([record]) is not None

    def decode(self, records: list[ndef.Record], area: ndef.Container) -> TagReading:
        found = opt.find(records)
        if found is None:
            raise TagError("No OpenPrintTag record on the tag")
        tag = opt.decode_payload(found[0], area.data_size, found[1])
        main = tag.main.values
        remaining = None
        consumed = tag.aux.values.get("consumed_weight") if tag.aux else None
        if isinstance(consumed, int | float):
            full = main.get("actual_netto_full_weight") or main.get(
                "nominal_netto_full_weight"
            )
            if isinstance(full, int | float):
                remaining = round(max(0.0, full - consumed), 1)
        sections = {"main": tag.main, "aux": tag.aux, "meta": tag.meta}
        return TagReading(
            format=self.key,
            container=area.kind,
            capacity=tag.capacity,
            regions={
                name: TagRegion(offset=item.offset, size=item.size, used=item.used)
                for name, item in tag.regions.items()
            },
            main={key: json_value(value) for key, value in main.items()},
            aux=(
                {key: json_value(value) for key, value in tag.aux.values.items()}
                if tag.aux is not None
                else None
            ),
            unknown={
                name: {
                    str(key): json_value(value) for key, value in part.unknown.items()
                }
                for name, part in sections.items()
                if part is not None and part.unknown
            },
            uris=tag.uris,
            uuids=opt.uuids(main),
            remaining_weight_g=remaining,
            suggested_profile={
                key: json_value(value) for key, value in main_to_profile(main).items()
            },
        )

    def image(
        self, profile: FilamentProfile, kind: ContainerKind, capacity: int
    ) -> bytes:
        if kind not in self.containers:
            raise TagError("OpenPrintTag needs an NFC-V tag such as ICODE SLIX2")
        if capacity < 64:
            raise TagError(
                f"The tag has {capacity} bytes; OpenPrintTag needs an NFC-V tag "
                "such as ICODE SLIX2"
            )
        return opt.encode(profile_main(profile), capacity=capacity)

    def preview(self, profile: FilamentProfile, capacity: int) -> TagPreview:
        content = opt.decode(self.image(profile, "type5", capacity))
        region = content.regions["main"]
        return TagPreview(
            format=self.key,
            capacity=capacity,
            fields={
                key: json_value(value) for key, value in content.main.values.items()
            },
            used_bytes=region.used,
            room_bytes=region.size,
            material_uuid=opt.uuids(content.main.values).get("material_uuid"),
            missing=_missing(profile, self.recommended),
        )


# OpenSpool ------------------------------------------------------------------


def profile_openspool(profile: FilamentProfile) -> dict[str, Any]:
    hex_value = color_hex(profile.color_hex)
    return {
        "type": material_type(profile.material) or profile.material,
        "color_hex": hex_value[1:] if hex_value else None,
        "brand": profile.manufacturer or "Generic",
        "min_temp": openspool.temperature(profile.nozzle_temp_min),
        "max_temp": openspool.temperature(profile.nozzle_temp_max),
    }


def openspool_to_profile(values: dict[str, Any]) -> dict[str, Any]:
    material = str(values.get("type") or "Other")
    name = " ".join(
        str(part) for part in (material, values.get("subtype")) if part
    ).strip()
    brand = values.get("brand")
    if str(brand or "").lower() == "generic":
        brand = None
    return {
        key: value
        for key, value in {
            "name": name or "Unnamed filament",
            "manufacturer": str(brand) if brand else None,
            "material": material_type(material) or material,
            "color_hex": color_hex(str(values.get("color_hex") or "")),
            "diameter_mm": 1.75,
            "nozzle_temp_min": openspool.temperature(values.get("min_temp")),
            "nozzle_temp_max": openspool.temperature(values.get("max_temp")),
        }.items()
        if value is not None
    }


class OpenSpool(TagFormat):
    """JSON on NTAG215/216 (also written by FilaMan stations)."""

    key = TagFormatKey.OPENSPOOL
    label = "OpenSpool"
    description = (
        "Small JSON record (material, color, brand, nozzle temperatures), "
        "usually on NTAG215/216 tags; FilaMan writes the same format. The tag "
        "is matched to the profile by brand, material and color."
    )
    containers = ("type2", "type5")
    preview_container = "type2"
    sizes = (
        (496, "NTAG215 (496 bytes)"),
        (872, "NTAG216 (872 bytes)"),
        (144, "NTAG213 (144 bytes)"),
    )
    default_capacity = 496
    download_extension = "json"
    download_media_type = "application/json"
    names_product = False
    recommended = ("manufacturer", "color_hex", "nozzle_temp_min", "nozzle_temp_max")

    def matches(self, record: ndef.Record) -> bool:
        return (
            record.tnf == ndef.TNF_MEDIA
            and record.type == openspool.MIME_TYPE.encode()
            and openspool.is_openspool(record.payload)
            # Tags naming a FilaMan spool or location are FilaMan tags.
            and not filaman_tag.is_filaman(record.payload)
        )

    def decode(self, records: list[ndef.Record], area: ndef.Container) -> TagReading:
        record = next((item for item in records if self.matches(item)), None)
        if record is None:
            raise TagError("No OpenSpool record on the tag")
        known, unknown = openspool.decode(record.payload)
        return TagReading(
            format=self.key,
            container=area.kind,
            capacity=area.data_size,
            regions={},
            main={key: json_value(value) for key, value in known.items()},
            unknown={"main": {key: json_value(v) for key, v in unknown.items()}}
            if unknown
            else {},
            uris=[uri for item in records if (uri := ndef.uri(item))],
            uuids={},
            suggested_profile={
                key: json_value(value)
                for key, value in openspool_to_profile(known).items()
            },
        )

    def _message(self, profile: FilamentProfile) -> bytes:
        payload = openspool.encode(profile_openspool(profile))
        record = ndef.Record(ndef.TNF_MEDIA, openspool.MIME_TYPE.encode(), payload)
        return ndef.encode_tlv(ndef.encode_record(record))

    def image(
        self, profile: FilamentProfile, kind: ContainerKind, capacity: int
    ) -> bytes:
        data = self._message(profile)
        if kind == "type5":
            data = ndef.type5_cc(capacity) + data
        data = ndef.pad_blocks(data)
        if len(data) > capacity:
            raise TagError(
                f"The data needs {len(data)} bytes and does not fit a "
                f"{capacity}-byte tag"
            )
        return data

    def preview(self, profile: FilamentProfile, capacity: int) -> TagPreview:
        used = len(self.image(profile, "type2", capacity))
        known, _ = openspool.decode(openspool.encode(profile_openspool(profile)))
        return TagPreview(
            format=self.key,
            capacity=capacity,
            fields={key: json_value(value) for key, value in known.items()},
            used_bytes=used,
            room_bytes=capacity,
            missing=_missing(profile, self.recommended),
        )

    def download(self, profile: FilamentProfile, capacity: int) -> bytes:
        """The JSON payload, for NFC apps that write a MIME record."""
        self.image(profile, "type2", capacity)  # size check
        return openspool.encode(profile_openspool(profile))


FORMATS: dict[TagFormatKey, TagFormat] = {
    item.key: item for item in (OpenPrintTag(), OpenSpool())
}


# FilaMan --------------------------------------------------------------------


class FilaManTag:
    """FilaMan spool/location tag: JSON on NTAG213/215/216 (`filaman_tag`).

    Written for a spool (`image`), not for a profile; read like OpenSpool for
    the extended data, plus the spool or location id.
    """

    key = TagFormatKey.FILAMAN
    label = "FilaMan"
    containers: tuple[ContainerKind, ...] = ("type2",)

    def matches(self, record: ndef.Record) -> bool:
        return (
            record.tnf == ndef.TNF_MEDIA
            and record.type == openspool.MIME_TYPE.encode()
            and filaman_tag.is_filaman(record.payload)
        )

    def decode(self, records: list[ndef.Record], area: ndef.Container) -> TagReading:
        record = next((item for item in records if self.matches(item)), None)
        if record is None:
            raise TagError("No FilaMan record on the tag")
        known, unknown = filaman_tag.decode(record.payload)
        extended = {
            key: value
            for key, value in known.items()
            if key in (*openspool.FIELDS, *openspool.OPTIONAL)
        }
        suggested = openspool_to_profile(extended) if extended.get("type") else {}
        return TagReading(
            format=self.key,
            container=area.kind,
            capacity=area.data_size,
            regions={},
            main={key: json_value(value) for key, value in known.items()},
            unknown={"main": {key: json_value(v) for key, v in unknown.items()}}
            if unknown
            else {},
            uris=[uri for item in records if (uri := ndef.uri(item))],
            uuids={},
            suggested_profile={
                key: json_value(value) for key, value in suggested.items()
            },
            spool_id=filaman_tag.spool_id(known),
            location_id=filaman_tag.location_id(known),
        )

    def image(
        self,
        spool_id: int,
        profile: FilamentProfile | None,
        kind: ContainerKind,
        capacity: int,
    ) -> bytes:
        """Data area image (page 4 on) of a spool tag; with the profile's
        OpenSpool fields when it has one and they fit."""
        if kind not in self.containers:
            raise TagError("FilaMan tags are NTAG213/215/216 tags")
        extended = profile_openspool(profile) if profile is not None else None
        for fields in (extended, None) if extended else (None,):
            payload = filaman_tag.encode(spool_id, fields)
            record = ndef.Record(ndef.TNF_MEDIA, openspool.MIME_TYPE.encode(), payload)
            data = ndef.pad_blocks(ndef.encode_tlv(ndef.encode_record(record)))
            if len(data) <= capacity:
                return data
        raise TagError(
            f"The spool tag needs {len(data)} bytes and does not fit a "
            f"{capacity}-byte tag"
        )


FILAMAN = FilaManTag()


def names_product(key: TagFormatKey) -> bool:
    """The format names the product (FilaMan: like OpenSpool, it does not)."""
    item = FORMATS.get(key)
    return item.names_product if item is not None else False


# Reading --------------------------------------------------------------------


def decode_memory(memory: bytes, kind: ContainerKind | None = None) -> TagReading:
    """Decode the first known format in the tag's NDEF message."""
    area = ndef.container(memory, kind)
    records = ndef.message(memory, area)
    if not records:
        raise TagError("The tag holds no NDEF message")
    if any(FILAMAN.matches(record) for record in records):
        return FILAMAN.decode(records, area)
    for item in FORMATS.values():
        if any(item.matches(record) for record in records):
            return item.decode(records, area)
    found = ", ".join(
        record.type.decode(errors="replace") or f"TNF {record.tnf}"
        for record in records
    )
    raise TagError(f"No known filament tag format (records: {found})")


def _same(left: Any, right: Any) -> bool:
    return str(left or "").strip().lower() == str(right or "").strip().lower()


async def match_profile(session: AsyncSession, reading: TagReading) -> uuid.UUID | None:
    shown = {item.id for item in (await list_profiles(session)).profiles}
    rows = [
        row
        for row in (await session.exec(select(FilamentProfile))).all()
        if row.id in shown
    ]
    wanted = reading.uuids.get("material_uuid")
    if wanted:
        for row in rows:
            if profile_uuid(row) == wanted:
                return row.id
    values = reading.suggested_profile
    brand = values.get("manufacturer")
    if names_product(reading.format):
        if reading.main.get("material_name"):
            for row in rows:
                if _same(row.manufacturer, brand) and _same(
                    material_name(row), values.get("name")
                ):
                    return row.id
        return None
    color = values.get("color_hex")
    material = values.get("material")
    for row in rows:
        if (
            _same(row.manufacturer, brand)
            and _same(material_type(row.material) or row.material, material)
            and _same(color_hex(row.color_hex), color)
        ):
            return row.id
    return None


async def read_memory(
    session: AsyncSession, memory: bytes, kind: ContainerKind | None = None
) -> TagReading:
    reading = decode_memory(memory, kind)
    reading.profile_id = await match_profile(session, reading)
    return reading
