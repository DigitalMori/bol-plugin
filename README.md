# bol.com

Sales-channel connector for ZenShop: imports bol.com orders (Retailer API v10) as marketplace orders and confirms shipments (carrier + tracking number) back to bol.com. The core is untouched.

## Setup
1. In the bol.com Partner Platform create Retailer API credentials (Settings > API settings) and paste the client ID and client secret in the plugin settings (the secret is stored encrypted).
2. Make each product's SKU in ZenShop equal to the **offer reference** you use on bol.com (default) or, with *Match products by = ean*, to the EAN.
3. The store currency must be EUR (bol.com orders are in euro; the core refuses a currency mismatch).
4. Optional: tick *Use the bol.com demo environment* to talk to `api.bol.com/retailer-demo` while testing.

Settings (`bol_` keys): client ID/secret, demo toggle, marketplace country (NL/BE, fallback buyer country), SKU source, import FBB orders (off), automatic sync (on).

## How it works
- A background job (every 10 minutes, `get_background_jobs`) and the staff button **Import orders now** run the same importer: `GET /orders?status=OPEN` (paginated, `latest-change-date` from the stored cursor minus one day), `GET /orders/{id}` for the details, then the core `external_order_importer_for(session)` port. Idempotency is the core's `(source="bol", reference=orderId)` key plus the plugin's `bol_order_links` table; stock is deducted by the core and the order starts as *processing*.
- Unknown / ambiguous SKUs, inactive products, insufficient stock: that order is reported (last result) and the batch continues; the cursor never moves past the day of an order that failed, so it is retried next run.
- Skipped without error: fully cancelled orders (quantity - quantityCancelled = 0, partly cancelled lines import the remaining units) and, by default, lines fulfilled by bol (FBB).
- Shipments: when a store order imported from bol becomes *shipped* and a carrier plugin (e.g. Sendcloud) reports a tracking code through `get_shipment_tracking`, the job sends `POST /shipments` (items + `transporterCode` + `trackAndTrace`). Staff can also confirm by hand. bol processes it asynchronously; the process status id is stored.
- Tables: `bol_sync_state` (cursor, last run, last result JSON), `bol_order_links` (bol order id, core order id, bol order item ids, shipped flag).

## API (permission `orders:manage`, under `/api/v1/plugins/bol`)
- `GET /status` cursor, last run and result. `POST /import` import now.
- `POST /orders/{bol_order_id}/shipment` body `{"carrier": "DHL", "tracking_number": "..."}`.
- Back office page: `/backoffice/plugins/bol/orders`.

## Limits and port gaps
- **Stock sync is not implemented**: pushing quantities (`PUT /offers/{offerId}/stock`) needs a core port that reads stock per SKU and notifies on change, and a SKU-to-offerId mapping; the core exposes neither to plugins.
- No shipping cost is imported (bol's order payload has none; orders carry shipping 0). Buyer details come from `shipmentDetails` (bol relay e-mail, optional phone).
- Cancellations or returns made on bol.com after import are not propagated to the core order. Only open (unshipped) orders are polled.
- No webhook: bol.com offers none for orders, so the import polls. A non-retryable API refusal for one order is reported, retryable errors (429/5xx, network) stop the run and keep the cursor. Rate limits: `Retry-After` is honoured, up to 4 attempts.
- Carrier names are mapped to bol `transporterCode` for DHL, DPD, PostNL(TNT), GLS, UPS, FedEx, bpost; any other carrier is sent as `OTHER`.

## Unverified against live API
Only tested with mocked `httpx` transports and the real core import port; never run against bol.com or its demo environment. Assumptions to verify: the `Accept: application/vnd.retailer.v10+json` header, the `GET /orders` filters (`status`, `fulfilment-method`, `latest-change-date`) and field names (`orderItems[].offer.reference`, `quantityCancelled`, `shipmentDetails.*`, `unitPrice` VAT included), that `quantity` includes cancelled units, `POST /shipments` body shape (`transport.transporterCode/trackAndTrace`) and the transporter code list, and the token endpoint answer (`access_token`, `expires_in`).

## Tests
`python -m pytest -q -p tests.conftest ../zenshop-plugins/bol/tests` from the ZenShop dir, with the plugin copied to `app/plugins/bol`.
