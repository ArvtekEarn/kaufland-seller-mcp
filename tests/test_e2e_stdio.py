"""End to end: start the real `kaufland-seller-mcp` process over stdio, talk to it with a real MCP
client, against a fake Kaufland API on localhost that verifies every signature. Checks that buyer
personal data never reaches the client and that only GET is used."""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kaufland_mcp.client import sign

CK, SK = "k" * 32, "s" * 64
SEEN = []


def _units(n):
    return {"data": [{"id_order_unit": i, "id_order": f"O{i}", "status": "need_to_be_sent",
                      "storefront": "de", "currency": "EUR", "price": 2499, "revenue_gross": 2499,
                      "id_offer": "SKU-1",
                      "buyer": {"id_buyer": 7, "email": "max@example.de"},
                      "shipping_address": {"first_name": "Max", "last_name": "Mustermann",
                                           "street": "Hauptstr.", "house_number": "5",
                                           "postcode": "10115", "city": "Berlin",
                                           "phone": "030123", "country": "DE"}}
                     for i in range(n)], "pagination": {"offset": 0, "limit": 100, "total": n}}


class FakeKaufland(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        host = f"http://127.0.0.1:{self.server.server_port}"
        ts = self.headers.get("Shop-Timestamp", "0")
        ok = (self.headers.get("Shop-Client-Key") == CK
              and abs(int(ts) - time.time()) < 300
              and self.headers.get("Shop-Signature") == sign("GET", host + self.path, "", int(ts), SK)
              and self.headers.get("User-Agent", "").startswith("kaufland-seller-mcp/"))
        SEEN.append(("GET", self.path, ok))
        if not ok:
            return self._send(401, {"message": "bad signature"})
        p = self.path.split("?")[0]
        if p == "/v2/order-units":
            return self._send(200, _units(3))
        if p == "/v2/status/ping":
            return self._send(200, {"message": "pong"})
        if p == "/v2/info/storefront":
            return self._send(200, {"data": ["de", "at", "cz"]})
        if p == "/v2/units":
            return self._send(200, {"data": [], "pagination": {"offset": 0, "limit": 1, "total": 42}})
        self._send(404, {})

    def do_POST(self):
        SEEN.append(("POST", self.path, False))
        self._send(405, {})

    do_PATCH = do_DELETE = do_PUT = do_POST


def _serve():
    srv = HTTPServer(("127.0.0.1", 0), FakeKaufland)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _env(port, **extra):
    base = {k: v for k, v in os.environ.items() if not k.startswith("KAUFLAND_")}
    return {**base, "KAUFLAND_CLIENT_KEY": CK, "KAUFLAND_SECRET_KEY": SK,
            "KAUFLAND_API_URL": f"http://127.0.0.1:{port}/v2", **extra}


def test_stdio_server_against_fake_kaufland():
    SEEN.clear()
    srv = _serve()
    params = StdioServerParameters(command=sys.executable, args=["-m", "kaufland_mcp.server"],
                                   env=_env(srv.server_port))

    async def run():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = {t.name for t in (await s.list_tools()).tools}
                one = await s.call_tool("list_order_units", {"status": ["need_to_be_sent"]})
                ov = await s.call_tool("sales_overview", {"created_from": "2026-11-01T00:00:00Z"})
                return tools, one, ov

    tools, one, ov = asyncio.run(run())
    srv.shutdown()
    assert len(tools) == 17

    def text(res):
        return json.dumps([c.model_dump() for c in res.content])

    t = text(one)
    assert "O0" in t and "Berlin" in t
    for pii in ("Mustermann", "Max", "max@example.de", "Hauptstr", "10115", "030123"):
        assert pii not in t, pii
    assert "74.97" in text(ov)
    assert SEEN and all(m == "GET" and ok for m, _, ok in SEEN), SEEN


def test_check_command():
    srv = _serve()
    out = subprocess.run([sys.executable, "-m", "kaufland_mcp.server", "--check"],
                         env=_env(srv.server_port), capture_output=True, text=True, timeout=30)
    srv.shutdown()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "OK: keys accepted; 3 storefronts; 42 offers" in out.stdout


def test_check_with_wrong_secret_fails_cleanly():
    srv = _serve()
    out = subprocess.run([sys.executable, "-m", "kaufland_mcp.server", "--check"],
                         env=_env(srv.server_port, KAUFLAND_SECRET_KEY="x" * 64),
                         capture_output=True, text=True, timeout=30)
    srv.shutdown()
    assert out.returncode == 1 and "FAILED" in out.stdout


def test_check_without_config_fails_cleanly():
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAUFLAND_")}
    out = subprocess.run([sys.executable, "-m", "kaufland_mcp.server", "--check"], env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 1 and "KAUFLAND_CLIENT_KEY" in out.stdout
