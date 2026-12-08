"""Screenshots of every tab with headless Microsoft Edge (not a test: run it by hand, then LOOK at the pictures).

    python tests/shots.py [--out specs/shots] [--only normal|empty]

Builds a normal and an empty data folder from tests/fakedata.py, starts the real server on test port 5596 for
each (no phone, no background work, WNA_NOW = fakedata.NOW), and takes a full-page picture of every tab at
desktop width (1366) and phone width (390). Pictures go to <out>/s5-normal and <out>/s5-empty.

Edge's --screenshot flag cannot make a true 390 px page (it keeps a wider minimum window), so Edge is driven
through its DevTools port (5597, this PC only) with device emulation. Standard library only: the few lines of
WebSocket needed are written out below.

For every picture it also reports: JavaScript errors, a page wider than the screen (sideways scrolling), and
an error box on the page. Exit code 1 when any of those was found.
"""
import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import fakedata  # noqa: E402
from wna.timeutil import iso  # noqa: E402

PORT, DEBUG_PORT = 5596, 5597
TABS = ["overview", "market", "category", "me", "besttimes", "months", "products", "future", "live", "notes", "import", "settings"]
SIZES = [("desktop", 1366, 900, False), ("phone", 390, 844, True)]
EDGE_PLACES = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
               r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]


class DevTools:
    """A very small DevTools client: one WebSocket, JSON messages, replies matched by id."""

    def __init__(self, ws_url):
        rest = ws_url[len("ws://"):]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, hostport, key)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.sock.recv(1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("Edge refused the DevTools connection: %r" % head[:200])
        self.next_id = 0
        self.events = []

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(min(65536, n - len(buf)))
            if not chunk:
                raise RuntimeError("Edge closed the DevTools connection")
            buf += chunk
        return buf

    def _frame(self):
        b1, b2 = self._read(2)
        size = b2 & 0x7F
        if size == 126:
            size = struct.unpack(">H", self._read(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", self._read(8))[0]
        data = self._read(size)
        return b1 & 0x80, b1 & 0x0F, data

    def _message(self):
        parts = []
        while True:
            fin, op, data = self._frame()
            if op == 9:                                    # ping -> pong
                self._send(data, 10)
                continue
            if op == 8:
                raise RuntimeError("Edge closed the DevTools connection")
            if op in (0, 1, 2):
                parts.append(data)
                if fin:
                    return json.loads(b"".join(parts).decode("utf-8"))

    def _send(self, data, op=1):
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | op])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def call(self, method, **params):
        self.next_id += 1
        mine = self.next_id
        self._send(json.dumps({"id": mine, "method": method, "params": params}).encode("utf-8"))
        while True:
            msg = self._message()
            if msg.get("id") == mine:
                if "error" in msg:
                    raise RuntimeError("%s: %s" % (method, msg["error"]))
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)

    def js(self, expression):
        out = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        return out.get("result", {}).get("value")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def start_server(folder):
    env = dict(os.environ)
    env["WNA_NOW"] = iso(fakedata.NOW)
    env["WNA_NEWSBOT_DB"] = str(Path(folder) / "no-such-newsbot.db")
    env.pop("WNA_DATA", None)
    proc = subprocess.Popen([sys.executable, "-m", "wna.server", "--port", str(PORT), "--data", str(folder),
                             "--no-phone", "--no-background"], cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/api/status" % PORT, timeout=2).read()
            return proc
        except OSError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("the test server did not start on port %d" % PORT)


def start_edge(profile):
    exe = next((p for p in EDGE_PLACES if os.path.exists(p)), None)
    if not exe:
        raise RuntimeError("Microsoft Edge was not found")
    proc = subprocess.Popen([exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                             "--disable-extensions", "--hide-scrollbars", "--remote-debugging-address=127.0.0.1",
                             "--remote-debugging-port=%d" % DEBUG_PORT, "--user-data-dir=%s" % profile,
                             "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            pages = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % DEBUG_PORT, timeout=2).read())
            page = [p for p in pages if p.get("type") == "page"]
            if page:
                return proc, page[0]["webSocketDebuggerUrl"]
        except OSError:
            pass
        time.sleep(0.2)
    proc.kill()
    raise RuntimeError("Edge did not open its DevTools port")


def shoot(dev, case, out_dir, problems, dark=False):
    for label, width, height, mobile in SIZES:
        dev.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)
        dev.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme",
                                                          "value": "dark" if dark else "light"}])
        for n, tab in enumerate(TABS if not dark else ["overview", "category", "besttimes"]):
            dev.events.clear()
            dev.call("Page.navigate", url="about:blank")
            dev.call("Page.navigate", url="http://127.0.0.1:%d/?shot=%s%d#%s" % (PORT, label, n, tab))
            ready = False
            for _ in range(150):
                time.sleep(0.1)
                ready = dev.js("(function(){var m=document.getElementById('main');return !!m && document.readyState==='complete'"
                               " && !m.classList.contains('loading') && m.children.length>0"
                               " && !(m.children.length===1 && /Loading/.test(m.textContent));})()")
                if ready:
                    break
            time.sleep(0.4)
            name = "%s-%s%s.png" % (label, "dark-" if dark else "", tab)
            info = dev.js("(function(){var d=document.documentElement;var w=[].slice.call(document.querySelectorAll('.warnbox'))"
                          ".filter(function(x){return /could not be shown/.test(x.textContent);}).map(function(x){return x.textContent;});"
                          "return {sw:d.scrollWidth,iw:window.innerWidth,h:Math.max(d.scrollHeight,document.body.scrollHeight),"
                          "err:w,tab:location.hash};})()") or {}
            if not ready:
                problems.append("%s/%s: the page never finished loading" % (case, name))
            if info.get("sw", 0) > info.get("iw", width) + 1:
                problems.append("%s/%s: page is %d px wide on a %d px screen (sideways scrolling)"
                                % (case, name, info["sw"], info["iw"]))
            for text in info.get("err") or []:
                problems.append("%s/%s: error box: %s" % (case, name, text[:200]))
            for ev in dev.events:
                if ev["method"] == "Runtime.exceptionThrown":
                    d = ev["params"]["exceptionDetails"]
                    problems.append("%s/%s: JavaScript error: %s" % (case, name, (d.get("exception") or {}).get("description") or d.get("text")))
                elif ev["method"] == "Log.entryAdded" and ev["params"]["entry"].get("level") == "error":
                    problems.append("%s/%s: browser error: %s" % (case, name, ev["params"]["entry"].get("text")))
            full = min(int(info.get("h") or height), 12000)
            shot = dev.call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                            clip={"x": 0, "y": 0, "width": width, "height": max(full, height), "scale": 1})
            (out_dir / name).write_bytes(base64.b64decode(shot["data"]))
            print("  %s/%s  %dx%d" % (case, name, width, max(full, height)), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "specs" / "shots"))
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="wna-shots-"))
    problems = []
    edge = server = dev = None
    try:
        edge, ws = start_edge(work / "edge-profile")
        dev = DevTools(ws)
        for domain in ("Page", "Runtime", "Log"):
            dev.call(domain + ".enable")
        for case in ("normal", "empty"):
            if args.only and args.only != case:
                continue
            folder = work / case
            conn, _ = fakedata.new_db(folder) if case == "empty" else fakedata.build(folder=folder)
            conn.close()
            out_dir = Path(args.out) / ("s5-" + case)
            out_dir.mkdir(parents=True, exist_ok=True)
            server = start_server(folder)
            try:
                shoot(dev, case, out_dir, problems)
                if case == "normal":
                    shoot(dev, case, out_dir, problems, dark=True)
            finally:
                server.kill()
                server.wait(timeout=10)
                server = None
    finally:
        if dev:
            try:
                dev.call("Browser.close")
            except Exception:
                pass
            dev.close()
        if edge:
            try:
                edge.wait(timeout=10)
            except subprocess.TimeoutExpired:
                edge.kill()
        if server:
            server.kill()
        time.sleep(0.5)
        shutil.rmtree(work, ignore_errors=True)
    print("\n%d problem(s) found by the script" % len(problems))
    for p in problems:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
