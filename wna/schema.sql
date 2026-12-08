-- WhatnotAnalytics database. Single source of truth for tables; applied on every connect (IF NOT EXISTS).
-- Changes must be ADDITIVE (new tables / new columns via db.py migrations), never renames.
-- Conventions: times are UTC text 'YYYY-MM-DDTHH:MM:SSZ'; days are 'YYYY-MM-DD' (local days only where the
-- column name says local_); money is whole cents (INTEGER); NULL means "no data", never 0.
-- Every data row records where it came from (source) and when it was fetched or imported.

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL            -- JSON
);

-- One row per collector run (or importer commit). Drives "last updated" and "stale since".
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    source      TEXT NOT NULL,     -- see db.SOURCES
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    ok          INTEGER,           -- 1 ok, 0 failed, NULL still running / crashed
    rows        INTEGER,           -- rows added or changed
    error       TEXT,              -- short, plain words, never a secret
    detail      TEXT               -- JSON, optional
);
CREATE INDEX IF NOT EXISTS runs_source ON runs(source, started_at);

-- ---------------------------------------------------------------- the owner's Whatnot data
CREATE TABLE IF NOT EXISTS shows (
    show_id            TEXT PRIMARY KEY,    -- Whatnot show id (API) or Livestream ID (CSV)
    title              TEXT,
    status             TEXT,                -- scheduled, live, stopped, ended, cancelled (API); NULL from CSV
    visibility         TEXT,
    scheduled_start_at TEXT,
    started_at         TEXT,                -- real start (analytics start_time); CSV: first order time (estimate)
    started_estimated  INTEGER NOT NULL DEFAULT 0,   -- 1 when started_at was inferred, not reported
    ended_at           TEXT,
    stream_minutes     INTEGER,
    peak_viewers       INTEGER,             -- max_concurrent_viewers
    total_views        INTEGER,
    distinct_viewers   INTEGER,
    impressions        INTEGER,             -- show_impression_count
    clickthrough_bps   INTEGER,             -- show_clickthrough_rate in basis points (1% = 100)
    sales_cents        INTEGER,             -- gross, as Whatnot reports it
    orders_count       INTEGER,             -- without giveaways (Whatnot's definition)
    buyers_count       INTEGER,
    first_time_buyers  INTEGER,
    returning_buyers   INTEGER,
    giveaway_orders    INTEGER,
    giveaway_spend_cents INTEGER,
    avg_order_cents    INTEGER,
    items_listed       INTEGER,             -- only from a show report CSV; NULL = unknown
    analytics_status   TEXT,                -- Whatnot calculation_status (GENERATED, ...) or NULL
    source             TEXT NOT NULL,       -- 'whatnot_api' | 'whatnot_csv'
    first_seen_at      TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS shows_started ON shows(started_at);

CREATE TABLE IF NOT EXISTS orders (
    order_id         TEXT PRIMARY KEY,
    show_id          TEXT,                  -- NULL for non-show orders
    status           TEXT,                  -- pending, pending_fulfillment, completed, cancelled, failed, ...
    transaction_type TEXT,                  -- auction, buy_it_now, giveaway, other
    subtotal_cents   INTEGER,
    shipping_cents   INTEGER,
    tax_cents        INTEGER,
    discount_cents   INTEGER,
    total_cents      INTEGER,
    created_at       TEXT,
    updated_at       TEXT,
    cancelled_at     TEXT,
    buyer_key        TEXT,                  -- salted hash of the buyer id/username, for repeat-buyer counts; never a name
    source           TEXT NOT NULL,         -- 'whatnot_api' | 'whatnot_csv'
    fetched_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_show ON orders(show_id);
CREATE INDEX IF NOT EXISTS orders_created ON orders(created_at);

CREATE TABLE IF NOT EXISTS order_items (
    order_id         TEXT NOT NULL,
    line_no          INTEGER NOT NULL,
    title            TEXT,
    quantity         INTEGER,
    unit_price_cents INTEGER,
    product_id       TEXT,
    sku              TEXT,
    source           TEXT NOT NULL,
    PRIMARY KEY (order_id, line_no)
);

-- Seller Weekly Orders Report / seller_financial_report rows: one per money event. Fees taken from the file.
CREATE TABLE IF NOT EXISTS ledger (
    ledger_id          TEXT PRIMARY KEY,    -- Ledger Transaction ID
    order_id           TEXT,
    show_id            TEXT,                -- Livestream ID
    show_title         TEXT,
    order_placed_at    TEXT,
    completed_at       TEXT,
    txn_type           TEXT,                -- order earnings, refund, tip, shipping charge, ...
    buy_format         TEXT,                -- auction, buy it now, giveaway
    sale_type          TEXT,
    title              TEXT,
    category           TEXT,
    quantity           INTEGER,
    original_price_cents INTEGER,
    post_coupon_cents  INTEGER,
    buyer_paid_cents   INTEGER,
    shipping_fee_cents INTEGER,
    commission_cents   INTEGER,
    processing_cents   INTEGER,
    fee_tax_cents      INTEGER,
    net_cents          INTEGER,             -- Transaction Amount
    buyer_state        TEXT,
    import_id          INTEGER,
    source             TEXT NOT NULL DEFAULT 'whatnot_csv'
);
CREATE INDEX IF NOT EXISTS ledger_show ON ledger(show_id);
CREATE INDEX IF NOT EXISTS ledger_order ON ledger(order_id);

-- Per-day account numbers (analytics_overview_report).
CREATE TABLE IF NOT EXISTS account_days (
    local_day          TEXT PRIMARY KEY,    -- as Whatnot reports it (Pacific per the help center)
    sales_cents        INTEGER,
    orders_count       INTEGER,
    buyers_count       INTEGER,
    follows_count      INTEGER,
    shows_count        INTEGER,
    stream_minutes     INTEGER,
    viewers_per_hour   REAL,
    avg_watch_seconds  REAL,
    source             TEXT NOT NULL,
    fetched_at         TEXT NOT NULL
);

-- Every imported file (dry-run previews are NOT stored here; only commits).
CREATE TABLE IF NOT EXISTS imports (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,          -- whatnot_weekly, whatnot_show_report, whatnot_livestreams_report, google_trends
    file_name   TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    rows_new    INTEGER NOT NULL,
    rows_dup    INTEGER NOT NULL,
    rows_bad    INTEGER NOT NULL,
    raw_path    TEXT                    -- Google Trends files only: copy kept under data/raw/imports/.
                                        -- Always NULL for Whatnot files (they hold buyer names): sha256 only.
);

-- ---------------------------------------------------------------- market: TCGCSV (TCGplayer prices)
CREATE TABLE IF NOT EXISTS tcg_groups (
    group_id     INTEGER PRIMARY KEY,
    category_id  INTEGER NOT NULL,      -- 2 Yu-Gi-Oh, 3 Pokemon, 68 One Piece
    name         TEXT,
    abbreviation TEXT,
    published_on TEXT,                  -- YYYY-MM-DD
    fetched_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tcg_products (
    product_id   INTEGER PRIMARY KEY,
    category_id  INTEGER NOT NULL,
    group_id     INTEGER,
    name         TEXT,
    kind         TEXT NOT NULL,         -- box, case, pack, bundle, tin, deck, collection, single, other
    is_sealed    INTEGER NOT NULL,
    rarity       TEXT,                  -- singles only
    fetched_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tcg_products_cat ON tcg_products(category_id, kind);

-- One row per product, printing type (sub_type: Normal, 1st Edition, Holofoil, ...) and day.
CREATE TABLE IF NOT EXISTS tcg_prices (
    product_id   INTEGER NOT NULL,
    sub_type     TEXT NOT NULL DEFAULT '',
    day          TEXT NOT NULL,         -- the TCGCSV snapshot day (UTC date)
    market_cents INTEGER,
    low_cents    INTEGER,
    mid_cents    INTEGER,
    source       TEXT NOT NULL,         -- 'tcgcsv_daily' | 'tcgcsv_archive'
    PRIMARY KEY (product_id, sub_type, day)
);
CREATE INDEX IF NOT EXISTS tcg_prices_day ON tcg_prices(day);

-- ---------------------------------------------------------------- Google Trends (owner's CSV downloads)
-- Each download is scaled to its own peak, so values are only comparable inside one import.
CREATE TABLE IF NOT EXISTS trends (
    import_id    INTEGER NOT NULL,
    term         TEXT NOT NULL,         -- as in the file header, e.g. 'Yu-Gi-Oh! Trading Card Game'
    game         TEXT,                  -- yugioh, pokemon, onepiece, sports, whatnot, other (mapped)
    period_start TEXT NOT NULL,         -- YYYY-MM-DD (week, month or day start)
    period       TEXT NOT NULL,         -- day, week, month
    value        REAL,                  -- 0-100; '<1' stored as 0.5 with below_one=1
    below_one    INTEGER NOT NULL DEFAULT 0,
    region       TEXT,
    PRIMARY KEY (import_id, term, period_start)
);

-- ---------------------------------------------------------------- all sellers together (published by Weftify)
-- One row per snapshot period and game. Totals Weftify observed, not a full count. Never published by us.
CREATE TABLE IF NOT EXISTS market_snapshots (
    source       TEXT NOT NULL,         -- 'weftify'
    start_day    TEXT NOT NULL,         -- first and last day the snapshot covers (days in time_zone)
    end_day      TEXT NOT NULL,
    game         TEXT NOT NULL,         -- yugioh, pokemon, onepiece, magic, dragonball, lorcana
    days         INTEGER NOT NULL,
    time_zone    TEXT NOT NULL,
    paid_units   INTEGER NOT NULL,
    sales_cents  INTEGER NOT NULL,
    sellers      INTEGER NOT NULL,      -- sellers with at least one paid sale
    sale_days    INTEGER NOT NULL,
    generated_at TEXT NOT NULL,         -- when Weftify made it
    fetched_at   TEXT NOT NULL,
    PRIMARY KEY (source, start_day, end_day, game)
);
CREATE TABLE IF NOT EXISTS market_cells (
    source       TEXT NOT NULL,
    start_day    TEXT NOT NULL,
    end_day      TEXT NOT NULL,
    game         TEXT NOT NULL,
    weekday      INTEGER NOT NULL,      -- 0 = Monday, in the snapshot's time_zone
    hour         INTEGER NOT NULL,
    occurrences  INTEGER NOT NULL,      -- how many of that weekday the snapshot holds
    paid_units   INTEGER NOT NULL,      -- sums over all occurrences
    sales_cents  INTEGER NOT NULL,
    sellers      INTEGER NOT NULL,      -- different sellers with a sale in this slot
    sale_dates   INTEGER NOT NULL,      -- on how many of the occurrences something sold
    live_sellers_sum INTEGER NOT NULL,  -- estimated live sellers, added up over the occurrences
    PRIMARY KEY (source, start_day, end_day, game, weekday, hour)
);

-- ---------------------------------------------------------------- interest per month (Wikipedia readers)
CREATE TABLE IF NOT EXISTS interest_months (
    source     TEXT NOT NULL,           -- 'wikipedia'
    game       TEXT NOT NULL,           -- yugioh, pokemon, onepiece, magic
    month      TEXT NOT NULL,           -- 'YYYY-MM', finished months only
    value      INTEGER NOT NULL,        -- page views by people
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, game, month)
);

-- ---------------------------------------------------------------- calendar
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,          -- release, banlist, ycs, regional, tournament, holiday, shopping, payday,
                                        -- tax_season, social_security, promo, other
    title       TEXT NOT NULL,
    start_date  TEXT NOT NULL,          -- local YYYY-MM-DD
    end_date    TEXT,                   -- inclusive; NULL = one day
    game        TEXT NOT NULL DEFAULT 'all',   -- yugioh, pokemon, onepiece, sports, all
    weight      REAL,                   -- optional importance 0-1 (release of a core set = 1)
    source      TEXT NOT NULL,          -- newsbot, ygoprodeck, tcgcsv, rules, owner
    source_ref  TEXT,
    created_by  TEXT NOT NULL DEFAULT 'auto',  -- auto | owner
    updated_at  TEXT NOT NULL,
    UNIQUE (kind, title, start_date, source)
);
CREATE INDEX IF NOT EXISTS events_date ON events(start_date);

-- ---------------------------------------------------------------- the owner's hand notes on the category
CREATE TABLE IF NOT EXISTS category_notes (
    id           INTEGER PRIMARY KEY,
    noted_at     TEXT NOT NULL,         -- when the owner looked (UTC)
    game         TEXT NOT NULL DEFAULT 'yugioh',   -- yugioh, pokemon, onepiece, sports
    live_shows   INTEGER,               -- shows live in the category; NULL = not counted
    top_viewers  INTEGER,               -- biggest viewer count seen
    note         TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notes_time ON category_notes(noted_at);
