"""Grocy API client that seeds the demo household, authenticated with the testbed's API key."""

from __future__ import annotations

from types import TracebackType
from typing import Self

import httpx


class GrocySeedClient:
    """Minimal synchronous client for the Grocy calls the seeding needs."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self.client = httpx.Client(
            base_url=f"{base_url.rstrip('/')}/api",
            headers={"GROCY-API-KEY": api_key, "Accept": "application/json"},
            timeout=30.0,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        response = self.client.request(method, path, **kwargs)
        response.raise_for_status()
        return response

    def get_objects(self, entity: str) -> list[dict]:
        return self._request("GET", f"/objects/{entity}").json()

    def create_object(self, entity: str, data: dict) -> int:
        return self._request("POST", f"/objects/{entity}", json=data).json()["created_object_id"]

    def add_stock(self, product_id: int, amount: float) -> None:
        self._request("POST", f"/stock/products/{product_id}/add", json={"amount": amount})
