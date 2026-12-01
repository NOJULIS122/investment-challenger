"""Configurable application thresholds; immutable research defaults."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Thresholds:
    high_amber: int = 75
    high_red: int = 90
    low_amber: int = 25
    low_red: int = 10

    def __post_init__(self) -> None:
        values = (self.low_red, self.low_amber, self.high_amber, self.high_red)
        if any(type(v) is not int for v in values) or not 0 < values[0] < values[1] < values[2] < values[3] < 100:
            raise ValueError("Percentiles must satisfy 0 < low red < low amber < high amber < high red < 100.")

EVALUATION_THRESHOLDS = Thresholds()
MIN_PEERS = 30
