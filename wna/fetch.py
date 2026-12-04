"""Polite web fetcher shared by every collector.

- Honest User-Agent, a minimum gap between requests per host, a size cap, a timeout.
- Retries with growing waits on 429 / 5xx / network errors (a cut-off or garbled answer counts as a network
  error). Retry-After is honoured, as seconds or as a date; when the site asks for a longer wait than this
  fetcher's cap, the request is NOT sent again early: it stops with a FetchError that carries the wait.
- Redirects only to the same host (so a token can never be sent elsewhere).
- Raises FetchError with a plain-words message; never returns garbage.
"""
import email.utils
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timezone

USER_AGENT = "WhatnotAnalytics/1.0 (personal seller analytics; polite, low volume)"


class FetchError(Exception):
    def __init__(self, message, status=None, kind="network", retry_after=None, body=None):
        super().__init__(message)
        self.status = status
        self.kind = kind            # network, http, too_big, bad_json, refused
        self.retry_after = retry_after
        self.body = body            # first bytes of an error body (never contains our secrets)


class Response:
    def __init__(self, status, headers, body: bytes, url):
        self.status = status
        self.headers = headers
        self.body = body
        self.url = url

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise FetchError(f"answer from {urllib.parse.urlsplit(self.url).netloc} was not valid JSON",
                             status=self.status, kind="bad_json") from e

    def text(self):
        return self.body.decode("utf-8", errors="replace")


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if new.scheme != "https" or new.netloc != old.netloc:
            raise FetchError(f"refused a redirect from {old.netloc} to {new.netloc}", kind="refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Fetcher:
    def __init__(self, min_interval=0.1, timeout=20, max_bytes=50 * 1024 * 1024, retries=3,
                 max_wait=120, user_agent=USER_AGENT, opener=None, sleep=time.sleep):
        self.min_interval = min_interval
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.retries = retries
        self.max_wait = max_wait
        self.user_agent = user_agent
        self._last = {}
        self._sleep = sleep
        self._opener = opener or urllib.request.build_opener(_SameHostRedirect())
        self.requests_made = 0

    def _pace(self, host):
        last = self._last.get(host)
        if last is not None:
            gap = time.monotonic() - last
            if gap < self.min_interval:
                self._sleep(self.min_interval - gap)
        self._last[host] = time.monotonic()

    def get(self, url, headers=None, allow_hosts=None) -> Response:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https":
            raise FetchError("only https addresses are fetched", kind="refused")
        if allow_hosts is not None and parts.netloc not in allow_hosts:
            raise FetchError(f"{parts.netloc} is not an allowed host", kind="refused")
        hdrs = {"User-Agent": self.user_agent, "Accept": "*/*"}
        hdrs.update(headers or {})
        attempt, wait = 0, 2.0
        while True:
            attempt += 1
            self._pace(parts.netloc)
            req = urllib.request.Request(url, headers=hdrs, method="GET")
            try:
                self.requests_made += 1
                with self._opener.open(req, timeout=self.timeout) as r:
                    body = r.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        raise FetchError(f"answer from {parts.netloc} was too big", kind="too_big")
                    return Response(r.status, dict(r.headers), body, url)
            except FetchError:
                raise
            except urllib.error.HTTPError as e:
                ra = _retry_after(e.headers.get("Retry-After") if e.headers else None)
                try:
                    ebody = e.read(4096)
                except Exception:
                    ebody = b""
                retryable = e.code == 429 or 500 <= e.code < 600
                too_long = ra is not None and ra > self.max_wait    # asked to stay away longer than we wait
                if retryable and attempt <= self.retries and not too_long:
                    self._sleep(ra if ra is not None else min(self.max_wait, wait))
                    wait *= 2
                    continue
                raise FetchError(f"{parts.netloc} answered {e.code}", status=e.code, kind="http",
                                 retry_after=ra, body=ebody) from None
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError,
                    OSError) as e:      # HTTPException: an answer cut off half way or with a garbled first line
                if attempt <= self.retries:
                    self._sleep(min(self.max_wait, wait))
                    wait *= 2
                    continue
                raise FetchError(f"could not reach {parts.netloc} ({type(e).__name__})", kind="network") from None


def _retry_after(value, now=None):
    """Seconds to wait from a Retry-After header: a number of seconds, or a date ('Wed, 03 Dec 2026 22:00:00
    GMT'). None when there is no header or it cannot be read."""
    if not value:
        return None
    value = str(value).strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = when.timestamp() - (time.time() if now is None else now)
    if seconds != seconds or seconds in (float("inf"), float("-inf")):
        return None
    return max(0.0, seconds)
