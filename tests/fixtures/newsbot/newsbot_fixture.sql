-- A small stand-in for Yugioh_NewsBot's database: only the tables and columns WhatnotAnalytics reads
-- (the owner's local research notes), plus a few it must ignore. Set names and dates are public release
-- information; tournaments are made-up "Sample" events. Tests build a temp database from this file.
CREATE TABLE sets (
    set_name   TEXT PRIMARY KEY,
    set_prefix TEXT,
    tcg_date   TEXT,
    num_cards  INTEGER,
    kind       TEXT,
    source_url TEXT,
    updated_at TEXT
);
INSERT INTO sets VALUES ('Glorious Victors', 'GLVI', '2026-12-04', 100, 'core', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Immortal Phoenix', 'IMPH', '2027-01-29', 100, 'core', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Structure Deck: HERO Force (All-Foil Edition)', 'SDHF', '2027-02-26', 50, 'deck', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Magnificent Maestros', 'MAMS', '2026-11-13', 60, 'special', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Ultimate Tournament Pack 2', 'UP02', '2026-11-04', 30, 'other', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Sample Mega Tin 2026', 'SMT6', '2026-09-18', 120, 'tin', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Sample Reprint Collection', 'SRC1', '2026-06-12', 80, 'reprint', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Sample Set With A New Kind', 'SNK1', '2026-05-01', 80, 'mystery', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Legend of Blue Eyes White Dragon', 'LOB', '2002-03-08', 126, 'core', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Sample Set Without A Date', 'SWD1', NULL, 10, 'other', NULL, '2026-12-03T14:00:01Z');
INSERT INTO sets VALUES ('Sample Set With A Bad Date', 'SBD1', 'soon', 10, 'other', NULL, '2026-12-03T14:00:01Z');

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO meta VALUES ('konami_tcg_banlist_date', '2026-10-19');
INSERT INTO meta VALUES ('konami_ocg_banlist_date', '2026-10-01');
INSERT INTO meta VALUES ('konami_tcg_banlist', '{"Forbidden": ["Sample Card"]}');

CREATE TABLE events (
    id        INTEGER PRIMARY KEY,
    name      TEXT,
    date      TEXT,
    kind      TEXT,
    region    TEXT,
    players   INTEGER,
    url       TEXT,
    source_id TEXT
);
INSERT INTO events VALUES (1, 'Sample YCS Dallas', '2026-11-07', 'YCS', 'NA', 1800, 'https://example.com/1', 's1');
INSERT INTO events VALUES (2, 'Sample YCS Bogota', '2026-11-28', 'YCS', 'LATAM', 900, 'https://example.com/2', 's2');
INSERT INTO events VALUES (3, 'Sample Regional Houston', '2026-11-14', 'WCQ Regional', 'NA', 300, 'https://example.com/3', 's3');
INSERT INTO events VALUES (4, 'Sample Regional Lyon', '2026-11-15', 'WCQ Regional', 'EU', 250, 'https://example.com/4', 's4');
INSERT INTO events VALUES (5, 'Sample Nationals', '2026-10-17', 'Nationals', 'NA', 500, 'https://example.com/5', 's5');
INSERT INTO events VALUES (6, 'Sample OCG Event', '2026-10-25', 'OCG', 'JP', 64, 'https://example.com/6', 's6');
INSERT INTO events VALUES (7, 'Sample Old Event', '2009-08-01', 'Other', NULL, 32, 'https://example.com/7', 's7');
INSERT INTO events VALUES (8, 'Sample Event Without A Date', NULL, 'Other', 'NA', 32, 'https://example.com/8', 's8');

-- tables we never read
CREATE TABLE event_decks (id INTEGER PRIMARY KEY, event_id INTEGER, player TEXT);
INSERT INTO event_decks VALUES (1, 1, 'Sample Player');
