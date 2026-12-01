"""Base exceptions and interfaces for external integrations."""


class IntegrationError(Exception):
    """Base exception for all external integration errors."""
    pass


class GSCAuthenticationError(IntegrationError):
    """Raised when Google Search Console authentication fails."""
    pass


class GSCQuotaExceededError(IntegrationError):
    """Raised when Google Search Console API daily or rate quotas are exhausted."""
    pass


class GSCAPIError(IntegrationError):
    """Raised when Google Search Console API returns an unexpected error."""
    pass
