"""Generic result assembly; the ten research checks are a later milestone."""
from .models import CheckResult, WarningLevel
from .benchmarks import classify
from .config import Thresholds

def percentile_check(name, assumption, calculation, benchmark=None, *, question,
                     thresholds=Thresholds(), tail="high") -> CheckResult:
    """Caller supplies a metadata-matched benchmark from peer selection."""
    warning = classify(calculation.value, benchmark, thresholds, tail=tail)
    comparison = None if benchmark is None else f"{benchmark.source}; {benchmark.industry}; {benchmark.revenue_group}; {benchmark.period}; {benchmark.price_basis}; {benchmark.units}; {benchmark.accounting_basis}; {benchmark.definition}; percentiles {benchmark.percentiles}"
    explanation = ("Cannot check — " + ("; ".join(calculation.issues) or "insufficient comparable companies or required percentiles.") if warning == WarningLevel.CANNOT_CHECK else f"{warning.value}: comparison with supplied peer percentiles. Investigate supporting evidence; this does not establish whether the assumption is realistic.")
    return CheckResult(name, assumption, calculation.value, comparison,
                       None if benchmark is None else benchmark.sample_size,
                       warning, explanation, question,
                       "Cannot check" if warning == WarningLevel.CANNOT_CHECK else "Available")


def revenue_review(actuals, plan, units, thresholds=Thresholds()):
    """Calculate comparable annual growth rates and preserve both time spans."""
    from dataclasses import asdict, replace
    from .calculations import revenue_cagr
    from .data_validation import validate_numbers
    from .text import TEXT as t

    first, last = int(actuals.index[0]), int(actuals.index[-1])
    end = int(plan.index[-1])
    opening = actuals['Revenue'].iloc[0]
    base = actuals['Revenue'].iloc[-1]
    forecast = plan['Revenue'].iloc[-1]
    historical = revenue_cagr(opening, base, last-first)
    growth = revenue_cagr(base, forecast, end-last)
    assumption = None if validate_numbers(revenue=forecast) else float(forecast)
    result = percentile_check(t['cagr'], assumption, growth, question=t['question'], thresholds=thresholds)
    comparison = t['history_missing'] if historical.value is None else t['history_comparison'].format(
        first=first, last=last, years=last-first, growth=historical.value)
    result = replace(result, comparison=comparison, explanation=t['peer_absent'] if growth.value is not None else result.explanation)
    return {
        **asdict(result), 'units': units, 'price_basis': 'Nominal',
        'actual_years': [first, last], 'plan_years': [last, end],
        'actual_start_revenue': None if validate_numbers(revenue=opening) else float(opening),
        'plan_start_revenue': None if validate_numbers(revenue=base) else float(base),
        'historical_cagr': historical.value, 'thresholds': asdict(thresholds),
        'peer_source': None,
    }
