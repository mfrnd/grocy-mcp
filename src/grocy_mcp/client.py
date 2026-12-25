"""Async HTTP client for the Grocy REST API."""

from __future__ import annotations

import asyncio
import functools
import logging
import re
import ssl
from collections.abc import Sequence
from datetime import datetime, timezone, tzinfo
from typing import Any, Self
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
    GrocyVersionError,
)

GROCY_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # the only form Grocy writes and takes a time in

_TRANSIENT_CODES = {502, 503, 504}
_MAX_RETRIES = 2
_RETRY_BACKOFF = 1.0
_MAYBE_APPLIED = (
    "The action may still have been carried out; check the current state before trying again."
)

# Grocy's setting "add products below their minimum stock to the shopping list" runs after a
# consume, an open, an inventory that lowers the amount and a change of a product has been saved.
# When the list it names was deleted, Grocy answers the saved write with this error. None of these
# requests names a list itself, so there the error always means that the write was saved.
NO_AUTO_LIST = "Shopping list does not exist"
_AUTO_LIST_HINT = (
    "Grocy saved this, but could not add products below their minimum stock to the shopping list: "
    "the list chosen for that in Grocy's stock settings does not exist. Choose another one there."
)
_log = logging.getLogger(__name__)

# The Grocy version last seen per Grocy (its API base URL), for `require_version`. A version new
# enough for a tool is not asked again; an older one is asked again on the next call, so an
# upgrade of Grocy takes effect without restarting the server. Grocy versions only go up.
_known_versions: dict[str, tuple[int, ...]] = {}


@functools.cache
def _tls_context() -> ssl.SSLContext:
    """The TLS context every client shares, built once per process.

    Building one loads the whole certificate bundle, which costs about half a second on some
    systems; a new context per client made every tool call pay that. httpx builds it, so the
    trusted certificates stay httpx's default: certifi's, or `SSL_CERT_FILE` / `SSL_CERT_DIR`
    as set when the first client is created.
    """
    return httpx.create_ssl_context()


def grocy_version_text(info: dict) -> str:
    """The Grocy version in a `/system/info` answer, as Grocy writes it, or "unknown"."""
    grocy_version = info.get("grocy_version", {})
    if isinstance(grocy_version, dict):
        return str(grocy_version.get("Version", "unknown"))
    return str(grocy_version)


def parse_grocy_version(text: str) -> tuple[int, ...] | None:
    """`"4.7.1"` as `(4, 7, 1)`, `"4.7"` as `(4, 7, 0)`; a suffix such as `-beta` is ignored.

    None if the text holds no version.
    """
    match = re.match(r"\s*v?(\d+(?:\.\d+)*)", text)
    if not match:
        return None
    parts = tuple(int(part) for part in match.group(1).split("."))
    return parts + (0,) * (3 - len(parts))


_PATH_NAME = re.compile(r"[A-Za-z0-9_-]+")


def _path_name(name: str, kind: str) -> str:
    """`name`, for a part of a request's path that a caller gives as text.

    The path is not escaped: "tasks?x=1", "%74asks" and "../objects/tasks" reach another
    endpoint than the name says, and pass the checks made for that name. Grocy's entities,
    userentities and file groups are named with these characters only.
    """
    if not _PATH_NAME.fullmatch(name):
        raise GrocyValidationError(
            f"{name!r} is not a valid {kind} name: only ASCII letters, digits, _ and - are taken."
        )
    return name


def _require_plain_values(data: object) -> None:
    """Refuse an object or a list as a field's value, before anything is sent.

    Grocy's database layer takes one for a row of another table, and either ignores it or fails,
    often only after it saved the record itself: a second try then makes a second record.
    """
    if not isinstance(data, dict):
        raise GrocyValidationError("The data must be one JSON object of fields and their values.")
    for field, value in data.items():
        if isinstance(value, (dict, list)):
            kind = "an object" if isinstance(value, dict) else "a list"
            raise GrocyValidationError(
                f"The field '{field}' was given {kind}, but a field takes one plain value, and "
                "this record was not written. Another record is given by its ID, as in "
                "category_id; userfields are set with entity_set_userfields."
            )


class GrocyClient:
    """Thin async wrapper around the Grocy REST API."""

    def __init__(self, base_url: str, api_key: str) -> None:
        # The HTTP library refuses such a key too, but with the key in its message
        if not re.fullmatch(r"[!-~]+", api_key):
            raise GrocyValidationError(
                "The Grocy API key is empty or holds a space, a line break or another character "
                "that no Grocy key has"
            )
        self._base = base_url.rstrip("/") + "/api"
        self._client = httpx.AsyncClient(
            base_url=self._base,
            headers={"GROCY-API-KEY": api_key, "Accept": "application/json"},
            timeout=httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0),
            verify=_tls_context(),
        )
        self._named: dict[str, list[dict]] = {}  # see `get_named_objects`

    @property
    def instance(self) -> str:
        """Identifies the Grocy server this client talks to (its API base URL)."""
        return self._base

    async def require_version(self, minimum: str, feature: str) -> None:
        """Raise `GrocyVersionError` unless the connected Grocy is at least `minimum`.

        For a tool whose endpoint an older supported Grocy lacks: called before that endpoint,
        it turns what would be a bare "Not found" into a message that names both versions. A
        Grocy that does not report a readable version is not refused; the call goes ahead.

        Args:
            minimum: The oldest Grocy version that has the feature, e.g. "4.7.1".
            feature: What needs it, as the start of a sentence, e.g. "Copying a product".
        """
        needed = parse_grocy_version(minimum)
        if needed is None:
            raise ValueError(f"Not a version: {minimum!r}")
        known = _known_versions.get(self._base)
        if known is not None and known >= needed:
            return
        text = await self.grocy_version()
        found = parse_grocy_version(text)
        if found is not None and found < needed:
            raise GrocyVersionError(
                f"{feature} needs Grocy {minimum} or newer; the connected Grocy is {text}."
            )

    async def grocy_version(self) -> str:
        """The connected Grocy's version as it writes it, or "unknown"; remembered for
        `require_version` when it is readable."""
        text = grocy_version_text(await self.get_system_info())
        found = parse_grocy_version(text)
        if found is not None:
            _known_versions[self._base] = found
        return text

    async def get_current_user(self) -> dict:
        """The Grocy user the API key belongs to."""
        resp = await self._request("GET", "/user")
        data = self._json(resp)
        # Grocy answers with a list that holds the one user
        if isinstance(data, list):
            return data[0] if data and isinstance(data[0], dict) else {}
        return data if isinstance(data, dict) else {}

    async def get_users(self) -> list[dict]:
        """Grocy's users, as it stores them bar the password; needs the permission USERS_READ."""
        resp = await self._request("GET", "/users")
        return self._json(resp)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        retry: bool | None = None,
        acts: bool | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a request, retrying a transient failure only when that cannot repeat an action.

        Grocy's writes are not idempotent: after a timeout or a gateway error the first attempt
        may already have been applied, and sending it again would, for example, book the stock
        twice. So only reads are retried, plus any request whose connection was never made.
        `retry=False` is for the GET endpoints that act, such as printing a label, or that have
        Grocy ask a slow service on the internet, which a retry would ask again. `acts` says
        whether a failure without a reply may have left the action applied, and so adds that
        note to the error; it is `not retry` unless given, `acts=False` for such a lookup.
        """
        if retry is None:
            retry = method == "GET"
        if acts is None:
            acts = not retry
        attempt = 0
        while True:
            can_retry = attempt < _MAX_RETRIES
            attempt += 1
            try:
                resp = await self._client.request(method, path, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                if can_retry:
                    await asyncio.sleep(_RETRY_BACKOFF)
                    continue
                raise GrocyServerError(f"Connection failed: {str(e) or type(e).__name__}") from e
            except httpx.TransportError as e:
                if retry and can_retry:
                    await asyncio.sleep(_RETRY_BACKOFF)
                    continue
                hint = f" {_MAYBE_APPLIED}" if acts else ""
                reason = str(e) or type(e).__name__  # a timeout often has no text
                raise GrocyServerError(f"Connection failed: {reason}.{hint}") from e

            if resp.status_code in _TRANSIENT_CODES:
                if retry and can_retry:
                    await asyncio.sleep(_RETRY_BACKOFF)
                    continue
                if not retry:
                    hint = f" {_MAYBE_APPLIED}" if acts else ""
                    raise GrocyServerError(f"Server error ({resp.status_code}): {resp.text}{hint}")

            self._raise_for_status(resp)
            return resp

    async def _write(self, method: str, path: str, data: dict) -> Any:
        """Send a write that Grocy's automatic shopping list follows, and return its answer.

        The write is done when only that step failed (see `NO_AUTO_LIST`): it is then logged and
        None returned, since an error would invite a retry that books a second time.
        """
        try:
            resp = await self._request(method, path, json=data)
        except GrocyValidationError as e:
            if NO_AUTO_LIST not in str(e):
                raise
            _log.warning("%s", _AUTO_LIST_HINT)
            return None
        return self._json(resp, required=False)

    @staticmethod
    def _json(resp: httpx.Response, *, required: bool = True) -> Any:
        """Decode a JSON body; an unreadable one becomes a GrocyServerError, not a raw
        ``JSONDecodeError`` that no ``GrocyError`` handler would catch.

        With ``required=False`` (writes whose body nobody reads) an unreadable body returns
        ``None`` instead: Grocy already acknowledged the write with a 2xx status, and reporting
        a failure would invite a retry that repeats an action that was in fact applied.
        """
        try:
            return resp.json()
        except ValueError as e:
            if not required:
                return None
            raise GrocyServerError(
                f"Grocy returned an unreadable response to {resp.request.method} "
                f"{resp.request.url.path}: {e}"
            ) from e

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        if resp.status_code < 300:
            return
        if resp.status_code < 400:
            # Redirects are not followed, so the request was not executed. Treating one as a
            # success would report an unexecuted write as applied.
            raise GrocyServerError(
                f"Grocy answered {resp.status_code} with a redirect to "
                f"{resp.headers.get('location', '?')}, so the request was not executed. Check "
                "GROCY_URL (http vs https, path prefix) and any login proxy in front of Grocy."
            )
        body = resp.text
        match resp.status_code:
            case 401:
                raise GrocyAuthError(f"Grocy refused the API key (401): {body}", 401)
            case 403:
                raise GrocyAuthError(
                    f"Grocy denied this request to the key's user (403): {body}", 403
                )
            case 400:
                raise GrocyValidationError(f"Validation error: {body}")
            case 404:
                raise GrocyNotFoundError(f"Not found: {body}")
            case code if code >= 500:
                raise GrocyServerError(f"Server error ({code}): {body}")
            case code:
                raise GrocyServerError(f"HTTP error ({code}): {body}")

    # --- Generic CRUD ---

    async def get_objects(
        self,
        entity: str,
        query: str | Sequence[str] | None = None,
        order: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[dict]:
        """The records of an entity that meet every condition in `query`.

        Each condition is sent as a `query[]` parameter of its own, which Grocy combines with
        AND; `order` (`field` or `field:desc`), `limit` and `offset` are Grocy's parameters.
        """
        conditions = [query] if isinstance(query, str) else list(query or ())
        params: list[tuple[str, str | int]] = [("query[]", c) for c in conditions if c]
        if order:
            params.append(("order", order))
        if limit is not None:
            params.append(("limit", limit))
        if offset is not None:
            params.append(("offset", offset))
        resp = await self._request(
            "GET", f"/objects/{_path_name(entity, 'entity')}", params=params or None
        )
        return self._json(resp)

    async def get_named_objects(self, entity: str) -> list[dict]:
        """The records a name is looked up among; of the recipes, those a person made.

        They are read once and kept until this client writes to the entity: a client lives for one
        tool call or command, which can look up many names. What has to be as it is in Grocy at
        this moment is read with `get_objects`.
        """
        if entity not in self._named:
            self._named[entity] = await (
                self.get_recipes() if entity == "recipes" else self.get_objects(entity)
            )
        return self._named[entity]

    async def get_object(self, entity: str, obj_id: int) -> dict:
        resp = await self._request("GET", f"/objects/{_path_name(entity, 'entity')}/{obj_id}")
        return self._json(resp)

    async def create_object(self, entity: str, data: dict) -> int:
        """Create a record and return its ID; without any field Grocy would create none."""
        _path_name(entity, "entity")
        if not data:
            raise GrocyValidationError("Give at least one field.")
        _require_plain_values(data)
        self._named.pop(entity, None)
        try:
            resp = await self._request("POST", f"/objects/{entity}", json=data)
        except GrocyValidationError as e:
            if entity != "products" or NO_AUTO_LIST not in str(e):
                raise
            # Grocy's answer lacks the new ID here; product names are unique, so this is it
            try:
                newest = await self.get_objects("products", order="id:desc", limit=1)
            except GrocyError:
                newest = []
            if not newest or newest[0].get("name") != data.get("name"):
                raise GrocyValidationError(
                    f"The product was created. {_AUTO_LIST_HINT} Do not create it again; "
                    "product_list gives its ID."
                ) from e
            _log.warning("%s", _AUTO_LIST_HINT)
            return newest[0]["id"]
        return int(self._json(resp)["created_object_id"])  # Grocy sends it as a string

    async def update_object(self, entity: str, obj_id: int, data: dict) -> None:
        """Change the fields in `data`; without any it is refused, as Grocy would accept it."""
        _path_name(entity, "entity")
        if not data:
            raise GrocyValidationError("Give at least one field to change.")
        _require_plain_values(data)
        self._named.pop(entity, None)
        if entity == "products":
            await self._write("PUT", f"/objects/{entity}/{obj_id}", data)
        else:
            await self._request("PUT", f"/objects/{entity}/{obj_id}", json=data)

    async def delete_object(self, entity: str, obj_id: int) -> None:
        self._named.pop(entity, None)
        await self._request("DELETE", f"/objects/{_path_name(entity, 'entity')}/{obj_id}")

    async def copy_product(self, product_id: int) -> int:
        """Copy a product's definition (Grocy 4.7.1+); returns the new product's ID."""
        self._named.pop("products", None)
        resp = await self._request("POST", f"/stock/products/{product_id}/copy")
        return int(self._json(resp)["created_object_id"])

    async def merge_products(self, keep_id: int, remove_id: int) -> None:
        """Move the records of `remove_id` to `keep_id` and delete it, in one transaction.

        Grocy works out the product's prices again after each booking it moves, so many bookings
        take it long: about 8 seconds for 1000.
        """
        self._named.pop("products", None)
        path = f"/stock/products/{keep_id}/merge/{remove_id}"
        await self._request("POST", path, timeout=httpx.Timeout(10.0, read=300.0))

    async def update_userfields(self, entity: str, obj_id: int, data: dict) -> None:
        _require_plain_values(data)
        await self._request(
            "PUT", f"/userfields/{_path_name(entity, 'entity')}/{obj_id}", json=data
        )

    # --- Stock ---

    async def get_stock(self) -> list[dict]:
        resp = await self._request("GET", "/stock")
        return self._json(resp)

    async def get_stock_product(self, product_id: int) -> dict:
        resp = await self._request("GET", f"/stock/products/{product_id}")
        return self._json(resp)

    async def add_stock(self, product_id: int, amount: float, **kwargs: Any) -> Any:
        data = {"amount": amount, **kwargs}
        resp = await self._request("POST", f"/stock/products/{product_id}/add", json=data)
        return self._json(resp, required=False)

    async def consume_stock(self, product_id: int, amount: float, **kwargs: Any) -> Any:
        data = {"amount": amount, **kwargs}
        return await self._write("POST", f"/stock/products/{product_id}/consume", data)

    async def get_stock_entries(self, product_id: int) -> list[dict]:
        resp = await self._request("GET", f"/stock/products/{product_id}/entries")
        return self._json(resp)

    async def get_stock_entry(self, entry_id: int) -> dict:
        resp = await self._request("GET", f"/stock/entry/{entry_id}")
        entry = self._json(resp)
        if entry is None:  # Grocy answers 200 with JSON null for an unknown or consumed entry
            raise GrocyNotFoundError(
                f"Stock entry {entry_id} not found; it may have been consumed. "
                "List current entries with stock_entries."
            )
        return entry

    async def update_stock_entry(self, entry_id: int, data: dict) -> Any:
        resp = await self._request("PUT", f"/stock/entry/{entry_id}", json=data)
        return self._json(resp, required=False)

    async def undo_booking(self, booking_id: int) -> None:
        await self._request("POST", f"/stock/bookings/{booking_id}/undo")

    async def undo_transaction(self, transaction_id: str) -> None:
        """Undo the bookings of a transaction, newest first; an error keeps those undone so far."""
        await self._request("POST", f"/stock/transactions/{transaction_id}/undo")

    async def get_stock_locations(self, product_id: int) -> list[dict]:
        resp = await self._request("GET", f"/stock/products/{product_id}/locations")
        return self._json(resp)

    async def transfer_stock(
        self,
        product_id: int,
        amount: float,
        to_location_id: int,
        from_location_id: int | None = None,
        stock_id: str | None = None,
    ) -> Any:
        """Transfer stock; `stock_id` is the string `stock_id` of one entry, not its `id`."""
        data: dict[str, Any] = {"amount": amount, "location_id_to": to_location_id}
        if from_location_id is not None:
            data["location_id_from"] = from_location_id
        if stock_id is not None:
            data["stock_entry_id"] = stock_id
        resp = await self._request("POST", f"/stock/products/{product_id}/transfer", json=data)
        return self._json(resp, required=False)

    async def inventory_stock(self, product_id: int, new_amount: float, **kwargs: Any) -> Any:
        data = {"new_amount": new_amount, **kwargs}
        return await self._write("POST", f"/stock/products/{product_id}/inventory", data)

    async def open_stock(self, product_id: int, amount: float = 1) -> Any:
        data = {"amount": amount}
        return await self._write("POST", f"/stock/products/{product_id}/open", data)

    async def get_volatile_stock(self, due_soon_days: int | None = None) -> dict:
        params = {"due_soon_days": due_soon_days} if due_soon_days is not None else None
        resp = await self._request("GET", "/stock/volatile", params=params)
        return self._json(resp)

    async def get_stock_by_barcode(self, barcode: str) -> dict:
        # a slash cannot be looked up: Grocy takes it for a part of the path, also as %2F
        if "/" in barcode or barcode in ("", ".", ".."):
            raise GrocyValidationError(f"Grocy cannot look up the barcode {barcode!r}.")
        path = f"/stock/products/by-barcode/{quote(barcode, safe='')}"
        resp = await self._request("GET", path)
        return self._json(resp)

    async def get_external_barcode_lookup(self, barcode: str) -> dict | None:
        """Ask Grocy's barcode lookup plugin about a barcode; None when it finds nothing.

        Always with `add=false`: Grocy then only reports what the plugin found and creates no
        product. Not retried, since the plugin may ask a slow service on the internet.
        """
        resp = await self._request(
            "GET",
            f"/stock/barcodes/external-lookup/{quote(barcode, safe='')}",
            params={"add": "false"},
            retry=False,
            acts=False,
        )
        return self._json(resp)

    # --- Shopping Lists ---

    async def get_shopping_list(self, list_id: int = 1) -> list[dict]:
        return await self.get_objects("shopping_list", f"shopping_list_id={list_id}")

    async def add_shopping_list_item(
        self,
        product_id: int | None,
        amount: float = 1,
        shopping_list_id: int = 1,
        note: str | None = None,
        qu_id: int | None = None,
    ) -> int:
        data: dict[str, Any] = {"amount": amount, "shopping_list_id": shopping_list_id}
        if product_id is not None:
            data["product_id"] = product_id
        if note:
            data["note"] = note
        if qu_id is not None:
            # the unit shown; the amount is in the product's stock unit, as Grocy stores it
            data["qu_id"] = qu_id
        return await self.create_object("shopping_list", data)

    async def update_shopping_list_item(self, item_id: int, data: dict) -> None:
        await self.update_object("shopping_list", item_id, data)

    async def remove_shopping_list_item(self, item_id: int) -> None:
        await self.delete_object("shopping_list", item_id)

    async def clear_shopping_list(self, list_id: int = 1) -> None:
        await self._request("POST", "/stock/shoppinglist/clear", json={"list_id": list_id})

    async def add_missing_products_to_shopping_list(self, list_id: int = 1) -> None:
        await self._request(
            "POST", "/stock/shoppinglist/add-missing-products", json={"list_id": list_id}
        )

    # --- Recipes ---

    async def get_recipes(self) -> list[dict]:
        """Recipes a person created, without the ones Grocy generates for the meal plan.

        Grocy keeps a hidden recipe per planned day, week and meal (types `mealplan-day`,
        `mealplan-week` and `mealplan-shadow`, with negative IDs) in the same table.
        """
        recipes = await self.get_objects("recipes")
        return [r for r in recipes if r.get("type", "normal") == "normal"]

    async def get_recipe(self, recipe_id: int) -> dict:
        return await self.get_object("recipes", recipe_id)

    async def get_recipe_fulfillment(self, recipe_id: int) -> dict:
        resp = await self._request("GET", f"/recipes/{recipe_id}/fulfillment")
        return self._json(resp)

    async def copy_recipe(self, recipe_id: int) -> int:
        """Copy a recipe, its ingredients and nested recipes; returns the new recipe's ID."""
        self._named.pop("recipes", None)
        resp = await self._request("POST", f"/recipes/{recipe_id}/copy")
        return int(self._json(resp)["created_object_id"])

    async def get_recipes_fulfillment(self) -> list[dict]:
        """The fulfillment of every recipe, the meal plan's hidden ones included, without names."""
        resp = await self._request("GET", "/recipes/fulfillment")
        return self._json(resp)

    async def consume_recipe(self, recipe_id: int) -> None:
        await self._request("POST", f"/recipes/{recipe_id}/consume")

    # --- Chores ---

    async def get_chores(self) -> list[dict]:
        resp = await self._request("GET", "/chores")
        return self._json(resp)

    async def execute_chore(
        self, chore_id: int, done_by: int | None = None, tracked_time: str | None = None
    ) -> None:
        data: dict[str, Any] = {}
        if done_by is not None:
            data["done_by"] = done_by
        if tracked_time is not None:
            data["tracked_time"] = tracked_time
        await self._request("POST", f"/chores/{chore_id}/execute", json=data)

    async def get_chore_executions(self, chore_id: int) -> list[dict]:
        return await self.get_objects("chores_log", f"chore_id={chore_id}")

    async def undo_chore_execution(self, execution_id: int) -> None:
        await self._request("POST", f"/chores/executions/{execution_id}/undo")

    async def print_chore_label(self, chore_id: int) -> dict:
        resp = await self._request("GET", f"/chores/{chore_id}/printlabel", retry=False)
        return self._json(resp)

    # --- Batteries ---

    async def get_batteries(self) -> list[dict]:
        resp = await self._request("GET", "/batteries")
        return self._json(resp)

    async def get_battery(self, battery_id: int) -> dict:
        resp = await self._request("GET", f"/batteries/{battery_id}")
        return self._json(resp)

    async def charge_battery(self, battery_id: int, tracked_time: str | None = None) -> dict:
        data: dict[str, Any] = {}
        if tracked_time is not None:
            data["tracked_time"] = tracked_time
        resp = await self._request("POST", f"/batteries/{battery_id}/charge", json=data)
        return self._json(resp)

    async def undo_battery_charge_cycle(self, charge_cycle_id: int) -> None:
        await self._request("POST", f"/batteries/charge-cycles/{charge_cycle_id}/undo")

    async def print_battery_label(self, battery_id: int) -> dict:
        resp = await self._request("GET", f"/batteries/{battery_id}/printlabel", retry=False)
        return self._json(resp)

    # --- Tasks ---

    async def get_tasks(self) -> list[dict]:
        resp = await self._request("GET", "/tasks")
        return self._json(resp)

    async def complete_task(self, task_id: int, done_time: str | None = None) -> dict | None:
        data: dict[str, Any] = {}
        if done_time is not None:
            data["done_time"] = done_time
        resp = await self._request("POST", f"/tasks/{task_id}/complete", json=data)
        return self._json(resp, required=False)  # Grocy answers 204 without a body

    async def undo_task(self, task_id: int) -> None:
        await self._request("POST", f"/tasks/{task_id}/undo")

    # --- Calendar ---

    async def get_calendar_ical(self) -> str:
        resp = await self._request("GET", "/calendar/ical")
        return resp.text

    async def get_calendar_sharing_link(self) -> dict:
        resp = await self._request("GET", "/calendar/ical/sharing-link")
        return self._json(resp)

    # --- Files ---

    async def download_file(
        self,
        group: str,
        file_name_b64: str,
        force_serve_as: str | None = None,
        best_fit_width: int | None = None,
        best_fit_height: int | None = None,
    ) -> tuple[bytes, str | None]:
        params: dict[str, Any] = {}
        if force_serve_as is not None:
            params["force_serve_as"] = force_serve_as
        if best_fit_width is not None:
            params["best_fit_width"] = best_fit_width
        if best_fit_height is not None:
            params["best_fit_height"] = best_fit_height

        resp = await self._request(
            "GET",
            f"/files/{_path_name(group, 'file group')}/{file_name_b64}",
            params=params or None,
        )
        return resp.content, resp.headers.get("Content-Type")

    async def upload_file(self, group: str, file_name_b64: str, content: bytes) -> None:
        await self._request(
            "PUT",
            f"/files/{_path_name(group, 'file group')}/{file_name_b64}",
            content=content,
            headers={"Content-Type": "application/octet-stream"},
        )

    async def delete_file(self, group: str, file_name_b64: str) -> None:
        await self._request("DELETE", f"/files/{_path_name(group, 'file group')}/{file_name_b64}")

    # --- Print ---

    async def print_stock_entry_label(self, entry_id: int) -> dict:
        resp = await self._request("GET", f"/stock/entry/{entry_id}/printlabel", retry=False)
        return self._json(resp)

    async def print_stock_product_label(self, product_id: int) -> dict:
        resp = await self._request("GET", f"/stock/products/{product_id}/printlabel", retry=False)
        return self._json(resp)

    async def print_recipe_label(self, recipe_id: int) -> dict:
        resp = await self._request("GET", f"/recipes/{recipe_id}/printlabel", retry=False)
        return self._json(resp)

    async def print_shopping_list_thermal(self) -> dict:
        resp = await self._request("GET", "/print/shoppinglist/thermal", retry=False)
        return self._json(resp)

    # --- System ---

    async def get_local_time(self) -> datetime:
        """The current time on the Grocy server, in its own time zone and without one.

        Grocy's timestamps are wall-clock times where Grocy runs, so they are compared with this,
        not with this machine's clock: the two can be in different time zones, and Grocy's zone
        can change while this server runs, so it is asked every time and never cached.
        """
        return datetime.strptime((await self.get_system_time())["time_local"], GROCY_TIME_FORMAT)

    async def get_time_zone(self) -> tzinfo:
        """Grocy's time zone, to convert a time given with an offset into Grocy's local time.

        Grocy names the zone; its rules come from this machine or the `tzdata` package, so a time
        gets the offset in force at that time, also on the other side of a change to or from
        summer time. A name neither knows falls back to Grocy's current offset from UTC. Asked
        every time, like `get_local_time`.
        """
        now = await self.get_system_time()
        try:
            return ZoneInfo(now["timezone"])
        except (KeyError, TypeError, ValueError):  # `ZoneInfoNotFoundError` is a `KeyError`
            local = datetime.strptime(now["time_local"], GROCY_TIME_FORMAT)
            return timezone(local - datetime.strptime(now["time_utc"], GROCY_TIME_FORMAT))

    async def get_system_time(self) -> dict:
        resp = await self._request("GET", "/system/time")
        return self._json(resp)

    async def get_system_info(self) -> dict:
        resp = await self._request("GET", "/system/info")
        return self._json(resp)

    async def get_system_config(self) -> dict:
        resp = await self._request("GET", "/system/config")
        return self._json(resp)
