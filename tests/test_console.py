from contextlib import asynccontextmanager

import httpx2
import pytest

from reeve.app import create_app
from reeve.config import Settings


@asynccontextmanager
async def serve(tmp_path, public_url="https://reeve.example.com", built=True):
    if built:
        (tmp_path / "assets").mkdir()
        (tmp_path / "index.html").write_text("<title>Reeve</title>", encoding="utf-8")
        (tmp_path / "assets/index-abc.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path.parent / "private.txt").write_text("outside", encoding="utf-8")
    app = create_app(
        Settings(
            database_url="sqlite:///:memory:",
            testing=True,
            secret_key="synthetic-console-secret-key-value-0000",
            public_url=public_url,
            console_dir=str(tmp_path),
        )
    )
    async with app.router.lifespan_context(app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=public_url
        ) as http:
            yield http


@pytest.mark.parametrize("path", ["/", "/setup", "/invite/one-time-token", "/login"])
async def test_console_pages_load_with_protective_headers(tmp_path, path):
    async with serve(tmp_path) as http:
        page = await http.get(path)
        assert page.status_code == 200 and "<title>Reeve</title>" in page.text
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert page.headers["cache-control"] == "no-cache"
        assert page.headers["referrer-policy"] == "no-referrer"
        assert page.headers["strict-transport-security"] == "max-age=31536000"


async def test_hashed_assets_are_cached_and_missing_files_are_not_the_console(tmp_path):
    async with serve(tmp_path) as http:
        asset = await http.get("/assets/index-abc.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
        for path in ("/assets/missing.js", "/robots.txt", "/api/unknown"):
            missing = await http.get(path)
            assert missing.status_code == 404, path
            assert missing.headers["content-type"] == "application/json"


@pytest.mark.parametrize("path", ["/../private.txt", "/%2e%2e/private.txt", "/assets/..%2f..%2fprivate.txt"])
async def test_files_outside_the_console_are_never_served(tmp_path, path):
    async with serve(tmp_path) as http:
        assert "outside" not in (await http.get(path)).text


async def test_mcp_and_api_keep_their_own_answers(tmp_path):
    async with serve(tmp_path, public_url="http://localhost:8080") as http:
        assert (await http.post("/mcp", json={})).status_code == 401
        health = await http.get("/api/health")
        assert health.json()["gateway_url"] == "http://localhost:8080/mcp"
        assert health.headers["cache-control"] == "no-store"
        assert "strict-transport-security" not in health.headers
        assert (await http.post("/anything")).status_code == 405


async def test_wrong_address_explains_which_one_to_use(tmp_path):
    async with serve(tmp_path, public_url="http://localhost:8080") as http:
        response = await http.post(
            "/api/auth/login", json={}, headers={"Origin": "http://127.0.0.1:8080"}
        )
        assert response.status_code == 403
        assert "Open Reeve at http://localhost:8080" in response.json()["detail"]


async def test_unbuilt_console_says_how_to_build_it(tmp_path):
    async with serve(tmp_path, built=False) as http:
        assert "npm run build" in (await http.get("/")).json()["detail"]
