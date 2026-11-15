"""Retrying a printer connection quietly while the printer is off.

A printer switched off (e.g. by its smart plug) fails every attempt for hours.
`Retry` warns once when the connection starts failing and logs further
failures at debug level, says when it is back, and slows down: the delay
doubles up to FAST_MAX, and after SLOW_AFTER of failures up to SLOW_MAX
(a printer that is switched on needs about that long to boot anyway).
"""

import logging
import time

FAST_MAX = 30.0
SLOW_AFTER = 300.0
SLOW_MAX = 60.0


class Retry:
    def __init__(
        self,
        logger: logging.Logger | logging.LoggerAdapter,
        what: str,
        first: float = 1.0,
    ):
        self.logger = logger
        self.what = what
        self.first = first
        self.delay = first
        self.failing_since: float | None = None

    @property
    def failing(self) -> bool:
        return self.failing_since is not None

    def failed(self, error: str, *, quiet: bool = False) -> float:
        """Record a failure; returns the seconds to wait before the next try.

        `quiet` skips the warning (another loop already reported the outage).
        """
        now = time.monotonic()
        if self.failing_since is None:
            self.failing_since = now
            log = self.logger.debug if quiet else self.logger.warning
            log(
                "%s unreachable; retrying quietly",
                self.what,
                extra={"error_type": error},
            )
        else:
            self.logger.debug("%s still unreachable (%s)", self.what, error)
        limit = SLOW_MAX if now - self.failing_since >= SLOW_AFTER else FAST_MAX
        delay = min(self.delay, limit)
        self.delay = min(self.delay * 2, limit)
        return delay

    def succeeded(self, *, quiet: bool = False) -> None:
        if self.failing_since is not None and not quiet:
            self.logger.info(
                "%s reachable again after %d s",
                self.what,
                time.monotonic() - self.failing_since,
            )
        self.failing_since = None
        self.delay = self.first
