"""Managing rules, and trying one on past calls before it counts."""
# ruff: noqa: F811

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select

from reeve.models import Audit, Upstream, User, now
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
        assert (await member.post("/api/rules/try", json={"rule": body})).status_code == 403
        assert (await member.get("/api/alerts")).status_code == 403


def past(app, server_id, *calls):
    """Put refunds of these amounts into Activity, oldest first, an hour apart."""
    with app.state.db.session() as session:
        user = session.scalar(select(User))
        for index, call in enumerate(calls):
            values = {"outcome": "success", "tool": "refund_order", "changes": True, **call}
            session.add(
                Audit(
                    user_id=user.id,
                    user_name=user.name,
                    user_email=user.email,
                    server_id=server_id,
                    server_name="Woo",
                    tool_name="woo__refund_order",
                    timestamp=now().replace(hour=1, minute=0)
                    - timedelta(days=1)
                    + timedelta(hours=index),
                    request_id=str(index),
                    currency="INR",
                    percent=Decimal("10"),
                    **values,
                )
            )


async def try_out(http, **rule):
    rule = {"name": "Trial", "effect": "ask", **rule}
    response = await http.post("/api/rules/try", json={"rule": rule, "days": 30})
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_rule_can_be_tried_on_past_calls(environment):
    app, http = environment
    server_id = seed_upstream(app)
    past(
        app,
        server_id,
        {"amount": Decimal("100")},
        {"amount": Decimal("700")},
        {"amount": Decimal("900"), "outcome": "waiting"},
        # The run of an approved request is the same request again.
        {"amount": Decimal("900"), "approved_by": "Asha"},
        {"amount": Decimal("800"), "outcome": "invalid_arguments"},
        {"tool": "list_orders", "changes": False, "amount": None},
    )
    result = await try_out(http, amount="500", currency="INR")
    assert (result["checked"], result["matched"], result["complete"]) == (3, 2, True)
    assert [item["amount"] for item in result["examples"]] == ["900", "700"]
    assert result["examples"][0]["effect"] == "ask"
    # Trying a rule neither saves it nor adds to Activity.
    assert (await http.get("/api/rules")).json()["rules"] == []
    looking = await try_out(http, tools=["list_orders"])
    assert (looking["checked"], looking["matched"]) == (1, 1)


async def test_trying_a_rule_shows_when_a_stricter_one_wins(environment):
    app, http = environment
    past(app, seed_upstream(app), {"amount": Decimal("700")})
    await http.post(
        "/api/rules",
        json={"name": "Never", "effect": "block", "amount": "600", "currency": "INR"},
    )
    result = await try_out(http, amount="500", currency="INR")
    assert result["examples"][0]["effect"] == "block"


async def test_daily_limits_are_replayed_day_by_day(environment):
    app, http = environment
    amounts = [{"amount": Decimal(amount)} for amount in ("400", "400", "400")]
    past(app, seed_upstream(app), *amounts)
    assert (await try_out(http, daily_amount="1000", currency="INR"))["matched"] == 1
    assert (await try_out(http, daily_calls=1))["matched"] == 2
    allowed = await try_out(http, effect="allow", daily_amount="800", currency="INR")
    assert allowed["matched"] == 2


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


async def test_alert_channels_never_show_their_address_again(environment, monkeypatch):
    app, http = environment
    address = "https://hooks.example.com/services/T1/secret-path"
    body = {"kind": "webhook", "name": "Ops", "url": address}
    created = (await http.post("/api/alerts", json=body)).json()
    assert created["secret"].startswith("reeve_wh_")
    assert created["channel"]["target"] == "hooks.example.com"
    listed = await http.get("/api/alerts")
    assert "secret-path" not in listed.text and created["secret"] not in listed.text
    slack = await http.post("/api/alerts", json={**body, "kind": "slack"})
    teams = await http.post("/api/alerts", json={**body, "url": address + "?sig=another-secret"})
    assert teams.status_code == 201 and "another-secret" not in teams.text
    assert slack.json()["secret"] is None
    channel_id = created["channel"]["id"]
    paused = await http.patch(f"/api/alerts/{channel_id}", json={"enabled": False})
    assert paused.json()["enabled"] is False
    assert (await http.delete(f"/api/alerts/{channel_id}")).status_code == 200
    assert len((await http.get("/api/alerts")).json()["channels"]) == 2


async def test_alerts_need_a_usable_address(environment):
    app, http = environment
    for body, message in (
        ({"kind": "webhook", "url": "http://169.254.169.254/latest"}, "public HTTPS"),
        ({"kind": "slack"}, "Enter the address"),
        ({"kind": "email", "email": "nobody"}, "valid email"),
        ({"kind": "email", "email": "ops@example.com"}, "REEVE_SMTP_URL"),
    ):
        response = await http.post("/api/alerts", json={"name": "Ops", **body})
        assert response.status_code == 422 and message in response.json()["detail"], body


async def test_a_test_message_reports_what_went_wrong(environment, monkeypatch):
    from reeve.alerts import AlertError

    app, http = environment
    body = {"kind": "slack", "name": "Ops", "url": "https://hooks.example.com/x"}
    channel_id = (await http.post("/api/alerts", json=body)).json()["channel"]["id"]

    async def send(channel, item):
        raise AlertError("The address answered with error 404")

    monkeypatch.setattr(app.state.alerts, "send", send)
    response = await http.post(f"/api/alerts/{channel_id}/test")
    assert response.status_code == 422
    assert response.json()["detail"] == "The address answered with error 404."
