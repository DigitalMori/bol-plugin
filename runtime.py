"""Composition root of the periodic job: import new orders, then confirm shipments."""

import logging
from typing import Optional

from app.plugins.bol import core_adapter as core
from app.plugins.bol.errors import BolAPIError
from app.plugins.bol.importer import SyncReport

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 600


def sync_now() -> Optional[SyncReport]:
    """One pass (the job and the staff button). ``None`` while the plugin is disabled, unconfigured or auto sync is off."""
    with core.unit_of_work() as uow:
        session = uow.session
        if not core.plugin_enabled(session):
            return None
        config = core.config_of(session)
        if not config.configured or not config.auto_sync:
            return None
        report = core.importer_for(session, config).run()
        try:
            core.shipments_for(session, config).confirm_shipped_orders()
        except BolAPIError as exc:
            logger.warning("bol shipment confirmation stopped: %s", exc)
        return report
