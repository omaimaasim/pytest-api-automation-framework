"""Framework-specific exceptions.

Each exception maps to one failure category in the reports, so a reader can
tell a product bug from a broken test or an unavailable environment.
"""


class FrameworkError(Exception):
    """Base class for all framework errors (category: test/framework issue)."""


class ConfigError(FrameworkError):
    """Configuration is missing or invalid."""


class EnvironmentUnavailableError(FrameworkError):
    """A service under test is down or unreachable (category: environment issue)."""


class TokenExpiredError(FrameworkError):
    """A manually issued token has expired and must be refreshed by a human."""


class AuthError(FrameworkError):
    """Authentication could not be performed (bad credentials, token endpoint failure)."""


class PollingTimeoutError(FrameworkError, AssertionError):
    """A wait-until condition was not met in time (treated as a product failure)."""
