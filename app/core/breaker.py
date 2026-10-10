"""Circuit breaker state machine for Redis operations.

Pure logic — no Redis import, no I/O. The clock is injectable so tests can
advance time deterministically. Single-process: state transitions happen
synchronously between awaits, so no locking is needed on one event loop.
"""
import logging
import time
from enum import Enum
from typing import Callable

logger = logging.getLogger(__name__)


class BreakerState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """closed -> (threshold consecutive failures) -> open -> (cooldown) -> half-open.

    Half-open admits exactly one probe: success closes the breaker, failure
    reopens it and restarts the cooldown.
    """

    def __init__(
        self,
        failure_threshold: int,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    @property
    def state(self) -> BreakerState:
        return self._state

    def _transition(self, new_state: BreakerState) -> None:
        logger.warning(f"Circuit breaker {self._state.value} -> {new_state.value}")
        self._state = new_state

    def allow(self) -> bool:
        """May a Redis op be attempted now?"""
        if self._state == BreakerState.OPEN:
            if self._clock() - self._opened_at >= self._cooldown_seconds:
                self._transition(BreakerState.HALF_OPEN)
                self._probe_in_flight = False
            else:
                return False
        if self._state == BreakerState.HALF_OPEN:
            if self._probe_in_flight:
                return False
            self._probe_in_flight = True
            return True
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._probe_in_flight = False
        if self._state != BreakerState.CLOSED:
            self._transition(BreakerState.CLOSED)

    def record_command_error(self) -> None:
        """Release a half-open probe slot without changing breaker state.

        A command error (e.g. WRONGTYPE), a cancellation, or any other
        non-connection outcome is neither a success nor a connection failure:
        per the spec it must not trip or close the breaker. But if ``allow()``
        admitted a half-open probe, that slot must be released here — otherwise
        the breaker stays wedged in half-open, refusing every later op, until
        the process restarts. No-op when closed.
        """
        self._probe_in_flight = False

    def record_failure(self) -> None:
        if self._state == BreakerState.HALF_OPEN:
            self._probe_in_flight = False
            self._opened_at = self._clock()
            self._transition(BreakerState.OPEN)
            return
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._opened_at = self._clock()
            self._transition(BreakerState.OPEN)