"""Deterministic logical clock for synthetic runs."""


class LogicalClock:
    __slots__ = ("_tick",)

    def __init__(self, tick: int = 0) -> None:
        if tick < 0:
            raise ValueError("Logical clock tick must be non-negative.")
        self._tick = tick

    @property
    def tick(self) -> int:
        return self._tick

    def advance(self, amount: int = 1) -> int:
        if amount < 0:
            raise ValueError("Logical clock advance must be non-negative.")
        self._tick += amount
        return self._tick
