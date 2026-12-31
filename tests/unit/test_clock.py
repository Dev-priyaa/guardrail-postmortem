import pytest

from guardrail_postmortem.clock import LogicalClock


def test_clock_starts_at_zero_and_advances_deterministically() -> None:
    clock = LogicalClock()
    assert clock.tick == 0
    assert clock.advance() == 1
    assert clock.advance(2) == 3
    assert clock.tick == 3


def test_clock_rejects_negative_values() -> None:
    with pytest.raises(ValueError):
        LogicalClock(tick=-1)
    clock = LogicalClock()
    with pytest.raises(ValueError):
        clock.advance(-1)
