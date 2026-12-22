"""Contract every marketplace integration implements.

Two separate concerns:
- MarketplaceClient — where raw responses come from (mock files now, HTTP API later);
- MarketplaceAdapter — how a marketplace's responses become the unified format.

The rest of the system sees only FetchResult and never knows which marketplace
or transport the operations came from.
"""

from abc import ABC, abstractmethod
from datetime import date
from typing import Any, ClassVar, Protocol

from app.integrations.common import FetchResult


class MarketplaceClient(Protocol):
    def get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        """Return the decoded JSON response of a marketplace API endpoint."""
        ...


class MarketplaceAdapter(ABC):
    code: ClassVar[str]
    """Marketplace code, must match `marketplaces.code` in the database."""

    def __init__(self, client: MarketplaceClient) -> None:
        self.client = client

    @abstractmethod
    def fetch(self, date_from: date, date_to: date) -> FetchResult:
        """Sales and returns with dates in [date_from, date_to], in the unified format."""
