"""Unit tests for the pure FIFO engine (Товар А from the assignment)."""

import pytest

from app.domain.fifo import (
    InsufficientStockError,
    Purchase,
    Return,
    ReturnExceedsSaleError,
    Sale,
    run_fifo,
)

LOTS_A = [
    Purchase(id=1, date="2026-12-01", quantity=1, unit_cost_kop=800_00),
    Purchase(id=2, date="2026-12-03", quantity=3, unit_cost_kop=1000_00),
]


def cost_by_sale(result) -> dict[int, int]:
    costs: dict[int, int] = {}
    for a in result.allocations:
        costs[a.sale_id] = costs.get(a.sale_id, 0) + a.quantity * a.unit_cost_kop
    return costs


def test_fifo_consumes_oldest_lots_first():
    sales = [Sale(10, "2026-12-05", 2), Sale(11, "2026-12-06", 1)]

    result = run_fifo(LOTS_A, sales, [])

    assert cost_by_sale(result) == {10: 800_00 + 1000_00, 11: 1000_00}
    assert result.stock_quantity == 1
    assert result.stock_value_kop == 1000_00


def test_backdated_sale_takes_older_lot_and_reallocates_later_sales():
    sales = [Sale(10, "2026-12-05", 2), Sale(11, "2026-12-06", 1)]
    backdated = Sale(12, "2026-12-02", 1)  # added later, but happened before the others

    result = run_fifo(LOTS_A, [*sales, backdated], [])

    assert cost_by_sale(result) == {12: 800_00, 10: 2000_00, 11: 1000_00}
    assert result.stock_quantity == 0


def test_sale_exceeding_stock_is_rejected():
    with pytest.raises(InsufficientStockError):
        run_fifo(LOTS_A, [Sale(10, "2026-12-05", 5)], [])

    # stock exists in total, but not yet on the sale date
    with pytest.raises(InsufficientStockError):
        run_fifo(LOTS_A, [Sale(10, "2026-12-02", 2)], [])


def test_restocked_return_reverses_last_lot_and_is_sold_again_at_original_cost():
    sales = [Sale(10, "2026-12-05", 2), Sale(11, "2026-12-08", 3)]
    returns = [Return(20, sale_id=10, date="2026-12-07", quantity=1, disposition="restock")]

    result = run_fifo(LOTS_A, sales, returns)

    # 1000 (lot 2) is reversed: the unit consumed last comes back first
    assert [(c.purchase_id, c.quantity, c.unit_cost_kop) for c in result.return_costs] == [(2, 1, 1000_00)]
    # sale 11: remaining 2 units of lot 2 + returned unit (arrived 07.12) = 3 * 1000
    assert cost_by_sale(result)[11] == 3000_00
    assert any(a.via_return_id == 20 for a in result.allocations)
    assert result.stock_quantity == 0


def test_written_off_return_does_not_come_back_to_stock():
    sales = [Sale(10, "2026-12-05", 2)]
    returns = [Return(20, sale_id=10, date="2026-12-07", quantity=1, disposition="write_off")]

    result = run_fifo(LOTS_A, sales, returns)

    assert [(c.quantity, c.unit_cost_kop, c.disposition) for c in result.return_costs] == [(1, 1000_00, "write_off")]
    assert result.stock_quantity == 2  # only what was never sold


def test_return_exceeding_sold_quantity_is_rejected():
    sales = [Sale(10, "2026-12-05", 2)]
    returns = [
        Return(20, 10, "2026-12-07", 1, "restock"),
        Return(21, 10, "2026-12-08", 2, "restock"),  # only 1 unit left to return
    ]
    with pytest.raises(ReturnExceedsSaleError):
        run_fifo(LOTS_A, sales, returns)
