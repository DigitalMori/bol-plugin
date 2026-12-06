"""bol.com order JSON (Retailer API v10) -> core ``ExternalOrder`` (pure, no I/O)."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.plugins.bol.config import BolConfig
from app.services.marketplace.models import ExternalBuyer, ExternalLine, ExternalOrder

SOURCE = "bol"
SKIP_FBB = "fulfilled by bol"
SKIP_CANCELLED = "cancelled"
SKIP_EMPTY = "no lines"


@dataclass(frozen=True)
class MappedOrder:
    external: Optional[ExternalOrder]
    item_ids: Tuple[str, ...] = ()
    skipped: Optional[str] = None      # why nothing is imported (not an error)


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _buyer(detail: Dict[str, Any], default_country: str) -> ExternalBuyer:
    ship = detail.get("shipmentDetails") or {}
    street = " ".join(p for p in (_text(ship.get("streetName")), _text(ship.get("houseNumber")) + _text(ship.get("houseNumberExtension"))) if p)
    return ExternalBuyer(
        name=" ".join(p for p in (_text(ship.get("firstName")), _text(ship.get("surname"))) if p),
        address=street, city=_text(ship.get("city")), postal_code=_text(ship.get("zipCode")),
        country=(_text(ship.get("countryCode")) or default_country).upper(),
        email=_text(ship.get("email")) or None, phone=_text(ship.get("deliveryPhoneNumber")) or None,
    )


def _sku(item: Dict[str, Any], source: str) -> str:
    ean = _text(item.get("ean") or (item.get("product") or {}).get("ean"))
    reference = _text((item.get("offer") or {}).get("reference"))
    return (ean or reference) if source == "ean" else (reference or ean)


def _is_fbb(item: Dict[str, Any]) -> bool:
    return str((item.get("fulfilment") or {}).get("method") or "").upper() == "FBB"


def _open_quantity(item: Dict[str, Any]) -> int:
    """Units still to deliver by us: ordered minus cancelled (a cancellation request alone does not cancel)."""
    return int(_number(item.get("quantity"))) - int(_number(item.get("quantityCancelled")))


def map_order(detail: Dict[str, Any], config: BolConfig) -> MappedOrder:
    """Map one ``GET /orders/{id}`` body. Cancelled units and (unless enabled) FBB lines are left out."""
    reference = _text(detail.get("orderId"))
    lines: List[ExternalLine] = []
    item_ids: List[str] = []
    skipped_fbb = cancelled = 0
    for item in detail.get("orderItems") or []:
        if not isinstance(item, dict):
            continue
        if _is_fbb(item) and not config.import_fbb:
            skipped_fbb += 1
            continue
        quantity = _open_quantity(item)
        if quantity <= 0:
            cancelled += 1
            continue
        lines.append(ExternalLine(sku=_sku(item, config.sku_source), quantity=quantity, unit_price=_number(item.get("unitPrice"))))
        if item.get("orderItemId"):
            item_ids.append(str(item["orderItemId"]))
    if not lines:
        return MappedOrder(None, skipped=SKIP_FBB if skipped_fbb else SKIP_CANCELLED if cancelled else SKIP_EMPTY)
    return MappedOrder(
        ExternalOrder(source=SOURCE, reference=reference, buyer=_buyer(detail, config.country), lines=tuple(lines),
                      shipping_cost=0.0, currency="EUR"),
        item_ids=tuple(item_ids),
    )
