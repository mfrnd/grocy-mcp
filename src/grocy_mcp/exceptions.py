"""Typed exceptions for Grocy API errors."""


class GrocyError(Exception):
    """Base exception for all Grocy errors."""


class GrocyAuthError(GrocyError):
    """Raised on 401/403 -- bad or missing API key."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GrocyValidationError(GrocyError):
    """Raised on 400 -- invalid request data."""


class GrocyNotFoundError(GrocyError):
    """Raised on 404 -- entity not found."""


class GrocyServerError(GrocyError):
    """Raised on 500 -- Grocy server error."""


class GrocyResolveError(GrocyError):
    """Raised when name-to-ID resolution fails (zero or ambiguous matches)."""


class GrocyConfigError(GrocyError, ValueError):
    """Raised when the Grocy URL, the API key or the config file is missing or unusable."""


class GrocyVersionError(GrocyError):
    """Raised when a tool needs a newer Grocy than the connected one."""
