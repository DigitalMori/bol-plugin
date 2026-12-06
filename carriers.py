"""Carrier names (as the store's carrier plugin reports them) -> bol ``transporterCode`` (SRP, data only)."""

_CODES = {
    "DHL": "DHL", "DHLFORYOU": "DHLFORYOU", "DHL PARCEL": "DHL", "DPD": "DPD-NL", "DPDNL": "DPD-NL", "DPD-NL": "DPD-NL", "DPD-BE": "DPD-BE",
    "POSTNL": "TNT", "TNT": "TNT", "GLS": "GLS", "UPS": "UPS", "FEDEX": "FEDEX_NL", "BPOST": "BPOST_BE", "BPOST-BE": "BPOST_BE",
    "COLISSIMO": "OTHER", "BRT": "OTHER",
}
DEFAULT = "OTHER"


def transporter_code(carrier_name: str) -> str:
    return _CODES.get(" ".join(str(carrier_name or "").upper().split()), DEFAULT)
