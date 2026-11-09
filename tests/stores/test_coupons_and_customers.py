from tests.stores.shop import Shop, query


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
