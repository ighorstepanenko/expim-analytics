-- EXPIM: core schema (SQLite dialect; maps 1:1 to PostgreSQL).
-- Money is stored as INTEGER kopecks to avoid floating-point errors.
-- Dates are ISO-8601 strings (YYYY-MM-DD).

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- Reference data (core)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS marketplaces (
    id    INTEGER PRIMARY KEY,
    code  TEXT NOT NULL UNIQUE,          -- 'ozon', 'wb'
    name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id    INTEGER PRIMARY KEY,
    sku   TEXT NOT NULL UNIQUE,          -- internal SKU, the single source of truth
    name  TEXT NOT NULL
);

-- One internal product may have different identifiers on each marketplace
-- (Ozon offer_id / sku, WB nmID). Integrations resolve products only via this table.
CREATE TABLE IF NOT EXISTS product_listings (
    id              INTEGER PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES products(id),
    marketplace_id  INTEGER NOT NULL REFERENCES marketplaces(id),
    external_sku    TEXT NOT NULL,
    UNIQUE (marketplace_id, external_sku)
);

-- ---------------------------------------------------------------------------
-- Facts (business operations). Never derived, only inserted/updated by sources.
-- ---------------------------------------------------------------------------

-- Each purchase is a FIFO lot.
CREATE TABLE IF NOT EXISTS purchases (
    id             INTEGER PRIMARY KEY,
    product_id     INTEGER NOT NULL REFERENCES products(id),
    purchase_date  TEXT NOT NULL,
    quantity       INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kop  INTEGER NOT NULL CHECK (unit_cost_kop >= 0),
    source         TEXT NOT NULL DEFAULT 'manual',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sales (
    id              INTEGER PRIMARY KEY,
    marketplace_id  INTEGER NOT NULL REFERENCES marketplaces(id),
    product_id      INTEGER NOT NULL REFERENCES products(id),
    external_id     TEXT,                -- posting_number (Ozon) / srid (WB); NULL for manual
    sale_date       TEXT NOT NULL,
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_kop  INTEGER NOT NULL CHECK (unit_price_kop >= 0),
    source          TEXT NOT NULL DEFAULT 'manual',   -- manual | api
    payload_hash    TEXT,                -- hash of normalized data: detects retroactive changes
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (marketplace_id, external_id) -- idempotent re-import
);

CREATE TABLE IF NOT EXISTS returns (
    id              INTEGER PRIMARY KEY,
    sale_id         INTEGER NOT NULL REFERENCES sales(id),
    marketplace_id  INTEGER NOT NULL REFERENCES marketplaces(id),
    external_id     TEXT,
    return_date     TEXT NOT NULL,
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    disposition     TEXT NOT NULL CHECK (disposition IN ('restock', 'write_off')),
    reason          TEXT,
    source          TEXT NOT NULL DEFAULT 'api',
    payload_hash    TEXT,
    UNIQUE (marketplace_id, external_id)
);

CREATE TABLE IF NOT EXISTS expenses (
    id              INTEGER PRIMARY KEY,
    marketplace_id  INTEGER NOT NULL REFERENCES marketplaces(id),
    product_id      INTEGER REFERENCES products(id),      -- NULL = not attributable to a product
    sale_id         INTEGER REFERENCES sales(id),         -- NULL = not tied to a specific sale
    return_id       INTEGER REFERENCES returns(id),
    expense_date    TEXT NOT NULL,
    expense_type    TEXT NOT NULL CHECK (expense_type IN
                    ('commission', 'logistics', 'ads', 'return_logistics', 'storage', 'penalty', 'other')),
    amount_kop      INTEGER NOT NULL,
    external_id     TEXT,
    source          TEXT NOT NULL DEFAULT 'manual',
    UNIQUE (marketplace_id, external_id)
);

-- ---------------------------------------------------------------------------
-- Derived data. Fully rebuilt per product by the FIFO ledger (app/ledger.py).
-- ---------------------------------------------------------------------------

-- Which lot (purchase or restocked return) was consumed by which sale, at which cost.
CREATE TABLE IF NOT EXISTS fifo_allocations (
    id                  INTEGER PRIMARY KEY,
    product_id          INTEGER NOT NULL REFERENCES products(id),
    sale_id             INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    purchase_id         INTEGER NOT NULL REFERENCES purchases(id),  -- original purchase lot
    via_return_id       INTEGER REFERENCES returns(id),             -- set if unit came back via a return
    quantity            INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kop       INTEGER NOT NULL
);

-- Cost of goods reversed by a return (restocked or written off).
CREATE TABLE IF NOT EXISTS return_costs (
    id              INTEGER PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES products(id),
    return_id       INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
    purchase_id     INTEGER NOT NULL REFERENCES purchases(id),
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kop   INTEGER NOT NULL
);

-- ---------------------------------------------------------------------------
-- Integration layer: raw API responses for audit, replay and idempotency.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS import_batches (
    id              INTEGER PRIMARY KEY,
    marketplace_id  INTEGER NOT NULL REFERENCES marketplaces(id),
    started_at      TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at     TEXT,
    status          TEXT NOT NULL DEFAULT 'running',   -- running | success | failed
    stats_json      TEXT
);

CREATE TABLE IF NOT EXISTS raw_events (
    id              INTEGER PRIMARY KEY,
    batch_id        INTEGER NOT NULL REFERENCES import_batches(id),
    entity          TEXT NOT NULL,       -- sale | return
    external_id     TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    payload_hash    TEXT NOT NULL,
    received_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------------
-- Indexes for reporting by period
-- ---------------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS ix_purchases_product_date ON purchases (product_id, purchase_date);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales (sale_date);
CREATE INDEX IF NOT EXISTS ix_sales_product_date ON sales (product_id, sale_date);
CREATE INDEX IF NOT EXISTS ix_returns_date ON returns (return_date);
CREATE INDEX IF NOT EXISTS ix_returns_sale ON returns (sale_id);
CREATE INDEX IF NOT EXISTS ix_expenses_date ON expenses (expense_date);
CREATE INDEX IF NOT EXISTS ix_expenses_sale ON expenses (sale_id);
CREATE INDEX IF NOT EXISTS ix_fifo_sale ON fifo_allocations (sale_id);
CREATE INDEX IF NOT EXISTS ix_fifo_product ON fifo_allocations (product_id);
CREATE INDEX IF NOT EXISTS ix_return_costs_return ON return_costs (return_id);
