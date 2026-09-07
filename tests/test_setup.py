import asyncio
import re
from contextlib import asynccontextmanager

import httpx2
import pytest
from sqlalchemy import select

from reeve.app import create_app
from reeve.config import Settings
from reeve.models import BootstrapState, User
from reeve.setup import setup_code

SECRET = "synthetic-setup-secret-key-value-000000"
ADMIN = {"name": "Asha Rao", "email": "Asha@Example.test", "password": "a-long-enough-password"}


@asynccontextmanager
async def new_installation():
    app = create_app(
        Settings(
            database_url="sqlite:///:memory:",
            testing=True,
            secret_key=SECRET,
            public_url="http://testserver",
        )
    )
    async with app.router.lifespan_context(app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            yield app, http


async def test_first_administrator_is_created_once_and_signed_in():
    async with new_installation() as (app, http):
        assert (await http.get("/api/setup")).json() == {"required": True}
        created = await http.post("/api/setup", json={**ADMIN, "code": setup_code(SECRET)})
        assert created.status_code == 201
        assert created.json()["user"]["role"] == "admin"
        assert created.json()["user"]["email"] == "asha@example.test"
        assert (await http.get("/api/auth/me")).json()["user"]["name"] == "Asha Rao"
        assert (await http.get("/api/setup")).json() == {"required": False}
        again = await http.post(
            "/api/setup", json={**ADMIN, "email": "second@example.test", "code": setup_code(SECRET)}
        )
        assert again.status_code == 409
        with app.state.db.session() as session:
            assert [user.email for user in session.scalars(select(User))] == ["asha@example.test"]


@pytest.mark.parametrize("code", ["wrong", "aaaaa-bbbbb-ccccc-ddddd", "é"])
async def test_setup_needs_the_code_from_the_log(code):
    async with new_installation() as (app, http):
        response = await http.post("/api/setup", json={**ADMIN, "code": code})
        assert response.status_code == 403
        assert setup_code(SECRET) not in response.text
        with app.state.db.session() as session:
            assert session.scalar(select(User)) is None


async def test_setup_code_tolerates_how_people_retype_it():
    async with new_installation() as (_, http):
        code = f"  {setup_code(SECRET).upper().replace('-', ' ')} "
        assert (await http.post("/api/setup", json={**ADMIN, "code": code})).status_code == 201


async def test_guessing_the_setup_code_is_rate_limited():
    async with new_installation() as (_, http):
        statuses = [
            (await http.post("/api/setup", json={**ADMIN, "code": "wrong"})).status_code
            for _ in range(11)
        ]
        assert statuses == [403] * 10 + [429]


async def test_two_people_finishing_setup_together_create_one_administrator():
    async with new_installation() as (app, http):
        with app.state.db.session() as session:
            # The other request reserved setup and has not saved its user yet.
            session.add(BootstrapState(name="administrator"))
        response = await http.post("/api/setup", json={**ADMIN, "code": setup_code(SECRET)})
        assert response.status_code == 409
        with app.state.db.session() as session:
            assert session.scalar(select(User)) is None


def test_log_shows_the_setup_link_only_until_setup_is_done(tmp_path, caplog):
    def start():
        settings = Settings(
            database_url=f"sqlite:///{tmp_path / 'reeve.db'}",
            testing=True,
            secret_key=SECRET,
            public_url="https://reeve.example.com",
        )

        async def once():
            app = create_app(settings)
            async with app.router.lifespan_context(app):
                return app

        caplog.clear()
        with caplog.at_level("INFO", logger="uvicorn.error"):
            return asyncio.run(once())

    app = start()
    assert re.search(r"https://reeve\.example\.com/setup#[a-z2-7]{5}(-[a-z2-7]{5}){3}", caplog.text)
    with app.state.db.session() as session:
        session.add(User(email="a@example.test", name="A", password_hash="x", role="admin"))
    start()
    assert "/setup#" not in caplog.text
