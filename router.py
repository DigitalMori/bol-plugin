"""HTTP adapter of the bol plugin, mounted under /api/v1/plugins/bol."""

import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError
from app.core.permissions import require_permission
from app.db.session import get_db
from app.plugins.bol import core_adapter as core
from app.plugins.bol.config import BolConfig
from app.plugins.bol.errors import BolAPIError, BolAuthError, BolNotConfiguredError
from app.plugins.bol.repository import BolSyncStateRepository

router = APIRouter(prefix="/bol", tags=["Plugin: bol.com"])

MANAGE_PERMISSION = "orders:manage"


class ShipmentBody(BaseModel):
    carrier: str = Field("", max_length=80)
    tracking_number: str = Field(..., min_length=1, max_length=60)


def get_bol_config(db: Session = Depends(get_db)) -> BolConfig:
    return core.config_of(db)


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, EntityNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, BolAuthError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, detail="bol.com refused the credentials.")
    if isinstance(exc, BolAPIError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if isinstance(exc, BusinessRuleViolationError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _state_view(db: Session, config: BolConfig) -> Dict[str, Any]:
    row = BolSyncStateRepository(db).get()
    try:
        result = json.loads(row.last_result) if row.last_result else None
    except ValueError:
        result = None
    return {
        "configured": config.configured, "demo": config.use_demo, "auto_sync": config.auto_sync, "cursor": row.cursor,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None, "last_status": row.last_status, "last_result": result,
    }


@router.get("/status", dependencies=[Depends(require_permission(MANAGE_PERMISSION))])
def sync_status(db: Session = Depends(get_db), config: BolConfig = Depends(get_bol_config)) -> Dict[str, Any]:
    return _state_view(db, config)


@router.post("/import", dependencies=[Depends(require_permission(MANAGE_PERMISSION))])
def import_orders(db: Session = Depends(get_db), config: BolConfig = Depends(get_bol_config)) -> Dict[str, Any]:
    """Fetch the open bol.com orders and import the new ones now (idempotent)."""
    if not config.configured:
        raise _http_error(BolNotConfiguredError("bol.com is not configured."))
    try:
        core.importer_for(db, config).run()
    except (BolAPIError, BusinessRuleViolationError, DomainValidationError) as exc:
        raise _http_error(exc)
    return _state_view(db, config)


@router.post("/orders/{bol_order_id}/shipment", dependencies=[Depends(require_permission(MANAGE_PERMISSION))])
def confirm_shipment(
    bol_order_id: str, body: ShipmentBody, db: Session = Depends(get_db), config: BolConfig = Depends(get_bol_config),
) -> Dict[str, Any]:
    """Tell bol.com the order is shipped with this carrier and tracking number."""
    if not config.configured:
        raise _http_error(BolNotConfiguredError("bol.com is not configured."))
    try:
        link = core.shipments_for(db, config).confirm(bol_order_id, body.carrier, body.tracking_number)
    except (EntityNotFoundError, BolAPIError, BusinessRuleViolationError, DomainValidationError) as exc:
        raise _http_error(exc)
    return {"bol_order_id": link.bol_order_id, "shipped": link.shipped_at is not None, "process_status_id": link.process_status_id}
