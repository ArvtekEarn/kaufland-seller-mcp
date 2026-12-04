"""Every tool calls a real GET operation of Kaufland's published Seller API v2 (swagger.json,
extracted 4 Dec 2026 into kaufland-get-ops.json) with query names that operation lists, and only GET."""
import asyncio
import json
import re
from pathlib import Path

import httpx
import respx

from kaufland_mcp import server
from kaufland_mcp.client import Credentials, KauflandClient

SPEC = json.loads((Path(__file__).parent / "kaufland-get-ops.json").read_text())
BASE = "https://sellerapi.kaufland.com/v2"

CALLS = {
    "list_orders": {"storefront": "de", "created_from": "2026-12-01T00:00:00Z"},
    "get_order": {"id_order": "ABC123"},
    "list_order_units": {"status": ["need_to_be_sent"], "storefront": "cz"},
    "get_order_unit": {"id_order_unit": "123"},
    "list_offers": {"ean": "4006381333931"},
    "get_offer": {"id_unit": 77},
    "buybox_ranking": {"id_product": 555},
    "product_by_ean": {"ean": "4006381333931", "with_offers": True},
    "list_returns": {"status": "return_requested"},
    "list_return_units": {"status": ["return_arrived"]},
    "list_tickets": {"status": ["opened"]},
    "get_ticket": {"id_ticket": "t1"},
    "list_ticket_messages": {},
    "list_order_invoices": {"created_from": "2026-11-01T00:00:00Z"},
    "category_fees": {"q": "laptop"},
    "sales_overview": {"created_from": "2026-11-01T00:00:00Z"},
}


def _op(path):
    for tmpl, params in SPEC.items():
        if re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", tmpl), path):
            return tmpl, set(params)
    return None, set()


def test_every_tool_hits_a_spec_get_with_known_params():
    server._client = KauflandClient(Credentials("c" * 32, "s" * 64), keep_pii=False)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith=BASE).mock(return_value=httpx.Response(200, json={}))
        for tool, args in CALLS.items():
            route.calls.reset()
            asyncio.run(server.mcp.call_tool(tool, args))
            assert route.calls, tool
            for call in route.calls:
                req = call.request
                assert req.method == "GET"
                path = req.url.path.removeprefix("/v2")
                tmpl, allowed = _op(path)
                assert tmpl, (tool, path)
                unknown = set(req.url.params) - allowed
                assert not unknown, (tool, tmpl, unknown)
    server._client = None


def test_storefront_list_tool_hits_info_endpoints():
    server._client = KauflandClient(Credentials("c" * 32, "s" * 64))
    with respx.mock() as mock:
        r1 = mock.get(f"{BASE}/info/storefront").mock(return_value=httpx.Response(200, json={"data": ["de"]}))
        r2 = mock.get(f"{BASE}/info/locale").mock(return_value=httpx.Response(200, json={"data": []}))
        asyncio.run(server.mcp.call_tool("list_storefronts", {}))
        assert r1.called and r2.called
    server._client = None


def test_tool_count_and_read_only_names():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert len(names) == 17
    assert not any(w in n for n in names
                   for w in ("update", "send", "cancel", "refund", "delete", "create", "patch"))


def test_sales_overview_pages_and_sums():
    pages = [{"data": [{"status": "sent", "storefront": "de", "currency": "EUR",
                        "revenue_gross": 1000, "id_offer": "A"}] * 100,
              "pagination": {"offset": 0, "limit": 100, "total": 130}},
             {"data": [{"status": "cancelled", "storefront": "cz", "currency": "CZK",
                        "revenue_gross": 50000, "id_offer": "B"}] * 30,
              "pagination": {"offset": 100, "limit": 100, "total": 130}}]
    server._client = KauflandClient(Credentials("c" * 32, "s" * 64))
    with respx.mock() as mock:
        mock.get(url__startswith=f"{BASE}/order-units").mock(
            side_effect=[httpx.Response(200, json=p) for p in pages])
        res = server.sales_overview("2026-11-01T00:00:00Z")
    server._client = None
    assert res["units_read"] == 130 and res["complete"]
    assert res["by_status"] == {"sent": 100, "cancelled": 30}
    assert res["revenue_gross_excluding_cancelled_and_returned"] == {"EUR": 1000.0}
    assert res["top_offers"] == [("A", 100)]
