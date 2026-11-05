"""Argument types that several WooCommerce tools share."""

from datetime import date
from typing import Annotated

from pydantic import Field

from reeve.stores.details import Period

Id = Annotated[int, Field(gt=0)]
Page = Annotated[int, Field(ge=1, le=10_000)]
PageSize = Annotated[int, Field(ge=1, le=50)]
Search = Annotated[str, Field(max_length=150)]
Amount = Annotated[str, Field(max_length=20, description="Decimal amount as text, such as 499.00")]
Name = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
LongText = Annotated[str, Field(max_length=10_000)]
When = Annotated[Period, Field(description="Days on the store's calendar")]
FirstDay = Annotated[
    date | None, Field(description="First day to include, as YYYY-MM-DD. Use instead of period")
]
LastDay = Annotated[
    date | None, Field(description="Last day to include, as YYYY-MM-DD. Use instead of period")
]
