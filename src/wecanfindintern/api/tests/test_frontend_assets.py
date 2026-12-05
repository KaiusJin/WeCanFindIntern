"""Fresh builds replace the entry document while hashed bundles remain cacheable."""

import asyncio

import httpx

from wecanfindintern.api import app as app_module


def test_frontend_assets_and_api_share_one_origin(tmp_path, monkeypatch):
    asyncio.run(_check_frontend_assets(tmp_path, monkeypatch))


async def _check_frontend_assets(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "main-ABC.js").write_text("console.log('test')")
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    (tmp_path / "appearance.js").write_text("/* appearance */")
    monkeypatch.setattr(app_module, "WEB_DIR", tmp_path)
    monkeypatch.delenv("WCFI_DESKTOP_TOKEN", raising=False)
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        entry = await client.get("/")
        bundle = await client.get("/assets/main-ABC.js")
        appearance = await client.get("/appearance.js")
        missing = await client.get("/assets/missing.js")
        api = await client.get("/openapi.json")
    assert entry.status_code == bundle.status_code == appearance.status_code == 200
    assert entry.headers["cache-control"] == "no-store"
    assert "immutable" in bundle.headers["cache-control"]
    assert "immutable" not in appearance.headers["cache-control"]
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")
    assert api.status_code == 200
    assert "/api/v1/jobs" in api.json()["paths"]
