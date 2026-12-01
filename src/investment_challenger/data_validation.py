"""Validation without imputation or access to company datasets."""
from math import isfinite
from numbers import Real
from .models import CalculationResult

def validate_numbers(**values: float | None) -> tuple[str, ...]:
    """Reject missing, nonnumeric, Boolean and nonfinite inputs."""
    return tuple(f"{name}: missing or nonfinite numeric input" for name, value in values.items()
                 if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value))

def validate_periods(years: list[int], months: list[int]) -> CalculationResult:
    """Require consecutive unique financial years and 12-month periods."""
    if not years or len(years) != len(months) or any(type(y) is not int for y in years):
        return CalculationResult.unavailable("Invalid financial years or reporting periods.")
    if any(m != 12 for m in months) or any(b-a != 1 for a,b in zip(years, years[1:])):
        return CalculationResult.unavailable("Consecutive financial years and 12-month periods required.")
    return CalculationResult(float(len(years)))

def validate_basis(currency: str, units: str, accounting_basis: str, price_basis: str) -> CalculationResult:
    """Require explicit metadata; no currency/unit conversion is inferred."""
    if currency != "EUR" or units not in {"EUR", "EUR thousands", "EUR millions"} or accounting_basis not in {"Consolidated", "Unconsolidated"} or price_basis not in {"Nominal", "Real"}:
        return CalculationResult.unavailable("Explicit supported currency, units, account basis and price basis required.")
    return CalculationResult(1.0)
