"""Plugin configuration read from the store ``extra_settings`` (SRP: parsing only, no I/O)."""

from dataclasses import dataclass
from typing import Any, Mapping

from app.core.security import decrypt_field

CLIENT_ID_KEY = "bol_client_id"
CLIENT_SECRET_KEY = "bol_client_secret"      # "secret" in the name: stored encrypted
SANDBOX_KEY = "bol_use_demo"
COUNTRY_KEY = "bol_marketplace_country"
SKU_SOURCE_KEY = "bol_sku_source"
IMPORT_FBB_KEY = "bol_import_fbb"
AUTO_SYNC_KEY = "bol_auto_sync"

COUNTRIES = ("NL", "BE")
SKU_SOURCES = ("reference", "ean")
LIVE_BASE = "https://api.bol.com/retailer"
DEMO_BASE = "https://api.bol.com/retailer-demo"
TOKEN_URL = "https://login.bol.com/token"


def _flag(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value in (True, "true", "True", "1", 1)


@dataclass(frozen=True)
class BolConfig:
    client_id: str = ""
    client_secret: str = ""
    use_demo: bool = False
    country: str = "NL"           # marketplace: used when an order carries no country code
    sku_source: str = "reference"  # which field of the order line is the store SKU: the offer reference or the EAN
    import_fbb: bool = False      # "Fulfilled by bol" orders are shipped by bol from its warehouse: skipped by default
    auto_sync: bool = True        # the background job imports orders and confirms shipments

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @property
    def base_url(self) -> str:
        return DEMO_BASE if self.use_demo else LIVE_BASE

    @classmethod
    def from_settings(cls, extra: Mapping[str, Any]) -> "BolConfig":
        country = str(extra.get(COUNTRY_KEY) or "NL").strip().upper()
        source = str(extra.get(SKU_SOURCE_KEY) or "reference").strip().lower()
        return cls(
            client_id=str(extra.get(CLIENT_ID_KEY) or "").strip(),
            client_secret=(decrypt_field(extra.get(CLIENT_SECRET_KEY, "")) or "").strip(),
            use_demo=_flag(extra.get(SANDBOX_KEY)),
            country=country if country in COUNTRIES else "NL",
            sku_source=source if source in SKU_SOURCES else "reference",
            import_fbb=_flag(extra.get(IMPORT_FBB_KEY)),
            auto_sync=_flag(extra.get(AUTO_SYNC_KEY), default=True),
        )
