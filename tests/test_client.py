"""Signature, auth headers, PII stripping, config errors."""
import httpx
import pytest
import respx

from kaufland_mcp.client import (Credentials, KauflandClient, KauflandError, load_credentials,
                                 sign, strip_pii)

CK, SK = "7bffc16ba2cc5ac1cbf527d6fa39263", "a7d0cb1da1ddbc86c96ee5fedd341b7d8ebfbb2f5c83cfe0909f4e57f05dd403"


def test_signature_matches_kaufland_published_example():
    # sellerapi.kaufland.com/?page=rest-api#signing-requests
    assert sign("POST", "https://sellerapi.kaufland.com/v2/units/", "", 1411055926, SK) == \
        "da0b65f51c0716c1d3fa658b7eaf710583630a762a98c9af8e9b392bd9df2e2a"


def test_get_sends_signed_headers_over_full_uri_with_query():
    c = KauflandClient(Credentials(CK, SK), keep_pii=False, clock=lambda: 1700000000)
    with respx.mock() as m:
        route = m.get(url__startswith="https://sellerapi.kaufland.com/v2/order-units").mock(
            return_value=httpx.Response(200, json={"data": []}))
        c.get("/order-units", {"status": ["open", "need_to_be_sent"], "limit": 5, "x": None})
        req = route.calls.last.request
    url = str(req.url)
    assert url == "https://sellerapi.kaufland.com/v2/order-units?status=open&status=need_to_be_sent&limit=5"
    h = req.headers
    assert h["Shop-Client-Key"] == CK and h["Shop-Timestamp"] == "1700000000"
    assert h["Shop-Signature"] == sign("GET", url, "", 1700000000, SK)
    assert h["Accept"] == "application/json"
    assert h["User-Agent"].startswith("kaufland-seller-mcp/")
    assert "Shop-Partner-Client-Key" not in h


def test_partner_headers_when_configured():
    creds = Credentials(CK, SK, partner_client_key="p" * 32, partner_secret_key="q" * 64)
    c = KauflandClient(creds, clock=lambda: 1700000000)
    with respx.mock() as m:
        route = m.get(url__startswith="https://sellerapi.kaufland.com").mock(
            return_value=httpx.Response(200, json={}))
        c.get("/status/ping")
        h = route.calls.last.request.headers
    url = "https://sellerapi.kaufland.com/v2/status/ping"
    assert h["Shop-Partner-Client-Key"] == "p" * 32
    assert h["Shop-Partner-Signature"] == sign("GET", url, "", 1700000000, "q" * 64)


def test_strip_pii_keeps_city_and_country():
    unit = {"id_order_unit": 1, "price": 1999, "buyer": {"id_buyer": 9, "email": "a@b.de"},
            "shipping_address": {"first_name": "Max", "last_name": "Muster", "street": "Weg",
                                 "house_number": "3", "postcode": "10115", "city": "Berlin",
                                 "phone": "0301", "country": "DE", "additional_field": "2. OG",
                                 "company_name": "ACME"}}
    out = strip_pii(unit)
    assert out["shipping_address"] == {"city": "Berlin", "country": "DE"}
    assert out["buyer"] == {"id_buyer": 9} and out["price"] == 1999


def test_errors_are_readable():
    c = KauflandClient(Credentials(CK, SK))
    with respx.mock() as m:
        m.get(url__startswith="https://sellerapi.kaufland.com").mock(return_value=httpx.Response(401))
        with pytest.raises(KauflandError, match="clock"):
            c.get("/units")
    with pytest.raises(KauflandError, match="KAUFLAND_CLIENT_KEY"):
        KauflandClient(None).get("/units") if load_credentials({}) is None else None


def test_load_credentials():
    assert load_credentials({}) is None
    c = load_credentials({"KAUFLAND_CLIENT_KEY": CK, "KAUFLAND_SECRET_KEY": SK,
                          "KAUFLAND_STOREFRONT": "CZ"})
    assert c.default_storefront == "cz" and c.base_url.endswith("/v2")
    with pytest.raises(KauflandError):
        load_credentials({"KAUFLAND_CLIENT_KEY": CK, "KAUFLAND_SECRET_KEY": SK,
                          "KAUFLAND_STOREFRONT": "uk"})
