"""Imports the open bol.com orders through the core marketplace port (SRP: orchestration only, ports injected)."""

import logging
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol

from app.core.exceptions import BusinessRuleViolationError, DomainValidationError
from app.plugins.bol.config import BolConfig
from app.plugins.bol.errors import BolAPIError
from app.plugins.bol.mapper import map_order
from app.services.marketplace.models import ExternalOrder, ImportResult, UnmatchedSkuError

logger = logging.getLogger(__name__)

MAX_REPORTED = 50
OVERLAP_DAYS = 1


class IOrderSource(Protocol):
    def open_orders(self, changed_since: Optional[str] = None) -> Iterable[Dict[str, Any]]: ...
    def get_order(self, order_id: str) -> Dict[str, Any]: ...


class IOrderSink(Protocol):
    def import_order(self, external: ExternalOrder) -> ImportResult: ...


class ILinkStore(Protocol):
    def by_bol_id(self, bol_order_id: str) -> Any: ...
    def add(self, bol_order_id: str, order_id: int, item_ids: List[str]) -> Any: ...
    def commit(self) -> None: ...


class ISyncState(Protocol):
    def get(self) -> Any: ...
    def save(self, cursor: Optional[str], status: str, result: dict) -> Any: ...


@dataclass
class SyncReport:
    imported: int = 0
    duplicates: int = 0
    skipped: int = 0
    unmatched_skus: List[str] = field(default_factory=list)
    failures: List[Dict[str, str]] = field(default_factory=list)
    error: str = ""

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        return "partial" if self.unmatched_skus or self.failures else "ok"

    def as_dict(self) -> dict:
        data = asdict(self)
        data["unmatched_skus"] = sorted(set(self.unmatched_skus))[:MAX_REPORTED]
        data["failures"] = self.failures[:MAX_REPORTED]
        return data


class BolOrderImporter:
    def __init__(
        self, source: IOrderSource, sink: IOrderSink, links: ILinkStore, state: ISyncState, config: BolConfig,
        today: Callable[[], date] = date.today,
    ):
        self._source, self._sink, self._links, self._state, self._config, self._today = source, sink, links, state, config, today

    def run(self) -> SyncReport:
        report = SyncReport()
        started = self._today()
        previous = self._state.get().cursor
        since = self._since(previous)
        earliest_open: Optional[date] = None
        try:
            for summary in self._source.open_orders(since):
                failed_day = self._import_one(str(summary["orderId"]), report)
                if failed_day is not None and (earliest_open is None or failed_day < earliest_open):
                    earliest_open = failed_day
        except BolAPIError as exc:
            report.error = str(exc)
        cursor = self._next_cursor(previous, started, earliest_open, bool(report.error))
        self._state.save(cursor, report.status, report.as_dict())
        return report

    def _since(self, cursor: Optional[str]) -> Optional[str]:
        try:
            return (date.fromisoformat(cursor) - timedelta(days=OVERLAP_DAYS)).isoformat() if cursor else None
        except ValueError:
            return None

    @staticmethod
    def _next_cursor(previous: Optional[str], started: date, earliest_open: Optional[date], failed: bool) -> Optional[str]:
        """Never moves past a day with an order that could not be imported (it is fetched again next run)."""
        if failed:
            return previous
        return min(started, earliest_open).isoformat() if earliest_open else started.isoformat()

    def _import_one(self, order_id: str, report: SyncReport) -> Optional[date]:
        """Import one order. Returns the day of an order that must be retried, else ``None``."""
        if self._links.by_bol_id(order_id) is not None:
            report.duplicates += 1
            return None
        detail: Dict[str, Any] = {}
        try:
            detail = self._source.get_order(order_id)
            mapped = map_order(detail, self._config)
            if mapped.external is None:
                report.skipped += 1
                return None
            result = self._sink.import_order(mapped.external)
            if result.duplicate:
                report.duplicates += 1
            else:
                report.imported += 1
            if self._links.by_bol_id(order_id) is None:
                self._links.add(order_id, result.order.id, list(mapped.item_ids))
                self._links.commit()
            return None
        except UnmatchedSkuError as exc:
            report.unmatched_skus.extend(exc.skus)
            report.failures.append({"order": order_id, "reason": "unmatched SKU: " + ", ".join(exc.skus)})
        except (BusinessRuleViolationError, DomainValidationError) as exc:
            report.failures.append({"order": order_id, "reason": str(exc)[:300]})
        except BolAPIError as exc:
            if not exc.retryable:  # this one order is refused; the others still go through
                report.failures.append({"order": order_id, "reason": str(exc)[:300]})
            else:
                raise
        return self._day_of(detail) or self._today()

    @staticmethod
    def _day_of(detail: Dict[str, Any]) -> Optional[date]:
        try:
            return date.fromisoformat(str(detail.get("orderPlacedDateTime") or "")[:10])
        except ValueError:
            return None
