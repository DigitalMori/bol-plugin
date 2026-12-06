"""The only module of the plugin that touches ZenShop internals (session, orders, port, plugin manager)."""

from typing import Any, Dict, Optional

from app.core.collaborators import external_order_importer_for, get_plugin_manager, order_repository_for
from app.core.uow import SqlAlchemyUnitOfWork
from app.plugins.bol.client import BolClient
from app.plugins.bol.config import BolConfig
from app.plugins.bol.importer import BolOrderImporter
from app.plugins.bol.repository import BolOrderLinkRepository, BolSyncStateRepository
from app.plugins.bol.shipments import ShipmentService

PLUGIN_ID = "bol"


def unit_of_work() -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork()


def plugin_enabled(session: Any) -> bool:
    return get_plugin_manager().is_enabled(PLUGIN_ID, session=session)


def config_of(session: Any) -> BolConfig:
    from app.repositories.settings import SettingsRepository
    store = SettingsRepository(session).get_settings(1)
    return BolConfig.from_settings(getattr(store, "extra_settings", None) or {})


def importer_for(session: Any, config: BolConfig, client: Optional[BolClient] = None) -> BolOrderImporter:
    return BolOrderImporter(
        client or BolClient(config), external_order_importer_for(session),
        BolOrderLinkRepository(session), BolSyncStateRepository(session), config,
    )


def shipments_for(session: Any, config: BolConfig, client: Optional[BolClient] = None) -> ShipmentService:
    orders = order_repository_for(session)

    def status_of(order_id: int) -> Optional[str]:
        return getattr(orders.get(order_id), "status", None)

    def tracking_of(order_id: int) -> Optional[Dict[str, str]]:
        return get_plugin_manager().shipment_tracking(order_id, session=session)

    return ShipmentService(client or BolClient(config), BolOrderLinkRepository(session), status_of, tracking_of)
