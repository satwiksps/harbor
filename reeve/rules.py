"""Decide whether a change may run, needs a person's approval, or is refused.

This module knows nothing about databases or requests. It judges a few facts about a
call, never its arguments, so the same code can judge past calls kept in Activity.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Effect = Literal["allow", "ask", "block"]
STRICTNESS: dict[Effect, int] = {"allow": 0, "ask": 1, "block": 2}


@dataclass(frozen=True)
class Call:
    user_id: str
    role: str
    connection_id: str
    tool: str
    changes: bool
    amount: Decimal | None = None
    currency: str | None = None
    percent: Decimal | None = None


@dataclass(frozen=True)
class Today:
    """What a rule's tools already did today on the same connection."""

    calls: int = 0
    amount: Decimal = Decimal(0)


class People(BaseModel):
    model_config = ConfigDict(extra="forbid")
    who: Literal["everyone", "members", "administrators", "only", "except"] = "everyone"
    ids: list[Annotated[str, Field(max_length=36)]] = Field(default=[], max_length=200)

    @model_validator(mode="after")
    def need_names(self):
        if self.who in {"only", "except"} and not self.ids:
            raise ValueError("Choose at least one person")
        if self.who not in {"only", "except"}:
            self.ids = []
        return self

    def include(self, user_id: str, role: str) -> bool:
        match self.who:
            case "members":
                return role == "member"
            case "administrators":
                return role == "admin"
            case "only":
                return user_id in self.ids
            case "except":
                return user_id not in self.ids
        return True


class Rule(BaseModel):
    """Limits are upper bounds for a rule that allows, and thresholds for the others.

    "Allow up to 500" and "ask above 500" therefore use the same number.
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    effect: Effect
    enabled: bool = True
    # Empty lists mean every connection, and every tool that makes changes.
    connections: list[Annotated[str, Field(max_length=36)]] = Field(default=[], max_length=100)
    tools: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default=[], max_length=200
    )
    people: People = People()
    amount: str | None = Field(default=None, max_length=20)
    daily_amount: str | None = Field(default=None, max_length=20)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    percent: str | None = Field(default=None, max_length=20)
    daily_calls: int | None = Field(default=None, ge=0, le=1_000_000)
    second_person: bool = False

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        if not value.strip():
            raise ValueError("Give the rule a name")
        return value.strip()

    @field_validator("amount", "daily_amount", "percent")
    @classmethod
    def read_number(cls, value):
        if value is None or not value.strip():
            return None
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            number = Decimal("NaN")
        if not number.is_finite() or not 0 <= number <= 1_000_000_000:
            raise ValueError("Write limits as plain numbers, for example 500 or 12.5")
        return value.strip()

    @model_validator(mode="after")
    def check_whole(self):
        if (self.amount or self.daily_amount) and not self.currency:
            raise ValueError("Choose the currency of the amount")
        if not self.amount and not self.daily_amount:
            self.currency = None
        if self.second_person and self.effect != "ask":
            raise ValueError("Only a rule that asks can need a second person")
        return self

    def covers(self, call: Call) -> bool:
        """Whether the rule is about this call at all, before looking at its limits."""
        if self.connections and call.connection_id not in self.connections:
            return False
        if call.tool not in self.tools if self.tools else not call.changes:
            return False
        return self.people.include(call.user_id, call.role)

    def applies(self, call: Call, today: Callable[["Rule"], Today]) -> bool:
        if not self.enabled or not self.covers(call):
            return False
        if self.currency and call.currency != self.currency:
            return False
        reached = []
        if self.amount is not None:
            reached.append((call.amount, self.amount))
        if self.percent is not None:
            reached.append((call.percent, self.percent))
        if self.daily_amount is not None or self.daily_calls is not None:
            so_far = today(self)
            if self.daily_amount is not None:
                total = None if call.amount is None else so_far.amount + call.amount
                reached.append((total, self.daily_amount))
            if self.daily_calls is not None:
                reached.append((Decimal(so_far.calls + 1), self.daily_calls))
        for value, limit in reached:
            # Without the number nobody can tell on which side of the limit a call is.
            if value is None or (value > Decimal(limit)) == (self.effect == "allow"):
                return False
        return True


@dataclass(frozen=True)
class Decision:
    effect: Effect
    # Names of the rules that led here. Empty when the default applied.
    rules: tuple[str, ...] = ()
    second_person: bool = False


def decide(
    rules: list[Rule], call: Call, default: Effect, today: Callable[[Rule], Today]
) -> Decision:
    """The strictest rule that applies wins, so their order never matters."""
    applying = [rule for rule in rules if rule.applies(call, today)]
    if not applying:
        # Looking something up only needs permission, unless a rule names the tool.
        return Decision(default if call.changes else "allow")
    effect = max((rule.effect for rule in applying), key=STRICTNESS.__getitem__)
    deciding = [rule for rule in applying if rule.effect == effect]
    return Decision(
        effect,
        tuple(rule.name for rule in deciding),
        any(rule.second_person for rule in deciding),
    )
