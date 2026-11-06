from decimal import Decimal

import pytest
from pydantic import ValidationError

from reeve.rules import Call, Decision, Rule, Today, decide


def refund(amount="100", **values):
    return Call(
        **{
            "user_id": "asha",
            "role": "member",
            "connection_id": "shop",
            "tool": "refund_order",
            "changes": True,
            "amount": amount and Decimal(amount),
            "currency": "INR",
            "percent": Decimal("10"),
            **values,
        }
    )


def rule(effect, **values):
    return Rule(name=values.pop("name", effect), effect=effect, **values)


def judge(rules, call, default="ask", today=Today()):
    return decide(rules, call, default, lambda rule: today)


def test_the_strictest_rule_wins_in_any_order():
    rules = [
        rule("allow", tools=["refund_order"]),
        rule("ask", amount="500", currency="INR"),
        rule("block", amount="5000", currency="INR"),
    ]
    for order in (rules, rules[::-1], [rules[1], rules[2], rules[0]]):
        assert judge(order, refund("500")).effect == "allow"
        assert judge(order, refund("500.01")) == Decision("ask", ("ask",))
        assert judge(order, refund("5000.01")) == Decision("block", ("block",))


def test_the_default_is_for_changes_no_rule_covers():
    assert judge([], refund()) == Decision("ask")
    assert judge([], refund(), default="allow") == Decision("allow")
    looking = refund(None, tool="list_orders", changes=False)
    assert judge([], looking) == Decision("allow")
    # A rule about every change says nothing about looking things up.
    assert judge([rule("block")], looking).effect == "allow"
    assert judge([rule("block", tools=["list_orders"])], looking).effect == "block"


def test_the_same_limit_means_up_to_or_above():
    below, above = refund(percent=Decimal("20")), refund(percent=Decimal("20.1"))
    assert judge([rule("allow", percent="20")], below).effect == "allow"
    assert judge([rule("allow", percent="20")], above).effect == "ask"
    assert judge([rule("block", percent="20")], below).effect == "ask"
    assert judge([rule("block", percent="20")], above).effect == "block"


@pytest.mark.parametrize("effect", ["allow", "block"])
def test_a_limit_needs_the_number_it_is_about(effect):
    unknown = refund(None, tool="add_order_note", percent=None)
    for limits in (
        {"amount": "1", "currency": "INR"},
        {"percent": "1"},
        {"daily_amount": "1", "currency": "INR"},
    ):
        assert judge([rule(effect, **limits)], unknown) == Decision("ask")


def test_amounts_only_compare_within_one_currency():
    dollars = refund("900", currency="USD")
    assert judge([rule("allow", amount="1000", currency="INR")], dollars).effect == "ask"
    assert judge([rule("block", amount="500", currency="INR")], dollars).effect == "ask"


def test_daily_limits_count_the_call_itself():
    today = Today(calls=2, amount=Decimal("900"))
    capped = rule("allow", daily_amount="1000", currency="INR")
    assert judge([capped], refund("100"), today=today).effect == "allow"
    assert judge([capped], refund("100.01"), today=today).effect == "ask"
    assert judge([rule("block", daily_calls=3)], refund(), today=today).effect == "ask"
    assert judge([rule("block", daily_calls=2)], refund(), today=today).effect == "block"
    assert judge([rule("block", daily_calls=0)], refund()).effect == "block"


def test_daily_totals_are_only_looked_up_when_a_rule_needs_them():
    def fail(rule):
        pytest.fail("Looked up a total that no rule asked for")

    rules = [
        rule("ask", amount="1", currency="INR"),
        rule("block", tools=["other"], daily_calls=1),
        rule("block", enabled=False, daily_calls=1),
    ]
    assert decide(rules, refund(), "allow", fail).effect == "ask"


def test_every_limit_in_a_rule_has_to_hold():
    both = rule("block", amount="50", currency="INR", percent="50")
    assert judge([both], refund("100", percent=Decimal("10"))).effect == "ask"
    assert judge([both], refund("100", percent=Decimal("60"))).effect == "block"


@pytest.mark.parametrize(
    ("people", "covered"),
    [
        ({}, {"asha", "ravi", "boss"}),
        ({"who": "members"}, {"asha", "ravi"}),
        ({"who": "administrators"}, {"boss"}),
        ({"who": "only", "ids": ["asha"]}, {"asha"}),
        ({"who": "except", "ids": ["asha"]}, {"ravi", "boss"}),
    ],
)
def test_rules_can_be_about_some_people(people, covered):
    roles = {"asha": "member", "ravi": "member", "boss": "admin"}
    blocked = {
        name
        for name, role in roles.items()
        if judge([rule("block", people=people)], refund(user_id=name, role=role)).effect == "block"
    }
    assert blocked == covered


def test_rules_can_be_about_some_connections():
    only = rule("block", connections=["other"])
    assert judge([only], refund()).effect == "ask"
    assert judge([only], refund(connection_id="other")).effect == "block"


def test_a_second_person_is_needed_when_any_deciding_rule_says_so():
    rules = [rule("ask", name="Plain"), rule("ask", name="Two people", second_person=True)]
    assert judge(rules, refund()) == Decision("ask", ("Plain", "Two people"), True)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"effect": "ask", "amount": "500"}, "currency"),
        ({"effect": "ask", "amount": "lots", "currency": "INR"}, "plain numbers"),
        ({"effect": "ask", "percent": "-1"}, "plain numbers"),
        ({"effect": "ask", "percent": "NaN"}, "plain numbers"),
        ({"effect": "block", "second_person": True}, "Only a rule that asks"),
        ({"effect": "ask", "people": {"who": "only"}}, "at least one person"),
        ({"effect": "ask", "name": "  "}, "name"),
        ({"effect": "maybe"}, "effect"),
    ],
)
def test_rules_that_make_no_sense_are_refused(values, message):
    with pytest.raises(ValidationError, match=message):
        Rule(**{"name": "Rule", **values})


def test_leftovers_from_a_changed_form_are_dropped():
    cleaned = Rule(
        name="R", effect="ask", currency="INR", amount=" ", people={"who": "members", "ids": ["x"]}
    )
    assert cleaned.currency is None and cleaned.amount is None and cleaned.people.ids == []
