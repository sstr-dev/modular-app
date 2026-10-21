from app.core.exceptions import DomainError as BaseDomainError


class DomainError(BaseDomainError):
    """An expected api keys failure."""
