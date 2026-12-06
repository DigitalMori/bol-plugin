import pytest

from app.plugins.bol.carriers import transporter_code
from app.plugins.bol.config import BolConfig
from app.plugins.bol.mapper import SKIP_CANCELLED, SKIP_FBB, map_order

CFG = BolConfig(client_id="i", client_secret="s")


def item(i="I1", ref="MUG-1", ean="8712345678906", qty=2, price=12.5, **kw):
    base = {"orderItemId": i, "ean": ean, "offer": {"reference": ref}, "quantity": qty, "quantityCancelled": 0,
            "unitPrice": price, "fulfilment": {"method": "FBR"}}
    base.update(kw)
    return base


def order(items=None, **ship):
    s = {"firstName": "Jan", "surname": "de Vries", "streetName": "Damrak", "houseNumber": "1", "houseNumberExtension": "A",
         "zipCode": "1012LG", "city": "Amsterdam", "countryCode": "nl", "email": "r@verderb.bol.com", "deliveryPhoneNumber": "+31 20"}
    s.update(ship)
    return {"orderId": "1042", "orderPlacedDateTime": "2026-12-01T10:00:00+01:00", "shipmentDetails": s,
            "orderItems": items if items is not None else [item()]}


def test_maps_buyer_lines_and_reference():
    m = map_order(order(), CFG)
    e = m.external
    assert (e.source, e.reference, e.currency, e.shipping_cost) == ("bol", "1042", "EUR", 0.0)
    assert (e.buyer.name, e.buyer.address, e.buyer.city, e.buyer.postal_code, e.buyer.country) == ("Jan de Vries", "Damrak 1A", "Amsterdam", "1012LG", "NL")
    assert (e.buyer.email, e.buyer.phone) == ("r@verderb.bol.com", "+31 20")
    assert [(l.sku, l.quantity, l.unit_price) for l in e.lines] == [("MUG-1", 2, 12.5)] and m.item_ids == ("I1",)


def test_missing_phone_email_and_country_fall_back():
    e = map_order(order(deliveryPhoneNumber=None, email="", countryCode=None), BolConfig(country="BE")).external
    assert e.buyer.phone is None and e.buyer.email is None and e.buyer.country == "BE"


def test_multiple_lines_and_partial_cancellation():
    m = map_order(order([item("I1", qty=3, quantityCancelled=1), item("I2", ref="CUP", qty=1), item("I3", ref="GONE", qty=1, quantityCancelled=1)]), CFG)
    assert [(l.sku, l.quantity) for l in m.external.lines] == [("MUG-1", 2), ("CUP", 1)] and m.item_ids == ("I1", "I2")


def test_fully_cancelled_order_is_skipped():
    m = map_order(order([item(qty=1, quantityCancelled=1)]), CFG)
    assert m.external is None and m.skipped == SKIP_CANCELLED


def test_fbb_lines_skipped_unless_enabled():
    fbb = item(fulfilment={"method": "FBB"})
    assert map_order(order([fbb]), CFG).skipped == SKIP_FBB
    assert map_order(order([fbb]), BolConfig(import_fbb=True)).external is not None


def test_sku_source_ean_and_fallbacks():
    assert map_order(order(), BolConfig(sku_source="ean")).external.lines[0].sku == "8712345678906"
    assert map_order(order([item(ref="")]), CFG).external.lines[0].sku == "8712345678906"


def test_no_items_is_skipped():
    assert map_order(order([]), CFG).external is None


@pytest.mark.parametrize("name,code", [("DHL", "DHL"), ("dpd", "DPD-NL"), ("PostNL", "TNT"), ("whatever", "OTHER"), ("", "OTHER")])
def test_transporter_code(name, code):
    assert transporter_code(name) == code
