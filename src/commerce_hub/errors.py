"""What can go wrong, by what is to be done about it."""


class HubError(Exception):
    """Base of every error that this package raises on purpose."""


class ConfigError(HubError):
    """The process cannot start with these settings."""


class Unavailable(HubError):
    """A service did not answer, or asked to wait. The same request may work later."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class Refused(HubError):
    """A service understood the request and said no. Repeating it will not help."""


class NotAuthorised(HubError):
    """The caller did not prove who they are."""


class BadExchange(HubError):
    """A file or a request that does not follow its format."""
