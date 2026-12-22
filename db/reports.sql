-- Reporting queries. Each block starts with "-- name: <query_name>" and is loaded by app/reports.py.
-- Parameters: :date_from, :date_to (YYYY-MM-DD, inclusive), :product_id, :marketplace (NULL = all).
-- Amounts are in kopecks.
--
-- Period attribution:
--   sales revenue and FIFO cost  -> sale date
--   returns (revenue and cost reversal, write-offs) -> return date
--   expenses -> expense date


-- name: pnl
-- Profit & loss by product x marketplace. The main management report:
-- dashboard totals, "by product" and "by marketplace" views are aggregated from these rows.
WITH
sales_agg AS (
    SELECT s.product_id, s.marketplace_id,
           SUM(s.quantity)                     AS sold_qty,
           SUM(s.quantity * s.unit_price_kop)  AS gross_revenue_kop
    FROM sales s
    WHERE s.sale_date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace_id
),
cogs_agg AS (
    SELECT s.product_id, s.marketplace_id,
           SUM(fa.quantity * fa.unit_cost_kop) AS cogs_kop
    FROM fifo_allocations fa
    JOIN sales s ON s.id = fa.sale_id
    WHERE s.sale_date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace_id
),
returns_agg AS (
    SELECT s.product_id, s.marketplace_id,
           SUM(r.quantity)                     AS returned_qty,
           SUM(r.quantity * s.unit_price_kop)  AS returns_kop
    FROM returns r
    JOIN sales s ON s.id = r.sale_id
    WHERE r.return_date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace_id
),
return_costs_agg AS (
    SELECT s.product_id, s.marketplace_id,
           SUM(rc.quantity * rc.unit_cost_kop) AS cogs_reversed_kop,
           SUM(CASE WHEN r.disposition = 'write_off' THEN rc.quantity * rc.unit_cost_kop ELSE 0 END) AS write_offs_kop
    FROM return_costs rc
    JOIN returns r ON r.id = rc.return_id
    JOIN sales s ON s.id = r.sale_id
    WHERE r.return_date BETWEEN :date_from AND :date_to
    GROUP BY s.product_id, s.marketplace_id
),
expenses_agg AS (
    SELECT e.product_id, e.marketplace_id,
           SUM(CASE WHEN e.expense_type = 'commission'       THEN e.amount_kop ELSE 0 END) AS commission_kop,
           SUM(CASE WHEN e.expense_type = 'logistics'        THEN e.amount_kop ELSE 0 END) AS logistics_kop,
           SUM(CASE WHEN e.expense_type = 'ads'              THEN e.amount_kop ELSE 0 END) AS ads_kop,
           SUM(CASE WHEN e.expense_type = 'return_logistics' THEN e.amount_kop ELSE 0 END) AS return_logistics_kop,
           SUM(CASE WHEN e.expense_type NOT IN ('commission', 'logistics', 'ads', 'return_logistics')
                    THEN e.amount_kop ELSE 0 END)                                        AS other_expenses_kop,
           SUM(e.amount_kop)                                                             AS expenses_kop
    FROM expenses e
    WHERE e.expense_date BETWEEN :date_from AND :date_to
    GROUP BY e.product_id, e.marketplace_id
),
keys AS (
    SELECT product_id, marketplace_id FROM sales_agg
    UNION SELECT product_id, marketplace_id FROM returns_agg
    UNION SELECT product_id, marketplace_id FROM expenses_agg
)
SELECT
    p.id                                                AS product_id,
    p.name                                              AS product,
    m.code                                              AS marketplace,
    m.name                                              AS marketplace_name,
    COALESCE(sa.sold_qty, 0)                            AS sold_qty,
    COALESCE(ra.returned_qty, 0)                        AS returned_qty,
    COALESCE(sa.gross_revenue_kop, 0)                   AS gross_revenue_kop,
    COALESCE(ra.returns_kop, 0)                         AS returns_kop,
    COALESCE(sa.gross_revenue_kop, 0) - COALESCE(ra.returns_kop, 0)            AS net_revenue_kop,
    COALESCE(ca.cogs_kop, 0) - COALESCE(rca.cogs_reversed_kop, 0)              AS cogs_kop,
    COALESCE(ea.commission_kop, 0)                      AS commission_kop,
    COALESCE(ea.logistics_kop, 0)                       AS logistics_kop,
    COALESCE(ea.ads_kop, 0)                             AS ads_kop,
    COALESCE(ea.return_logistics_kop, 0)                AS return_logistics_kop,
    COALESCE(ea.other_expenses_kop, 0)                  AS other_expenses_kop,
    COALESCE(ea.expenses_kop, 0)                        AS expenses_kop,
    COALESCE(rca.write_offs_kop, 0)                     AS write_offs_kop,
    COALESCE(sa.gross_revenue_kop, 0) - COALESCE(ra.returns_kop, 0)
      - (COALESCE(ca.cogs_kop, 0) - COALESCE(rca.cogs_reversed_kop, 0))
      - COALESCE(ea.expenses_kop, 0)
      - COALESCE(rca.write_offs_kop, 0)                 AS profit_kop
FROM keys k
JOIN products p     ON p.id = k.product_id
JOIN marketplaces m ON m.id = k.marketplace_id
LEFT JOIN sales_agg sa         ON sa.product_id = k.product_id  AND sa.marketplace_id = k.marketplace_id
LEFT JOIN cogs_agg ca          ON ca.product_id = k.product_id  AND ca.marketplace_id = k.marketplace_id
LEFT JOIN returns_agg ra       ON ra.product_id = k.product_id  AND ra.marketplace_id = k.marketplace_id
LEFT JOIN return_costs_agg rca ON rca.product_id = k.product_id AND rca.marketplace_id = k.marketplace_id
LEFT JOIN expenses_agg ea      ON ea.product_id = k.product_id  AND ea.marketplace_id = k.marketplace_id
ORDER BY p.name, m.code;


-- name: sales_list
SELECT s.id, s.external_id, s.sale_date, s.source,
       m.code AS marketplace, m.name AS marketplace_name, p.id AS product_id, p.name AS product,
       s.quantity, s.unit_price_kop, s.quantity * s.unit_price_kop AS revenue_kop,
       COALESCE((SELECT SUM(fa.quantity * fa.unit_cost_kop) FROM fifo_allocations fa WHERE fa.sale_id = s.id), 0) AS cogs_kop,
       COALESCE((SELECT SUM(e.amount_kop) FROM expenses e WHERE e.sale_id = s.id), 0) AS expenses_kop,
       COALESCE((SELECT SUM(r.quantity) FROM returns r WHERE r.sale_id = s.id), 0) AS returned_qty,
       COALESCE((SELECT SUM(rc.quantity * rc.unit_cost_kop) FROM return_costs rc JOIN returns r ON r.id = rc.return_id
                 WHERE r.sale_id = s.id AND r.disposition = 'restock'), 0) AS restocked_cost_kop
FROM sales s
JOIN marketplaces m ON m.id = s.marketplace_id
JOIN products p ON p.id = s.product_id
WHERE s.sale_date BETWEEN :date_from AND :date_to
  AND (:product_id IS NULL OR p.id = :product_id)
  AND (:marketplace IS NULL OR m.code = :marketplace)
ORDER BY s.sale_date DESC, s.id DESC;


-- name: purchases_list
-- What happened to each lot: quantity = net sold + written off + remaining.
-- Shipped counts every shipment (a restocked unit sold again counts twice), restocked units come back to the lot.
WITH lot_moves AS (
    SELECT pu.id,
           COALESCE((SELECT SUM(fa.quantity) FROM fifo_allocations fa WHERE fa.purchase_id = pu.id), 0) AS shipped_qty,
           COALESCE((SELECT SUM(rc.quantity) FROM return_costs rc JOIN returns r ON r.id = rc.return_id
                     WHERE rc.purchase_id = pu.id AND r.disposition = 'restock'), 0) AS restocked_qty,
           COALESCE((SELECT SUM(rc.quantity) FROM return_costs rc JOIN returns r ON r.id = rc.return_id
                     WHERE rc.purchase_id = pu.id AND r.disposition = 'write_off'), 0) AS written_off_qty
    FROM purchases pu
)
SELECT pu.id, pu.purchase_date, pu.source, p.id AS product_id, p.name AS product,
       pu.quantity, pu.unit_cost_kop, pu.quantity * pu.unit_cost_kop AS amount_kop,
       lm.shipped_qty - lm.restocked_qty - lm.written_off_qty AS sold_qty,
       lm.restocked_qty,
       lm.written_off_qty,
       pu.quantity - lm.shipped_qty + lm.restocked_qty AS remaining_qty,
       (pu.quantity - lm.shipped_qty + lm.restocked_qty) * pu.unit_cost_kop AS remaining_kop
FROM purchases pu
JOIN lot_moves lm ON lm.id = pu.id
JOIN products p ON p.id = pu.product_id
WHERE pu.purchase_date BETWEEN :date_from AND :date_to
  AND (:product_id IS NULL OR p.id = :product_id)
ORDER BY pu.purchase_date DESC, pu.id DESC;


-- name: returns_list
SELECT r.id, r.external_id, r.return_date, r.quantity, r.disposition, r.reason,
       m.code AS marketplace, m.name AS marketplace_name, p.id AS product_id, p.name AS product,
       s.id AS sale_id, s.external_id AS sale_external_id, s.sale_date, s.quantity AS sale_quantity,
       r.quantity * s.unit_price_kop AS revenue_reversed_kop,
       COALESCE((SELECT SUM(rc.quantity * rc.unit_cost_kop) FROM return_costs rc WHERE rc.return_id = r.id), 0) AS cost_kop,
       COALESCE((SELECT SUM(e.amount_kop) FROM expenses e WHERE e.return_id = r.id), 0) AS return_logistics_kop,
       -- sale expenses (commission, logistics, ads) attributable to returned units: spent and not recovered
       CAST(ROUND(COALESCE((SELECT SUM(e.amount_kop) FROM expenses e WHERE e.sale_id = s.id AND e.return_id IS NULL), 0)
                  * 1.0 * r.quantity / s.quantity) AS INTEGER) AS sunk_sale_expenses_kop
FROM returns r
JOIN sales s ON s.id = r.sale_id
JOIN products p ON p.id = s.product_id
JOIN marketplaces m ON m.id = r.marketplace_id
WHERE r.return_date BETWEEN :date_from AND :date_to
  AND (:product_id IS NULL OR p.id = :product_id)
  AND (:marketplace IS NULL OR m.code = :marketplace)
ORDER BY r.return_date DESC, r.id DESC;


-- name: revenue_ops
-- Drill-down: operations that make up net revenue.
SELECT * FROM (
    SELECT 'sale' AS kind, s.id AS sale_id, s.sale_date AS op_date, m.name AS marketplace, p.name AS product,
           'Продажа ' || COALESCE(s.external_id, '#' || s.id) AS label,
           s.quantity, s.unit_price_kop AS unit_kop, s.quantity * s.unit_price_kop AS amount_kop
    FROM sales s JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.id = s.marketplace_id
    WHERE s.sale_date BETWEEN :date_from AND :date_to
      AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
    UNION ALL
    SELECT 'return', s.id, r.return_date, m.name, p.name,
           'Возврат по продаже ' || COALESCE(s.external_id, '#' || s.id),
           r.quantity, s.unit_price_kop, -r.quantity * s.unit_price_kop
    FROM returns r JOIN sales s ON s.id = r.sale_id
    JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.id = s.marketplace_id
    WHERE r.return_date BETWEEN :date_from AND :date_to
      AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
) ORDER BY op_date, kind DESC;


-- name: cogs_ops
-- Drill-down: FIFO lots consumed by sales minus cost reversed by returns.
SELECT * FROM (
    SELECT 'sale' AS kind, s.id AS sale_id, s.sale_date AS op_date, m.name AS marketplace, p.name AS product,
           'Продажа ' || COALESCE(s.external_id, '#' || s.id) || ' ← партия от ' || strftime('%d.%m.%Y', pu.purchase_date)
             || CASE WHEN fa.via_return_id IS NOT NULL THEN ' (вернулась с возвратом)' ELSE '' END AS label,
           fa.quantity, fa.unit_cost_kop AS unit_kop, fa.quantity * fa.unit_cost_kop AS amount_kop
    FROM fifo_allocations fa
    JOIN sales s ON s.id = fa.sale_id JOIN purchases pu ON pu.id = fa.purchase_id
    JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.id = s.marketplace_id
    WHERE s.sale_date BETWEEN :date_from AND :date_to
      AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
    UNION ALL
    SELECT 'return', s.id, r.return_date, m.name, p.name,
           'Сторно: возврат по продаже ' || COALESCE(s.external_id, '#' || s.id) || ', партия от ' || strftime('%d.%m.%Y', pu.purchase_date),
           rc.quantity, rc.unit_cost_kop, -rc.quantity * rc.unit_cost_kop
    FROM return_costs rc
    JOIN returns r ON r.id = rc.return_id JOIN sales s ON s.id = r.sale_id JOIN purchases pu ON pu.id = rc.purchase_id
    JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.id = s.marketplace_id
    WHERE r.return_date BETWEEN :date_from AND :date_to
      AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
) ORDER BY op_date, kind DESC;


-- name: expense_ops
SELECT e.expense_type AS kind, e.sale_id, e.expense_date AS op_date, m.name AS marketplace,
       COALESCE(p.name, '—') AS product,
       CASE WHEN e.sale_id IS NOT NULL THEN 'Продажа ' || COALESCE(s.external_id, '#' || s.id) ELSE 'Без привязки к продаже' END AS label,
       NULL AS quantity, NULL AS unit_kop, e.amount_kop
FROM expenses e
JOIN marketplaces m ON m.id = e.marketplace_id
LEFT JOIN products p ON p.id = e.product_id
LEFT JOIN sales s ON s.id = e.sale_id
WHERE e.expense_date BETWEEN :date_from AND :date_to
  AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
ORDER BY e.expense_date, e.id;


-- name: write_off_ops
SELECT 'write_off' AS kind, s.id AS sale_id, r.return_date AS op_date, m.name AS marketplace, p.name AS product,
       'Брак: возврат по продаже ' || COALESCE(s.external_id, '#' || s.id) || ', партия от ' || strftime('%d.%m.%Y', pu.purchase_date)
         || COALESCE(' (' || r.reason || ')', '') AS label,
       rc.quantity, rc.unit_cost_kop AS unit_kop, rc.quantity * rc.unit_cost_kop AS amount_kop
FROM return_costs rc
JOIN returns r ON r.id = rc.return_id JOIN sales s ON s.id = r.sale_id JOIN purchases pu ON pu.id = rc.purchase_id
JOIN products p ON p.id = s.product_id JOIN marketplaces m ON m.id = s.marketplace_id
WHERE r.disposition = 'write_off' AND r.return_date BETWEEN :date_from AND :date_to
  AND (:product_id IS NULL OR p.id = :product_id) AND (:marketplace IS NULL OR m.code = :marketplace)
ORDER BY r.return_date;
