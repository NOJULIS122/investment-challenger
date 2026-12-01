"""Read-only reference layer for the supplied Orbis CPI reconstruction."""
from functools import lru_cache
import json
from pathlib import Path

from .config import MIN_PEERS
from .peer_groups import candidate_hierarchy

FILENAME = 'orbis_supplied_inflation.json'
CUTS = (10, 25, 50, 75, 90)
ACCOUNTING_CODES = {
    'Consolidated':'Consolidated_C1_C2',
    'Unconsolidated':'Unconsolidated_U1_U2',
}


@lru_cache(maxsize=2)
def load_reference(path, version):
    """Cache the aggregate index by file version."""
    document = json.loads(Path(path).read_text())
    rows = {tuple(row[:4]):row[4:] for row in document['rows']}
    return document['source'], rows


def supplied_references(path, request, fallback, nominal, real):
    if not path.exists() or not request:
        return []
    source, rows = load_reference(str(path), path.stat().st_mtime_ns)
    attempts = list(candidate_hierarchy(request['industry'], request['revenue_group'], fallback))
    target_basis = request['accounting_basis']
    bases = [target_basis] if target_basis else ['Unconsolidated','Consolidated']
    if target_basis == 'Consolidated':
        bases.append('Unconsolidated')
    result = []
    for basis in bases:
        code = ACCOUNTING_CODES[basis]
        window = request['period']
        available = [(industry,band,level,rows.get((industry,band,window,code)))
                     for industry,band,level in attempts]
        chosen = next((entry for entry in available if entry[-1] and entry[-1][0] >= MIN_PEERS), None)
        if chosen is None:
            checked = [entry for entry in available if entry[-1] is not None]
            chosen = max(checked,key=lambda entry:entry[-1][0],default=None)
        if chosen is None:
            continue
        industry,band,level,values = chosen
        n, nominal_cuts, real_cuts = values
        # A supplied cohort uses independent eligibility and does not drive app warnings.
        for price_basis, cuts, forecast in [('Nominal',nominal_cuts,nominal),('Real',real_cuts,real)]:
            if n < MIN_PEERS:
                status = 'Cannot check — fewer than 30 peers'
            elif price_basis=='Real' and forecast is None:
                status = ('Context only — forecast inflation is missing or invalid' if nominal is not None
                          else 'Context only — seller growth is unavailable')
            else:
                status = 'Reference only — independent cohort rules'
            result.append({
                'Source':source, 'Group':industry, 'Revenue bands':band,'Accounting basis':basis,
                'Accounting codes': code,'Period':window,'Price basis':price_basis,
                'Peer count':n, 'Industry fallback level':level,
                'Reference level':4, 'Status':status,'Seller CAGR (%)':forecast,
                'Hierarchy counts':' → '.join(f'{ind} {band_}: {data[0] if data is not None else "not supplied"}'
                                              for ind,band_,_,data in available),
                **{f'P{p}':cut for p,cut in zip(CUTS,cuts if n >= MIN_PEERS else [None]*len(CUTS),strict=True)},
            })
        if target_basis == basis and n >= MIN_PEERS:
            break
    return result
