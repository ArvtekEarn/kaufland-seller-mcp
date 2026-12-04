"""Small Kaufland Marketplace Seller API v2 client: GET only, HMAC-signed, buyer personal data removed.

One seller account covers every Kaufland storefront (de, at, cz, sk, pl, fr, it, es, nl). The seller
creates a Client Key and Secret Key on the seller portal's API settings page. Both stay on this machine.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from . import __version__

DEFAULT_BASE = "https://sellerapi.kaufland.com/v2"
STOREFRONTS = ("de", "at", "cz", "sk", "pl", "fr", "it", "es", "nl")

# Buyer personal data (from every address/buyer schema in Kaufland's published spec) never leaves
# this process. City and country are kept so sales can still be analysed by region.
PII_KEYS = {
    "first_name", "last_name", "company_name", "street", "house_number", "postcode",
    "postal_code", "additional_field", "address_additional", "phone", "phone_number", "email",
    "email_address", "fallback_email", "dhl_post_number",
}


def strip_pii(obj: Any) -> Any:
    """Return a copy with personal data removed (nested dicts and lists included)."""
    if isinstance(obj, dict):
        return {k: strip_pii(v) for k, v in obj.items() if k not in PII_KEYS}
    if isinstance(obj, list):
        return [strip_pii(v) for v in obj]
    return obj


def sign(method: str, uri: str, body: str, timestamp: int, secret: str) -> str:
    """Kaufland's request signature: HMAC-SHA256 over method, full URI, body, timestamp."""
    msg = "\n".join([method, uri, body, str(timestamp)])
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


try:  # mcp >= 2 only shows the message of a ToolError to the client
    from mcp.server.mcpserver.exceptions import ToolError as _Base
except ImportError:  # mcp 1.x
    try:
        from mcp.server.fastmcp.exceptions import ToolError as _Base
    except ImportError:
        _Base = RuntimeError


class KauflandError(_Base):
    pass


@dataclass
class Credentials:
    client_key: str
    secret_key: str
    base_url: str = DEFAULT_BASE
    user_agent: str = f"kaufland-seller-mcp/{__version__}"
    partner_client_key: str | None = None
    partner_secret_key: str | None = None
    default_storefront: str | None = None


def load_credentials(env: dict[str, str] | None = None) -> Credentials | None:
    """KAUFLAND_CLIENT_KEY and KAUFLAND_SECRET_KEY (required); optional KAUFLAND_STOREFRONT
    (default storefront, e.g. de), KAUFLAND_USER_AGENT, KAUFLAND_API_URL, and, for registered
    technology partners, KAUFLAND_PARTNER_CLIENT_KEY / KAUFLAND_PARTNER_SECRET_KEY."""
    env = dict(os.environ if env is None else env)
    ck, sk = env.get("KAUFLAND_CLIENT_KEY", ""), env.get("KAUFLAND_SECRET_KEY", "")
    if not ck or not sk:
        return None
    sf = (env.get("KAUFLAND_STOREFRONT") or "").lower() or None
    if sf and sf not in STOREFRONTS:
        raise KauflandError(f"KAUFLAND_STOREFRONT '{sf}' unknown; one of {', '.join(STOREFRONTS)}.")
    return Credentials(
        ck, sk, (env.get("KAUFLAND_API_URL") or DEFAULT_BASE).rstrip("/"),
        env.get("KAUFLAND_USER_AGENT") or f"kaufland-seller-mcp/{__version__}",
        env.get("KAUFLAND_PARTNER_CLIENT_KEY") or None,
        env.get("KAUFLAND_PARTNER_SECRET_KEY") or None, sf)


class KauflandClient:
    def __init__(self, creds: Credentials | None = None, http: httpx.Client | None = None,
                 keep_pii: bool | None = None, clock: Callable[[], float] = time.time):
        self.creds = load_credentials() if creds is None else creds
        if keep_pii is None:
            keep_pii = os.environ.get("KAUFLAND_KEEP_PII", "") == "1"
        self.keep_pii = keep_pii
        self.http = http or httpx.Client(timeout=30)
        self.clock = clock

    def _creds(self) -> Credentials:
        if self.creds is None:
            raise KauflandError("Not configured. Set KAUFLAND_CLIENT_KEY and KAUFLAND_SECRET_KEY "
                                "(seller portal > Settings > API).")
        return self.creds

    def storefront(self, sf: str | None) -> str | None:
        sf = (sf or self._creds().default_storefront or "").lower() or None
        if sf and sf not in STOREFRONTS:
            raise KauflandError(f"Unknown storefront '{sf}'; one of {', '.join(STOREFRONTS)}.")
        return sf

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        c = self._creds()
        clean: list[tuple[str, str]] = []
        for k, v in (params or {}).items():
            if v is None:
                continue
            if isinstance(v, bool):
                clean.append((k, str(v).lower()))
            elif isinstance(v, (list, tuple)):
                clean.extend((k, str(x)) for x in v)
            else:
                clean.append((k, str(v)))
        url = str(httpx.URL(c.base_url + path, params=clean))
        ts = int(self.clock())
        headers = {
            "Accept": "application/json", "User-Agent": c.user_agent,
            "Shop-Client-Key": c.client_key, "Shop-Timestamp": str(ts),
            "Shop-Signature": sign("GET", url, "", ts, c.secret_key),
        }
        if c.partner_client_key and c.partner_secret_key:
            headers["Shop-Partner-Client-Key"] = c.partner_client_key
            headers["Shop-Partner-Signature"] = sign("GET", url, "", ts, c.partner_secret_key)
        r = self.http.get(url, headers=headers)
        if r.status_code == 401:
            raise KauflandError("Keys refused (401): check KAUFLAND_CLIENT_KEY / KAUFLAND_SECRET_KEY "
                                "and that this machine's clock is right (±5 min).")
        if r.status_code == 403:
            raise KauflandError(f"Not allowed to call {path} (403): {r.text[:200]}")
        if r.status_code == 429:
            raise KauflandError(f"Rate limit hit; retry after {r.headers.get('Retry-After', '?')} s.")
        if r.status_code == 404:
            return {}
        if r.status_code >= 400:
            raise KauflandError(f"Kaufland error {r.status_code}: {r.text[:300]}")
        data = r.json() if r.content else {}
        return data if self.keep_pii else strip_pii(data)
