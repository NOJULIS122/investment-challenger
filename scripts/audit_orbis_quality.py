"""Audit Orbis source screens and selected cohorts using aggregate output only."""
import argparse
import json
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from investment_challenger.config import EVALUATION_THRESHOLDS
from investment_challenger.investor_workbook import read_investor_workbook
from investment_challenger.orbis_members import OrbisMembers
from investment_challenger.orbis_windows import company_window
from investment_challenger.peer_explorer import selected_cohorts
from investment_challenger.workbook_review import analyse


def source_diagnostics(lookup):
    data = lookup.data
    source_rows = data.source_row
    aligned = data.supplement_closing_date_y0.notna() & data.latest_year.notna()
    closing_years = lookup.prepared[5][0].dt.year
    basis = lookup.prepared[4]
    eligible_counts = {'Consolidated':0,'Unconsolidated':0}
    loss_making = set()
    invalid_costs = {'staff':0,'materials':0}
    for offset in range(6):
        frame,mask,*_ = company_window(data,lookup.prepared,lookup.cpi,offset,5)
        for group in eligible_counts:
            eligible_counts[group] += int((mask & frame.accounting_basis.eq(group)).sum())
        loss_making.update(frame.index[mask & frame.margin.lt(0)])
        for metric,field in (('staff','staff_cost'),('materials','materials')):
            column = f'{field}_y{offset}'
            if column in data:
                invalid_costs[metric] += int((mask & lookup.prepared[1](column).lt(0)).sum())
    return {
        'records':len(data),
        'raw accounting codes':{str(k):int(n) for k,n in data.consolidation.value_counts(dropna=False).items()},
        'known codes disagreeing with supplement':int((basis.notna() & data.supplement_supplement_consolidation.notna()
                                                       & data.consolidation.ne(data.supplement_supplement_consolidation)).sum()),
        'unrecognised or missing accounting codes':int(basis.isna().sum()),
        'reported latest year differs from recorded close':int((aligned & closing_years.notna()
                                                                  & closing_years.ne(lookup.prepared[1]('latest_year'))).sum()),
        'missing final closing dates':int(closing_years.isna().sum()),
        'duplicate source row keys':int((source_rows.notna() & source_rows.duplicated(keep=False)).sum()),
        'eligible five-year windows by accounting basis':eligible_counts,
        'distinct eligible companies with negative final EBITDA in at least one window':len(loss_making),
        'eligible company-windows with negative cost excluded from that metric':invalid_costs,
        'audit counts':dict(lookup.prepared[0]),
    }


def cohort_diagnostics(lookup, published, peer):
    detail = lookup.lookup(peer)
    cloud_detail = published.lookup(peer) if published else None
    if detail is None or (published is not None and
        (cloud_detail is None or not np.allclose(detail['Benchmark observation'],cloud_detail['Benchmark observation'],
                                                 rtol=0,atol=1e-8))):
        raise ValueError(f"Unable to reproduce cohort {peer['Key']} {peer['Group']} {peer['Benchmark period']}")
    values = detail['Benchmark observation']
    q25,q75 = values.quantile([.25,.75])
    iqr = q75-q25
    outliers = (values < q25-3*iqr) | (values > q75+3*iqr)
    probabilities = [.10,.25,.50,.75,.90]
    observed = values.quantile(probabilities).round(6).tolist()
    sensitivity = values[~outliers].quantile(probabilities).round(6).tolist() if (~outliers).sum()>=30 else None
    return {
        'metric':peer['Key'],'industry':peer['Group'],'basis':peer['Comparison basis'],
        'band':peer['Selected revenue bands'],'period':peer['Benchmark period'],
        'n':len(values),'negative observations':int(values.lt(0).sum()),
        'observations outside three IQR fences':int(outliers.sum()),
        'percentiles P10 P25 P50 P75 P90':observed,
        'diagnostic percentiles without outside-fence observations':sensitivity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('master',type=Path)
    parser.add_argument('workbooks',type=Path,nargs='+')
    parser.add_argument('--catalog',type=Path,default=ROOT/'data/processed/orbis_peers.json')
    parser.add_argument('--published-source',type=Path)
    args = parser.parse_args()
    cpi = ROOT/'config/cpi.json'
    lookup = OrbisMembers(args.master,args.catalog,cpi)
    published = OrbisMembers(args.published_source,args.catalog,cpi) if args.published_source else None
    report = {'source':source_diagnostics(lookup),'cases':[]}
    for workbook in args.workbooks:
        content = workbook.read_bytes()
        review = analyse(read_investor_workbook(content),sha256(content).hexdigest(),
                         EVALUATION_THRESHOLDS,args.catalog,draft2=True)
        cohorts = [cohort_diagnostics(lookup,published,peer) for peer in selected_cohorts(review)]
        report['cases'].append({'file':workbook.name,'cohorts':cohorts})
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
