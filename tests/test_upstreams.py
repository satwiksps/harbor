import httpx
import pytest

from upstreams.rules import get_policy, money, quote_shipping
from upstreams.server import build_server, create_app


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "1.001", "10000001", "oops"])
def test_invalid_money_is_rejected(value):
    with pytest.raises(ValueError):
        money(value)


def test_decimal_money_is_exact():
    assert money("0.10") == "0.10"
    assert money("499") == "499.00"


def test_shipping_boundary_and_half_kg_rounding():
    assert quote_shipping("1499.99")["amount"] == "59.00"
    assert quote_shipping("1500.00")["amount"] == "0.00"
    assert quote_shipping("100", weight_kg="0.51")["amount"] == "79.00"
    assert quote_shipping("100", state="AS")["amount"] == "99.00"
    assert quote_shipping("100", country="US")["available"] is False
    assert get_policy("shipping")["free_shipping_threshold"] == "1500.00"


async def test_authentication_cannot_be_skipped_for_mcp():
    app = create_app("policies", "a" * 32)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/health/live")).status_code == 200
        assert (await client.post("/mcp", json={})).status_code == 401
        assert (
            await client.post("/mcp", json={}, headers={b"Authorization": b"Bearer \xff"})
        ).status_code == 401


async def test_real_tool_schemas_and_name_collision():
    policies = await build_server("policies").list_tools()
    shipping = await build_server("shipping").list_tools()
    assert "search" in {t.name for t in policies} & {t.name for t in shipping}
