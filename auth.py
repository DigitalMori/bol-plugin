"""OAuth2 client-credentials token of login.bol.com, cached until shortly before it expires (SRP)."""

import logging
import time
from typing import Callable, Optional

import httpx

from app.plugins.bol.config import TOKEN_URL, BolConfig
from app.plugins.bol.errors import BolAPIError, BolAuthError

logger = logging.getLogger(__name__)

EXPIRY_MARGIN_SECONDS = 30.0
TIMEOUT_SECONDS = 20.0


class TokenProvider:
    def __init__(self, config: BolConfig, transport: Optional[httpx.BaseTransport] = None, clock: Callable[[], float] = time.monotonic):
        self._config, self._transport, self._clock = config, transport, clock
        self._token: Optional[str] = None
        self._expires_at = 0.0

    def token(self) -> str:
        if self._token is None or self._clock() >= self._expires_at:
            self._refresh()
        return self._token or ""

    def invalidate(self) -> None:
        """Forget the token (the API answered 401 for it): the next call gets a new one."""
        self._token = None

    def _refresh(self) -> None:
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as http:
                response = http.post(
                    TOKEN_URL, params={"grant_type": "client_credentials"},
                    auth=(self._config.client_id, self._config.client_secret), headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.warning("bol token request failed: %s", exc.__class__.__name__)
            raise BolAPIError("Could not reach bol.com.", retryable=True) from exc
        if response.status_code in (400, 401, 403):
            raise BolAuthError("bol.com refused the client credentials.", response.status_code)
        if response.status_code >= 400:
            raise BolAPIError(f"bol.com login answered {response.status_code}.", response.status_code, retryable=response.status_code >= 500)
        try:
            body = response.json()
            token = str(body["access_token"])
            lifetime = float(body.get("expires_in") or 300)
        except (ValueError, KeyError, TypeError) as exc:
            raise BolAuthError("Invalid token response from bol.com.", response.status_code) from exc
        self._token = token
        self._expires_at = self._clock() + max(lifetime - EXPIRY_MARGIN_SECONDS, 0.0)
