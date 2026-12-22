"""Pure FIFO cost engine for a single product.

No database access: takes facts, returns derived data. This makes the core
business logic deterministic and easy to test. The ledger (app/ledger.py)
persists the result.

Rules:
- Events are processed chronologically; within a day purchases come first,
  then returns, then sales (goods must be on hand before they are sold).
- A sale consumes the oldest lots first.
- A return reverses the cost of its sale, starting from the lot consumed last.
  'restock' puts the units back to stock as a new lot (arrival = return date)
  with their original cost; 'write_off' turns the cost into a loss.
"""

from collections import deque
from dataclasses import dataclass

from app.domain.errors import InvalidOperationError

RESTOCK = "restock"
WRITE_OFF = "write_off"


class LedgerError(InvalidOperationError):
    """Facts are inconsistent; the change that caused it must be rejected."""


class InsufficientStockError(LedgerError):
    pass


class ReturnExceedsSaleError(LedgerError):
    pass


@dataclass(frozen=True)
class Purchase:
    id: int
    date: str
    quantity: int
    unit_cost_kop: int


@dataclass(frozen=True)
class Sale:
    id: int
    date: str
    quantity: int


@dataclass(frozen=True)
class Return:
    id: int
    sale_id: int
    date: str
    quantity: int
    disposition: str


@dataclass
class Allocation:
    sale_id: int
    purchase_id: int
    via_return_id: int | None
    quantity: int
    unit_cost_kop: int


@dataclass
class ReturnCost:
    return_id: int
    purchase_id: int
    quantity: int
    unit_cost_kop: int
    disposition: str


@dataclass
class Lot:
    purchase_id: int
    via_return_id: int | None
    date: str
    quantity: int
    unit_cost_kop: int

    @property
    def value_kop(self) -> int:
        return self.quantity * self.unit_cost_kop


@dataclass
class FifoResult:
    allocations: list[Allocation]
    return_costs: list[ReturnCost]
    remaining_lots: list[Lot]

    @property
    def stock_quantity(self) -> int:
        return sum(lot.quantity for lot in self.remaining_lots)

    @property
    def stock_value_kop(self) -> int:
        return sum(lot.value_kop for lot in self.remaining_lots)


@dataclass
class _Reversible:
    """A sale allocation and how many of its units can still be returned."""

    allocation: Allocation
    left: int


_KIND_ORDER = {"purchase": 0, "return": 1, "sale": 2}


def _ru(iso_date: str) -> str:
    return ".".join(reversed(iso_date.split("-")))


def run_fifo(
    purchases: list[Purchase],
    sales: list[Sale],
    returns: list[Return],
    until: str | None = None,
) -> FifoResult:
    """Run FIFO over all events (optionally only those dated <= `until`)."""
    events: list[tuple[str, int, int, Purchase | Sale | Return]] = []
    events += [(p.date, _KIND_ORDER["purchase"], p.id, p) for p in purchases]
    events += [(r.date, _KIND_ORDER["return"], r.id, r) for r in returns]
    events += [(s.date, _KIND_ORDER["sale"], s.id, s) for s in sales]
    if until is not None:
        events = [e for e in events if e[0] <= until]
    events.sort(key=lambda e: e[:3])

    lots: deque[Lot] = deque()
    allocations: list[Allocation] = []
    return_costs: list[ReturnCost] = []
    sale_allocations: dict[int, list[_Reversible]] = {}

    for _, _, _, event in events:
        if isinstance(event, Purchase):
            lots.append(Lot(event.id, None, event.date, event.quantity, event.unit_cost_kop))
        elif isinstance(event, Sale):
            sale_allocations[event.id] = _consume(lots, event, allocations)
        elif isinstance(event, Return):
            _reverse(lots, event, sale_allocations, return_costs)

    return FifoResult(allocations, return_costs, [lot for lot in lots if lot.quantity > 0])


def _consume(lots: deque[Lot], sale: Sale, allocations: list[Allocation]) -> list[_Reversible]:
    available = sum(lot.quantity for lot in lots)
    if available < sale.quantity:
        raise InsufficientStockError(
            f"Недостаточно товара на {_ru(sale.date)}: для продажи нужно {sale.quantity} шт.,"
            f" в остатке {available} шт. (с учётом всех продаж до этой даты)"
        )
    need = sale.quantity
    taken: list[_Reversible] = []
    while need > 0:
        lot = lots[0]
        qty = min(need, lot.quantity)
        alloc = Allocation(sale.id, lot.purchase_id, lot.via_return_id, qty, lot.unit_cost_kop)
        allocations.append(alloc)
        taken.append(_Reversible(alloc, qty))
        lot.quantity -= qty
        need -= qty
        if lot.quantity == 0:
            lots.popleft()
    return taken


def _reverse(
    lots: deque[Lot],
    ret: Return,
    sale_allocations: dict[int, list[_Reversible]],
    return_costs: list[ReturnCost],
) -> None:
    if ret.disposition not in (RESTOCK, WRITE_OFF):
        raise LedgerError(f"Неизвестный тип возврата: {ret.disposition}")
    taken = sale_allocations.get(ret.sale_id)
    if taken is None:
        raise LedgerError(f"Возврат {ret.id} от {_ru(ret.date)} раньше продажи или продажа не найдена")
    reversible = sum(item.left for item in taken)
    if ret.quantity > reversible:
        raise ReturnExceedsSaleError(
            f"Возврат {ret.quantity} шт. больше, чем осталось невозвращённым по продаже ({reversible} шт.)"
        )
    need = ret.quantity
    for item in reversed(taken):
        if need == 0:
            break
        alloc = item.allocation
        qty = min(need, item.left)
        if qty == 0:
            continue
        item.left -= qty
        need -= qty
        return_costs.append(ReturnCost(ret.id, alloc.purchase_id, qty, alloc.unit_cost_kop, ret.disposition))
        if ret.disposition == RESTOCK:
            lots.append(Lot(alloc.purchase_id, ret.id, ret.date, qty, alloc.unit_cost_kop))
