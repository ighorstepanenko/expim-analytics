"""Single registration point for marketplace adapters.

Adding a marketplace = one module with `@register class XAdapter(MarketplaceAdapter)`
imported in `app/integrations/__init__.py` + a row in the `marketplaces` table.
The sync service picks up every registered adapter automatically.
"""

from app.integrations.base import MarketplaceAdapter

ADAPTERS: dict[str, type[MarketplaceAdapter]] = {}


def register[A: type[MarketplaceAdapter]](adapter: A) -> A:
    if adapter.code in ADAPTERS:
        raise ValueError(f"Adapter for marketplace {adapter.code!r} is already registered")
    ADAPTERS[adapter.code] = adapter
    return adapter
