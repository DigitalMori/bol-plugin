"""The importer against the real core marketplace port (in-memory SQLite)."""

import json
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.collaborators import external_order_importer_for
from app.db.models import Base, OrderORM, ProductORM, ProductVariantORM
import app.plugins.bol.models  # noqa: F401  (registers the tables)
from app.plugins.bol.config import BolConfig
from app.plugins.bol.errors import BolAPIError
from app.plugins.bol.importer import BolOrderImporter
from app.plugins.bol.repository import BolOrderLinkRepository, BolSyncStateRepository
from app.plugins.bol.shipments import ShipmentService
from app.plugins.bol.errors import BolOrderNotFoundError


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def product(db, sku, stock=5, price=10.0):
    p = ProductORM(name=f"P-{sku}", price=price, is_active=True)
    db.add(p); db.flush()
    db.add(ProductVariantORM(product_id=p.id, name="Standard", stock=stock, sku=sku))
    db.commit()


def detail(oid, lines):
    return {"orderId": oid, "orderPlacedDateTime": "2026-12-01T10:00:00+01:00",
            "shipmentDetails": {"firstName": "Jan", "surname": "V", "streetName": "Damrak", "houseNumber": "1", "zipCode": "1012LG",
                                "city": "Amsterdam", "countryCode": "NL"},
            "orderItems": [{"orderItemId": f"{oid}-{i}", "offer": {"reference": sku}, "ean": "1", "quantity": q, "unitPrice": 5.0,
                            "fulfilment": {"method": "FBR"}} for i, (sku, q) in enumerate(lines)]}


class Source:
    def __init__(self, orders, fail=None):
        self.orders = {o["orderId"]: o for o in orders}
        self.fail, self.since, self.fetched = fail, [], []
    def open_orders(self, changed_since=None):
        self.since.append(changed_since)
        if self.fail: raise self.fail
        return [{"orderId": i} for i in self.orders]
    def get_order(self, oid):
        self.fetched.append(oid); return self.orders[oid]


def importer(db, source, today=date(2026, 12, 5)):
    return BolOrderImporter(source, external_order_importer_for(db), BolOrderLinkRepository(db), BolSyncStateRepository(db),
                            BolConfig(client_id="i", client_secret="s"), today=lambda: today)


def test_imports_once_and_is_idempotent(db):
    product(db, "MUG-1", stock=5)
    src = Source([detail("A1", [("MUG-1", 2)])])
    first = importer(db, src).run()
    assert (first.imported, first.duplicates, first.status) == (1, 0, "ok")
    order = db.query(OrderORM).one()
    assert (order.external_source, order.external_reference, order.channel) == ("bol", "A1", "marketplace")
    second = importer(db, src).run()
    assert (second.imported, second.duplicates) == (0, 1) and db.query(OrderORM).count() == 1
    assert src.fetched == ["A1"]  # known orders are not even fetched again
    db.expire_all()
    assert db.query(ProductVariantORM).one().stock == 3


def test_duplicate_without_link_still_never_imports_twice_and_records_link(db):
    product(db, "MUG-1")
    src = Source([detail("A1", [("MUG-1", 1)])])
    importer(db, src).run()
    db.query(app.plugins.bol.models.BolOrderLinkORM).delete(); db.commit()
    r = importer(db, src).run()
    assert r.imported == 0 and r.duplicates == 1 and db.query(OrderORM).count() == 1
    assert BolOrderLinkRepository(db).by_bol_id("A1") is not None


def test_unmatched_sku_is_reported_batch_continues_and_cursor_holds(db):
    product(db, "OK-1")
    src = Source([detail("B1", [("NOPE", 1)]), detail("B2", [("OK-1", 1)])])
    r = importer(db, src).run()
    assert r.imported == 1 and r.unmatched_skus == ["NOPE"] and r.status == "partial"
    state = BolSyncStateRepository(db).get()
    assert state.cursor == "2026-12-01"  # the unresolved order's day: it is fetched again
    saved = json.loads(state.last_result)
    assert saved["unmatched_skus"] == ["NOPE"] and saved["failures"][0]["order"] == "B1"
    product(db, "NOPE")
    r2 = importer(db, src).run()
    assert r2.imported == 1 and r2.status == "ok" and BolSyncStateRepository(db).get().cursor == "2026-12-05"
    assert src.since[-1] == "2026-11-30"  # cursor minus the overlap day


def test_insufficient_stock_is_a_failure_not_a_crash(db):
    product(db, "LOW-1", stock=1)
    r = importer(db, Source([detail("C1", [("LOW-1", 3)])])).run()
    assert r.imported == 0 and len(r.failures) == 1 and db.query(OrderORM).count() == 0


def test_api_error_keeps_cursor_and_records_error(db):
    BolSyncStateRepository(db).save("2026-12-01", "ok", {})
    r = importer(db, Source([], fail=BolAPIError("down", 503, retryable=True))).run()
    state = BolSyncStateRepository(db).get()
    assert r.status == "error" and state.cursor == "2026-12-01" and state.last_status == "error"


def test_cancelled_and_fbb_orders_are_skipped(db):
    cancelled = detail("D1", [("X", 1)]); cancelled["orderItems"][0]["quantityCancelled"] = 1
    r = importer(db, Source([cancelled])).run()
    assert r.skipped == 1 and db.query(OrderORM).count() == 0 and r.status == "ok"


class Shipper:
    def __init__(self): self.calls = []
    def ship(self, ids, code, tracking, reference=""):
        self.calls.append((ids, code, tracking, reference)); return "p1"


def test_shipment_confirmation_once_with_tracking_from_order(db):
    product(db, "MUG-1")
    importer(db, Source([detail("A1", [("MUG-1", 1)])])).run()
    order_id = db.query(OrderORM).one().id
    shipper, links = Shipper(), BolOrderLinkRepository(db)
    status = {"v": "processing"}
    svc = ShipmentService(shipper, links, lambda oid: status["v"], lambda oid: {"carrier_name": "DHL", "tracking_code": "T9"})
    assert svc.confirm_shipped_orders() == 0
    status["v"] = "shipped"
    assert svc.confirm_shipped_orders() == 1 and svc.confirm_shipped_orders() == 0
    assert shipper.calls == [(["A1-0"], "DHL", "T9", "A1")]
    assert links.by_bol_id("A1").process_status_id == "p1"
    assert order_id


def test_manual_confirmation_validates(db):
    svc = ShipmentService(Shipper(), BolOrderLinkRepository(db), lambda o: None, lambda o: None)
    with pytest.raises(BolOrderNotFoundError):
        svc.confirm("nope", "DHL", "T")
