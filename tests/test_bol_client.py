import json
from datetime import date

import httpx
import pytest

from app.plugins.bol.auth import TokenProvider
from app.plugins.bol.client import BolClient
from app.plugins.bol.config import CLIENT_ID_KEY, CLIENT_SECRET_KEY, DEMO_BASE, LIVE_BASE, BolConfig
from app.core.security import encrypt_field
from app.plugins.bol.errors import BolAPIError, BolAuthError, BolRateLimitError

CONFIG = BolConfig(client_id="id", client_secret="sec")


class Clock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now


def make(handler, config=CONFIG, clock=None, sleeps=None):
    clock = clock or Clock()
    sleeps = sleeps if sleeps is not None else []
    return BolClient(config, transport=httpx.MockTransport(handler), clock=clock, sleep=sleeps.append)


def api(token_calls=None, orders=None):
    def handler(req):
        if req.url.host == "login.bol.com":
            if token_calls is not None: token_calls.append(req)
            return httpx.Response(200, json={"access_token": f"tok{len(token_calls or [])}", "expires_in": 299})
        return orders(req)
    return handler


def test_config_parsing_and_encryption():
    c = BolConfig.from_settings({CLIENT_ID_KEY: " id ", CLIENT_SECRET_KEY: encrypt_field("s3"), "bol_use_demo": "true",
                                 "bol_marketplace_country": "be", "bol_sku_source": "EAN"})
    assert (c.client_id, c.client_secret, c.use_demo, c.country, c.sku_source) == ("id", "s3", True, "BE", "ean")
    assert c.configured and c.base_url == DEMO_BASE
    d = BolConfig.from_settings({})
    assert not d.configured and d.base_url == LIVE_BASE and d.country == "NL" and d.auto_sync and not d.import_fbb
    assert BolConfig.from_settings({"bol_marketplace_country": "XX", "bol_sku_source": "zzz"}).sku_source == "reference"


def test_token_is_cached_then_refreshed_after_expiry_and_sent_with_basic_auth():
    calls, clock = [], Clock()
    seen = []
    client = make(api(calls, lambda r: (seen.append(r.headers["authorization"]), httpx.Response(200, json={"orders": []}))[1]), clock=clock)
    list(client.open_orders()); list(client.open_orders())
    assert len(calls) == 1 and calls[0].url.params["grant_type"] == "client_credentials"
    assert calls[0].headers["authorization"].startswith("Basic ")
    clock.now = 400
    list(client.open_orders())
    assert len(calls) == 2 and seen == ["Bearer tok1", "Bearer tok1", "Bearer tok2"]


def test_401_invalidates_the_token_and_retries_once():
    calls, state = [], {"n": 0}
    def orders(req):
        state["n"] += 1
        return httpx.Response(401) if state["n"] == 1 else httpx.Response(200, json={"orders": []})
    assert list(make(api(calls, orders)).open_orders()) == [] and len(calls) == 2


def test_refused_credentials_raise_auth_error_without_leaking_secrets():
    client = make(lambda r: httpx.Response(401, json={"error": "invalid_client"}))
    with pytest.raises(BolAuthError) as exc:
        list(client.open_orders())
    assert "sec" not in str(exc.value)


def test_pagination_stops_on_empty_page_and_sends_filters():
    pages = {1: [{"orderId": "A"}, {"orderId": "B"}], 2: [{"orderId": "C"}]}
    seen = []
    def orders(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"orders": pages.get(int(req.url.params["page"]), [])})
    got = [o["orderId"] for o in make(api([], orders)).open_orders("2026-01-01")]
    assert got == ["A", "B", "C"] and len(seen) == 3
    assert seen[0]["latest-change-date"] == "2026-01-01" and seen[0]["status"] == "OPEN"


def test_429_waits_retry_after_then_succeeds():
    sleeps, state = [], {"n": 0}
    def orders(req):
        state["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "3"}) if state["n"] < 3 else httpx.Response(200, json={"orders": []})
    assert list(make(api([], orders), sleeps=sleeps).open_orders()) == [] and sleeps == [3.0, 3.0]


def test_persistent_429_and_5xx_are_mapped_and_retryable():
    with pytest.raises(BolRateLimitError) as e1:
        list(make(api([], lambda r: httpx.Response(429))).open_orders())
    assert e1.value.retryable
    with pytest.raises(BolAPIError) as e2:
        list(make(api([], lambda r: httpx.Response(503, json={"title": "down"}))).open_orders())
    assert e2.value.retryable and e2.value.status_code == 503


def test_4xx_is_not_retryable_and_message_comes_from_body():
    with pytest.raises(BolAPIError) as exc:
        make(api([], lambda r: httpx.Response(404, json={"title": "Not found", "detail": "No such order"}))).get_order("X1")
    assert str(exc.value) == "No such order" and not exc.value.retryable


def test_network_error_is_mapped():
    def boom(req):
        if req.url.host == "login.bol.com": return httpx.Response(200, json={"access_token": "t", "expires_in": 300})
        raise httpx.ConnectError("x")
    with pytest.raises(BolAPIError) as exc:
        make(boom).get_order("1")
    assert exc.value.retryable


def test_unconfigured_client_refuses():
    with pytest.raises(BolAPIError):
        make(lambda r: httpx.Response(200), config=BolConfig()).get_order("1")


def test_order_id_is_path_quoted_and_demo_base_used():
    urls = []
    def orders(req):
        urls.append(str(req.url)); return httpx.Response(200, json={"orderId": "x"})
    make(api([], orders), config=BolConfig(client_id="i", client_secret="s", use_demo=True)).get_order("a/../b")
    assert urls == [f"{DEMO_BASE}/orders/a%2F..%2Fb"]


def test_ship_posts_items_and_transport():
    bodies = []
    def orders(req):
        bodies.append((req.method, req.url.path, json.loads(req.content), req.headers["content-type"]))
        return httpx.Response(202, json={"processStatusId": "77"})
    assert make(api([], orders)).ship(["i1", "i2"], "DHL", "TRK", "ref") == "77"
    method, path, body, ctype = bodies[0]
    assert (method, path) == ("POST", "/retailer/shipments") and "v10" in ctype
    assert body["orderItems"] == [{"orderItemId": "i1"}, {"orderItemId": "i2"}]
    assert body["transport"] == {"transporterCode": "DHL", "trackAndTrace": "TRK"} and body["shipmentReference"] == "ref"
