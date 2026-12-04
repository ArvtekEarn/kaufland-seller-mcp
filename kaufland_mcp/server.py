"""MCP tools. All read-only: nothing here can send, cancel, refund, reprice or change stock."""
from __future__ import annotations

from collections import Counter
from typing import Literal

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .client import KauflandClient, KauflandError

mcp = _Server(
    "kaufland-seller",
    instructions=(
        "Read-only access to the user's own seller account on Kaufland Global Marketplace "
        "(storefronts de, at, cz, sk, pl, fr, it, es, nl). Tools: orders and order units, offers "
        "(units), buy box ranking per product, returns, customer tickets and messages, invoices, "
        "category fees, and a sales overview across storefronts. Money amounts are integer cents "
        "of the given currency. Buyer names, addresses, e-mails and phone numbers are removed "
        "before results reach you."
    ),
)

_client: KauflandClient | None = None


def client() -> KauflandClient:
    global _client
    if _client is None:
        _client = KauflandClient()
    return _client


Storefront = Literal["de", "at", "cz", "sk", "pl", "fr", "it", "es", "nl"]
Fulfillment = Literal["fulfilled_by_kaufland", "fulfilled_by_merchant"]
OrderUnitStatus = Literal["cancelled", "need_to_be_sent", "open", "received", "returned",
                          "returned_paid", "sent", "sent_and_autopaid"]
ReturnStatus = Literal["return_requested", "label_generated", "package_sent", "package_received",
                       "label_deleted"]
ReturnUnitStatus = Literal["need_to_be_returned", "return_arrived", "return_accepted",
                           "return_rejected", "return_closed", "return_in_repair",
                           "return_in_clarification"]
TicketStatus = Literal["opened", "buyer_closed", "seller_closed", "both_closed",
                       "customer_service_closed_final"]


def _sf(storefront: str | None) -> str | None:
    return client().storefront(storefront)


@mcp.tool()
def list_storefronts() -> dict:
    """The Kaufland storefronts (countries) and the locales the API knows."""
    return {"storefronts": client().get("/info/storefront"), "locales": client().get("/info/locale")}


@mcp.tool()
def list_orders(storefront: Storefront | None = None, created_from: str | None = None,
                units_updated_from: str | None = None, fulfillment_type: Fulfillment | None = None,
                limit: int = 30, offset: int = 0) -> dict:
    """Orders (GET /orders). Dates ISO 8601, e.g. 2026-12-01T00:00:00Z. limit <= 100;
    page with offset (response has pagination.total)."""
    return client().get("/orders", {
        "storefront": _sf(storefront), "ts_created_from_iso": created_from,
        "ts_units_updated_from_iso": units_updated_from, "fulfillment_type": fulfillment_type,
        "limit": min(limit, 100), "offset": offset})


@mcp.tool()
def get_order(id_order: str, with_invoices: bool = True) -> dict:
    """One order with its units, prices and shipping city/country (GET /orders/{id_order})."""
    return client().get(f"/orders/{id_order}",
                        {"embedded": "order_invoices" if with_invoices else None})


@mcp.tool()
def list_order_units(storefront: Storefront | None = None,
                     status: list[OrderUnitStatus] | None = None, id_offer: str | None = None,
                     created_from: str | None = None, updated_from: str | None = None,
                     fulfillment_type: Fulfillment | None = None,
                     sort: Literal["ts_created:desc", "ts_updated:desc"] = "ts_created:desc",
                     limit: int = 30, offset: int = 0) -> dict:
    """Order units, one per item sold (GET /order-units): status, price and revenue in cents,
    delivery deadline. status need_to_be_sent = still to ship. limit <= 100."""
    return client().get("/order-units", {
        "storefront": _sf(storefront), "status": status, "id_offer": id_offer,
        "ts_created_from_iso": created_from, "ts_updated_from_iso": updated_from,
        "fulfillment_type": fulfillment_type, "sort": sort, "limit": min(limit, 100),
        "offset": offset})


@mcp.tool()
def get_order_unit(id_order_unit: str) -> dict:
    """One order unit with its tickets, return and delivery details (GET /order-units/{id})."""
    return client().get(f"/order-units/{id_order_unit}",
                        {"embedded": ["tickets", "return_unit", "delivery"]})


@mcp.tool()
def list_offers(storefront: Storefront | None = None, id_offer: str | None = None,
                ean: str | None = None, id_product: int | None = None,
                fulfillment_type: Fulfillment | None = None, with_product: bool = True,
                limit: int = 30, offset: int = 0) -> dict:
    """The seller's offers ("units"): price and minimum price in cents, stock (amount), condition,
    handling time, is_live (GET /units). limit <= 100."""
    return client().get("/units", {
        "storefront": _sf(storefront), "id_offer": id_offer, "ean": ean,
        "id_product": id_product, "fulfillment_type": fulfillment_type,
        "embedded": "products" if with_product else None, "limit": min(limit, 100),
        "offset": offset})


@mcp.tool()
def get_offer(id_unit: int, storefront: Storefront | None = None) -> dict:
    """One offer (unit) in detail (GET /units/{id_unit})."""
    return client().get(f"/units/{id_unit}", {"storefront": _sf(storefront),
                                              "embedded": "products"})


@mcp.tool()
def buybox_ranking(id_product: int, storefront: Storefront | None = None,
                   condition: str | None = None, limit: int = 10) -> dict:
    """Offers on one product ranked for the buy box, yours and competitors', to compare prices
    (GET /buybox). limit <= 20. Find id_product with product_by_ean."""
    return client().get("/buybox", {"id_product": id_product, "storefront": _sf(storefront),
                                    "condition": condition, "limit": min(limit, 20)})


@mcp.tool()
def product_by_ean(ean: str, storefront: Storefront | None = None,
                   with_offers: bool = False) -> dict:
    """A Kaufland catalogue product by EAN: id_product, title, category (GET /products/ean/{ean})."""
    return client().get(f"/products/ean/{ean}", {
        "storefront": _sf(storefront),
        "embedded": ["category", "units"] if with_offers else "category"})


@mcp.tool()
def list_returns(storefront: Storefront | None = None, status: ReturnStatus | None = None,
                 created_from: str | None = None, updated_from: str | None = None,
                 tracking_code: str | None = None, fulfillment_type: Fulfillment | None = None,
                 limit: int = 30, offset: int = 0) -> dict:
    """Returns (GET /returns). limit <= 100."""
    return client().get("/returns", {
        "storefront": _sf(storefront), "status": status, "ts_created_from_iso": created_from,
        "ts_updated_from_iso": updated_from, "tracking_code": tracking_code,
        "fulfillment_type": fulfillment_type, "sort": "ts_created:desc",
        "limit": min(limit, 100), "offset": offset})


@mcp.tool()
def list_return_units(storefront: Storefront | None = None,
                      status: list[ReturnUnitStatus] | None = None,
                      created_from: str | None = None, limit: int = 30, offset: int = 0) -> dict:
    """Returned items with their reason and state (GET /return-units), e.g. return_arrived =
    waiting for your decision."""
    return client().get("/return-units", {
        "storefront": _sf(storefront), "status": status, "ts_created_from_iso": created_from,
        "sort": "ts_created:desc", "limit": min(limit, 100), "offset": offset})


@mcp.tool()
def list_tickets(storefront: Storefront | None = None, status: list[TicketStatus] | None = None,
                 open_reason: str | None = None, topic: str | None = None,
                 created_from: str | None = None, updated_from: str | None = None,
                 limit: int = 30, offset: int = 0) -> dict:
    """Customer service tickets (GET /tickets), e.g. status opened = needs an answer.
    limit <= 30."""
    return client().get("/tickets", {
        "storefront": _sf(storefront), "status": status, "open_reason": open_reason,
        "topic": topic, "ts_created_from_iso": created_from, "ts_updated_from_iso": updated_from,
        "sort": "ts_updated_iso:desc", "limit": min(limit, 30), "offset": offset})


@mcp.tool()
def get_ticket(id_ticket: str) -> dict:
    """One ticket with its messages, product and order units (GET /tickets/{id_ticket}).
    Message text is shown as written."""
    return client().get(f"/tickets/{id_ticket}",
                        {"embedded": ["messages", "product", "order_units"]})


@mcp.tool()
def list_ticket_messages(created_from: str | None = None, limit: int = 30,
                         offset: int = 0) -> dict:
    """Latest ticket messages across all tickets (GET /tickets/messages). limit <= 30."""
    return client().get("/tickets/messages", {
        "ts_created_from_iso": created_from, "sort": "ts_created_iso:desc",
        "limit": min(limit, 30), "offset": offset})


@mcp.tool()
def list_order_invoices(storefront: Storefront | None = None, created_from: str | None = None,
                        limit: int = 30, offset: int = 0) -> dict:
    """Invoices uploaded for orders (GET /order-invoices), e.g. to find orders still missing one."""
    return client().get("/order-invoices", {
        "storefront": _sf(storefront), "ts_created_from_iso": created_from,
        "limit": min(limit, 100), "offset": offset})


@mcp.tool()
def category_fees(q: str, storefront: Storefront | None = None, limit: int = 20) -> dict:
    """Search categories by name: Kaufland's commission (variable_fee %, fixed_fee) and VAT
    per category (GET /categories)."""
    return client().get("/categories", {"q": q, "storefront": _sf(storefront),
                                        "limit": min(limit, 100)})


@mcp.tool()
def sales_overview(created_from: str, storefront: Storefront | None = None,
                   max_units: int = 2000) -> dict:
    """Order units created since created_from (ISO 8601): count and gross revenue per status,
    per storefront, and the top offers. Reads up to max_units units (100 per call).
    Revenue is in the units' currency, converted from cents."""
    by_status: Counter = Counter()
    by_sf: Counter = Counter()
    revenue: Counter = Counter()
    offers: Counter = Counter()
    seen, total, offset = 0, None, 0
    while seen < max_units:
        page = client().get("/order-units", {
            "storefront": _sf(storefront), "ts_created_from_iso": created_from,
            "sort": "ts_created:desc", "limit": 100, "offset": offset})
        units = page.get("data", []) if isinstance(page, dict) else []
        total = (page.get("pagination") or {}).get("total", total) if isinstance(page, dict) else total
        for u in units:
            st = u.get("status", "?")
            by_status[st] += 1
            by_sf[u.get("storefront", "?")] += 1
            if st not in ("cancelled", "returned", "returned_paid"):
                cents = u.get("revenue_gross", u.get("price")) or 0
                revenue[u.get("currency", "?")] += int(cents)
                offers[u.get("id_offer", "?")] += 1
        seen += len(units)
        offset += len(units)
        if len(units) < 100:
            break
    return {"units_read": seen, "total": total, "complete": total is None or seen >= total,
            "by_status": dict(by_status), "by_storefront": dict(by_sf),
            "revenue_gross_excluding_cancelled_and_returned": {
                cur: round(c / 100, 2) for cur, c in revenue.items()},
            "top_offers": offers.most_common(10)}


def check() -> int:
    """`kaufland-seller-mcp --check`: verify the keys with one signed read, without the AI."""
    try:
        client().get("/status/ping")
        sfs = client().get("/info/storefront")
        n = len(sfs.get("data", [])) if isinstance(sfs, dict) else "?"
        units = client().get("/units", {"limit": 1})
        tot = (units.get("pagination") or {}).get("total", "?") if isinstance(units, dict) else "?"
    except KauflandError as e:
        print(f"FAILED: {e}")
        return 1
    print(f"OK: keys accepted; {n} storefronts; {tot} offers on the account.")
    return 0


def main() -> None:
    import sys
    if "--check" in sys.argv[1:]:
        raise SystemExit(check())
    if "--version" in sys.argv[1:]:
        from . import __version__
        print(__version__)
        return
    mcp.run()


if __name__ == "__main__":
    main()
