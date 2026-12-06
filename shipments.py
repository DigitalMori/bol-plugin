"""Confirms shipments to bol.com (tracking number + carrier), by staff request or from the order's tracking."""

import logging
from typing import Any, Callable, Dict, Optional, Protocol

import json

from app.core.utils import utc_now
from app.plugins.bol.carriers import transporter_code
from app.plugins.bol.errors import BolAPIError, BolOrderNotFoundError
from app.core.exceptions import DomainValidationError

logger = logging.getLogger(__name__)


class IShipper(Protocol):
    def ship(self, order_item_ids: list, transporter_code: str, tracking_reference: str, reference: str = "") -> str: ...


class ShipmentService:
    def __init__(
        self, shipper: IShipper, links: Any, order_status: Callable[[int], Optional[str]],
        tracking_of: Callable[[int], Optional[Dict[str, str]]],
    ):
        self._shipper, self._links, self._order_status, self._tracking_of = shipper, links, order_status, tracking_of

    def confirm(self, bol_order_id: str, carrier_name: str, tracking_code: str) -> Any:
        link = self._links.by_bol_id(bol_order_id)
        if link is None:
            raise BolOrderNotFoundError("This order was not imported from bol.com.")
        code = " ".join(str(tracking_code or "").split())
        if not code or len(code) > 60:
            raise DomainValidationError("A tracking number (up to 60 characters) is required.")
        if link.shipped_at is not None:
            return link
        link.process_status_id = self._shipper.ship(json.loads(link.order_item_ids), transporter_code(carrier_name), code, bol_order_id)
        link.shipped_at = utc_now()
        self._links.commit()
        return link

    def confirm_shipped_orders(self) -> int:
        """Orders the store marked *shipped* whose carrier plugin knows a tracking code: tell bol. Failures retry next run."""
        confirmed = 0
        for link in self._links.unshipped():
            if self._order_status(link.order_id) != "shipped":
                continue
            tracking = self._tracking_of(link.order_id)
            if not tracking:
                continue
            try:
                self.confirm(link.bol_order_id, tracking.get("carrier_name", ""), tracking.get("tracking_code", ""))
                confirmed += 1
            except (BolAPIError, DomainValidationError) as exc:
                logger.warning("bol shipment confirmation failed for link %s: %s", link.id, exc)
        return confirmed
