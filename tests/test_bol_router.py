"""The plugin through the real application: routes exist and are staff-only."""

from tests.conftest import client, customer_headers, db_session, registered_customer, setup_test_db  # noqa: F401

BASE = "/api/v1/plugins/bol"


def test_routes_require_staff(client, customer_headers):
    for method, path in (("get", "/status"), ("post", "/import"), ("post", "/orders/1/shipment")):
        anon = getattr(client, method)(BASE + path, **({"json": {"tracking_number": "T"}} if "shipment" in path else {}))
        assert anon.status_code in (401, 403), path
        denied = getattr(client, method)(BASE + path, headers=customer_headers, **({"json": {"tracking_number": "T"}} if "shipment" in path else {}))
        assert denied.status_code == 403, path


def test_plugin_metadata_and_settings():
    from app.plugins.bol.plugin import BolPlugin
    p = BolPlugin()
    assert (p.id, p.version, p.author) == ("bol", "1.0.0", "ZenShop Team")
    assert all(k["key"].startswith("bol_") for k in p.get_extra_settings_schema())
    assert [j.name for j in p.get_background_jobs()] == ["bol-order-sync"]
