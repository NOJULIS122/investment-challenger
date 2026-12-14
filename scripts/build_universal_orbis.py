"""Build the local aggregate artifact without changing the research database."""

import argparse
from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

from investment_challenger.config import MIN_PEERS
from investment_challenger.peer_groups import ADJACENT_BANDS
from investment_challenger.research_orbis import BANDS, DATABASE, METRICS, accounts, readonly
from investment_challenger.universal_orbis import LOCAL_CATALOG, ROOT, SCHEMA, SOURCE

DEFINITIONS = {
    'growth': ('growth', METRICS['growth'], 'five-year CAGR', 'Nominal', '%'),
    'real_growth': ('growth', METRICS['real_growth'], 'five-year CAGR', 'Real', '%'),
    'margin': ('margin', 'ebitda_margin', 'reported EBITDA', 'Nominal', '%'),
    'margin_change': ('margin_change', 'margin_change_pp', 'reported EBITDA change', 'Nominal', 'pp'),
    'staff': ('staff', 'staff_ratio', 'staff costs', 'Nominal', '%'),
    'materials': ('materials', 'materials_ratio', 'material costs', 'Nominal', '%'),
    'ebit_margin': ('ebit_margin', 'ebit_margin', 'reported EBIT / revenue', 'Nominal', '%'),
}
ANNUAL = ('margin', 'staff', 'materials', 'ebit_margin')
STANDARD_CUTS = (10, 25, 50, 75, 90)
DENSE_CUT_MINIMUM = 500
UNAVAILABLE = {
    'other_operating_expenses': 'No verified consistently defined Other operating expenses numerator.',
    'productivity': 'Employee counts exist. A consistent year-end headcount definition is unverified.',
    'capex_revenue': 'No usable gross additions to fixed assets in the reconciled financial inputs.',
    'capex_depreciation': 'Gross additions are unavailable. Combined D&A differs from depreciation.',
    'trade_nwc': 'Total debtors and creditors are not verified as trade balances.',
    'cash_flow': 'Sparse reported cash flow and no verified comparable CAPEX or operating NWC.',
    'adjusted_ebitda': 'Normalisation requires deal-specific evidence.',
    'valuation': 'Comparable transaction enterprise values and EBITDA are outside the account database.',
    'downside': 'Returns require case-specific assumptions and acquisition financing.',
}


def rows(frame, period, annual, labels, members):
    nace = frame.nace.astype('string').str.replace('.', '', regex=False)
    divisions = nace.str[:2]
    frame = frame.assign(division=divisions.where(divisions.isin(labels)))
    groups = list(frame.groupby('division', dropna=True))
    for group, prefixes in members.items():
        subset = frame.loc[nace.str.startswith(tuple(prefixes), na=False)]
        groups.append((group, subset))
    bands = {band: (band,) for band in BANDS}
    bands.update(dict(ADJACENT_BANDS.values()))
    for industry, group in groups:
        for band, parts in bands.items():
            if len(parts) > 1 and (industry in members or annual):
                continue
            for basis, peers in group.loc[group.revenue_group.isin(parts)].groupby('account_basis'):
                if len(peers) < MIN_PEERS:
                    continue
                for key in ANNUAL if annual else DEFINITIONS:
                    metric, column, definition, price, units = DEFINITIONS[key]
                    values = pd.to_numeric(peers[column], errors='coerce')
                    valid = values[np.isfinite(values)]
                    if len(valid) < MIN_PEERS:
                        continue
                    cuts = range(1, 100) if len(valid) >= DENSE_CUT_MINIMUM else STANDARD_CUTS
                    yield dict(
                        industry=industry, industry_description=labels.get(industry, industry),
                        revenue_group=band, period=period, reporting_year=int(period[-4:]),
                        accounting_basis=basis, eligible_companies=len(peers), sample_size=len(valid),
                        usable_observations=len(valid), metric=metric, definition=definition,
                        price_basis=price, units=units, source=SOURCE,
                        data_quality='Reconciled, metric-valid EUR accounts; German Local GAAP; 12 months',
                        cohort_status='Supplementary' if (
                            annual or industry in members or len(parts)>1 or key=='ebit_margin'
                        ) else 'Formal candidate',
                        band_reference='reporting-year revenue' if annual else 'opening-year revenue',
                        percentiles=dict(zip(cuts, map(float, np.percentile(valid, cuts)))),
                    )


def build(database, config):
    labels = {code: name for code, name in config['industry_labels'].items() if len(code)==2}
    fallbacks = config.get('fallbacks', {})
    members = {group: tuple(dict.fromkeys(
        code for code, groups in fallbacks.items() if group in groups))
        for groups in fallbacks.values() for group in groups}
    members.update(config.get('related_members', {}))
    labels.update({group: group.removeprefix('Related: ').capitalize() for group in members})
    with closing(readonly(database)) as conn:
        years = [int(year) for year, in conn.execute(
            "SELECT DISTINCT substr(closing_date,1,4) FROM research_metrics "
            "WHERE country='DE' AND months=12 AND basis='Local GAAP' ORDER BY 1")]
    result = []
    version = database.stat().st_mtime_ns
    for year in years:
        period = f'{year-5}–{year}'
        frame = accounts(database, version, period).copy()
        for field in ('revenue', 'ebit'):
            frame[field] = pd.to_numeric(frame[field], errors='coerce')
        frame['ebit_margin'] = frame.ebit.div(frame.revenue.where(frame.revenue.gt(0))).mul(100)
        result.extend(rows(frame, period, False, labels, members))
        annual = frame.assign(revenue_group=pd.cut(
            frame.revenue, [2000,10000,50000,np.nextafter(200000.,np.inf)], labels=BANDS, right=False))
        result.extend(rows(annual, str(year), True, labels, members))
    return dict(schema=SCHEMA, minimum_companies=MIN_PEERS, publication_status='Local only',
                industry_labels=labels, related_members=members, fallbacks=fallbacks,
                unavailable_metrics=UNAVAILABLE, standard_percentiles=STANDARD_CUTS,
                dense_cut_minimum=DENSE_CUT_MINIMUM, aggregates=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DATABASE)
    parser.add_argument('--output', type=Path, default=LOCAL_CATALOG)
    parser.add_argument('--taxonomy', type=Path, default=ROOT/'data/processed/orbis_peers.json')
    args = parser.parse_args()
    catalog = build(args.database, json.loads(args.taxonomy.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix('.tmp')
    with gzip.open(temporary, 'wt', encoding='utf-8') as stream:
        json.dump(catalog, stream, separators=(',', ':'), allow_nan=False)
    temporary.replace(args.output)
    print(f'{len(catalog["aggregates"]):,} distributions in {args.output}')
    print(Counter(row['metric'] for row in catalog['aggregates']))


if __name__ == '__main__':
    main()
