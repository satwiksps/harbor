"""Describe store tools as ordinary Python functions.

A function's signature becomes the input schema and its docstring the description, so
what an AI client reads cannot drift from the code that runs.
"""

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, create_model


class StoreError(Exception):
    """A problem worth explaining to the caller.

    Activity keeps the message, so it must not contain store data. `detail` holds the
    store's own words and only goes to the caller. `uncertain` means a change may have
    happened even though the store did not confirm it.
    """

    def __init__(self, message: str, detail: str = "", *, uncertain: bool = False):
        super().__init__(message)
        self.detail, self.uncertain = detail, uncertain


@dataclass(frozen=True)
class Preview:
    """What a change would do, for the person who decides about it."""

    title: str
    # Each has a label and the values before and after. An empty "from" means it is new.
    changes: tuple[dict[str, str | None], ...] = ()
    notes: tuple[str, ...] = ()
    # The only parts that rules see and that Activity keeps.
    amount: Decimal | None = None
    percent: Decimal | None = None


def change(label: str, before, after) -> dict[str, str | None]:
    return {
        "label": label,
        "from": None if before in (None, "") else str(before),
        "to": None if after in (None, "") else str(after),
    }


@dataclass(frozen=True)
class StoreTool:
    name: str
    description: str
    arguments: type[BaseModel]
    run: Callable[..., Awaitable[dict[str, Any]]]
    changes: bool
    personal: bool
    one_per: tuple[str, ...]
    preview: Callable[..., Awaitable[Preview]] | None

    def listing(self) -> dict[str, Any]:
        """The tool as MCP describes it."""
        schema = self.arguments.model_json_schema()
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": _plain(schema, schema.get("$defs", {})),
            "annotations": {"readOnlyHint": not self.changes, "openWorldHint": True},
            "_meta": {"reeve/personal": self.personal},
        }


def _plain(node, definitions):
    """Inline references and drop generated titles, which some AI clients cannot read."""
    if isinstance(node, list):
        return [_plain(item, definitions) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _plain(definitions[node["$ref"].rsplit("/", 1)[1]], definitions)
    return {
        key: _plain(value, definitions)
        for key, value in node.items()
        if key != "$defs" and not (key == "title" and isinstance(value, str))
    }


class Toolbox:
    """The tools one store platform offers."""

    def __init__(self):
        self._tools: dict[str, StoreTool] = {}

    @classmethod
    def joining(cls, *groups: "Toolbox") -> "Toolbox":
        result = cls()
        for group in groups:
            result._tools |= group._tools
        return result

    def tool(
        self,
        *,
        changes: bool = False,
        preview: Callable[..., Awaitable[Preview]] | None = None,
        personal: bool = False,
        one_per: tuple[str, ...] = (),
    ):
        """Register a function whose first parameter is the store.

        `changes` marks tools that alter the store. `preview` takes the same arguments, checks
        them, and describes the result without changing anything. `personal` marks tools that return
        names, contact details or addresses. `one_per` names the arguments that identify
        what is being changed, so that two calls for the same thing never overlap.
        """

        def register(function):
            parameters = list(inspect.signature(function).parameters.values())[1:]
            fields = {
                item.name: (item.annotation, ... if item.default is item.empty else item.default)
                for item in parameters
            }
            arguments = create_model(
                function.__name__, __config__=ConfigDict(extra="forbid"), **fields
            )
            self._tools[function.__name__] = StoreTool(
                name=function.__name__,
                description=inspect.cleandoc(function.__doc__),
                arguments=arguments,
                run=function,
                changes=changes or preview is not None,
                personal=personal,
                one_per=one_per,
                preview=preview,
            )
            return function

        return register

    def __iter__(self):
        return iter(self._tools.values())

    def catalog(self) -> list[dict[str, Any]]:
        return [tool.listing() for tool in self]

    def team_reads(self) -> list[str]:
        """Tools that neither change the store nor reveal who its customers are."""
        return [tool.name for tool in self if not tool.changes and not tool.personal]

    def _read(self, name: str, arguments: dict[str, Any]) -> tuple[StoreTool, dict[str, Any]]:
        tool = self._tools.get(name)
        if tool is None:
            raise StoreError("This tool is no longer available")
        try:
            values = tool.arguments.model_validate(arguments)
        except ValidationError as error:
            first = error.errors()[0]
            field = ".".join(str(part) for part in first["loc"])
            raise StoreError("Tool arguments are invalid", f"{field}: {first['msg']}") from None
        return tool, {field: getattr(values, field) for field in type(values).model_fields}

    async def preview(self, store, name: str, arguments: dict[str, Any]) -> Preview | None:
        """Describe a change. None means the tool only looks something up."""
        tool, given = self._read(name, arguments)
        return await tool.preview(store, **given) if tool.preview else None

    async def call(self, store, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool, given = self._read(name, arguments)
        if not tool.one_per:
            return await tool.run(store, **given)
        async with store.one_at_a_time(
            ":".join([tool.name, *(str(given[field]) for field in tool.one_per)])
        ):
            return await tool.run(store, **given)
