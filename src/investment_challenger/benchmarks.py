"""Consume supplied aggregate percentiles only. No real benchmarks bundled."""
from dataclasses import dataclass
from .config import Thresholds, MIN_PEERS
from .models import WarningLevel
from .data_validation import validate_numbers

@dataclass(frozen=True)
class AggregateBenchmark:
    metric: str
    industry: str
    revenue_group: str
    period: str
    source: str
    sample_size: int
    percentiles: dict[int, float]
    price_basis: str = "Nominal"
    units: str = "decimal ratio"
    accounting_basis: str = "Unconsolidated"
    definition: str = ""
    revenue_composition: dict[str, int] | None = None

    def __post_init__(self):
        if type(self.sample_size) is not int or self.sample_size < 0:
            raise ValueError("Sample size must be a nonnegative company count.")
        if not all((self.metric, self.industry, self.revenue_group, self.period, self.source)):
            raise ValueError("Benchmark provenance is required.")
        pairs = sorted(self.percentiles.items())
        if any(type(p) is not int or not 0 <= p <= 100 or validate_numbers(value=v) for p,v in pairs):
            raise ValueError("Invalid aggregate percentiles.")
        if any(a[1] > b[1] for a,b in zip(pairs, pairs[1:])):
            raise ValueError("Percentiles must be monotonic.")

def classify(value, benchmark: AggregateBenchmark | None, thresholds=Thresholds(), *, tail="high") -> WarningLevel:
    """Strict tail boundaries: equality at amber is unflagged; at red is amber."""
    if tail not in {"high", "low"}:
        raise ValueError("Tail must be high or low.")
    if validate_numbers(value=value) or benchmark is None or benchmark.sample_size < MIN_PEERS:
        return WarningLevel.CANNOT_CHECK
    amber, red = ((thresholds.high_amber, thresholds.high_red) if tail == "high" else (thresholds.low_amber, thresholds.low_red))
    if amber not in benchmark.percentiles or red not in benchmark.percentiles:
        return WarningLevel.CANNOT_CHECK
    a, r = benchmark.percentiles[amber], benchmark.percentiles[red]
    if (value > r if tail == "high" else value < r):
        return WarningLevel.RED
    if (value > a if tail == "high" else value < a):
        return WarningLevel.AMBER
    return WarningLevel.NONE


def numerical_signal(value, peer, threshold_values, tail, unit):
    """Describe the seller's numerical position independently of comparability."""
    outcome = peer.get('Reference warning') or peer.get('Status')
    if value is None or outcome not in ('Amber','Red','No percentile warning'):
        return ''
    thresholds = Thresholds(**threshold_values)
    if tail=='high':
        cut = thresholds.high_red if outcome=='Red' else thresholds.high_amber
        relation = 'At or below' if outcome=='No percentile warning' else 'Above'
    else:
        cut = thresholds.low_red if outcome=='Red' else thresholds.low_amber
        relation = 'At or above' if outcome=='No percentile warning' else 'Below'
    limit = peer.get(f'P{cut}')
    if limit is None:
        limit = (peer.get('Distribution') or {}).get(f'P{cut}')
    if limit is None:
        return ''
    suffix = unit if unit in ('%','×') else f' {unit}'
    return f'{relation} P{cut} ({value:,.2f}{suffix} vs {limit:,.2f}{suffix})'
