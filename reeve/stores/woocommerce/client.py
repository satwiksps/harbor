"""Requests to one WooCommerce store, through its REST API and an API key."""

import base64
import html
import json
import math
import re
from contextlib import nullcontext
from dataclasses import replace
from urllib.parse import urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfoNotFoundError

import httpcore2
import httpx2
from oauthlib.oauth1 import SIGNATURE_HMAC_SHA256
from oauthlib.oauth1 import Client as Signer

from reeve.network import PrivateAddress, RedirectRefused, ResponseTooLarge
from reeve.stores.details import StoreDetails, read_zone
from reeve.stores.toolbox import StoreError

API = "/wp-json/wc/v3/"
# WooCommerce lets a key read its analytics routes too.
ANALYTICS = "/wp-json/wc-analytics/"
USER_AGENT = "Reeve (+https://github.com/satwiksps/reeve)"
UNCERTAIN = "The change may have gone through. Check the store before trying again."


class KeysRefused(StoreError):
    def __init__(self, detail: str = ""):
        super().__init__(
            "The store did not accept these keys. Copy both again, and check that their user "
            "can manage WooCommerce.",
            detail,
        )


def finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Not a finite number")
    return number


def not_a_number(value: str):
    raise ValueError("Not a finite number")


def plain_text(value, limit=300) -> str:
    """WordPress messages can contain markup."""
    # Stopping at the next "<" keeps the time in proportion to the length, whatever is in it.
    text = html.unescape(re.sub(r"<[^<>]*>", " ", value)) if isinstance(value, str) else ""
    return " ".join(text.split())[:limit]


class WooCommerce:
    def __init__(
        self,
        http,
        url: str,
        keys: dict[str, str],
        details: StoreDetails | None = None,
        one_at_a_time=lambda name: nullcontext(),
    ):
        self.http, self.url, self.keys, self.details = http, url.rstrip("/"), keys, details
        # Holds a name while a change that must not run twice is under way.
        self.one_at_a_time = one_at_a_time
        # Becomes true just before the first request that could alter the store.
        self.sent_change = False

    def _authorization(self, method: str, path: str) -> str:
        """HTTPS stores take the key pair. Others need a signature, which hides the secret."""
        key, secret = self.keys["key"], self.keys["secret"]
        signing_url = self.details.signing_url if self.details else ""
        if not signing_url:
            return "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode()
        signer = Signer(key, client_secret=secret, signature_method=SIGNATURE_HMAC_SHA256)
        return signer.sign(signing_url + path, http_method=method)[1]["Authorization"]

    async def request(self, method: str, path: str, params=None, body=None, *, private=True):
        """Send one request and return its JSON with the response headers. Never repeats it."""
        changes = method != "GET"
        path += "?" + urlencode(params) if params else ""
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if private:
            headers["Authorization"] = self._authorization(method, path)

        def problem(message, detail="", *, uncertain=changes):
            message = f"{message} {UNCERTAIN}" if uncertain else message
            return StoreError(message, detail, uncertain=uncertain)

        self.sent_change = self.sent_change or changes
        try:
            response = await self.http.request(
                method, self.url + path, headers=headers, json=body if changes else None
            )
        except RedirectRefused as error:
            raise problem("The store sent Reeve to another address.", moved_to(error)) from None
        except ResponseTooLarge:
            raise problem("The store's answer was too large. Ask for fewer items.") from None
        except PrivateAddress:
            raise problem(
                "This address leads to a private network. To allow it, add the host to "
                "REEVE_ALLOWED_INTERNAL_HOSTS.",
                uncertain=False,
            ) from None
        except (httpcore2.ConnectError, httpcore2.ConnectTimeout, httpx2.ConnectError):
            raise problem(
                "Could not connect to the store. Check its address and that it is online.",
                uncertain=False,
            ) from None
        except (httpcore2.TimeoutException, httpx2.TimeoutException):
            raise problem("The store took too long to answer.") from None
        except (httpcore2.NetworkError, httpcore2.ProtocolError, httpx2.HTTPError):
            raise problem("The connection to the store broke.") from None
        except ValueError:
            raise problem("The store sent an answer Reeve cannot read.") from None
        try:
            # json.loads also skips the invisible mark some plugins print first.
            content = json.loads(response.content, parse_constant=not_a_number, parse_float=finite)
        except (ValueError, RecursionError):
            content = None
        if response.status_code >= 400:
            raise self._refusal(response.status_code, content, changes, problem)
        if content is None:
            raise problem("The store sent something other than JSON.")
        return content, response.headers

    def _refusal(self, status: int, content, changes: bool, problem) -> StoreError:
        content = content if isinstance(content, dict) else {}
        code = content.get("code") if isinstance(content.get("code"), str) else ""
        message = plain_text(content.get("message"))
        data = content.get("data")
        if isinstance(data, dict) and isinstance(data.get("params"), dict):
            # WordPress explains invalid values here and only names them in the message.
            message = plain_text(" ".join(str(value) for value in data["params"].values()))
        if status in {401, 403}:
            if not code:
                return problem(
                    "A firewall or security plugin in front of the store refused the request.",
                    uncertain=False,
                )
            if changes and code == "woocommerce_rest_authentication_error":
                # Wrong keys already fail while connecting, and that is what reads use too.
                return problem(
                    "This key can only read. Create one with Read/Write access.", uncertain=False
                )
            return KeysRefused(message)
        if status == 404 and code.endswith("_invalid_id"):
            return problem("Nothing in the store has that ID.", uncertain=False)
        if status == 404:
            return problem(
                "WooCommerce was not found at this address. Check the address, and that "
                "WordPress permalinks are not set to Plain.",
                uncertain=False,
            )
        if status == 429:
            return problem("The store is limiting requests. Try again later.", uncertain=False)
        if status < 500:
            return problem("The store refused the request.", message, uncertain=False)
        return problem(f"The store failed with error {status}.", message)

    async def get(self, path: str, params=None):
        return (await self.request("GET", API + path, params))[0]

    async def send(self, method: str, path: str, body: dict):
        return (await self.request(method, API + path, body=body))[0]

    async def page(self, path: str, page: int, per_page: int, params=None, *, api=API):
        """One page of a list, with the totals WordPress reports in its headers."""
        items, headers = await self.request(
            "GET", api + path, {**(params or {}), "page": page, "per_page": per_page}
        )
        if not isinstance(items, list):
            raise StoreError("The store returned an invalid list")
        totals = []
        for name in ("x-wp-total", "x-wp-totalpages"):
            value = headers.get(name, "")
            if not re.fullmatch(r"[0-9]{1,10}", value):
                raise StoreError("The store returned a list without its size")
            totals.append(int(value))
        return items, {"page": page, "total": totals[0], "total_pages": totals[1]}

    async def check(self) -> StoreDetails:
        """Prove that the address and keys work, and learn how the store counts."""
        self.details = None
        # Without this filter the index describes every route, which can exceed a megabyte.
        index, _ = await self.request(
            "GET",
            "/wp-json/",
            {"_fields": "name,home,timezone_string,gmt_offset,namespaces"},
            private=False,
        )
        if not isinstance(index, dict) or "wc/v3" not in (index.get("namespaces") or []):
            raise StoreError("This WordPress site does not have WooCommerce turned on")
        found = StoreDetails(
            name=plain_text(index.get("name"), 100),
            currency="",
            decimals=2,
            timezone=zone_name(index),
            signing_url="" if self.url.startswith("https://") else signing_url(index, self.url),
        )
        self.details = found
        options = {"_fields": "id,value"}
        try:
            settings = await self.get("settings/general", options)
        except KeysRefused as error:
            # Behind some proxies WordPress does not notice that visitors use HTTPS, and
            # then only accepts signatures.
            if found.signing_url:
                raise
            self.details = replace(found, signing_url=signing_url(index, self.url))
            try:
                settings = await self.get("settings/general", options)
            except StoreError:
                raise error from None
        values = {
            item.get("id"): item.get("value")
            for item in (settings if isinstance(settings, list) else [])
            if isinstance(item, dict)
        }
        currency = values.get("woocommerce_currency")
        decimals = str(values.get("woocommerce_price_num_decimals", "2"))
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise StoreError("The store did not say which currency it uses")
        self.details = replace(
            self.details,
            currency=currency,
            decimals=int(decimals) if re.fullmatch(r"[0-6]", decimals) else 2,
        )
        return self.details


def moved_to(error: RedirectRefused) -> str:
    """Name the address a store really lives at, so that it can be entered instead."""
    parts = urlsplit(error.location)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return ""
    path = parts.path.split("/wp-json")[0].rstrip("/")
    return f"Use {parts.scheme}://{parts.netloc}{path} instead."[:300]


def zone_name(index: dict) -> str:
    name = index.get("timezone_string")
    try:
        if isinstance(name, str) and name:
            read_zone(name)
            return name
    except (ZoneInfoNotFoundError, ValueError):
        pass
    # WordPress can use a fixed offset instead of a region.
    try:
        minutes = round(float(index.get("gmt_offset") or 0) * 60)
    except (TypeError, ValueError):
        minutes = 0
    sign = "-" if minutes < 0 else "+"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def signing_url(index: dict, url: str) -> str:
    """WooCommerce checks signatures against its own idea of the address, over http."""
    home = urlsplit(index["home"] if isinstance(index.get("home"), str) else url)
    if not home.hostname:
        home = urlsplit(url)
    return urlunsplit(("http", home.netloc, home.path, "", "")).rstrip("/")


def record(item, expected_id: int | None = None) -> dict:
    if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] <= 0:
        raise StoreError("The store returned an invalid record")
    if expected_id is not None and item["id"] != expected_id:
        raise StoreError("The store returned a different record")
    return item


def pick(item: dict, *names: str) -> dict:
    return {name: item[name] for name in names if name in item}


def rows(item: dict, name: str) -> list[dict]:
    values = item.get(name) or []
    if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
        raise StoreError("The store returned an invalid record")
    return values


def difference(before: dict, after: dict, names) -> dict[str, dict]:
    return {
        name: {"from": before.get(name), "to": after.get(name)}
        for name in names
        if before.get(name) != after.get(name)
    }


def in_words(changed: dict[str, dict]) -> str:
    return (
        ", ".join(
            f"{name.replace('_', ' ')} from {value['from'] or 'none'} to {value['to'] or 'none'}"
            for name, value in changed.items()
        )
        or "nothing was different"
    )


def confirmed(item, expected_id: int | None = None) -> dict:
    """Check the store's answer to a change, which has happened by now."""
    try:
        return record(item, expected_id)
    except StoreError as error:
        raise StoreError(f"{error}. {UNCERTAIN}", uncertain=True) from None
