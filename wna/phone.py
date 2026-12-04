"""The phone page: a second listener on this PC's Tailscale address only (port 5591), behind a 6-digit PIN.

The phone can read everything the PC page shows and add category notes. Nothing else: no token, no settings,
no import, no collecting, no deleting. Pattern copied from Yugioh_NewsBot newsbot/server.py.

- The PIN is made on first start and kept in paths.phone_path() (secret: never printed or logged). It is shown
  on the PC's Settings tab only.
- A phone that typed the right PIN gets a cookie good for 30 days (kept in memory: a server restart logs
  every phone out).
- 5 wrong PINs in a row lock the login for 5 minutes. Every further lock lasts twice as long (10, 20, 40
  minutes ... up to 24 hours) until the right PIN is typed or "New PIN" is pressed on the PC, which also
  unlocks it. The Settings tab shows how many wrong PINs were tried since the last good login. The counts are
  kept in the PIN file, so restarting the app does not hand out fresh tries.
- The listener only binds an address that Tailscale itself reports (`tailscale ip -4`). No Tailscale = no
  phone page.
"""
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

PIN_TRIES = 5              # wrong PINs in a row before the login locks
PIN_LOCK = 300             # seconds the first lock lasts; each lock after it lasts twice as long
PIN_LOCK_MAX = 24 * 3600   # the longest lock
SESSION_DAYS = 30          # how long a phone stays logged in
PHONE_RECHECK = 15         # seconds between looks at the Tailscale address
COOKIE = "wna_phone"
MAX_SESSIONS = 50


def is_tailscale(ip) -> bool:
    """True for 100.64.0.0/10, the addresses Tailscale hands out."""
    try:
        a, b = (int(x) for x in ip.split(".")[:2])
    except (ValueError, AttributeError):
        return False
    return a == 100 and 64 <= b <= 127


def _count(value, highest):
    """A saved counter: a whole number from 0 to `highest`, else 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return min(value, highest)


def wait_words(seconds) -> str:
    """'5 minutes', '1 hour 20 minutes', '24 hours': how long a lock still lasts, rounded up to the minute."""
    minutes = max(1, (int(seconds) + 59) // 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append("%d hour%s" % (hours, "" if hours == 1 else "s"))
    if minutes:
        parts.append("%d minute%s" % (minutes, "" if minutes == 1 else "s"))
    return " ".join(parts)


def _tailscale_exe():
    for cand in (r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe"):
        if os.path.isfile(cand):
            return cand
    return None


def _tailscale(*args):
    exe = _tailscale_exe()
    if not exe:
        return None
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=8,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def tailscale_ip():
    """This PC's Tailscale IPv4 address (`tailscale ip -4`), or None. No fallback to Windows' own address list:
    100.64.0.0/10 is also handed out by some internet providers and hotspots."""
    out = _tailscale("ip", "-4")
    for line in (out or "").split():
        if is_tailscale(line.strip()):
            return line.strip()
    return None


def tailscale_dns_name():
    """This PC's exact Tailscale name (for example pc.tail1234.ts.net), or None."""
    out = _tailscale("status", "--json")
    try:
        name = (json.loads(out or "{}").get("Self") or {}).get("DNSName") or ""
    except (ValueError, AttributeError):
        return None
    name = name.strip().rstrip(".").lower()
    return name if name.endswith(".ts.net") else None


class Phone:
    """The PIN, the logged-in phones and the lockout."""

    def __init__(self, path, port):
        self.path = Path(path)
        self.port = port
        self.lock = threading.Lock()
        self.addr, self.note = None, "Starting"
        self.fails, self.locked_until = 0, 0.0
        self.locks = 0                     # locks in a row since the last right PIN / New PIN: sets the lock length
        self.lock_seconds = 0              # how long the lock now in force lasts
        self.wrong_tries = 0               # wrong PINs since the last right PIN / New PIN
        self.wrong_since = None            # UTC text of the first of them
        self.clock = time.monotonic        # tests put their own clock here
        self.sessions = {}
        self.pin = None
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            pin = saved.get("pin")
            if isinstance(pin, str) and re.fullmatch(r"\d{6}", pin):
                self.pin = pin
                self.locks = _count(saved.get("locks"), 64)
                self.wrong_tries = _count(saved.get("wrong_tries"), 10 ** 9)
                since = saved.get("wrong_since")
                if self.wrong_tries and isinstance(since, str) and re.fullmatch(
                        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", since):
                    self.wrong_since = since
        except (OSError, ValueError, AttributeError):
            pass
        if self.pin is None:
            self.new_pin()

    def _save(self):
        """Write the PIN file (call with the lock held). A failed write never breaks a login."""
        tmp = self.path.with_name("phone.json.%s.tmp" % secrets.token_hex(4))
        try:
            tmp.write_text(json.dumps({"pin": self.pin, "locks": self.locks, "wrong_tries": self.wrong_tries,
                                       "wrong_since": self.wrong_since}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False
        return True

    def _forget_wrong_tries(self):
        changed = bool(self.locks or self.wrong_tries or self.wrong_since)
        self.fails, self.locked_until, self.locks, self.lock_seconds = 0, 0.0, 0, 0
        self.wrong_tries, self.wrong_since = 0, None
        return changed

    def new_pin(self):
        with self.lock:
            self.pin = "%06d" % secrets.randbelow(10 ** 6)
            self._forget_wrong_tries()
            self.sessions.clear()          # every phone logs in again with the new PIN
            tmp = self.path.with_name("phone.json.%s.tmp" % secrets.token_hex(4))
            tmp.write_text(json.dumps({"pin": self.pin, "locks": 0, "wrong_tries": 0, "wrong_since": None}),
                           encoding="utf-8")
            os.replace(tmp, self.path)

    def _wrong(self):
        self.wrong_tries += 1
        if self.wrong_since is None:
            self.wrong_since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def login(self, given):
        """(verdict, cookie value): verdict 'ok' | 'wrong' | 'locked'."""
        with self.lock:
            now = self.clock()
            right = isinstance(given, str) and secrets.compare_digest(given.encode("utf-8"),
                                                                      self.pin.encode("utf-8"))
            if now < self.locked_until:
                if not right:
                    self._wrong()          # counted for the Settings tab; written with the next lock or login
                return "locked", None
            if right:
                if self._forget_wrong_tries():
                    self._save()
                if len(self.sessions) >= MAX_SESSIONS:
                    oldest = min(self.sessions, key=self.sessions.get)
                    del self.sessions[oldest]
                token = secrets.token_urlsafe(32)
                self.sessions[token] = time.time() + SESSION_DAYS * 86400
                return "ok", token
            self.fails += 1
            self._wrong()
            if self.fails >= PIN_TRIES:
                # 5, 10, 20, 40 ... minutes, at most 24 hours, until a right PIN or New PIN
                self.lock_seconds = min(PIN_LOCK_MAX, PIN_LOCK * 2 ** min(self.locks, 30))
                self.locks += 1
                self.fails, self.locked_until = 0, now + self.lock_seconds
                self._save()
                return "locked", None
            self._save()
            return "wrong", None

    def lock_left(self) -> int:
        """Seconds until the login unlocks (0 when it is not locked)."""
        with self.lock:
            return max(0, int(self.locked_until - self.clock() + 0.999))

    def session_ok(self, token) -> bool:
        if not token:
            return False
        with self.lock:
            exp = self.sessions.get(token)
            if exp is None:
                return False
            if exp < time.time():
                del self.sessions[token]
                return False
            return True

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)

    def set(self, addr, note):
        with self.lock:
            self.addr, self.note = addr, note

    def status(self, with_pin=False):
        with self.lock:
            urls = []
            if self.addr:
                if is_tailscale(self.addr):
                    urls.append("http://%s:%d/" % (socket.gethostname().lower(), self.port))
                urls.append("http://%s:%d/" % (self.addr, self.port))
            left = max(0, int(self.locked_until - self.clock() + 0.999))
            out = {"enabled": True, "up": self.addr is not None, "note": self.note, "port": self.port,
                   "address": self.addr, "urls": urls, "locked": left > 0, "locked_seconds_left": left,
                   "wrong_tries": self.wrong_tries, "wrong_since": self.wrong_since,
                   "phones_logged_in": len(self.sessions)}
            if with_pin:
                out["pin"] = self.pin
            return out


def run_phone(phone, make_server, log, fixed_host=None, stop=None):
    """Keeps the phone listener on the Tailscale address: waits while Tailscale is off and follows the address
    if it changes. make_server(ip, port) returns a listening server. fixed_host pins it to one address (tests
    only). stop is a threading.Event that ends the loop."""
    stop = stop or threading.Event()
    announced = None
    while not stop.is_set():
        ip = fixed_host or tailscale_ip()
        if not ip:
            phone.set(None, "Tailscale is off on this PC, so the phone page is off")
            if announced != "off":
                log("Phone page: no Tailscale address on this PC, so there is no phone listener.")
                announced = "off"
            stop.wait(PHONE_RECHECK)
            continue
        try:
            httpd = make_server(ip, phone.port)
        except OSError as e:
            phone.set(None, "Could not listen on %s:%d (%s)" % (ip, phone.port, e))
            if announced != "err":
                log("Phone page: could not listen on %s:%d (%s)" % (ip, phone.port, e))
                announced = "err"
            stop.wait(PHONE_RECHECK)
            continue
        httpd.dns_name = None if fixed_host else tailscale_dns_name()
        phone.set(ip, "")
        log("Phone page: http://%s:%d/ (Tailscale only, PIN on the Settings tab)" % (ip, phone.port))
        announced = "up"
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        while not stop.is_set() and (fixed_host or tailscale_ip() == ip):
            stop.wait(PHONE_RECHECK)
        httpd.shutdown()
        httpd.server_close()
        phone.set(None, "Stopped" if stop.is_set() else "The Tailscale address changed, moving")


def make_handler(base, get_phone):
    """The phone's request handler, built on the PC handler `base` (wna.server.Handler). get_phone() returns the
    Phone in use."""

    class PhoneHandler(base):
        phone = True
        OPEN_FILES = {"login.html", "login.js", "style.css", "favicon.ico"}
        POSTS = {"/api/login", "/api/logout", "/api/notes"}

        def own_hosts(self):
            host, port = self.server.server_address[:2]
            return {"%s:%d" % (host, port), "%s:%d" % (socket.gethostname().lower(), port)}

        def host_ok(self):
            port = self.server.server_address[1]
            h = (self.headers.get("Host") or "").lower()
            dns = getattr(self.server, "dns_name", None)     # the exact name from Tailscale, not any *.ts.net
            return h in self.own_hosts() or (bool(dns) and h == "%s:%d" % (dns, port))

        def change_ok(self):
            origin = self.headers.get("Origin")
            return (self.host_ok() and self.headers.get(self.HEADER) == "1" and origin is not None
                    and origin.lower() == "http://" + (self.headers.get("Host") or "").lower())

        def cookie(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return ""

        def logged_in(self):
            return get_phone().session_ok(self.cookie())

        def route(self):
            if not self.host_ok():
                return self.send_text(403, "Forbidden")
            path = urllib.parse.urlsplit(self.path).path
            if path.lstrip("/") in self.OPEN_FILES:
                return self.serve_web(path.lstrip("/"))
            if not self.logged_in():
                if path.startswith("/api/"):
                    return self.send_json(401, {"error": "Type the PIN first.", "login": True})
                if path in ("/", "/index.html", "/login"):
                    return self.serve_web("login.html")
                return self.send_text(404, "Not found")
            if path == "/login":
                return self._send(303, b"", "text/plain; charset=utf-8", {"Location": "/"})
            if path == "/api/settings":            # holds the PIN: PC only
                return self.send_text(404, "Not found")
            self.get_routes()

        def change_route(self, method, path):
            if method != "POST" or path not in self.POSTS:
                return self.send_json(403, {"error": "The phone page can only read and add notes. "
                                                     "Change this on the PC."})
            if path == "/api/login":
                return self.with_json(self.post_login)
            if not self.logged_in():
                return self.send_json(401, {"error": "Type the PIN first.", "login": True})
            if path == "/api/logout":
                return self.with_json(self.post_logout)
            return self.with_json(self.post_note)

        def post_login(self, data, conn):
            if set(data) != {"pin"} or not isinstance(data["pin"], str) or len(data["pin"]) > 20:
                raise self.BadInput("Send the 6-digit PIN.")
            verdict, token = get_phone().login(data["pin"].strip())
            if verdict == "ok":
                cookie = "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (COOKIE, token, SESSION_DAYS * 86400)
                return 200, {"ok": True}, {"Set-Cookie": cookie}
            if verdict == "locked":
                return 429, {"error": "Too many wrong PINs. Wait %s, or press New PIN on the PC's Settings tab."
                                      % wait_words(get_phone().lock_left())}
            return 401, {"error": "Wrong PIN."}

        def post_logout(self, data, conn):
            get_phone().logout(self.cookie())
            return 200, {"ok": True}, {"Set-Cookie": "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict" % COOKIE}

    return PhoneHandler
