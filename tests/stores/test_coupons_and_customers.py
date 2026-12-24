import pytest

from reeve.stores.toolbox import StoreError
from tests.stores.shop import Shop, query

COUPON = {
    "id": 4,
    "code": "monsoon",
    "discount_type": "percent",
    "amount": "10.00",
    "date_expires": None,
    "usage_count": 3,
    "usage_limit": None,
}


async def test_last_day_is_the_last_day_a_coupon_works():
    stored = {**COUPON, "date_expires": "2027-01-01T00:00:00"}
    shop = Shop({"POST coupons": stored})
    result = await shop.call(
        "create_coupon",
        code="MONSOON",
        discount_type="percent",
        amount="10",
        last_day="2026-12-31",
        usage_limit=50,
        minimum_spend="500",
    )
    body = shop.changes[0][2]
    assert body["date_expires"] == "2027-01-01T00:00:00"
    assert body["usage_limit"] == 50 and body["minimum_amount"] == "500"
    assert "usage_limit_per_user" not in body
    assert result["stops_at"] == "2027-01-01T00:00:00" and "date_expires" not in result
    assert result["summary"] == "Created coupon monsoon: 10.00% off."


@pytest.mark.parametrize(
    ("kind", "amount", "message"),
    [
        ("percent", "101", "more than 100"),
        ("percent", "0", "more than zero"),
        ("fixed_cart", "5.555", "decimal places"),
    ],
)
async def test_impossible_discounts_are_refused(kind, amount, message):
    shop = Shop()
    with pytest.raises(StoreError, match=message):
        await shop.call("create_coupon", code="X", discount_type=kind, amount=amount)
    assert shop.requests == []


async def test_coupon_changes_check_against_the_stored_kind():
    shop = Shop({"GET coupons/4": COUPON, "PUT coupons/4": {**COUPON, "amount": "15.00"}})
    with pytest.raises(StoreError, match="more than 100"):
        await shop.call("update_coupon", coupon_id=4, amount="150")
    with pytest.raises(StoreError, match="Say what to change"):
        await shop.call("update_coupon", coupon_id=4)
    result = await shop.call("update_coupon", coupon_id=4, amount="15")
    assert shop.changes == [("PUT", "coupons/4", {"amount": "15"})]
    assert result["summary"] == "Updated coupon monsoon: amount from 10.00 to 15.00."


async def test_coupon_list_states_whose_clock_it_uses():
    result = await Shop({"GET coupons": [COUPON]}).call("list_coupons", search="mon")
    assert result["timezone"] == "Asia/Kolkata" and result["coupons"][0]["usage_count"] == 3


async def test_customers_show_contact_details_and_order_count():
    person = {
        "id": 5,
        "first_name": "Meera",
        "email": "meera@example.com",
        "billing": {"city": "Mysuru", "phone": "080", "company": ""},
        "shipping": [],
        "role": "customer",
        "meta_data": [{"key": "session", "value": "private"}],
    }
    shop = Shop({"GET customers/5": person, "GET customers": [person], "GET orders": [{"id": 1}]})
    result = await shop.call("get_customer", customer_id=5)
    assert result["billing"] == {"city": "Mysuru", "phone": "080"} and result["shipping"] == {}
    assert result["orders"] == 1 and "meta_data" not in result and "role" not in result
    listed = await shop.call("list_customers", search="meera")
    assert listed["customers"][0]["email"] == "meera@example.com"
    assert "billing" not in listed["customers"][0]
    assert query(shop.requests[-1])["search"] == "meera"
