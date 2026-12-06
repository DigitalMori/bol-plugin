"""Tables owned by the bol plugin."""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.core.utils import utc_now
from app.db.base import Base


class BolSyncStateORM(Base):
    """One row: where the order import stopped and how the last run went."""

    __tablename__ = "bol_sync_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cursor = Column(String(10), nullable=True)            # ISO date: orders changed from this day on are fetched next
    last_run_at = Column(DateTime, nullable=True)
    last_status = Column(String(20), nullable=True)       # ok | partial | error
    last_result = Column(Text, nullable=True)             # JSON: counts, unmatched SKUs, failures
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class BolOrderLinkORM(Base):
    """Links an imported bol order to the core order, with the line ids bol needs to confirm the shipment."""

    __tablename__ = "bol_order_links"

    id = Column(Integer, primary_key=True, autoincrement=True)
    bol_order_id = Column(String(80), nullable=False, unique=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_ids = Column(Text, nullable=False)         # JSON list of bol orderItemId
    shipped_at = Column(DateTime, nullable=True)
    process_status_id = Column(String(80), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
