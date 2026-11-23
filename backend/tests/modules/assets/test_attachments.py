import hashlib

import pytest

from app.modules.assets.config import get_settings
from tests.modules.assets.test_assets import ALL, BASE, create, grant

pytestmark = pytest.mark.anyio

PNG = b"\x89PNG\r\n\x1a\n" + b"picture-data"
JPEG = b"\xff\xd8\xff\xe0" + b"thumbnail-data"
PDF = b"%PDF-1.7 invoice"


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


def blob(root, namespace, content):
    sha256 = hashlib.sha256(content).hexdigest()
    return root / namespace / sha256[:2] / sha256


async def setup_assets(client, headers):
    kind = await create(client, headers, "/types", {"key": "pc", "name": "PC"})
    model = await create(
        client, headers, "/models", {"name": "M", "type_id": kind["id"]}
    )
    first = await create(
        client,
        headers,
        "",
        {"name": "One", "type_id": kind["id"], "model_id": model["id"]},
    )
    second = await create(client, headers, "", {"name": "Two", "type_id": kind["id"]})
    return model, first, second


def path(target, target_id, kind):
    return f"{BASE}/attachments/{target}/{target_id}/{kind}"


async def upload_image(client, headers, url, content, thumbnail=None, status=201):
    files = {"file": ("photo.png", content, "image/png")}
    if thumbnail:
        files["thumbnail"] = ("thumb.jpg", thumbnail, "image/jpeg")
    response = await client.post(
        url, headers=headers, files=files, data={"width": "640"}
    )
    assert response.status_code == status, response.text
    return response.json()


async def test_images(client, headers, blob_storage, monkeypatch):
    model, first, second = await setup_assets(client, headers)
    images = path("asset", first["id"], "images")
    photo = await upload_image(client, headers, images, PNG, JPEG)
    assert (photo["is_primary"], photo["has_thumbnail"], photo["content_type"]) == (
        True, True, "image/png",
    )  # fmt: skip
    assert photo["width"] == 640
    other = await upload_image(client, headers, images, JPEG)
    assert other["is_primary"] is False
    await upload_image(client, headers, path("model", model["id"], "images"), PNG)

    # Primary first, model image appended as inherited
    listing = (await client.get(images, headers=headers)).json()["data"]
    assert [(item["id"], item["inherited"]) for item in listing][:2] == [
        (photo["id"], False), (other["id"], False),
    ]  # fmt: skip
    assert listing[2]["inherited"] is True

    response = await client.patch(
        f"{BASE}/images/{other['id']}",
        headers=headers,
        json={"is_primary": True, "caption": "Front", "sort_order": 1},
    )
    assert response.json()["caption"] == "Front"
    listing = (await client.get(images, headers=headers)).json()["data"]
    assert [item["is_primary"] for item in listing[:2]] == [True, False]

    content = await client.get(f"{BASE}/images/{photo['id']}/content", headers=headers)
    assert content.content == PNG
    thumb = await client.get(
        f"{BASE}/images/{photo['id']}/content",
        headers=headers,
        params={"thumbnail": True},
    )
    assert thumb.content == JPEG

    # Only real images, size limit
    await upload_image(client, headers, images, PDF, status=422)
    monkeypatch.setattr(get_settings(), "ASSET_IMAGE_MAX_BYTES", 8)
    await upload_image(client, headers, images, PNG, status=413)
    monkeypatch.undo()

    # Shared content stays until its last user is gone
    await upload_image(client, headers, path("asset", second["id"], "images"), JPEG)
    response = await client.delete(f"{BASE}/images/{other['id']}", headers=headers)
    assert response.status_code == 204
    assert blob(blob_storage, "asset-images", JPEG).exists()  # thumbnail + second asset

    # Deleting the asset removes its images and their unused files
    assert (
        await client.delete(f"{BASE}/{first['id']}", headers=headers)
    ).status_code == 200
    assert blob(blob_storage, "asset-images", PNG).exists()  # model image still uses it
    assert blob(blob_storage, "asset-images", JPEG).exists()  # second asset
    assert (
        await client.delete(f"{BASE}/{second['id']}", headers=headers)
    ).status_code == 200
    assert not blob(blob_storage, "asset-images", JPEG).exists()


async def test_documents(client, headers, blob_storage):
    model, first, second = await setup_assets(client, headers)
    docs = path("asset", first["id"], "documents")
    invoice = await client.post(
        docs,
        headers=headers,
        files={"file": ("invoice.pdf", PDF, "application/pdf")},
        data={"document_type": "invoice", "document_date": "2026-11-01"},
    )
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()
    assert (invoice["title"], invoice["storage"], invoice["content_type"]) == (
        "invoice.pdf", "local", "application/pdf",
    )  # fmt: skip
    link = await client.post(
        path("model", model["id"], "documents"),
        headers=headers,
        data={
            "url": "https://example.com/manual",
            "title": "Manual",
            "document_type": "manual",
        },
    )
    assert link.status_code == 201, link.text
    for data in ({}, {"url": "ftp://example.com/x"}):
        response = await client.post(docs, headers=headers, data=data)
        assert response.status_code == 422
    response = await client.post(
        docs,
        headers=headers,
        files={"file": ("x.pdf", PDF)},
        data={"url": "https://x.y"},
    )
    assert response.status_code == 422

    # Asset sees its own and its model's documents
    listing = (await client.get(docs, headers=headers)).json()
    assert [(item["title"], item["inherited"]) for item in listing["data"]] == [
        ("invoice.pdf", False), ("Manual", True),
    ]  # fmt: skip

    # One invoice for two assets
    attach = f"{path('asset', second['id'], 'documents')}/{invoice['id']}"
    assert (await client.post(attach, headers=headers)).status_code == 201
    assert (await client.post(attach, headers=headers)).status_code == 409
    library = (
        await client.get(f"{BASE}/documents", headers=headers, params={"q": "invoice"})
    ).json()
    assert library["data"][0]["link_count"] == 2

    download = await client.get(
        f"{BASE}/documents/{invoice['id']}/content", headers=headers
    )
    assert download.content == PDF
    assert "attachment" in download.headers["content-disposition"]
    response = await client.get(
        f"{BASE}/documents/{link.json()['id']}/content", headers=headers
    )
    assert response.status_code == 409

    response = await client.put(
        f"{BASE}/documents/{invoice['id']}",
        headers=headers,
        json={"title": "Invoice 4711", "document_type": "invoice"},
    )
    assert response.json()["title"] == "Invoice 4711"

    # Detaching keeps it for the other asset; the last detach deletes it
    first_link = f"{docs}/{invoice['id']}"
    assert (await client.delete(first_link, headers=headers)).status_code == 204
    assert blob(blob_storage, "asset-documents", PDF).exists()
    assert (await client.delete(attach, headers=headers)).status_code == 204
    assert not blob(blob_storage, "asset-documents", PDF).exists()
    response = await client.get(
        f"{BASE}/documents/{invoice['id']}/content", headers=headers
    )
    assert response.status_code == 404

    # Deleting the model drops its unlinked link document
    await client.put(
        f"{BASE}/{first['id']}",
        headers=headers,
        json={"name": "One", "type_id": first["type_id"]},
    )
    assert (
        await client.delete(f"{BASE}/models/{model['id']}", headers=headers)
    ).status_code == 200
    library = (await client.get(f"{BASE}/documents", headers=headers)).json()
    assert library["count"] == 0


async def test_read_only_cannot_upload(client, db, normal_user_token_headers):
    headers = normal_user_token_headers
    await grant(db, *ALL)
    _, first, _ = await setup_assets(client, headers)
    from sqlmodel import delete, select

    from app.modules.rbac.models import Permission, UserPermission

    write = (
        await db.exec(select(Permission).where(Permission.key == "assets:write"))
    ).one()
    await db.exec(
        delete(UserPermission).where(UserPermission.permission_id == write.id)
    )
    await db.commit()
    await upload_image(
        client, headers, path("asset", first["id"], "images"), PNG, status=403
    )
    response = await client.get(path("asset", first["id"], "images"), headers=headers)
    assert response.status_code == 200
