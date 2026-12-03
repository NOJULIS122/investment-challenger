"""The local Orbis input and eligibility rules shared by aggregation and peer lookup."""
from collections import Counter

import numpy as np
import pandas as pd

MASTER = 'Orbis_Investment_Challenger_Master_65096_LOCAL_ONLY.csv'
BANDS = ('2–10m', '10–50m', '50–200m')
DEFINITIONS = {'growth':'five-year CAGR', 'margin':'reported EBITDA',
               'margin_change':'reported EBITDA change', 'staff':'staff costs',
               'materials':'material costs'}


def read_source(master, *, include_company=False):
    columns = ('source_row','country','nace4','consolidation','latest_year',
               'supplement_bvd_id','supplement_supplement_consolidation','supplement_supplement_nace4',
               'preliminary_EBITDA_y0_th_EUR','preliminary_EBITDA_y5_th_EUR',
               'preliminary_EBITDA_y0_source','preliminary_EBITDA_y5_source',
               'preliminary_recovered_EBITDA_years')
    prefixes = ('revenue','ebitda','staff_cost','materials','supplement_closing_date',
                'supplement_months','supplement_accounting_practice')
    if include_company:
        columns += ('company','peer_record_key')
        prefixes += ('employees','depreciation','inventory','capex')
    return pd.read_csv(master, usecols=lambda c: c in columns or c.startswith(tuple(p+'_y' for p in prefixes)),
                       dtype={'supplement_bvd_id':'string','peer_record_key':'string','nace4':'string'},
                       low_memory=False)


def prepare(data, labels):
    """Normalise the authoritative dataset without removing rows or losing their identity."""
    counts = Counter(records=len(data))
    n = lambda name: pd.to_numeric(data[name],errors='coerce').replace([np.inf,-np.inf],np.nan)
    identifier = 'peer_record_key' if 'peer_record_key' in data else 'supplement_bvd_id'
    ids = data[identifier].str.strip().replace('',pd.NA)
    unique = ids.notna() & ~ids.duplicated(keep=False)
    counts.update(missing_ids=int(ids.isna().sum()), duplicate_id_rows=int((ids.notna() & ~unique).sum()))
    identity = unique & data.source_row.notna() & ~data.source_row.duplicated(keep=False)
    pattern = r'^[A-Za-z]?([0-9]{2})(?:\.?([0-9]{2}))?(?:\.0)?$'
    def normalize(column):
        parts = data[column].astype('string').str.strip().str.extract(pattern)
        return parts[0] + parts[1].fillna('')
    primary = normalize('nace4')
    supplement = normalize('supplement_supplement_nace4')
    conflict = primary.notna() & supplement.notna() & primary.ne(supplement).fillna(False)
    nace = primary.combine_first(supplement).mask(conflict)
    counts['conflicting_nace_rows'] = int(conflict.sum())
    counts['export_nace_2822_records'] = int(nace.eq('2822').sum())
    if labels:
        padded = ~nace.isin(labels) & nace.str.len().eq(4)
        padded_division = padded & nace.str.endswith('00') & nace.str[:2].isin(labels)
        padded_group = padded & nace.str.endswith('0') & nace.str[:3].isin(labels)
        division_only = padded_division | padded_group
        counts['padded_nace_rows_used_at_division_only'] = int(division_only.sum())
        nace = nace.mask(division_only,nace.str[:2])
        invalid = nace.notna() & ~nace.isin(labels)
        counts['unrecognized_nace_rows'] = int(invalid.sum())
        nace = nace.mask(invalid)
    counts['missing_or_invalid_nace_rows'] = int(nace.isna().sum())
    basis = data.consolidation.map({'U1':'Unconsolidated','U2':'Unconsolidated','C1':'Consolidated','C2':'Consolidated'})
    dates = [pd.to_datetime(data[f'supplement_closing_date_y{i}'],format='ISO8601',errors='coerce') for i in range(11)]
    revenue = [n(f'revenue_y{i}') for i in range(11)]
    ebitda = [n(f'ebitda_y{i}') for i in range(11)]
    recovered = [x.copy() for x in ebitda]
    for i in (0,5):
        tag = data[f'preliminary_EBITDA_y{i}_source'].astype(str).str.contains('recover|reconstruct', case=False, regex=True)
        eligible = identity & tag & n('preliminary_recovered_EBITDA_years').eq(1) & ebitda[i].isna()
        value = n(f'preliminary_EBITDA_y{i}_th_EUR')
        recovered[i] = ebitda[i].mask(eligible, value)
        counts['verified_package_recoveries'] += int((eligible & value.notna()).sum())
    return counts, n, identity, nace, basis, dates, revenue, ebitda, recovered


def company_window(data, prepared, cpi, i, years):
    """Return one reporting window with eligibility masks and metric-specific values."""
    _, n, identity, nace, basis, dates, revenue, _, recovered = prepared
    j = i+years
    expiry = dates[i].dt.year
    closing_year_agrees = dates[0].dt.year.eq(n('latest_year'))
    periods = closing_year_agrees.copy()
    for k in range(i,j+1):
        d = dates[k]
        same_day = d.dt.day.eq(dates[i].dt.day) | (
            d.dt.month.eq(2) & d.dt.day.isin([28,29]) & dates[i].dt.day.isin([28,29]))
        periods &= d.dt.year.eq(expiry-(k-i)) & d.dt.month.eq(dates[i].dt.month) & same_day & n(f'supplement_months_y{k}').eq(12)
    valid_revenue = pd.concat(revenue[i:j+1],axis=1).gt(0).all(axis=1)
    local = pd.concat([data[f'supplement_accounting_practice_y{k}'].eq('Local GAAP')
                       for k in range(i,j+1)],axis=1).all(axis=1)
    supported = identity & data.country.eq('DE') & basis.notna() & nace.notna() & local & data.consolidation.eq(data.supplement_supplement_consolidation)
    start = revenue[j]
    band = pd.cut(start,[2000,10000,50000,200000.000001],labels=BANDS,right=False)
    mask = supported & periods & valid_revenue & band.notna()
    period = (expiry-years).astype('Int64').astype('string') + '–' + expiry.astype('Int64').astype('string')
    frame = pd.DataFrame(dict(industry=nace,accounting_basis=basis,revenue_group=band,period=period))
    ratio = revenue[i].div(start.where(start.gt(0)))
    frame['growth'] = (ratio.pow(1/years)-1)*100
    frame['real_growth'] = ((ratio*(expiry-years).map(cpi)/expiry.map(cpi)).pow(1/years)-1)*100
    frame['margin'] = recovered[i].div(revenue[i].where(revenue[i].gt(0)))*100
    frame['margin_change'] = frame.margin - recovered[j].div(start.where(start.gt(0)))*100
    for key, col in [('staff','staff_cost'),('materials','materials')]:
        cost = n(f'{col}_y{i}')
        frame[key] = cost.where(cost.ge(0)).div(revenue[i].where(revenue[i].gt(0)))*100
    return frame, mask, expiry, closing_year_agrees, periods, valid_revenue, supported, band
