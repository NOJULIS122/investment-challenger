"""Shared immutable calculation and check contracts."""
from dataclasses import dataclass
from enum import StrEnum

class WarningLevel(StrEnum):
    NONE = "No percentile warning"
    AMBER = "Amber"
    RED = "Red"
    REVIEW = "Review"
    CANNOT_CHECK = "Cannot check"

@dataclass(frozen=True)
class CalculationResult:
    value: float | None = None
    status: str = "Available"
    issues: tuple[str, ...] = ()

    @classmethod
    def unavailable(cls, *issues: str) -> "CalculationResult":
        return cls(None, "Cannot check", tuple(issues))

@dataclass(frozen=True)
class CheckResult:
    check_name: str
    seller_assumption: float | None
    calculated_metric: float | None
    comparison: str | None
    peer_sample_size: int | None
    warning_level: WarningLevel
    explanation: str
    question_for_seller: str
    data_availability_status: str
