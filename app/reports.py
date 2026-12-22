"""Management reports built on top of db/reports.sql.

Amounts are kept in kopecks inside SQL and converted to rubles at the edge
(keys ending with `_kop` become rubles without the suffix).
"""

import re
import sqlite3
from datetime import date, timedelta
from functools import cache
from typing import Any

from app import clock, db, ledger

REPORTS_SQL = db.ROOT / "db" / "reports.sql"
ALL_TIME = ("0001-01-01", "9999-12-31")

Row = dict[str, Any]

SUM_FIELDS = [
    "sold_qty",
    "returned_qty",
    "gross_revenue_kop",
    "returns_kop",
    "net_revenue_kop",
    "cogs_kop",
    "commission_kop",
    "logistics_kop",
    "ads_kop",
    "return_logistics_kop",
    "other_expenses_kop",
    "expenses_kop",
    "write_offs_kop",
    "profit_kop",
]

EXPENSE_LABELS = {
    "commission": "Комиссия",
    "logistics": "Логистика",
    "ads": "Реклама",
    "return_logistics": "Обратная логистика",
    "storage": "Хранение",
    "penalty": "Штрафы",
    "other": "Прочее",
}


@cache
def queries() -> dict[str, str]:
    text = REPORTS_SQL.read_text(encoding="utf-8")
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def _params(date_from: str, date_to: str, product_id: int | None = None, marketplace: str | None = None) -> Row:
    return {"date_from": date_from, "date_to": date_to, "product_id": product_id, "marketplace": marketplace}


def _rows(conn: sqlite3.Connection, name: str, params: Row) -> list[Row]:
    return [dict(r) for r in conn.execute(queries()[name], params)]


def to_rub(row: Row) -> Row:
    out = {}
    for key, value in row.items():
        if key.endswith("_kop"):
            out[key[:-4]] = None if value is None else value / 100
        else:
            out[key] = value
    return out


def _margin(profit_kop: int, revenue_kop: int) -> float | None:
    return round(profit_kop / revenue_kop * 100, 1) if revenue_kop else None


def _sum(rows: list[Row]) -> Row:
    total = {f: sum(r[f] for r in rows) for f in SUM_FIELDS}
    total["margin"] = _margin(total["profit_kop"], total["net_revenue_kop"])
    return total


def _group(rows: list[Row], keys: tuple[str, ...]) -> list[Row]:
    groups: dict[tuple[Any, ...], list[Row]] = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in keys), []).append(r)
    result = []
    for key, items in groups.items():
        result.append({**dict(zip(keys, key, strict=True)), **_sum(items)})
    return sorted(result, key=lambda g: g["profit_kop"], reverse=True)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


def pnl_rows(conn: sqlite3.Connection, date_from: str, date_to: str) -> list[Row]:
    return _rows(conn, "pnl", _params(date_from, date_to))


def stock(conn: sqlite3.Connection, date_to: str) -> Row:
    """Stock and its FIFO value at the end of the period, but never later than today."""
    today_iso = clock.today().isoformat()
    as_of = min(date_to, today_iso)
    as_of_date = date.fromisoformat(as_of)
    products = []
    for p in conn.execute("SELECT id, name FROM products ORDER BY name").fetchall():
        result = ledger.compute(conn, p["id"], until=as_of)
        purchase_dates = {
            r["id"]: r["purchase_date"]
            for r in conn.execute("SELECT id, purchase_date FROM purchases WHERE product_id = ?", (p["id"],))
        }
        # money is frozen since the purchase, even if the unit came back via a return
        lots = sorted(
            (
                {
                    "purchase_id": lot.purchase_id,
                    "purchase_date": purchase_dates[lot.purchase_id],
                    "arrived": lot.date,
                    "via_return": lot.via_return_id is not None,
                    "quantity": lot.quantity,
                    "unit_cost": lot.unit_cost_kop / 100,
                    "value": lot.value_kop / 100,
                    "age_days": (as_of_date - date.fromisoformat(purchase_dates[lot.purchase_id])).days,
                }
                for lot in result.remaining_lots
            ),
            key=lambda lot: lot["purchase_date"],
        )
        qty = result.stock_quantity
        products.append(
            {
                "product_id": p["id"],
                "product": p["name"],
                "quantity": qty,
                "value": result.stock_value_kop / 100,
                "avg_cost": round(result.stock_value_kop / qty / 100, 2) if qty else None,
                "oldest_purchase_date": lots[0]["purchase_date"] if lots else None,
                "max_age_days": lots[0]["age_days"] if lots else None,
                "lots": lots,
            }
        )
    products.sort(key=lambda p: p["value"], reverse=True)
    in_stock = [p for p in products if p["quantity"]]
    oldest = max(in_stock, key=lambda p: p["max_age_days"], default=None)
    return {
        "as_of": as_of,
        "is_today": as_of == today_iso,
        "quantity": sum(p["quantity"] for p in products),
        "value": round(sum(p["value"] for p in products), 2),
        "products_in_stock": len(in_stock),
        "products_total": len(products),
        "oldest": {"product": oldest["product"], "age_days": oldest["max_age_days"]} if oldest else None,
        "products": products,
    }


def previous_period(date_from: str, date_to: str) -> tuple[str, str] | None:
    """Period of the same length right before the given one (None for open-ended periods)."""
    try:
        start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    except ValueError:
        return None
    length = (end - start).days + 1
    if start.year < 2000 or end.year > 2100 or length <= 0:
        return None
    prev_end = start - timedelta(days=1)
    return (prev_end - timedelta(days=length - 1)).isoformat(), prev_end.isoformat()


def _totals(conn: sqlite3.Connection, date_from: str, date_to: str, rows: list[Row] | None = None) -> Row:
    rows = pnl_rows(conn, date_from, date_to) if rows is None else rows
    stock_data = stock(conn, date_to)
    totals = to_rub(_sum(rows))
    totals["stock_value"] = stock_data["value"]
    totals["stock_qty"] = stock_data["quantity"]
    totals["returns_loss"] = returns_report(conn, date_from, date_to)["summary"]["losses"]["total"]
    totals["has_data"] = bool(rows)
    return totals


def dashboard(
    conn: sqlite3.Connection,
    date_from: str,
    date_to: str,
    compare_from: str | None = None,
    compare_to: str | None = None,
    compare: bool = True,
) -> Row:
    rows = pnl_rows(conn, date_from, date_to)
    stock_data = stock(conn, date_to)
    totals = _totals(conn, date_from, date_to, rows)

    compare_range = (compare_from, compare_to) if compare_from and compare_to else previous_period(date_from, date_to)
    previous = None
    if compare_range and compare:
        previous = {"date_from": compare_range[0], "date_to": compare_range[1], "totals": _totals(conn, *compare_range)}

    return {
        "period": {"date_from": date_from, "date_to": date_to},
        "totals": totals,
        "previous": previous,
        "by_product": [to_rub(g) for g in _group(rows, ("product_id", "product"))],
        "by_marketplace": [to_rub(g) for g in _group(rows, ("marketplace", "marketplace_name"))],
        "rows": [to_rub({**r, "margin": _margin(r["profit_kop"], r["net_revenue_kop"])}) for r in rows],
        "stock": stock_data,
    }


# ---------------------------------------------------------------------------
# Returns report
# ---------------------------------------------------------------------------


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 1) if whole else None


def returns_report(conn: sqlite3.Connection, date_from: str, date_to: str) -> Row:
    items = _rows(conn, "returns_list", _params(date_from, date_to))
    for it in items:
        write_off = it["cost_kop"] if it["disposition"] == "write_off" else 0
        it["write_off_kop"] = write_off
        it["loss_kop"] = it["return_logistics_kop"] + it["sunk_sale_expenses_kop"] + write_off

    rows = pnl_rows(conn, date_from, date_to)

    def summarize(group_rows: list[Row], group_items: list[Row]) -> Row:
        sold = sum(r["sold_qty"] for r in group_rows)
        returned = sum(r["returned_qty"] for r in group_rows)
        gross = sum(r["gross_revenue_kop"] for r in group_rows)
        returned_kop = sum(r["returns_kop"] for r in group_rows)
        return {
            "sold_qty": sold,
            "returned_qty": returned,
            "rate_qty": _rate(returned, sold),
            "returns": returned_kop / 100,
            "rate_amount": _rate(returned_kop, gross),
            "restocked_qty": sum(i["quantity"] for i in group_items if i["disposition"] == "restock"),
            "written_off_qty": sum(i["quantity"] for i in group_items if i["disposition"] == "write_off"),
            "losses": {
                "return_logistics": sum(i["return_logistics_kop"] for i in group_items) / 100,
                "write_offs": sum(i["write_off_kop"] for i in group_items) / 100,
                "sunk_sale_expenses": sum(i["sunk_sale_expenses_kop"] for i in group_items) / 100,
                "total": sum(i["loss_kop"] for i in group_items) / 100,
            },
        }

    def by(key: str, label: str) -> list[Row]:
        result = []
        for value in sorted({r[key] for r in rows}):
            g_rows = [r for r in rows if r[key] == value]
            g_items = [i for i in items if i[key] == value]
            result.append({key: value, "name": g_rows[0][label], **summarize(g_rows, g_items)})
        return sorted(result, key=lambda g: g["losses"]["total"], reverse=True)

    return {
        "summary": summarize(rows, items),
        "by_product": by("product_id", "product"),
        "by_marketplace": by("marketplace", "marketplace_name"),
        "items": [to_rub(i) for i in items],
    }


# ---------------------------------------------------------------------------
# Lists and drill-downs
# ---------------------------------------------------------------------------


def sales_list(
    conn: sqlite3.Connection,
    date_from: str,
    date_to: str,
    product_id: int | None = None,
    marketplace: str | None = None,
) -> list[Row]:
    result = []
    for s in _rows(conn, "sales_list", _params(date_from, date_to, product_id, marketplace)):
        returned_revenue = s["returned_qty"] * s["unit_price_kop"]
        s["profit_kop"] = (
            s["revenue_kop"] - returned_revenue - s["cogs_kop"] + s["restocked_cost_kop"] - s["expenses_kop"]
        )
        result.append(to_rub(s))
    return result


def purchases_list(conn: sqlite3.Connection, date_from: str, date_to: str, product_id: int | None = None) -> list[Row]:
    return [to_rub(r) for r in _rows(conn, "purchases_list", _params(date_from, date_to, product_id))]


def sale_detail(conn: sqlite3.Connection, sale_id: int) -> Row | None:
    sale = next((r for r in sales_list(conn, ALL_TIME[0], ALL_TIME[1]) if r["id"] == sale_id), None)
    if sale is None:
        return None
    allocations = [
        to_rub(dict(r))
        for r in conn.execute(
            "SELECT pu.purchase_date, fa.via_return_id IS NOT NULL AS via_return, fa.quantity,"
            " fa.unit_cost_kop, fa.quantity * fa.unit_cost_kop AS amount_kop"
            " FROM fifo_allocations fa JOIN purchases pu ON pu.id = fa.purchase_id WHERE fa.sale_id = ? ORDER BY fa.id",
            (sale_id,),
        )
    ]
    expenses = [
        {**to_rub(dict(r)), "label": EXPENSE_LABELS.get(r["expense_type"], r["expense_type"])}
        for r in conn.execute(
            "SELECT expense_type, expense_date, amount_kop FROM expenses WHERE sale_id = ? ORDER BY id", (sale_id,)
        )
    ]
    returns = [
        to_rub(dict(r))
        for r in conn.execute(
            "SELECT r.id, r.external_id, r.return_date, r.quantity, r.disposition, r.reason,"
            " COALESCE((SELECT SUM(rc.quantity * rc.unit_cost_kop) FROM return_costs rc WHERE rc.return_id = r.id), 0)"
            " AS cost_kop FROM returns r WHERE r.sale_id = ? ORDER BY r.return_date",
            (sale_id,),
        )
    ]
    return {"sale": sale, "allocations": allocations, "expenses": expenses, "returns": returns}


METRICS = {
    "revenue": "Выручка (за вычетом возвратов)",
    "cogs": "Себестоимость продаж (FIFO)",
    "expenses": "Расходы",
    "write_offs": "Списания (брак)",
    "profit": "Прибыль",
    "returns_loss": "Потери от возвратов",
}


def breakdown(
    conn: sqlite3.Connection,
    metric: str,
    date_from: str,
    date_to: str,
    product_id: int | None = None,
    marketplace: str | None = None,
    expense_type: str | None = None,
) -> Row:
    """Operations a metric is made of. Lines sum up exactly to `total`."""
    if metric not in METRICS:
        raise KeyError(metric)
    params = _params(date_from, date_to, product_id, marketplace)

    def lines(query: str, section: str, sign: int = 1) -> list[Row]:
        out = []
        for r in _rows(conn, query, params):
            if query == "expense_ops":
                if expense_type and r["kind"] != expense_type:
                    continue
                r["label"] = f"{EXPENSE_LABELS.get(r['kind'], r['kind'])}: {r['label']}"
            r["amount_kop"] *= sign
            out.append({**to_rub(r), "section": section})
        return out

    if metric == "revenue":
        result = lines("revenue_ops", "Выручка")
        formula = "Продажи − возвраты"
    elif metric == "cogs":
        result = lines("cogs_ops", "Себестоимость")
        formula = "Σ (кол-во из партии × цена закупки партии) − сторно по возвратам"
    elif metric == "expenses":
        result = lines("expense_ops", "Расходы")
        formula = "Комиссия + логистика + реклама + обратная логистика"
    elif metric == "write_offs":
        result = lines("write_off_ops", "Списания")
        formula = "Себестоимость возвращённого брака"
    elif metric == "profit":
        result = (
            lines("revenue_ops", "Выручка")
            + lines("cogs_ops", "Себестоимость", -1)
            + lines("expense_ops", "Расходы", -1)
            + lines("write_off_ops", "Списания", -1)
        )
        formula = "Выручка − себестоимость − расходы − списания"
    else:  # returns_loss
        report = returns_report(conn, date_from, date_to)
        logistics, sunk, write_offs = [], [], []
        for it in sorted(report["items"], key=lambda i: (i["return_date"], i["id"])):
            if (product_id and it["product_id"] != product_id) or (marketplace and it["marketplace"] != marketplace):
                continue
            base = {
                "op_date": it["return_date"],
                "marketplace": it["marketplace_name"],
                "product": it["product"],
                "sale_id": it["sale_id"],
                "quantity": it["quantity"],
                "unit": None,
                "kind": it["disposition"],
            }
            sale_ref = it["sale_external_id"] or f"#{it['sale_id']}"
            logistics.append(
                {
                    **base,
                    "section": "Обратная логистика",
                    "label": f"Возврат по {sale_ref}",
                    "amount": it["return_logistics"],
                }
            )
            sunk.append(
                {
                    **base,
                    "section": "Невозвратные расходы продажи",
                    "label": f"Доля комиссии, логистики и рекламы продажи {sale_ref}",
                    "amount": it["sunk_sale_expenses"],
                }
            )
            if it["write_off"]:
                write_offs.append(
                    {**base, "section": "Списания", "label": f"Брак по {sale_ref}", "amount": it["write_off"]}
                )
        result = logistics + sunk + write_offs
        formula = "Обратная логистика + невозвратные расходы исходной продажи + брак"

    return {
        "metric": metric,
        "title": METRICS[metric],
        "formula": formula,
        # cost metrics: a positive amount is bad (shown red), income metrics: positive is good
        "polarity": "income" if metric in ("revenue", "profit") else "cost",
        "total": round(sum(line["amount"] for line in result), 2),
        "lines": result,
    }
