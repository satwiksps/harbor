"""A small made-up shop, for looking at every page of the console at once."""

from datetime import UTC, datetime, timedelta


def ago(**span):
    return (datetime.now(UTC) - timedelta(**span)).isoformat().replace("+00:00", "Z")


def ahead(**span):
    return ago(**{unit: -amount for unit, amount in span.items()})


PEOPLE = [
    {
        "id": str(number),
        "name": name,
        "email": f"{name.split()[0].lower()}@example.test",
        "role": role,
        "active": active,
        "created_at": ago(days=days),
    }
    for number, (name, role, active, days) in enumerate(
        [
            ("Asha Rao", "admin", True, 80),
            ("Morgan Lee", "member", True, 61),
            ("Ravi Iyer", "member", True, 12),
            ("Former Colleague", "member", False, 300),
        ],
        1,
    )
]


def tool(name, description, permission="read", changes=False, personal=False):
    return {
        "name": name,
        "description": description,
        "inputSchema": {"type": "object"},
        "permission": permission,
        "changes": changes,
        "personal": personal,
    }


TOOLS = [
    tool("list_products", "List products with price and stock, newest first."),
    tool("get_order", "Read one order with its items, totals and refunds."),
    tool("find_customers", "Find customers by name or email.", "write", personal=True),
    tool("refund_order", "Refund part or all of an order.", "write", changes=True),
    tool("set_stock", "Set how many of a product are in stock.", "write", changes=True),
]


def connection(slug, name, **values):
    return {
        "id": slug,
        "slug": slug,
        "name": name,
        "kind": "woocommerce",
        "store": {"name": name, "currency": "INR", "timezone": "Asia/Kolkata"},
        "url": f"https://{slug}.example.test",
        "enabled": True,
        "status": "Connected",
        "last_error": None,
        "last_checked_at": ago(minutes=2),
        "tools": TOOLS,
        **values,
    }


CONNECTIONS = [
    connection("tea", "Tea & Co"),
    connection("ceramics", "Kiln Street Ceramics", enabled=False),
    connection(
        "shipping",
        "Shipping rates",
        kind="mcp",
        store=None,
        status="Offline",
        last_error="Did not answer within 8 seconds",
        tools=[tool("quote_shipping", "Quote delivery for a basket.")],
    ),
]


def call(number, minutes, what, title=None, outcome="success", **values):
    person = PEOPLE[1 + number % 2]
    return {
        "id": f"call-{number}",
        "user_id": person["id"],
        "user_name": person["name"],
        "user_email": person["email"],
        "client": ("ChatGPT", "Claude")[number % 2],
        "server_name": "Tea & Co",
        "tool_name": f"tea__{what}_1a2b3c4d",
        "tool": what,
        "title": title,
        "changes": title is not None,
        "timestamp": ago(minutes=minutes),
        "duration_ms": 180 + 37 * number,
        "outcome": outcome,
        "error": None,
        "rule": None,
        "approved_by": None,
        "request_id": f"7f3c2a90-{number}",
        **values,
    }


CALLS = [
    call(1, 4, "list_orders"),
    call(2, 18, "refund_order", "Refund 210.00 INR on order 1039", rule="Small refunds"),
    call(3, 22, "get_order"),
    call(4, 55, "set_stock", "Set stock of Darjeeling to 40", approved_by="Asha Rao"),
    call(
        5,
        130,
        "refund_order",
        "Refund 9,800.00 INR on order 1021",
        "denied",
        rule="Never above 5,000",
        error='Blocked by the rule "Never above 5,000". Nothing has changed.',
    ),
    call(6, 200, "refund_order", "Refund 1,450.00 INR on order 1042", "waiting"),
    call(7, 320, "quote_shipping", outcome="timeout", server_name="Shipping rates"),
    call(
        8,
        1600,
        "create_coupon",
        "Create coupon RAIN10",
        "tool_error",
        error="A coupon with this code exists already.",
    ),
]


def request(number, title, changes, hours, **values):
    person = PEOPLE[1 + number % 2]
    return {
        "id": f"request-{number}",
        "status": "waiting",
        "title": title,
        "changes": [{"label": label, "from": old, "to": new} for label, old, new in changes],
        "notes": [],
        "arguments": {"order_id": 1042},
        "rules": ["Large refunds"],
        "requested_by": person["name"],
        "own": False,
        "client": "Claude",
        "server_name": "Tea & Co",
        "tool": "refund_order",
        "created_at": ago(hours=1),
        "expires_at": ahead(hours=hours),
        "decided_at": None,
        "decided_by": None,
        "reason": None,
        "answer": None,
        "version": "seen",
        "second_person": False,
        "can_approve": True,
        **values,
    }


WAITING = [
    request(
        1,
        "Refund 1,450.00 INR on order 1042",
        [("Refunded, of 3,200.00 INR", "0.00", "1,450.00 INR"), ("Covers", None, "1 × Teapot")],
        22,
        notes=["The money goes back through Card. This cannot be undone."],
    ),
    request(2, "Change the price of Assam tea", [("Price", "349.00", "299.00 INR")], 19, rules=[]),
    request(3, "Publish “Monsoon sampler”", [("Status", "draft", "published")], 3),
]
DECIDED = [
    request(4, "Create coupon RAIN10", [], 0, status="done", decided_by="Asha Rao"),
    request(5, "Refund 640.00 INR on order 1019", [], 0, status="rejected", reason="Replaced"),
    request(6, "Refund 90.00 INR on order 1002", [], 0, status="failed", answer="Already done."),
    request(7, "Change the price of Teapot", [], 0, status="expired"),
]


def access(number, name, **values):
    return {
        "id": f"key-{number}",
        "name": name,
        "prefix": "",
        "user_id": str(1 + number % 3),
        "created_at": ago(days=20),
        "expires_at": ahead(days=28),
        "last_used_at": ago(hours=1),
        "revoked_at": None,
        "kind": "app",
        "read_only": False,
        **values,
    }


ACCESS = [
    access(1, "Claude"),
    access(2, "ChatGPT", read_only=True),
    access(3, "Night report", kind="key", prefix="reeve_9fK2", expires_at=ahead(days=5)),
    access(4, "Old laptop", kind="key", prefix="reeve_77aB", expires_at=ago(days=2)),
    access(5, "Lost phone", kind="key", prefix="reeve_1xYz", revoked_at=ago(days=3)),
]


def rule(number, name, effect, **values):
    return {
        "id": f"rule-{number}",
        "name": name,
        "effect": effect,
        "enabled": True,
        "connections": [],
        "tools": ["refund_order"],
        "people": {"who": "everyone", "ids": []},
        "amount": None,
        "daily_amount": None,
        "currency": "INR",
        "percent": None,
        "daily_calls": None,
        "second_person": False,
        **values,
    }


RULES = [
    rule(1, "Small refunds", "allow", amount="500.00", daily_amount="2000.00"),
    rule(2, "Large refunds", "ask", amount="500.00", second_person=True),
    rule(3, "Never above 5,000", "block", amount="5000.00"),
    rule(4, "Price changes", "ask", tools=["update_product"], percent="20", enabled=False),
]
CHANNELS = [
    {
        "id": "slack",
        "kind": "slack",
        "name": "Store team",
        "target": "hooks.slack.com",
        "enabled": True,
        "last_sent_at": ago(hours=3),
        "last_error": None,
    },
    {
        "id": "pager",
        "kind": "webhook",
        "name": "Pager",
        "target": "pager.example.test",
        "enabled": False,
        "last_sent_at": None,
        "last_error": "The address answered with error 500",
    },
]


def numbers(calls, failed, usual, slow):
    return {
        "calls": calls,
        "completed_calls": calls - 9,
        "failed_calls": failed,
        "failure_rate": failed / (calls - 9),
        "latency_samples": calls - 9,
        "p50_latency_ms": usual,
        "p95_latency_ms": slow,
        "outcomes": {},
    }


SUMMARY = {
    "window": "24h",
    "from": ago(hours=24),
    "to": ago(minutes=0),
    "scope": "team",
    "user_id": None,
    "server_id": None,
    "totals": numbers(301, 6, 214, 1480),
    "servers": [
        {
            "server_id": "tea",
            "server_name": "Tea & Co",
            "server_deleted": False,
            **numbers(284, 2, 230, 1310),
        },
        {
            "server_id": "old",
            "server_name": "Old shop",
            "server_deleted": True,
            **numbers(17, 4, 88, 8000),
        },
    ],
}
ANSWER = {
    "message": "Two orders came in today, worth **3,120.00 INR**.\n\n| Order | Total |\n"
    "| --- | --- |\n| 1044 | 1,870.00 |\n| 1043 | 1,250.00 |\n\nBoth are `processing`.",
    "tool_calls": [
        {
            "name": "tea__list_orders_1a2b3c4d",
            "arguments": {"after": "2026-12-24"},
            "result": {"orders": 2},
            "is_error": number == 1,
            "duration_ms": 231,
        }
        for number in range(2)
    ],
    "confirmation": {
        "id": "request-8",
        "summary": "Refund 210.00 INR on order 1039",
        "tool_name": "tea__refund_order_1a2b3c4d",
        "arguments": {"order_id": 1039},
        "changes": [{"label": "Refunded", "from": "0.00", "to": "210.00 INR"}],
        "notes": ["The money goes back through Card. This cannot be undone."],
        "version": "seen",
        "can_approve": True,
    },
}


def overview(fresh=False):
    dates = [(datetime.now(UTC) - timedelta(days=back)).date() for back in range(6, -1, -1)]
    changes = [0] * 7 if fresh else [2, 0, 5, 3, 1, 4, 3]
    lookups = [0] * 7 if fresh else [38, 52, 61, 47, 12, 9, 58]
    return {
        "days": [
            {"date": date.isoformat(), "changes": change, "lookups": lookup}
            for date, change, lookup in zip(dates, changes, lookups, strict=True)
        ],
        "changes": sum(changes),
        "lookups": sum(lookups),
        "blocked": 0 if fresh else 3,
        "turned_down": 0 if fresh else 2,
        "failed": 0 if fresh else 1,
        "recent": []
        if fresh
        else [item for item in CALLS if item["changes"] and item["outcome"] != "waiting"],
        "setup": {name: not fresh for name in ("has_client", "has_rules", "has_team")},
    }


def answers(role="admin", signed_in=True, fresh=False, setup=False):
    """What the API would say, by path. A status goes first where it is not 200."""
    person = PEOPLE[0] if role == "admin" else PEOPLE[1]
    waiting = [] if fresh else WAITING
    return {
        "/auth/me": {"user": person, "csrf_token": "sample"}
        if signed_in
        else (401, {"detail": "Sign in to continue"}),
        "/setup": {"required": setup},
        "/health": {
            "status": "ok",
            "chat_configured": True,
            "store_url": "https://tea.example.test",
            "gateway_url": "https://reeve.example.test/mcp",
            "app_sign_in": True,
        },
        "/overview": overview(fresh),
        "/servers": [] if fresh else CONNECTIONS,
        "/members": PEOPLE,
        "/invites": [
            {
                "id": "open",
                "email": "lena@example.test",
                "role": "member",
                "expires_at": ahead(days=6),
                "accepted_at": None,
            }
        ],
        "/invites/sample": {
            "email": "lena@example.test",
            "role": "member",
            "expires_at": ahead(days=6),
        },
        "/keys": [] if fresh else ACCESS,
        "/rules": {"default": "ask", "rules": [] if fresh else RULES},
        "/alerts": {"email_ready": False, "channels": [] if fresh else CHANNELS},
        "/approvals": {"items": waiting, "total": len(waiting)},
        "/approvals?decided": {"items": [] if fresh else DECIDED, "total": 0 if fresh else 41},
        "/audit": {"items": [] if fresh else CALLS, "total": 0 if fresh else 1284},
        "/audit/summary": SUMMARY,
        "/chat": ANSWER,
        "/connect/sample": {
            "client_name": "Claude",
            "verified_host": "claude.ai",
            "sends_to": "claude.ai",
            "local": False,
        },
        "/connect/unknown": {
            "client_name": "Desk agent",
            "verified_host": None,
            "sends_to": "this computer",
            "local": True,
        },
    }


def answering(**situation):
    """A Playwright route that plays the API, and the requests it could not answer."""
    known, unexpected = answers(**situation), []

    async def route(route):
        path, _, query = route.request.url.partition("/api")[2].partition("?")
        if path == "/approvals" and "status=decided" in query:
            path += "?decided"
        if path not in known:
            unexpected.append(f"{route.request.method} {path}")
            await route.fulfill(status=404, json={"detail": "Not part of the sample"})
            return
        body = known[path]
        status, body = body if isinstance(body, tuple) else (200, body)
        await route.fulfill(status=status, json=body)

    return route, unexpected
