import json
from typing import List, Optional

from sqlalchemy.orm import Session

from app.core.utils import utc_now
from app.plugins.bol.models import BolOrderLinkORM, BolSyncStateORM


class BolSyncStateRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self) -> BolSyncStateORM:
        row = self.db.query(BolSyncStateORM).order_by(BolSyncStateORM.id).first()
        if row is None:
            row = BolSyncStateORM()
            self.db.add(row)
            self.db.flush()
        return row

    def save(self, cursor: Optional[str], status: str, result: dict) -> BolSyncStateORM:
        row = self.get()
        row.cursor, row.last_status, row.last_run_at = cursor, status, utc_now()
        row.last_result = json.dumps(result)
        self.db.commit()
        return row


class BolOrderLinkRepository:
    def __init__(self, db: Session):
        self.db = db

    def by_bol_id(self, bol_order_id: str) -> Optional[BolOrderLinkORM]:
        return self.db.query(BolOrderLinkORM).filter(BolOrderLinkORM.bol_order_id == bol_order_id).first()

    def add(self, bol_order_id: str, order_id: int, item_ids: List[str]) -> BolOrderLinkORM:
        link = BolOrderLinkORM(bol_order_id=bol_order_id, order_id=order_id, order_item_ids=json.dumps(item_ids))
        self.db.add(link)
        return link

    def unshipped(self, limit: int = 100) -> List[BolOrderLinkORM]:
        return self.db.query(BolOrderLinkORM).filter(BolOrderLinkORM.shipped_at.is_(None)).order_by(BolOrderLinkORM.id).limit(limit).all()

    def commit(self) -> None:
        self.db.commit()
