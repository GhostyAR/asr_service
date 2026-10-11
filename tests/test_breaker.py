"""Unit tests for the circuit breaker state machine (fake clock, no Redis)."""
from app.core.breaker import BreakerState, CircuitBreaker


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_breaker(threshold=3, cooldown=15.0):
    clock = FakeClock()
    return CircuitBreaker(failure_threshold=threshold, cooldown_seconds=cooldown, clock=clock), clock


def test_starts_closed_and_allows():
    breaker, _ = make_breaker()
    assert breaker.state == BreakerState.CLOSED
    assert breaker.allow() is True


def test_opens_after_threshold_consecutive_failures():
    breaker, _ = make_breaker(threshold=3)
    for _ in range(3):
        breaker.record_failure()
    assert breaker.state == BreakerState.OPEN
    assert breaker.allow() is False


def test_success_resets_consecutive_failures():
    breaker, _ = make_breaker(threshold=3)
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == BreakerState.CLOSED


def test_stays_open_until_cooldown_elapses():
    breaker, clock = make_breaker(cooldown=15.0)
    for _ in range(3):
        breaker.record_failure()
    clock.advance(14.9)
    assert breaker.allow() is False
    clock.advance(0.2)
    assert breaker.allow() is True
    assert breaker.state == BreakerState.HALF_OPEN


def test_half_open_admits_single_probe():
    breaker, clock = make_breaker()
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    assert breaker.allow() is False


def test_half_open_success_closes():
    breaker, clock = make_breaker()
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    breaker.record_success()
    assert breaker.state == BreakerState.CLOSED
    assert breaker.allow() is True


def test_half_open_failure_reopens_and_restarts_cooldown():
    breaker, clock = make_breaker(cooldown=15.0)
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    clock.advance(10.0)
    breaker.record_failure()
    assert breaker.state == BreakerState.OPEN
    clock.advance(10.0)
    assert breaker.allow() is False
    clock.advance(5.1)
    assert breaker.allow() is True
    assert breaker.state == BreakerState.HALF_OPEN


def test_command_error_releases_probe_without_state_change():
    breaker, clock = make_breaker(cooldown=15.0)
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True  # admits the half-open probe
    breaker.record_command_error()  # probe ends with no connection outcome
    assert breaker.state == BreakerState.HALF_OPEN  # neither closed nor reopened
    assert breaker.allow() is True  # probe slot released → admits again