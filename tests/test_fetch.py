"""Tests for wna.fetch.Fetcher (review R3, findings M4 and L1). A made-up opener, never the network."""
import email.message
import email.utils
import http.client
import io
import time
import unittest
import urllib.error
import warnings

from wna.fetch import FetchError, Fetcher, _retry_after

# The made-up HTTP errors below are never closed by hand; that is fine in tests.
warnings.filterwarnings("ignore", category=ResourceWarning, message="Implicitly cleaning up")

URL = "https://example.invalid/thing"


class _Reply:
    status = 200
    headers = {}

    def __init__(self, body=b"ok", fail=None):
        self.body, self.fail = body, fail

    def read(self, n=-1):
        if self.fail is not None:
            raise self.fail
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    """Answers from a list, one per request; the last one repeats. An Exception in the list is raised by open();
    a _Reply with fail= raises while the body is read (an answer cut off half way)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.count = 0

    def open(self, req, timeout=None):
        self.count += 1
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, Exception):
            raise r
        return r


def http_error(code, retry_after=None):
    msg = email.message.Message()
    if retry_after is not None:
        msg["Retry-After"] = retry_after
    return urllib.error.HTTPError(URL, code, "error", msg, io.BytesIO(b"{}"))


class Case(unittest.TestCase):
    def setUp(self):
        self.sleeps = []

    def fetcher(self, opener, **kw):
        kw.setdefault("max_wait", 60)
        return Fetcher(min_interval=0, opener=opener, sleep=self.sleeps.append, **kw)


class BrokenAnswers(Case):
    """M4: an answer cut off half way, or with a garbled first line, is a network error: retried, then
    FetchError. It used to escape as IncompleteRead / BadStatusLine after one try."""

    def test_cut_off_answer_is_retried_then_works(self):
        o = Opener(_Reply(fail=http.client.IncompleteRead(b"half", 100)), _Reply(b"whole"))
        r = self.fetcher(o).get(URL)
        self.assertEqual((r.body, o.count), (b"whole", 2))
        self.assertEqual(len(self.sleeps), 1)

    def test_cut_off_answer_every_time_is_a_fetch_error(self):
        o = Opener(_Reply(fail=http.client.IncompleteRead(b"half", 100)))
        with self.assertRaises(FetchError) as c:
            self.fetcher(o).get(URL)
        self.assertEqual(c.exception.kind, "network")
        self.assertIn("IncompleteRead", str(c.exception))
        self.assertEqual(o.count, 4)                    # the first try and 3 more
        self.assertEqual(self.sleeps, [2.0, 4.0, 8.0])

    def test_garbled_status_line_is_retried_then_a_fetch_error(self):
        o = Opener(http.client.BadStatusLine("<<<garbage>>>"))
        with self.assertRaises(FetchError) as c:
            self.fetcher(o).get(URL)
        self.assertEqual((c.exception.kind, o.count), ("network", 4))

    def test_other_http_client_errors_too(self):
        for exc in (http.client.RemoteDisconnected("gone"), http.client.LineTooLong("header")):
            o = Opener(exc, _Reply(b"fine"))
            self.assertEqual(self.fetcher(o).get(URL).body, b"fine")


class RetryAfter(Case):
    """L1: a wait longer than the cap means stop and report, never ask again early; the date form is read."""

    def test_short_wait_is_honoured(self):
        o = Opener(http_error(429, "7"), _Reply(b"ok"))
        self.assertEqual(self.fetcher(o).get(URL).body, b"ok")
        self.assertEqual(self.sleeps, [7.0])

    def test_wait_longer_than_the_cap_stops_at_once(self):
        o = Opener(http_error(429, "3600"))
        with self.assertRaises(FetchError) as c:
            self.fetcher(o, max_wait=60).get(URL)
        self.assertEqual(o.count, 1, "no request may go out inside the time the site asked us to stay away")
        self.assertEqual(self.sleeps, [])
        self.assertEqual((c.exception.status, c.exception.retry_after), (429, 3600.0))

    def test_wait_longer_than_the_cap_on_a_server_error(self):
        o = Opener(http_error(503, "86400"))
        with self.assertRaises(FetchError) as c:
            self.fetcher(o, max_wait=120).get(URL)
        self.assertEqual((o.count, c.exception.status), (1, 503))

    def test_date_form_is_read(self):
        soon = email.utils.formatdate(time.time() + 30, usegmt=True)
        o = Opener(http_error(429, soon), _Reply(b"ok"))
        self.assertEqual(self.fetcher(o).get(URL).body, b"ok")
        self.assertEqual(len(self.sleeps), 1)
        self.assertTrue(25 <= self.sleeps[0] <= 31, self.sleeps)       # the wait asked for, not the 2 s default

    def test_date_form_far_away_stops_at_once(self):
        later = email.utils.formatdate(time.time() + 4 * 3600, usegmt=True)
        o = Opener(http_error(429, later))
        with self.assertRaises(FetchError) as c:
            self.fetcher(o).get(URL)
        self.assertEqual((o.count, self.sleeps), (1, []))
        self.assertGreater(c.exception.retry_after, 3 * 3600)

    def test_reading_the_header(self):
        now = 1_800_000_000
        self.assertEqual(_retry_after("120"), 120.0)
        self.assertEqual(_retry_after(" 0 "), 0.0)
        self.assertEqual(_retry_after("-5"), 0.0)
        self.assertEqual(_retry_after(email.utils.formatdate(now + 90, usegmt=True), now=now), 90.0)
        self.assertEqual(_retry_after(email.utils.formatdate(now - 90, usegmt=True), now=now), 0.0)   # in the past
        for junk in (None, "", "soon", "nan", "inf", "Wed, 99 Foo 2026"):
            self.assertIsNone(_retry_after(junk), junk)

    def test_no_header_keeps_the_growing_waits(self):
        o = Opener(http_error(500))
        with self.assertRaises(FetchError):
            self.fetcher(o).get(URL)
        self.assertEqual((o.count, self.sleeps), (4, [2.0, 4.0, 8.0]))


if __name__ == "__main__":
    unittest.main()
