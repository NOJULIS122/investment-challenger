"""Transparent selection of precomputed groups; never pools industries."""
from dataclasses import dataclass
from .benchmarks import AggregateBenchmark
from .config import MIN_PEERS

@dataclass(frozen=True)
class PeerSelection:
    original_industry: str
    benchmark: AggregateBenchmark | None
    fallback_used: bool
    explanation: str

def industry_hierarchy(industry, fallback_mapping=None):
    """Order a known class, its parent division and curated related groups."""
    code = industry.replace('.', '')
    division = code[:2] if code.isdecimal() else code
    mapping = fallback_mapping or {}
    return list(dict.fromkeys([code, division, *mapping.get(code, ()), *mapping.get(division, ())]))


ADJACENT_BANDS = {
    '2–10m': ('2–50m', ('2–10m','10–50m')),
    '10–50m': ('2–200m', ('2–10m','10–50m','50–200m')),
    '50–200m': ('10–200m', ('10–50m','50–200m')),
}


def candidate_hierarchy(industry, revenue_group, fallback_mapping=None):
    """Yield (industry, band, level) in order of comparison preference."""
    industries = industry_hierarchy(industry, fallback_mapping)
    code = industries[0]
    division = code[:2] if code.isdecimal() else code
    yield code,revenue_group,1 if len(code)==4 else 2
    if code != division:
        yield division,revenue_group,2
    if division.isdecimal() and revenue_group in ADJACENT_BANDS:
        yield division,ADJACENT_BANDS[revenue_group][0],3
    for related in industries:
        if related not in (code,division):
            yield related,revenue_group,4


def draft2_hierarchy(industry, revenue_group, fallback_mapping=None):
    """Keep the original revenue band and start at the two-digit division."""
    industries = industry_hierarchy(industry,fallback_mapping)
    code = industries[0]
    division = code[:2] if code.isdecimal() else code
    yield division,revenue_group,2
    for related in industries:
        if related not in (code,division):
            yield related,revenue_group,4


def preceding_five_year_window(period):
    """Use only the immediately preceding cohort and keep the five-year horizon."""
    try:
        start, end = map(int,period.split('–'))
    except (AttributeError,ValueError):
        return None
    return f'{start-1}–{end-1}' if end-start==5 else None


def select_peer_group(aggregates, *, industry, metric, revenue_group, period,
                      price_basis, units, accounting_basis, definition,
                      fallback_mapping=None, draft2=False) -> PeerSelection:
    """Fallback map names a separately supplied related-industry aggregate."""
    hierarchy = draft2_hierarchy if draft2 else candidate_hierarchy
    candidates = list(hierarchy(industry,revenue_group,fallback_mapping))
    for candidate, band, level in candidates:
        matches = [b for b in aggregates if (b.industry, b.metric, b.revenue_group, b.period, b.price_basis, b.units, b.accounting_basis, b.definition) == (candidate, metric, band, period, price_basis, units, accounting_basis, definition)]
        if len(matches) > 1:
            return PeerSelection(industry, None, False, "Cannot check — ambiguous duplicate aggregate groups.")
        if matches and matches[0].sample_size >= MIN_PEERS:
            return PeerSelection(industry, matches[0], (candidate,band)!=(candidates[0][0],candidates[0][1]), "Supplied aggregate selected; source and actual group must be displayed.")
    return PeerSelection(industry, None, False, "Cannot check — insufficient comparable companies.")

def primary_peer_record(records):
    """Select by comparability and catalog order, independently of the seller result."""
    eligible = []
    for peer in records:
        period, band = peer.get('Period'),peer.get('Size')
        target_basis = peer.get('Accounting-basis status')
        original, group = peer.get('Original industry'),peer.get('Group')
        if original and group!=original[:2] and not (group and group.startswith('Related: ') and peer.get('Level')==4):
            continue
        if ((peer.get('Valid peers') or 0) < MIN_PEERS
                or target_basis not in ('Consolidated','Unconsolidated')
                or peer.get('Comparison basis')!=target_basis
                or peer.get('Period match')=='Previous five-year window'
                or (period and peer.get('Benchmark period')!=period)
                or not period or not band or peer.get('Selected revenue bands')!=band):
            continue
        eligible.append(peer)
    return min(eligible,key=lambda peer:peer.get('Accounting comparability')!='Formal',default=None)
