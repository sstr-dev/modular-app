"""Cameras stored on the printer (`Printer.cameras`, up to MAX_CAMERAS).

The browser never gets a camera's address or credentials: it reads images
through the backend (`/printer-cameras/{printer}/{camera}/snapshot` and
`/stream`). Passwords are stored as DB_ENC_KEY tokens, like secret settings.
"""

import uuid
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers.camera.feed import CameraError, Source
from app.modules.printers.config import http_url

MAX_CAMERAS = 8
type Rotation = Literal[0, 90, 180, 270]
type AuthScheme = Literal["basic", "digest"]


def camera_url(value: str | None) -> str | None:
    value = http_url((value or "").strip() or None)
    if value and urlsplit(value).username:
        raise ValueError("Enter the user name and password in their own fields")
    return value


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Orientation(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    rotation: Rotation = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False


class CameraView(Orientation):
    """What viewers need: which cameras exist and their orientation."""

    id: str
    name: str


class CameraFields(Orientation):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="Camera", min_length=1, max_length=64)
    # MJPEG stream; snapshots are polled when only the snapshot URL is set.
    stream_url: str | None = Field(default=None, max_length=2048)
    snapshot_url: str | None = Field(default=None, max_length=2048)
    username: str | None = Field(default=None, max_length=128)
    auth: AuthScheme = "basic"
    # Stored with the print: one image when it ends, and a timelapse of
    # images taken every `timelapse_interval_s` while it runs.
    snapshot_on_finish: bool = True
    timelapse: bool = False
    # "layer": one image per layer change (printers reporting layers, e.g.
    # Moonraker); the interval applies while no layer is known.
    timelapse_mode: Literal["interval", "layer"] = "interval"
    timelapse_interval_s: int = Field(default=30, ge=5, le=3600)

    _urls = field_validator("stream_url", "snapshot_url")(camera_url)

    @field_validator("name")
    @classmethod
    def trimmed_name(cls, value: str) -> str:
        return value.strip() or "Camera"

    @field_validator("username")
    @classmethod
    def blank_username(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @model_validator(mode="after")
    def some_url(self) -> Self:
        if not (self.stream_url or self.snapshot_url):
            raise ValueError("Enter a stream or snapshot URL")
        return self


class CameraInput(CameraFields):
    # None keeps the stored password, "" removes it (stored encrypted).
    password: str | None = Field(default=None, max_length=256)


class CameraStored(CameraFields):
    model_config = ConfigDict(extra="ignore")
    id: str
    password: str | None = None  # DB_ENC_KEY token


class CameraPublic(CameraFields):
    model_config = STRICT_RESPONSE_SCHEMA
    id: str
    has_password: bool = False


class CameraSuggestion(Orientation):
    """A webcam the printer announces (Moonraker)."""

    name: str
    stream_url: str | None = None
    snapshot_url: str | None = None


def stored(value: list[Any] | None) -> list[CameraStored]:
    """Stored cameras; entries that no longer validate are skipped."""
    result = []
    for item in value or []:
        try:
            result.append(CameraStored.model_validate(item))
        except ValidationError:
            continue
    return result


def find(value: list[Any] | None, camera_id: str) -> CameraStored | None:
    return next((cam for cam in stored(value) if cam.id == camera_id), None)


def views(value: list[Any] | None) -> list[CameraView]:
    return [
        CameraView(
            id=cam.id,
            name=cam.name,
            rotation=cam.rotation,
            flip_horizontal=cam.flip_horizontal,
            flip_vertical=cam.flip_vertical,
        )
        for cam in stored(value)
    ]


def public(camera: CameraStored) -> CameraPublic:
    return CameraPublic(
        **camera.model_dump(exclude={"password"}), has_password=bool(camera.password)
    )


def to_store(
    body: CameraInput, previous: CameraStored | None, camera_id: str
) -> dict[str, Any]:
    from app.core.encryption import encrypt_db_secret
    from app.modules.app_settings.sections import encryption_available

    token = previous.password if previous else None
    if body.password is not None:
        if body.password and not encryption_available():
            raise ValueError("Set DB_ENC_KEY to store a camera password")
        token = encrypt_db_secret(body.password) if body.password else None
    if not body.username:
        token = None
    return {
        "id": camera_id,
        **body.model_dump(mode="json", exclude={"password"}),
        "password": token,
    }


def source(camera: CameraFields, password_token: str | None) -> Source:
    from app.core.encryption import decrypt_db_secret

    password = None
    if password_token:
        try:
            password = decrypt_db_secret(password_token)
        except ValueError:
            raise CameraError("Cannot decrypt the camera password") from None
    return Source(
        stream_url=camera.stream_url,
        snapshot_url=camera.snapshot_url,
        username=camera.username,
        password=password,
        auth=camera.auth,
    )
