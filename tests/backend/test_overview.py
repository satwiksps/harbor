"""The numbers on the Overview, counted in days as the reader has them."""

from datetime import datetime, timedelta

from sqlalchemy import select

from reeve.models import Approval, Audit, User, now
from reeve.overview import day_starts, overview, time_zone
from reeve.security import Principal
from tests.backend.test_approvals import REFUND, approve, refunds, waiting
from tests.backend.test_backend import environment as environment
from tests.backend.test_backend import member_client
from tests.backend.test_stores import connect, mcp_client, replace_store, tool
from tests.test_postgres_concurrency import postgres_app as postgres_app

# Friday, 1:30 in the night in Kolkata and still Thursday evening in UTC.
MOMENT = datetime(2026, 12, 24, 20, 0)


def principal(app, role="admin"):
    with app.state.db.session() as session:
        user = session.scalar(select(User).order_by(User.created_at))
        return Principal(user.id, user.email, user.name, role)


def record(app, *calls, user_id=None):
    owner = user_id or principal(app).id
    with app.state.db.session() as session:
        for index, (when, changes, outcome, values) in enumerate(calls):
            session.add(
                Audit(
                    user_id=owner,
                    user_name="Asha",
                    user_email="asha@example.test",
                    server_name="Tea & Co",
                    tool_name="tea-co__refund_order_1a2b3c4d",
                    request_id=str(index),
                    timestamp=when,
                    changes=changes,
                    outcome=outcome,
                    **values,
                )
            )


def check_counts(app):
    midnight = datetime(2026, 12, 24, 18, 30)
    record(
        app,
        (midnight, True, "success", {"title": "Refund 100.00 INR on order 1042"}),
        (midnight - timedelta(seconds=1), True, "success", {"tool": "refund_order"}),
        (midnight - timedelta(days=6), False, "success", {}),
        (midnight - timedelta(days=6, seconds=1), False, "success", {}),
        (midnight + timedelta(minutes=5), False, "denied", {}),
        (midnight + timedelta(minutes=6), True, "waiting", {}),
        (
            midnight + timedelta(minutes=7),
            True,
            "timeout",
            {"client": "Claude", "tool": "set_stock"},
        ),
        (midnight + timedelta(minutes=8), True, "pending", {}),
    )
    seen = overview(app.state.db, principal(app), 7, "Asia/Kolkata", MOMENT)
    assert [day["date"] for day in seen["days"]] == [f"2026-12-{day}" for day in range(19, 26)]
    assert [day["changes"] for day in seen["days"]] == [0, 0, 0, 0, 0, 1, 1]
    assert [day["lookups"] for day in seen["days"]] == [1, 0, 0, 0, 0, 0, 0]
    assert (seen["changes"], seen["lookups"], seen["blocked"], seen["failed"]) == (2, 1, 1, 1)
    # What waits is shown elsewhere, and what still runs has no outcome yet.
    assert [(row["title"], row["outcome"]) for row in seen["recent"]] == [
        # Without a title the tool's own name has to do.
        ("Set stock", "timeout"),
        ("Refund 100.00 INR on order 1042", "success"),
        ("Refund order", "success"),
    ]
    assert seen["recent"][0]["client"] == "Claude"


def test_days_begin_at_midnight_where_the_reader_is():
    kolkata = day_starts(7, time_zone("Asia/Kolkata"), MOMENT)
    assert kolkata[-1] == ("2026-12-25", datetime(2026, 12, 24, 18, 30))
    # Browsers still use the earlier name of this zone.
    assert day_starts(7, time_zone("Asia/Calcutta"), MOMENT) == kolkata
    assert day_starts(7, time_zone("UTC"), MOMENT)[-1][0] == "2026-12-24"
    # A day with 25 hours, when clocks go back.
    berlin = dict(day_starts(7, time_zone("Europe/Berlin"), datetime(2026, 10, 27, 12)))
    assert berlin["2026-10-26"] - berlin["2026-10-25"] == timedelta(hours=25)
    for unknown in ("Nowhere/At all", "", "../etc/passwd", "Asia"):
        assert time_zone(unknown).key == "UTC"


async def test_calls_are_counted_by_day_and_outcome(environment):
    check_counts(environment[0])


async def test_calls_are_counted_by_day_and_outcome_on_postgresql(postgres_app):
    check_counts(postgres_app)


async def test_the_overview_shows_a_change_in_words_and_who_used_what(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("get_order"), {"order_id": 42})
        await client.call_tool(tool("refund_order"), REFUND)
        assert (await http.get("/api/overview")).json()["recent"] == []
        (item,) = await waiting(http)
        await approve(http, item)
    seen = (await http.get("/api/overview", params={"days": 30, "zone": "Asia/Kolkata"})).json()
    assert len(seen["days"]) == 30 and seen["days"][-1] | {"date": ""} == {
        "date": "",
        "changes": 1,
        "lookups": 1,
    }
    (row,) = seen["recent"]
    assert row["title"] == "Refund 100.00 INR on order 1042"
    assert (row["client"], row["approved_by"]) == ("external", "Administrator")
    entries = (await http.get("/api/audit")).json()["items"]
    assert {entry["client"] for entry in entries} == {"external"}
    for wanted in (True, False):
        some = (await http.get("/api/audit", params={"changes": wanted})).json()["items"]
        assert some and {entry["changes"] for entry in some} == {wanted}
    # A look-up needs no title of its own.
    assert {entry["title"] for entry in entries if not entry["changes"]} == {None}


async def test_members_see_their_own_numbers(environment):
    app, http = environment
    record(app, (now(), True, "success", {}))
    member, _ = await member_client(app, http)
    seen = (await member.get("/api/overview")).json()
    assert seen["changes"] == 0 and seen["recent"] == [] and "setup" not in seen
    await member.aclose()
    assert (await http.get("/api/overview")).json()["changes"] == 1


async def test_only_refusals_by_someone_else_count_as_turned_down(environment):
    app, http = environment
    asked = principal(app).id
    with app.state.db.session() as session:
        for name, decided_by in (("a", asked), ("b", "someone-else")):
            session.add(
                Approval(
                    id=name,
                    status="rejected",
                    user_id=asked,
                    user_name="Asha",
                    client="Claude",
                    server_id="s",
                    server_name="Shop",
                    tool="refund_order",
                    public_name="x",
                    target_hash="t",
                    arguments={},
                    title="Refund",
                    changes=[],
                    notes=[],
                    rules=[],
                    second_person=False,
                    expires_at=now(),
                    decided_at=now(),
                    decided_by=decided_by,
                )
            )
    assert (await http.get("/api/overview")).json()["turned_down"] == 1


async def test_setup_steps_are_ticked_off_as_they_are_done(environment):
    app, http = environment
    before = (await http.get("/api/overview")).json()["setup"]
    assert before == {"has_client": False, "has_rules": False, "has_team": False}
    await http.post("/api/keys", json={"name": "Claude"})
    await http.post("/api/rules", json={"name": "Small", "effect": "allow"})
    await http.post("/api/invites", json={"email": "ravi@example.test"})
    after = (await http.get("/api/overview")).json()["setup"]
    assert after == {"has_client": True, "has_rules": True, "has_team": True}
    assert (await http.get("/api/overview", params={"days": 1})).status_code == 422
