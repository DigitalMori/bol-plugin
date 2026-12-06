from typing import Any, Dict, List, Optional

from fastapi import APIRouter

from app.core.background import PeriodicJob
from app.core.i18n import N_
from app.core.plugins import BasePlugin
from app.plugins.bol import runtime
from app.plugins.bol.config import AUTO_SYNC_KEY, CLIENT_ID_KEY, CLIENT_SECRET_KEY, COUNTRY_KEY, IMPORT_FBB_KEY, SANDBOX_KEY, SKU_SOURCE_KEY
from app.plugins.bol.models import BolOrderLinkORM, BolSyncStateORM
from app.plugins.bol.router import MANAGE_PERMISSION, router as bol_router

ADMIN_TEMPLATE = "bol/templates/admin.jinja2"


class BolPlugin(BasePlugin):
    """Imports bol.com orders into ZenShop and confirms their shipment (tracking) back to bol.com."""

    id = "bol"
    name = "bol.com"
    version = "1.0.0"
    description = "Sales channel connector: imports bol.com orders as marketplace orders and confirms shipments with the tracking number."
    author = "ZenShop Team"

    def get_models(self) -> List[Any]:
        return [BolSyncStateORM, BolOrderLinkORM]

    def get_api_router(self) -> Optional[APIRouter]:
        return bol_router

    def get_background_jobs(self) -> List[Any]:
        return [PeriodicJob(name="bol-order-sync", run=runtime.sync_now, interval_seconds=runtime.INTERVAL_SECONDS, first_delay_seconds=90)]

    def get_navigation_items(self) -> List[Dict[str, Any]]:
        return [{
            "url": "/backoffice/plugins/bol/orders", "title": N_("bol.com"), "icon": "ti ti-shopping-bag",
            "active_view": "bol", "permission": MANAGE_PERMISSION,
        }]

    def get_backoffice_pages(self) -> List[Dict[str, Any]]:
        return [{"slug": "orders", "template": ADMIN_TEMPLATE, "permission": MANAGE_PERMISSION, "active_view": "bol"}]

    def get_extra_settings_schema(self) -> List[Dict[str, Any]]:
        return [
            {"key": CLIENT_ID_KEY, "label": N_("bol.com client ID"), "type": "text", "default": "",
             "description": N_("Client ID of your bol.com Retailer API credentials (Partner Platform > Settings > API settings).")},
            {"key": CLIENT_SECRET_KEY, "label": N_("bol.com client secret"), "type": "text", "default": "",
             "description": N_("Client secret of the same credentials. Stored encrypted.")},
            {"key": SANDBOX_KEY, "label": N_("Use the bol.com demo environment"), "type": "boolean", "default": False,
             "description": N_("Talk to api.bol.com/retailer-demo instead of the live API. Use it to test; the demo returns sample data.")},
            {"key": COUNTRY_KEY, "label": N_("Marketplace country"), "type": "text", "default": "NL",
             "description": N_("NL or BE. Used as the buyer's country when an order does not carry one.")},
            {"key": SKU_SOURCE_KEY, "label": N_("Match products by"), "type": "text", "default": "reference",
             "description": N_("reference: the offer reference equals the product SKU in ZenShop (default). ean: the EAN of the order line equals the SKU.")},
            {"key": IMPORT_FBB_KEY, "label": N_("Import orders fulfilled by bol"), "type": "boolean", "default": False,
             "description": N_("Orders shipped by bol from its own warehouse are skipped unless you turn this on (it would deduct your own stock).")},
            {"key": AUTO_SYNC_KEY, "label": N_("Synchronise automatically"), "type": "boolean", "default": True,
             "description": N_("Every 10 minutes import new orders and confirm shipped orders to bol.com. Off: use the buttons on the bol.com page.")},
        ]
