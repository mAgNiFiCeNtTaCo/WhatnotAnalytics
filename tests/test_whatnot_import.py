"""Tests for the import registry and the Whatnot CSV importer. Hand-made files only."""
import hashlib
import unittest

from test_whatnot_support import DataCase, NOW, fixture

from wna import importers, paths
from wna.importers import whatnot_csv

RESULT_KEYS = {"kind", "kind_label", "rows_total", "rows_new", "rows_dup", "rows_bad", "problems", "sample",
               "date_from", "date_to", "message"}


class ImportCase(DataCase):
    def ledger(self, lid):
        return self.conn.execute("SELECT * FROM ledger WHERE ledger_id=?", (lid,)).fetchone()

    def show(self, sid):
        return self.conn.execute("SELECT * FROM shows WHERE show_id=?", (sid,)).fetchone()

    def counts(self, res):
        return (res["rows_total"], res["rows_new"], res["rows_dup"], res["rows_bad"])


class DetectTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(importers.detect("a.csv", fixture("weekly_title_case.csv")), "whatnot_weekly")
        self.assertEqual(importers.detect("a.csv", fixture("weekly_capitals.csv")), "whatnot_weekly")
        self.assertEqual(importers.detect("a.csv", fixture("show_report.csv")), "whatnot_show_report")
        self.assertEqual(importers.detect("a.csv", fixture("livestreams_report.csv")),
                         "whatnot_livestreams_report")

    def test_the_file_name_does_not_matter(self):
        self.assertEqual(importers.detect("holiday-photos.txt", fixture("weekly_title_case.csv")),
                         "whatnot_weekly")
        self.assertIsNone(importers.detect("Seller Weekly Orders Report.csv", fixture("unknown.csv")))

    def test_not_ours(self):
        for data in (fixture("unknown.csv"), fixture("purchase_history.csv"), b"", b"   \r\n", b"\x00\x01\x02",
                     b"just one line of words", b"%PDF-1.7 not a csv at all"):
            self.assertIsNone(importers.detect("x.csv", data))

    def test_the_api_financial_report_headers_are_read_as_weekly(self):
        data = (b"transaction_completed_at_utc,order_placed_at_utc,seller_id,transaction_type,order_id,"
                b"listing_title,buy_format,quantity_sold,livestream_id,livestream_title,buyer_name,buyer_state,"
                b"transaction_currency,transaction_amount,post_coupon_price,seller_shipping_charge,commission_fee,"
                b"commission_tax,processing_fee,processing_fee_tax,ledger_transaction_id\n"
                b"2026-11-24 19:20:45,2026-11-21 02:15:45,1,ORDER_EARNINGS,900301,Sample Box Break Spot 9,AUCTION,"
                b"1,show-ggg-777,Sample Report Show,Sample Buyer,TX,USD,21.61,25.00,0.00,2.00,0.11,1.20,0.08,"
                b"led-0301\n")
        self.assertEqual(whatnot_csv.detect("r.csv", data), "whatnot_weekly")


class WeeklyTests(ImportCase):
    def test_preview_writes_nothing(self):
        data = fixture("weekly_title_case.csv")
        res = importers.preview(self.conn, "weekly.csv", data)
        self.assertTrue(RESULT_KEYS <= set(res))
        self.assertNotIn("import_id", res)
        self.assertEqual((res["kind"], res["kind_label"]), ("whatnot_weekly", "Whatnot weekly orders report"))
        self.assertEqual(self.counts(res), (8, 8, 0, 0))
        self.assertEqual(res["problems"], [])
        self.assertEqual(len(res["sample"]), 8)
        self.assertEqual((res["date_from"], res["date_to"]), ("2026-11-13", "2026-11-15"))   # Central time days
        self.assertEqual((res["shows_found"], res["shows_new"], res["refund_rows"]), (2, 2, 1))
        for table in ("ledger", "shows", "imports", "runs", "orders"):
            self.assertEqual(self.count(table), 0, table)
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [])

    def test_commit_good_file(self):
        data = fixture("weekly_title_case.csv")
        res = whatnot_csv.commit(self.conn, "C:\\Downloads\\weekly.csv", data, now=NOW)
        self.assertTrue(res["ok"])
        self.assertEqual(self.counts(res), (8, 8, 0, 0))
        self.assertIsInstance(res["import_id"], int)
        self.assertEqual(self.count("ledger"), 8)

        r = self.ledger("led-0001")
        self.assertEqual((r["order_id"], r["show_id"], r["show_title"]),
                         ("900001", "show-aaa-111", "Sample Box Break Friday"))
        self.assertEqual((r["order_placed_at"], r["completed_at"]),
                         ("2026-11-14T01:05:10Z", "2026-11-17T15:00:00Z"))
        self.assertEqual((r["txn_type"], r["buy_format"], r["quantity"], r["category"]),
                         ("order_earnings", "auction", 1, "Trading Card Games"))
        self.assertEqual((r["original_price_cents"], r["post_coupon_cents"], r["buyer_paid_cents"]),
                         (2000, 2000, 2540))
        self.assertEqual((r["shipping_fee_cents"], r["commission_cents"], r["processing_cents"],
                          r["fee_tax_cents"], r["net_cents"]), (0, 160, 104, 7, 1729))
        self.assertEqual((r["buyer_state"], r["import_id"], r["source"]), ("TX", res["import_id"], "whatnot_csv"))

        g = self.ledger("led-0003")     # giveaway: price 0, the seller paid the shipping
        self.assertEqual((g["buy_format"], g["post_coupon_cents"], g["shipping_fee_cents"], g["net_cents"]),
                         ("giveaway", 0, 450, -450))
        tip = self.ledger("led-0005")   # blank cells are "no data", not 0
        self.assertEqual((tip["txn_type"], tip["net_cents"]), ("tips", 500))
        self.assertIsNone(tip["order_id"])
        self.assertIsNone(tip["order_placed_at"])
        self.assertIsNone(tip["commission_cents"])
        self.assertIsNone(tip["quantity"])
        self.assertEqual(self.ledger("led-0007")["buy_format"], "buy_it_now")
        self.assertEqual(self.ledger("led-0007")["sale_type"], "flash")
        self.assertEqual(self.ledger("led-0007")["title"], "Sample Pokémon Single")

        # shows made from the rows: start = earliest order, marked as an estimate
        a = self.show("show-aaa-111")
        self.assertEqual((a["title"], a["started_at"], a["started_estimated"], a["source"]),
                         ("Sample Box Break Friday", "2026-11-14T01:05:10Z", 1, "whatnot_csv"))
        self.assertIsNone(a["status"])
        self.assertIsNone(a["peak_viewers"])
        self.assertEqual(self.show("show-bbb-222")["started_at"], "2026-11-15T23:10:00Z")

        imp = self.conn.execute("SELECT * FROM imports").fetchall()
        self.assertEqual(len(imp), 1)
        sha = hashlib.sha256(data).hexdigest()
        self.assertEqual((imp[0]["kind"], imp[0]["file_name"], imp[0]["sha256"]),
                         ("whatnot_weekly", "weekly.csv", sha))
        self.assertEqual((imp[0]["rows_new"], imp[0]["rows_dup"], imp[0]["rows_bad"]), (8, 0, 0))
        # the file itself is NOT kept (it holds buyer names): only its sha256, enough to spot a repeat
        self.assertIsNone(imp[0]["raw_path"])
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [])
        run = self.runs("whatnot_csv")
        self.assertEqual((len(run), run[0]["ok"], run[0]["rows"]), (1, 1, 8))

        self.assertNotIn("Sample Buyer", self.dump())       # buyer names are never stored

    def test_refund_is_kept_beside_its_order(self):
        whatnot_csv.commit(self.conn, "weekly.csv", fixture("weekly_title_case.csv"), now=NOW)
        rows = self.conn.execute("SELECT txn_type, net_cents FROM ledger WHERE order_id='900002' "
                                 "ORDER BY completed_at").fetchall()
        self.assertEqual([(r["txn_type"], r["net_cents"]) for r in rows],
                         [("order_earnings", 3062), ("order_refund", -3062)])
        self.assertEqual(sum(r["net_cents"] for r in rows), 0)      # the refund takes the sale back out
        ship = self.conn.execute("SELECT SUM(net_cents) FROM ledger WHERE order_id='900001'").fetchone()[0]
        self.assertEqual(ship, 1729 - 125)

    def test_capitals_header_spelling(self):
        res = importers.commit(self.conn, "caps.csv", fixture("weekly_capitals.csv"))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.counts(res), (3, 3, 0, 0))
        self.assertEqual(res["unrecognised_columns"], [])
        r = self.ledger("led-0101")
        self.assertEqual((r["txn_type"], r["buy_format"], r["net_cents"], r["commission_cents"],
                          r["processing_cents"], r["fee_tax_cents"]),
                         ("order_earnings", "auction", 2161, 200, 120, 19))
        self.assertEqual(r["order_placed_at"], "2026-11-21T02:15:45Z")
        self.assertEqual(self.ledger("led-0102")["buy_format"], "giveaway")
        self.assertEqual(self.show("show-ccc-333")["title"], "Sample Box Break Saturday")

    def test_two_spellings_of_overlapping_weeks_do_not_double(self):
        importers.commit(self.conn, "title.csv", fixture("weekly_title_case.csv"))
        res = importers.preview(self.conn, "caps.csv", fixture("weekly_capitals.csv"))
        self.assertEqual(self.counts(res), (3, 2, 1, 0))            # led-0008 is in both files
        res = importers.commit(self.conn, "caps.csv", fixture("weekly_capitals.csv"))
        self.assertEqual(self.counts(res), (3, 2, 1, 0))
        self.assertEqual(self.count("ledger"), 10)
        self.assertEqual(self.count("ledger", "ledger_id='led-0008'"), 1)

    def test_same_file_twice_is_all_duplicates(self):
        data = fixture("weekly_title_case.csv")
        first = importers.commit(self.conn, "weekly.csv", data)
        pre = importers.preview(self.conn, "weekly.csv", data)
        self.assertEqual(self.counts(pre), (8, 0, 8, 0))
        self.assertEqual(pre["sample"], [])
        self.assertIn("already imported", pre["message"])
        again = importers.commit(self.conn, "weekly.csv", data)
        self.assertEqual(self.counts(again), (8, 0, 8, 0))
        self.assertEqual(again["import_id"], first["import_id"])
        self.assertEqual((self.count("ledger"), self.count("imports"), self.count("shows")), (8, 1, 2))

    def test_renamed_copy_is_still_the_same_file(self):
        data = fixture("weekly_title_case.csv")
        importers.commit(self.conn, "weekly.csv", data)
        res = importers.commit(self.conn, "totally different name (1).csv", data)
        self.assertEqual(self.counts(res), (8, 0, 8, 0))
        self.assertIn("weekly.csv", res["message"])
        self.assertEqual((self.count("ledger"), self.count("imports")), (8, 1))

    def test_same_rows_saved_again_by_a_spreadsheet_are_duplicates_too(self):
        data = fixture("weekly_title_case.csv")
        importers.commit(self.conn, "weekly.csv", data)
        resaved = data.replace(b"\n", b"\r\n")       # other bytes, other sha256, same Whatnot ids
        res = importers.commit(self.conn, "weekly-resaved.csv", resaved)
        self.assertEqual(self.counts(res), (8, 0, 8, 0))
        self.assertEqual((self.count("ledger"), self.count("imports")), (8, 2))

    def test_utf16_file(self):
        text = fixture("weekly_title_case.csv").decode("utf-8")
        for data in (text.encode("utf-16"), text.encode("utf-16-le"), text.replace(",", "\t").encode("utf-16")):
            with self.subTest(first=data[:4]):
                self.setUp_again()
                res = importers.commit(self.conn, "weekly-utf16.csv", data)
                self.assertEqual(res["kind"], "whatnot_weekly")
                self.assertEqual(self.counts(res), (8, 8, 0, 0))
                self.assertEqual(self.ledger("led-0007")["title"], "Sample Pokémon Single")
                self.assertEqual(self.ledger("led-0001")["net_cents"], 1729)

    def test_cp1252_file(self):
        data = fixture("weekly_title_case.csv").decode("utf-8").encode("cp1252")
        self.assertIn(b"Pok\xe9mon", data)
        res = importers.commit(self.conn, "weekly-cp1252.csv", data)
        self.assertEqual(self.counts(res), (8, 8, 0, 0))
        self.assertEqual(self.ledger("led-0007")["title"], "Sample Pokémon Single")

    def test_utf8_with_bom(self):
        data = b"\xef\xbb\xbf" + fixture("weekly_title_case.csv")
        res = importers.commit(self.conn, "weekly-bom.csv", data)
        self.assertEqual(self.counts(res), (8, 8, 0, 0))
        self.assertEqual(self.ledger("led-0001")["order_placed_at"], "2026-11-14T01:05:10Z")

    def setUp_again(self):
        self.tearDown()
        self.setUp()

    def test_file_with_bad_rows(self):
        data = fixture("weekly_bad_rows.csv")
        res = importers.preview(self.conn, "bad.csv", data)
        self.assertEqual(self.counts(res), (11, 5, 0, 6))
        reasons = {p["row"]: p["reason"] for p in res["problems"]}
        self.assertEqual(sorted(reasons), [3, 4, 5, 6, 7, 8])       # row numbers as a spreadsheet shows them
        self.assertIn("not an amount of money", reasons[3])
        self.assertIn("No Ledger Transaction ID and no Order ID", reasons[4])
        self.assertIn("not a date and time", reasons[5])
        self.assertIn("comma where the cents should be", reasons[6])
        self.assertIn("EUR", reasons[7])
        self.assertIn("not a number", reasons[8])
        self.assertEqual(res["unrecognised_columns"], ["Mystery Column"])
        self.assertIn("Mystery Column", res["message"])
        self.assertTrue(any("new to this app" in w["reason"] for w in res["warnings"]))

        res = importers.commit(self.conn, "bad.csv", data)
        self.assertTrue(res["ok"])
        self.assertEqual(self.counts(res), (11, 5, 0, 6))
        self.assertEqual(self.count("ledger"), 5)
        # no Ledger Transaction ID: order id + type + amount, and two real identical rows stay two rows
        keys = [r[0] for r in self.conn.execute("SELECT ledger_id FROM ledger WHERE order_id='900208' "
                                                "ORDER BY ledger_id")]
        self.assertEqual(keys, ["order:900208:order_earnings:440", "order:900208:order_earnings:440#2"])
        self.assertEqual(self.ledger("led-0210")["net_cents"], 131870)      # "$1,318.70"
        self.assertEqual(self.ledger("led-0210")["post_coupon_cents"], 150000)
        self.assertEqual(self.ledger("led-0209")["txn_type"], "loyalty_bonus")
        self.assertEqual(self.count("ledger", "ledger_id IN ('led-0202','led-0204','led-0205','led-0206')"), 0)
        again = importers.commit(self.conn, "bad-again.csv", data + b"\n")
        self.assertEqual(self.counts(again), (11, 0, 5, 6))
        self.assertEqual(self.count("ledger"), 5)

    def test_a_show_the_api_already_has_is_left_alone(self):
        self.conn.execute("INSERT INTO shows(show_id, title, status, started_at, started_estimated, peak_viewers, "
                          "source, first_seen_at, updated_at) VALUES('show-aaa-111','Real Title','ended',"
                          "'2026-11-14T01:00:30Z',0,41,'whatnot_api','2026-11-14T05:00:00Z','2026-11-14T05:00:00Z')")
        self.conn.commit()
        res = importers.commit(self.conn, "weekly.csv", fixture("weekly_title_case.csv"))
        self.assertEqual((res["shows_found"], res["shows_new"]), (2, 1))
        a = self.show("show-aaa-111")
        self.assertEqual((a["title"], a["started_at"], a["started_estimated"], a["peak_viewers"], a["source"]),
                         ("Real Title", "2026-11-14T01:00:30Z", 0, 41, "whatnot_api"))

    def test_header_only_file(self):
        header = fixture("weekly_title_case.csv").split(b"\n")[0] + b"\n"
        res = importers.commit(self.conn, "empty-week.csv", header)
        self.assertFalse(res["ok"])
        self.assertIsNone(res["import_id"])
        self.assertEqual(self.counts(res), (0, 0, 0, 0))
        self.assertEqual(self.count("imports"), 0)


class CancelledAndShowReportTests(ImportCase):
    def test_show_report(self):
        data = fixture("show_report.csv")
        pre = importers.preview(self.conn, "show.csv", data)
        self.assertEqual(pre["kind"], "whatnot_show_report")
        self.assertEqual(self.counts(pre), (6, 5, 0, 1))
        self.assertEqual(pre["problems"], [{"row": 6, "reason": "No order number."}])
        self.assertEqual(pre["unrecognised_columns"], ["Warehouse Bin"])
        self.assertEqual((pre["orders_new"], pre["cancelled_rows"]), (4, 1))
        self.assertTrue(any("which show" in w["reason"] for w in pre["warnings"]))
        self.assertEqual(self.count("orders"), 0)

        res = importers.commit(self.conn, "show.csv", data)
        self.assertTrue(res["ok"])
        self.assertEqual(self.count("orders"), 4)
        a2 = self.conn.execute("SELECT * FROM orders WHERE order_id='ord-a2'").fetchone()
        self.assertEqual((a2["subtotal_cents"], a2["status"], a2["created_at"], a2["source"]),
                         (3800, "completed", "2026-11-14T01:20:00Z", "whatnot_csv"))
        self.assertIsNone(a2["show_id"])
        self.assertIsNone(a2["buyer_key"])
        items = self.conn.execute("SELECT title, quantity, unit_price_cents FROM order_items WHERE "
                                  "order_id='ord-a2' ORDER BY line_no").fetchall()
        self.assertEqual([tuple(i) for i in items], [("Sample Box Break Spot 2", 1, 3500),
                                                     ("Sample Bonus Pack", 2, 300)])
        self.assertNotIn("samplebuyer", self.dump())

    def test_cancelled_orders_are_marked_so_they_never_count_as_sales(self):
        importers.commit(self.conn, "show.csv", fixture("show_report.csv"))
        a3 = self.conn.execute("SELECT status FROM orders WHERE order_id='ord-a3'").fetchone()
        self.assertEqual(a3["status"], "cancelled")
        paid = self.conn.execute("SELECT COUNT(*), SUM(subtotal_cents) FROM orders WHERE status NOT IN "
                                 "('cancelled','failed')").fetchone()
        self.assertEqual(tuple(paid), (3, 2000 + 3800 + 0))

    def test_show_report_twice_and_after_the_api(self):
        data = fixture("show_report.csv")
        importers.commit(self.conn, "show.csv", data)
        res = importers.commit(self.conn, "show-copy.csv", data.replace(b"\n", b"\r\n"))
        self.assertEqual(self.counts(res), (6, 0, 5, 1))
        self.assertEqual((self.count("orders"), self.count("order_items")), (4, 5))

    def test_orders_the_api_already_gave_are_not_overwritten(self):
        self.conn.execute("INSERT INTO orders(order_id, status, subtotal_cents, source, fetched_at) "
                          "VALUES('ord-a1','completed',2000,'whatnot_api','2026-11-14T02:00:00Z')")
        self.conn.commit()
        res = importers.commit(self.conn, "show.csv", fixture("show_report.csv"))
        self.assertEqual(self.counts(res), (6, 4, 1, 1))
        self.assertEqual(self.conn.execute("SELECT source FROM orders WHERE order_id='ord-a1'").fetchone()[0],
                         "whatnot_api")


class LivestreamsReportTests(ImportCase):
    def test_numbers_per_show(self):
        data = fixture("livestreams_report.csv")
        res = importers.commit(self.conn, "live.csv", data)
        self.assertTrue(res["ok"])
        self.assertEqual(res["kind"], "whatnot_livestreams_report")
        self.assertEqual(self.counts(res), (4, 2, 0, 2))
        self.assertEqual(sorted(p["row"] for p in res["problems"]), [4, 5])
        a = self.show("show-aaa-111")
        self.assertEqual((a["title"], a["started_at"], a["started_estimated"]),
                         ("Sample Box Break Friday", "2026-11-14T01:00:30Z", 0))
        self.assertEqual((a["impressions"], a["clickthrough_bps"], a["sales_cents"], a["orders_count"],
                          a["avg_order_cents"], a["giveaway_orders"], a["giveaway_spend_cents"]),
                         (4100, 275, 31050, 18, 1725, 1, 450))
        self.assertEqual((a["buyers_count"], a["first_time_buyers"], a["returning_buyers"], a["stream_minutes"],
                          a["peak_viewers"], a["total_views"], a["distinct_viewers"]), (12, 3, 9, 165, 41, 520, 260))
        self.assertEqual(a["source"], "whatnot_csv")
        quiet = self.show("show-eee-555")       # sold nothing: 0 is data; blank click-through is "no data"
        self.assertEqual((quiet["sales_cents"], quiet["orders_count"], quiet["peak_viewers"]), (0, 0, 6))
        self.assertIsNone(quiet["clickthrough_bps"])
        self.assertIsNone(quiet["avg_order_cents"])
        self.assertIsNone(self.show("show-fff-666"))

        again = importers.commit(self.conn, "live2.csv", data + b"\n")
        self.assertEqual(self.counts(again), (4, 0, 2, 2))

    def test_fills_in_a_show_first_seen_in_a_weekly_file(self):
        importers.commit(self.conn, "weekly.csv", fixture("weekly_title_case.csv"))
        self.assertEqual(self.show("show-aaa-111")["started_estimated"], 1)
        importers.commit(self.conn, "live.csv", fixture("livestreams_report.csv"))
        a = self.show("show-aaa-111")
        self.assertEqual((a["started_at"], a["started_estimated"], a["peak_viewers"]),
                         ("2026-11-14T01:00:30Z", 0, 41))
        # and a later weekly file does not push the real start time back to an estimate
        importers.commit(self.conn, "caps.csv", fixture("weekly_capitals.csv"))
        self.assertEqual(self.show("show-aaa-111")["started_estimated"], 0)

    def test_api_numbers_win(self):
        self.conn.execute("INSERT INTO shows(show_id, title, peak_viewers, analytics_status, source, first_seen_at, "
                          "updated_at) VALUES('show-aaa-111','Real',99,'GENERATED','whatnot_api',"
                          "'2026-11-14T05:00:00Z','2026-11-14T05:00:00Z')")
        self.conn.commit()
        res = importers.commit(self.conn, "live.csv", fixture("livestreams_report.csv"))
        self.assertEqual(self.counts(res), (4, 1, 1, 2))
        self.assertEqual(self.show("show-aaa-111")["peak_viewers"], 99)


class RefusalTests(ImportCase):
    def check_refused(self, res, *words):
        self.assertFalse(res["ok"])
        self.assertIsNone(res["kind"])
        self.assertEqual(self.counts(res), (0, 0, 0, 0))
        for w in words:
            self.assertIn(w, res["message"])
        self.assertNotIn("Traceback", res["message"])
        for table in ("ledger", "orders", "shows", "imports", "runs"):
            self.assertEqual(self.count(table), 0, table)

    def test_unknown_csv_is_refused_plainly(self):
        data = fixture("unknown.csv")
        self.check_refused(importers.preview(self.conn, "sleeves.csv", data),
                           "not one the app knows how to read", "Name, Colour, Count")
        res = importers.commit(self.conn, "sleeves.csv", data)
        self.check_refused(res, "not one the app knows how to read")
        self.assertIsNone(res["import_id"])
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [])

    def test_purchase_history_is_refused_with_its_own_message(self):
        self.check_refused(importers.commit(self.conn, "bought.csv", fixture("purchase_history.csv")),
                           "things you bought")

    def test_ledger_export_is_refused_with_advice(self):
        data = b"Created date,Amount,Order ID,Message,Status,Transaction type,Completed date\n" \
               b"2026-11-01,10.00,900001,,Completed,Sales,2026-11-03\n"
        self.check_refused(importers.preview(self.conn, "ledger.csv", data), "Seller Weekly Orders Report")

    def test_empty_and_junk(self):
        self.check_refused(importers.preview(self.conn, "empty.csv", b""), "empty")
        self.check_refused(importers.commit(self.conn, "junk.bin", bytes(range(256)) * 20))


if __name__ == "__main__":
    unittest.main()
