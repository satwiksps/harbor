"""Managing rules, and trying one on past calls before it counts."""
# ruff: noqa: F811

from datetime import UTC, datetime
from types import SimpleNamespace

from reeve.models import Upstream
from reeve.policy import start_of_day
from reeve.stores.details import StoreDetails, read_zone
from tests.backend.test_backend import (  # noqa: F401
    environment,
    member_client,
    seed_upstream,
    use_client,
)


async def test_rules_are_saved_changed_and_removed(environment):
    _, http = environment
    assert (await http.get("/api/rules")).json() == {"default": "ask", "rules": []}
    body = {"name": " Big refunds ", "effect": "ask", "amount": "500", "currency": "INR"}
    rule = (await http.post("/api/rules", json=body)).json()
    assert rule["name"] == "Big refunds" and rule["people"] == {"who": "everyone", "ids": []}
    changed = {key: value for key, value in rule.items() if key != "id"} | {"effect": "block"}
    updated = await http.put(f"/api/rules/{rule['id']}", json=changed)
    assert updated.json()["effect"] == "block"
    assert (await http.get("/api/rules")).json()["rules"] == [updated.json()]
    assert (await http.delete(f"/api/rules/{rule['id']}")).status_code == 200
    assert (await http.delete(f"/api/rules/{rule['id']}")).status_code == 404
    assert (await http.put("/api/rules/default", json={"effect": "allow"})).status_code == 200
    assert (await http.get("/api/rules")).json() == {"default": "allow", "rules": []}
    # Blocking every change by default would make "allow" rules the only way to work.
    assert (await http.put("/api/rules/default", json={"effect": "block"})).status_code == 422


async def test_mistakes_in_a_rule_are_explained(environment):
    _, http = environment
    response = await http.post(
        "/api/rules", json={"name": "Refunds", "effect": "ask", "amount": "500"}
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Choose the currency of the amount"


async def test_members_can_read_the_rules_but_not_change_them(environment):
    app, http = environment
    member, _ = await member_client(app, http)
    async with use_client(member):
        assert (await member.get("/api/rules")).status_code == 200
        body = {"name": "Free pass", "effect": "allow"}
        assert (await member.post("/api/rules", json=body)).status_code == 403
        assert (await member.put("/api/rules/default", json={"effect": "allow"})).status_code == 403


def test_days_start_at_midnight_in_the_store():
    moment = datetime(2026, 12, 24, 19, 0)
    kolkata = read_zone("Asia/Kolkata")
    # 19:00 in UTC is 00:30 the next day in India.
    assert start_of_day(kolkata, moment) == datetime(2026, 12, 24, 18, 30)
    assert start_of_day(UTC, moment) == datetime(2026, 12, 24)
    from reeve.policy import zone_of

    details = StoreDetails("Tea", "INR", 2, "Asia/Kolkata").save()
    assert zone_of(SimpleNamespace(details=details)) == kolkata
    assert zone_of(Upstream(details=None)) is UTC and zone_of(None) is UTC
