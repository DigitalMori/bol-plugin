"""Minimal bol.com Retailer API v10 client: bearer token, pagination, rate-limit backoff, error mapping."""

import logging
import time
from urllib.parse import quote
from typing import Any, Callable, Dict, Iterator, List, Optional

import httpx

from app.plugins.bol.auth import TIMEOUT_SECONDS, TokenProvider
from app.plugins.bol.config import BolConfig
from app.plugins.bol.errors import BolAPIError, BolAuthError, BolRateLimitError

logger = logging.getLogger(__name__)

MEDIA_TYPE = "application/vnd.retailer.v10+json"
MAX_PAGES = 50
MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 30.0


class BolClient:
    def __init__(
        self, config: BolConfig, transport: Optional[httpx.BaseTransport] = None,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
        tokens: Optional[TokenProvider] = None,
    ):
        self._config, self._transport, self._sleep = config, transport, sleep
        self._tokens = tokens or TokenProvider(config, transport=transport, clock=clock)

    @property
    def is_configured(self) -> bool:
        return self._config.configured

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
            message = body.get("detail") or body.get("title") if isinstance(body, dict) else None
            if not message and isinstance(body, dict) and isinstance(body.get("violations"), list) and body["violations"]:
                message = (body["violations"][0] or {}).get("reason")
        except ValueError:
            message = None
        return str(message or f"bol.com answered {response.status_code}.")[:300]

    @staticmethod
    def _wait_of(response: httpx.Response, attempt: int) -> float:
        try:
            return min(max(float(response.headers.get("Retry-After", "")), 0.0), MAX_WAIT_SECONDS)
        except ValueError:
            return min(2.0 ** attempt, MAX_WAIT_SECONDS)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self.is_configured:
            raise BolAPIError("bol.com is not configured.")
        refreshed = False
        for attempt in range(MAX_ATTEMPTS):
            headers = {"Accept": MEDIA_TYPE, "Authorization": f"Bearer {self._tokens.token()}"}
            if "json" in kwargs:
                headers["Content-Type"] = MEDIA_TYPE
            try:
                with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as http:
                    response = http.request(method, f"{self._config.base_url}{path}", headers=headers, **kwargs)
            except httpx.HTTPError as exc:
                logger.warning("bol request failed: %s", exc.__class__.__name__)
                raise BolAPIError("Could not reach bol.com.", retryable=True) from exc
            code = response.status_code
            if code == 401 and not refreshed:  # the token may have been revoked: one fresh token, one more try
                refreshed = True
                self._tokens.invalidate()
                continue
            if code == 429 or code >= 500:
                if attempt + 1 < MAX_ATTEMPTS:
                    self._sleep(self._wait_of(response, attempt))
                    continue
                if code == 429:
                    raise BolRateLimitError("bol.com rate limit reached: try again later.", code, retryable=True)
                raise BolAPIError(self._error_message(response), code, retryable=True)
            if code in (401, 403):
                raise BolAuthError(self._error_message(response), code)
            if code >= 400:
                raise BolAPIError(self._error_message(response), code)
            return response
        raise BolAPIError("bol.com request failed.", retryable=True)  # unreachable: the loop returns or raises

    def _json(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        response = self._send(method, path, **kwargs)
        try:
            body = response.json() if response.content else {}
        except ValueError as exc:
            raise BolAPIError("Invalid response from bol.com.", response.status_code) from exc
        return body if isinstance(body, dict) else {}

    def open_orders(self, changed_since: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """Order summaries (id and items only) of unshipped orders, page after page, until an empty page."""
        for page in range(1, MAX_PAGES + 1):
            params: Dict[str, Any] = {"page": page, "status": "OPEN", "fulfilment-method": "ALL"}
            if changed_since:
                params["latest-change-date"] = changed_since
            orders = self._json("GET", "/orders", params=params).get("orders")
            if not isinstance(orders, list) or not orders:
                return
            for order in orders:
                if isinstance(order, dict) and order.get("orderId"):
                    yield order

    def get_order(self, order_id: str) -> Dict[str, Any]:
        return self._json("GET", f"/orders/{quote(str(order_id), safe='')}")

    def ship(self, order_item_ids: List[str], transporter_code: str, tracking_reference: str, reference: str = "") -> str:
        """Confirm a shipment (asynchronous: bol answers a process status). Returns the process status id."""
        body: Dict[str, Any] = {
            "orderItems": [{"orderItemId": str(i)} for i in order_item_ids],
            "transport": {"transporterCode": transporter_code, "trackAndTrace": tracking_reference},
        }
        if reference:
            body["shipmentReference"] = reference
        return str(self._json("POST", "/shipments", json=body).get("processStatusId") or "")
