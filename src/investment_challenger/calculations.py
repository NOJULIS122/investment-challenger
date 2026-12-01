"""Pure formulas. Ratios are decimals; margin changes are percentage points.
Monetary inputs must share currency, units and reporting periods. Costs and
CAPEX are positive outflows. Negative EBITDA, EBIT and NWC are allowed.
"""
from collections.abc import Sequence
from math import exp, expm1, log
from .models import CalculationResult as Result
from .data_validation import validate_numbers

def _calculate(formula, **inputs) -> Result:
    issues = validate_numbers(**inputs)
    if issues:
        return Result.unavailable(*issues)
    try:
        value = float(formula())
        if validate_numbers(result=value):
            return Result.unavailable("Calculation produced a nonfinite result.")
        return Result(value)
    except (ValueError, ZeroDivisionError, OverflowError):
        return Result.unavailable("Inputs outside the formula's valid domain.")

def _ratio(numerator, denominator) -> Result:
    """Numerator / denominator; strictly positive denominator required."""
    return _calculate(lambda: numerator / denominator if denominator > 0 else float('nan'), numerator=numerator, denominator=denominator)

def revenue_cagr(start: float | None, end: float | None, years: int | None = 5) -> Result:
    """(End / start) ** (1 / years) - 1; positive revenues and duration."""
    return _calculate(lambda: expm1((log(end)-log(start))/years) if years > 0 else float('nan'), start=start, end=end, years=years)

def ebitda_margin(ebitda: float | None, revenue: float | None) -> Result:
    """EBITDA / revenue."""
    return _ratio(ebitda, revenue)

def ebitda_margin_change(current_margin: float | None, final_margin: float | None) -> Result:
    """(Final decimal margin - current decimal margin) * 100 percentage points."""
    return _calculate(lambda: (final_margin-current_margin)*100, current_margin=current_margin, final_margin=final_margin)

def _nonnegative_ratio(numerator: float | None, denominator: float | None) -> Result:
    """Expense, investment and sales magnitudes cannot be negative."""
    if not validate_numbers(numerator=numerator) and numerator < 0:
        return Result.unavailable('A nonnegative input is required.')
    return _ratio(numerator,denominator)


def revenue_per_employee(revenue: float | None, employees: float | None) -> Result:
    """Positive revenue divided by positive headcount."""
    if not validate_numbers(revenue=revenue) and revenue <= 0:
        return Result.unavailable('Positive revenue is required.')
    return _ratio(revenue,employees)

def staff_cost_ratio(staff_costs: float | None, revenue: float | None) -> Result:
    """Staff costs / revenue."""
    return _nonnegative_ratio(staff_costs, revenue)

def material_cost_ratio(material_costs: float | None, revenue: float | None) -> Result:
    """Material costs / revenue."""
    return _nonnegative_ratio(material_costs, revenue)

def capex_revenue_ratio(capex: float | None, revenue: float | None) -> Result:
    """CAPEX / revenue."""
    return _nonnegative_ratio(capex, revenue)

def capex_depreciation_ratio(capex: float | None, depreciation: float | None) -> Result:
    """CAPEX / depreciation (not automatically total D&A)."""
    return _nonnegative_ratio(capex, depreciation)


def trade_working_capital_ratio(inventory: float | None, trade_receivables: float | None, trade_payables: float | None, revenue: float | None) -> Result:
    """(Inventory + trade receivables - trade payables) / revenue; no proxies."""
    return _calculate(lambda: (inventory+trade_receivables-trade_payables)/revenue if revenue > 0 else float('nan'), inventory=inventory, trade_receivables=trade_receivables, trade_payables=trade_payables, revenue=revenue)

def fcff(ebit: float | None, tax_rate: float | None, da: float | None, capex: float | None, change_operating_nwc: float | None) -> Result:
    """EBIT * (1-tax rate) + D&A - CAPEX - change in full operating NWC.
    Uses a flat supplied tax rate, including the implied loss tax benefit.
    """
    return _calculate(lambda: ebit*(1-tax_rate)+da-capex-change_operating_nwc if 0 <= tax_rate <= 1 and da >= 0 and capex >= 0 else float('nan'), ebit=ebit, tax_rate=tax_rate, da=da, capex=capex, change_operating_nwc=change_operating_nwc)

def ev_normalised_ebitda(enterprise_value: float | None, normalised_ebitda: float | None) -> Result:
    """Enterprise value / strictly positive normalised EBITDA."""
    return _ratio(enterprise_value, normalised_ebitda)

def moic(total_equity_proceeds: float | None, invested_equity: float | None) -> Result:
    """Total equity proceeds (including distributions) / invested equity."""
    return _ratio(total_equity_proceeds, invested_equity)

def irr(cash_flows: Sequence[float | None] | None) -> Result:
    """Periodic IRR for equally spaced annual cash flows.
    Supports one initial outflow followed by nonnegative inflows. Rejects
    nonconventional flows, which can have multiple roots. Not date-based XIRR.
    """
    if cash_flows is None or len(cash_flows) < 2:
        return Result.unavailable("At least two annual cash flows required.")
    issues = validate_numbers(**{f"cash_flow_{i}": v for i,v in enumerate(cash_flows)})
    if issues:
        return Result.unavailable(*issues)
    if cash_flows[0] >= 0 or any(v < 0 for v in cash_flows[1:]) or not any(v > 0 for v in cash_flows[1:]):
        return Result.unavailable("IRR requires an initial outflow and subsequent nonnegative inflows with at least one positive inflow.")
    # Discounted inflows decrease monotonically in log(1+r). Compare their
    # logarithm to the investment to avoid overflow and underflow.
    investment = log(-cash_flows[0])
    inflows = [(i, log(v)) for i, v in enumerate(cash_flows[1:], 1) if v > 0]

    def residual(log_factor: float) -> float:
        terms = [amount - year * log_factor for year, amount in inflows]
        largest = max(terms)
        return largest + log(sum(exp(term - largest) for term in terms)) - investment

    lo, hi = -1.0, 1.0
    while residual(lo) < 0:
        lo *= 2
    while residual(hi) > 0:
        hi *= 2
    for _ in range(100):
        mid = (lo + hi) / 2
        if residual(mid) > 0:
            lo = mid
        else:
            hi = mid
    result = _calculate(lambda: expm1((lo + hi) / 2), initial=cash_flows[0])
    if result.value == -1:
        return Result.unavailable("IRR is too close to -100% to represent accurately.")
    return result
