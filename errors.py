from app.core.exceptions import BusinessRuleViolationError, EntityNotFoundError


class BolAPIError(Exception):
    """The bol.com API refused or could not answer. ``retryable`` tells a later run may succeed."""

    def __init__(self, message: str, status_code: int = 0, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class BolAuthError(BolAPIError):
    """The client credentials were refused (or the token could not be obtained)."""


class BolRateLimitError(BolAPIError):
    """Still rate limited after the allowed retries."""


class BolNotConfiguredError(BusinessRuleViolationError):
    pass


class BolOrderNotFoundError(EntityNotFoundError):
    pass
