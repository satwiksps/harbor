"""What people can do with their own account."""

import httpx2

from tests.backend.test_backend import environment as environment


async def test_changing_the_password_signs_out_everyone_else(environment):
    app, http = environment
    old = app.state.settings.admin_password
    login = {"email": app.state.settings.admin_email, "password": old}
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://testserver"
    ) as other:
        await other.post("/api/auth/login", json=login)
        assert (await other.get("/api/auth/me")).status_code == 200
        new = "a much better password"
        wrong = await http.post("/api/auth/password", json={"current": "guess", "new": new})
        assert wrong.status_code == 403 and "current password" in wrong.json()["detail"]
        short = await http.post("/api/auth/password", json={"current": old, "new": "short"})
        assert short.status_code == 422
        changed = await http.post("/api/auth/password", json={"current": old, "new": new})
        assert changed.status_code == 200
        assert (await other.get("/api/auth/me")).status_code == 401
        assert (await http.get("/api/auth/me")).status_code == 200
        assert (await other.post("/api/auth/login", json=login)).status_code == 401
        again = await other.post("/api/auth/login", json={**login, "password": new})
        assert again.status_code == 200
