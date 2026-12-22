"""Clients that deliver raw marketplace responses.

MockClient serves saved responses from data/mock_api/. A real HttpClient (token,
retries with backoff, rate limits, pagination) implements the same `get` and
replaces it without touching the adapters.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.integrations.base import MarketplaceClient

# (marketplace, endpoint) -> saved response file
MOCK_RESPONSES = {
    ("ozon", "/v3/posting/fbo/list"): "ozon_postings.json",
    ("ozon", "/v1/returns/list"): "ozon_returns.json",
    ("wb", "/api/v5/supplier/reportDetailByPeriod"): "wb_report_detail.json",
}


class MockClient:
    """Ignores request params (date window, paging): the saved responses are small and fixed."""

    def __init__(self, mock_dir: Path, marketplace: str) -> None:
        self.mock_dir = mock_dir
        self.marketplace = marketplace

    def get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        file = MOCK_RESPONSES.get((self.marketplace, endpoint))
        if file is None:
            raise LookupError(f"No mock response for {self.marketplace} {endpoint}")
        data: dict[str, Any] = json.loads((self.mock_dir / file).read_text(encoding="utf-8"))
        return data


ClientFactory = Callable[[str], MarketplaceClient]


def mock_clients(mock_dir: Path) -> ClientFactory:
    return lambda marketplace: MockClient(mock_dir, marketplace)
