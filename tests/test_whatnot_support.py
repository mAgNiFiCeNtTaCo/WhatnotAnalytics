"""Helpers for the Whatnot tests (no tests in this file): a fake web opener fed with saved replies, and a
temp data folder. Nothing here touches the network or the live data folder."""
import email.message
import fnmatch
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
import urllib.parse
import warnings
from datetime import datetime, timezone
from pathlib import Path

# The made-up HTTP errors below are never closed by hand; that is fine in tests.
warnings.filterwarnings("ignore", category=ResourceWarning, message="Implicitly cleaning up")

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "whatnot"
REPLIES = json.loads((FIXTURES / "api_replies.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 3, 18, 0, 0, tzinfo=timezone.utc)
TOKEN = "wn_pat_tk_" + "TESTONLY" * 4          # made up; has the right shape, opens nothing
S1 = "11111111-aaaa-4aaa-8aaa-000000000001"
S2 = "11111111-aaaa-4aaa-8aaa-000000000002"
S3 = "11111111-aaaa-4aaa-8aaa-000000000003"
S9 = "11111111-aaaa-4aaa-8aaa-000000000009"


def fixture(name) -> bytes:
    return (FIXTURES / name).read_bytes()


def ok(name_or_obj):
    """A 200 reply: a name from api_replies.json, or any JSON-ready object."""
    return ("json", REPLIES[name_or_obj] if isinstance(name_or_obj, str) else name_or_obj)


def http(code, name=None, headers=None):
    return ("http", code, REPLIES[name] if name else {}, headers or {})


NET_DOWN = ("net",)


class _Reply:
    def __init__(self, body: bytes):
        self.status = 200
        self.headers = {"Content-Type": "application/json"}
        self._body = body

    def read(self, n=-1):
        return self._body if n is None or n < 0 else self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """Stands in for urllib's opener. Routes are (path pattern, {query items that must match}, [replies]);
    the most specific matching route answers; its last reply repeats. A request nobody expected fails the
    test, and so does any request that is not https://api.whatnot.com with the Bearer header."""

    def __init__(self):
        self.routes = []
        self.calls = []         # (path, {query})

    def on(self, path, query=None, *replies):
        query = dict(query or {})
        self.routes = [r for r in self.routes if not (r[0] == path and r[1] == query)]   # same route: replaced
        self.routes.append((path, query, list(replies)))
        return self

    def paths(self):
        return [c[0] for c in self.calls]

    def open(self, req, timeout=None):
        parts = urllib.parse.urlsplit(req.full_url)
        assert parts.scheme == "https" and parts.netloc == "api.whatnot.com", req.full_url
        assert parts.path.startswith("/seller-api/rest/v2/"), req.full_url
        assert req.get_header("Authorization") == "Bearer " + TOKEN, "token header missing or wrong"
        path = parts.path[len("/seller-api/rest/v2"):]
        query = dict(urllib.parse.parse_qsl(parts.query))
        self.calls.append((path, query))
        best = None
        for pattern, need, replies in self.routes:
            if not fnmatch.fnmatchcase(path, pattern):
                continue
            if any(query.get(k) != v for k, v in need.items()):
                continue
            score = (len(need), "*" not in pattern)
            if best is None or score > best[0]:
                best = (score, replies)
        if best is None:
            raise AssertionError(f"unexpected request: {path} {query}")
        replies = best[1]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if reply[0] == "net":
            raise urllib.error.URLError("made-up network failure")
        if reply[0] == "http":
            _, code, body, headers = reply
            msg = email.message.Message()
            for k, v in headers.items():
                msg[k] = v
            raise urllib.error.HTTPError(req.full_url, code, "error", msg,
                                         io.BytesIO(json.dumps(body).encode("utf-8")))
        return _Reply(json.dumps(reply[1]).encode("utf-8"))


class DataCase(unittest.TestCase):
    """A test with its own empty data folder (WNA_DATA) and database connection."""

    def setUp(self):
        self._old_env = os.environ.get("WNA_DATA")
        self.tmp = tempfile.mkdtemp(prefix="wna-test-s1-")
        os.environ["WNA_DATA"] = self.tmp
        from wna import db
        self.conn = db.connect()
        self.sleeps = []

    def tearDown(self):
        self.conn.close()
        if self._old_env is None:
            os.environ.pop("WNA_DATA", None)
        else:
            os.environ["WNA_DATA"] = self._old_env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fetcher(self, opener):
        from wna.fetch import Fetcher
        return Fetcher(min_interval=0, opener=opener, sleep=self.sleeps.append)

    def count(self, table, where="1=1", args=()):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]

    def runs(self, source):
        return [dict(r) for r in self.conn.execute("SELECT * FROM runs WHERE source=? ORDER BY id", (source,))]

    def dump(self):
        """Every stored value as one text, to check that something (a name, the token) is nowhere."""
        out = []
        for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for row in self.conn.execute(f"SELECT * FROM {name}"):
                out.append(" ".join(str(v) for v in row))
        return "\n".join(out)
