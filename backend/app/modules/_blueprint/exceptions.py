"""Optional domain errors.

Expected failures normally raise `app.core.exceptions.DomainError` (status code
and detail); the global handler answers HTTP requests, so routers do not
translate it. Subclass it here only when callers need to tell errors apart.
"""


class BlueprintError(Exception):
    """Base exception for this domain."""
