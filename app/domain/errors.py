"""Business errors. Their messages are meant for the user; the API maps them to HTTP codes."""


class DomainError(Exception):
    pass


class NotFoundError(DomainError):
    """Referenced entity (product, marketplace, sale, metric) does not exist."""


class InvalidOperationError(DomainError):
    """The change would break a business rule and must be rejected as a whole."""
