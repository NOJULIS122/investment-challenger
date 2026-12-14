"""Reconcile aggregate percentiles with direct read-only SQLite queries."""

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
from math import floor, ceil, isclose

from investment_challenger.config import EVALUATION_THRESHOLDS, MIN_PEERS
from investment_challenger.investor_workbook import read_investor_workbook
from investment_challenger.peer_groups import ADJACENT_BANDS
from investment_challenger.research_orbis import DATABASE, readonly
from investment_challenger.universal_orbis import LOCAL_CATALOG, ROOT, SOURCE, load_catalog
from investment_challenger.workbook_review import analyse

BANDS = {'2–10m': (2000, 10000), '10–50m': (10000, 50000), '50–200m': (50000, 200000)}
BANDS.update({band: (BANDS[parts[0]][0], BANDS[parts[-1]][1])
              for band, parts in ADJACENT_BANDS.values()})
CUTS = (10, 25, 50, 75, 90)
FIELDS = {
    'growth': 'five_year_revenue_multiple',
    'margin': 'CASE WHEN revenue>0 THEN 100.0*ebitda/revenue END',
    'margin_change': 'margin_change_pp',
    'staff': 'CASE WHEN employee_costs>=0 AND revenue>0 THEN 100.0*employee_costs/revenue END',
    'materials': 'CASE WHEN material_costs>=0 AND revenue>0 THEN 100.0*material_costs/revenue END',
    'ebit_margin': 'CASE WHEN revenue>0 THEN 100.0*ebit/revenue END',
}


def direct(db, row, catalog):
    period = row['period']
    end = int(period[-4:])
    annual = period.isdecimal()
    band_field = 'revenue' if annual else 'starting_revenue'
    low, high = BANDS[row['revenue_group']]
    prefixes = catalog['related_members'].get(row['industry'], (row['industry'],))
    scope = ' OR '.join("replace(nace,'.','') LIKE ?" for _ in prefixes)
    codes = ('C1', 'C2') if row['accounting_basis']=='Consolidated' else ('U1', 'U2')
    entries = db.execute(f"""
        WITH scoped_year AS (
            SELECT *, COUNT(*) OVER (PARTITION BY bvd_id) AS alternatives
            FROM research_metrics
            WHERE closing_date >= ? AND closing_date < ? AND country='DE'
              AND months=12 AND basis='Local GAAP' AND consolidation IN (?,?)
        )
        SELECT {FIELDS[row['metric']]} FROM scoped_year
        WHERE alternatives=1 AND ({scope}) AND {band_field}>=? AND
              {band_field} {'<=' if high==200000 else '<'} ?
        """, (f'{end}-01-01',f'{end+1}-01-01', *codes, *(p+'%' for p in prefixes), low, high)).fetchall()
    values = [value for value, in entries if value is not None]
    if row['metric']=='growth':
        factor = 1
        if row['price_basis']=='Real':
            cpi = json.loads((ROOT/'config/cpi.json').read_text())['index']
            factor = cpi[str(end-5)]/cpi[str(end)]
        values = [(pow(value*factor, .2)-1)*100 for value in values if value>0]
    values.sort()
    assert len(entries)==row['eligible_companies'] and len(values)==row['sample_size']==row['usable_observations'], row
    for cut, saved in row['percentiles'].items():
        index = (len(values)-1)*int(cut)/100
        expected = values[floor(index)] + (index-floor(index))*(values[ceil(index)]-values[floor(index)])
        assert isclose(saved, expected, abs_tol=1e-8, rel_tol=1e-12), (row, cut, expected)


def identity(r):
    return tuple(r[k] for k in ('metric','industry','revenue_group','period','accounting_basis','price_basis'))


def validate(database, path, cases):
    catalog = load_catalog(path)
    rows = catalog['aggregates']
    lookup = {identity(r): r for r in rows}
    assert len(lookup)==len(rows)
    for row in rows:
        assert row['eligible_companies']>=row['sample_size']>=MIN_PEERS
        assert set(map(str,CUTS)) <= row['percentiles'].keys()
        if row['sample_size'] < catalog['dense_cut_minimum']:
            assert set(row['percentiles'])==set(map(str,CUTS))
        assert not {'company_name','bvd_id','members','source_rows','observations'} & row.keys()
    divisions = sorted({r['industry'] for r in rows if r['industry'].isdecimal()})
    periods = sorted({r['period'] for r in rows if not r['period'].isdecimal()})
    years = sorted({r['period'] for r in rows if r['period'].isdecimal()})
    lines = [
        '# Universal Orbis benchmark catalog validation', '',
        f'- {len(rows):,} aggregate distributions across {len(divisions)} NACE divisions.',
        f'- {len(years)} annual reporting years ({years[0]}–{years[-1]}). Annual cohorts use reporting-year revenue and are supplementary only.',
        f'- {len(periods)} five-year periods ({", ".join(periods)}). Five-year cohorts use opening-year revenue.',
        '- Three original revenue bands, three adjacent-band sensitivities and separate consolidated and unconsolidated distributions.',
        '- Six metric definitions. Growth has nominal and real variants.',
        '- Distribution counts by metric: ' + ', '.join(f'{key} {n:,}' for key,n in sorted(Counter(r['metric'] for r in rows).items())) + '.',
        '- Qualifying related groups: ' + ', '.join(sorted({r['industry'] for r in rows if not r['industry'].isdecimal()})) + '.',
        '- Reconciled German 12-month Local GAAP accounts, one unambiguous account per company and consolidation basis per closing year. An observation counts once per metric and cohort.',
        '- Unresolved values are missing at the field level. Legitimate negative EBITDA/EBIT remain. No imputation or winsorisation.',
        '', '## Workbook validation', '',
        '| Case | Metric | NACE group | Basis | Opening band | Window | n | Comparability | P10 | P25 | P50 | P75 | P90 |',
        '|---|---|---|---|---|---|---:|---|---:|---:|---:|---:|---:|',
    ]
    tested = {}
    for label, file in cases:
        content = file.read_bytes()
        case = read_investor_workbook(content)
        review = analyse(case, sha256(content).hexdigest(), EVALUATION_THRESHOLDS, path, draft2=True)
        assert {int(p['Check'].split()[0]) for p in review['checks']} == set(range(1,11))
        assert any(p['Key']=='productivity' and p['Status']=='Cannot check' for p in review['peers'])
        assert any(p.get('Source')==SOURCE for p in review['peers']), (label, review['peers'])
        for peer in review['peers']:
            if peer.get('Source')!=SOURCE:
                continue
            metric, price = ('growth','Real') if peer['Key']=='real_growth' else (peer['Key'],'Nominal')
            key = (metric,peer['Group'],peer['Selected revenue bands'],peer['Benchmark period'],peer['Comparison basis'],price)
            tested[key] = lookup[key]
            cuts = [peer['Distribution'][f'P{p}'] for p in CUTS]
            assert cuts == [lookup[key]['percentiles'][str(p)] for p in CUTS]
            lines.append(f"| {label} | {peer['Key']} | {peer['Group']} | {peer['Comparison basis']} | "
                         f"{peer['Selected revenue bands']} | {peer['Benchmark period']} | {peer['Valid peers']} | "
                         f"{peer['Accounting comparability']} | " + ' | '.join(f'{cut:.2f}' for cut in cuts) + ' |')
    # Independently validate a distribution for every metric/price, period, band and accounting basis.
    representatives = {}
    for row in rows:
        for field in ('period','revenue_group','accounting_basis'):
            representatives.setdefault((field,row[field]), row)
        representatives.setdefault(('metric',row['metric'],row['price_basis']), row)
    tested.update((identity(row),row) for row in representatives.values())
    with closing(readonly(database)) as conn:
        for row in tested.values():
            direct(conn,row,catalog)
    lines += ['', f'All saved percentile cuts and eligible/usable counts matched direct SQLite calculations for {len(tested)} distributions.',
              '', '## Unavailable peer metrics', '']
    lines += [f'- **{metric}**. {reason}' for metric, reason in catalog['unavailable_metrics'].items()]
    return '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DATABASE)
    parser.add_argument('--catalog', type=Path, default=LOCAL_CATALOG)
    parser.add_argument('--velbrueck', type=Path, default=ROOT/'examples/synthetic-investor-package.xlsx')
    parser.add_argument('--hohenwald', type=Path, required=True)
    parser.add_argument('--future', type=Path, required=True)
    args = parser.parse_args()
    cases = [('Velbrück',args.velbrueck),('Hohenwald',args.hohenwald),('Future workbook',args.future)]
    report = validate(args.database,args.catalog,cases)
    target = args.catalog.parent/'validation.md'
    target.write_text(report)
    print(target)


if __name__ == '__main__':
    main()
