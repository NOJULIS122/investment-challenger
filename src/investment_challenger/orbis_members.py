"""Look up named members of existing catalog cohorts using the original local master."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import MIN_PEERS
from .orbis_windows import BANDS, company_window, prepare, read_source

COHORT_FIELDS = ('metric','price_basis','industry','accounting_basis','revenue_group','period')
SOURCE = 'Orbis local master, date and account screened'
BAND_MEMBERS = {**{band:(band,) for band in BANDS}, '2–50m':BANDS[:2],
                '2–200m':BANDS, '10–200m':BANDS[1:]}
ANNUAL = (('revenue','Revenue (€k)'),('ebitda','EBITDA (€k)'),('margin','EBITDA margin (%)'),
          ('staff_cost','Staff costs (€k)'),('capex','CAPEX (€k)'),('employees','Headcount'),
          ('materials','Material costs (€k)'),('depreciation','Depreciation (€k)'),
          ('inventory','Inventory (€k)'))


def related_industries(catalog):
    members = {}
    for division,groups in catalog.get('fallbacks',{}).items():
        for group in groups:
            members.setdefault(group,[]).append(division)
    return {**members,**catalog.get('related_members',{})}


class OrbisMembers:
    """Read-only cohort lookup. Named rows are released only after verification."""

    def __init__(self, master, catalog, cpi_file):
        catalog_data = json.loads(Path(catalog).read_text())
        self.cohorts = {tuple(row[field] for field in COHORT_FIELDS):row
                        for row in catalog_data['aggregates'] if row['source']==SOURCE}
        self.related = related_industries(catalog_data)
        self.cpi = {int(k):v for k,v in json.loads(Path(cpi_file).read_text())['index'].items()}
        self.data = read_source(master,include_company=True)
        self.prepared = prepare(self.data,catalog_data['industry_labels'])

    def lookup(self, peer):
        key = peer['Key']
        cohort = self.cohorts.get(('growth' if key=='real_growth' else key,
                                  'Real' if key=='real_growth' else 'Nominal',
                                  peer['Group'],peer['Comparison basis'],
                                  peer['Selected revenue bands'],peer['Benchmark period']))
        if (not cohort or peer.get('Source')!=SOURCE or peer['Valid peers']<MIN_PEERS
                or cohort['sample_size']!=peer['Valid peers']
                or any(not np.isclose(value, cohort['percentiles'].get(p[1:], np.nan), rtol=0, atol=1e-8)
                       for p,value in (peer.get('Distribution') or {}).items())):
            return None
        first, last = map(int,cohort['period'].split('–'))
        years = last-first
        group = cohort['industry']
        bands = BAND_MEMBERS[cohort['revenue_group']]
        parts = []
        window_offsets = (0,) if years==4 else range(6)
        for offset in window_offsets:
            if not self.prepared[5][offset].dt.year.eq(last).any():
                continue
            frame, mask, *_ = company_window(self.data,self.prepared,self.cpi,offset,years)
            if group in self.related:
                scope = frame.industry.str.startswith(tuple(self.related[group]))
            elif len(group)==2:
                scope = frame.industry.str.startswith(group)
            else:
                scope = frame.industry.eq(group)
            exact_period = frame.period.eq(cohort['period']).fillna(False).astype(bool)
            match = (mask & scope & exact_period &
                     frame.accounting_basis.eq(cohort['accounting_basis']) &
                     frame.revenue_group.isin(bands) & np.isfinite(frame[key]))
            records = frame.loc[match]
            if not records.empty:
                parts.append((offset,records))
        if not parts:
            return None
        members = pd.concat([frame for _,frame in parts])
        if len(members)!=cohort['sample_size'] or members.index.has_duplicates:
            return None
        composition = {str(band):int(count) for band,count in members.revenue_group.value_counts().items() if count}
        if composition!=cohort['revenue_composition']:
            return None
        cuts = cohort['percentiles']
        if not np.allclose(members[key].quantile([int(p)/100 for p in cuts]),list(cuts.values()),
                           rtol=0,atol=1e-8):
            return None

        detail = pd.concat([self._financials(offset,years,last,frame) for offset,frame in parts])
        names = detail['Company name'].astype('string').str.strip()
        if names.isna().any() or names.eq('').any():
            return None
        detail['Benchmark observation'] = members[key]
        ranks = ('25','75','90')
        distances = np.abs(members[key].to_numpy()[:,None]-[cuts[rank] for rank in ranks])
        nearest = np.isclose(distances,distances.min(axis=1,keepdims=True),rtol=0,atol=1e-10)
        markers = [' / '.join(f'P{rank}' for rank,matched in zip(ranks,row) if matched) for row in nearest]
        detail.insert(1,'Closest to',markers)
        columns = ['Company name','Closest to','Benchmark observation']
        columns += [name for name in detail if name not in columns]
        return detail[columns].sort_values('Benchmark observation',kind='stable').reset_index(drop=True)

    def _financials(self, offset, years, last, records):
        idx = records.index
        _, number, _, _, _, _, revenue, reported, recovered = self.prepared
        rows = pd.DataFrame({'Company name':self.data.loc[idx,'company'],
                             'NACE':records.industry,
                             'Starting revenue band':records.revenue_group.astype('string'),
                             'Nominal revenue CAGR (%)':records.growth,
                             'Real revenue CAGR (%)':records.real_growth})
        recovered_years = []
        for step in range(years+1):
            i, year = offset+step, last-step
            recovered_years.append(pd.Series(str(year),index=idx).where(
                reported[i].loc[idx].isna() & recovered[i].loc[idx].notna()))
            for field, label in ANNUAL:
                if field=='revenue':
                    values = revenue[i]
                elif field=='ebitda':
                    values = recovered[i]
                elif field=='margin':
                    values = recovered[i].div(revenue[i].where(revenue[i].gt(0)))*100
                elif f'{field}_y{i}' in self.data:
                    values = number(f'{field}_y{i}')
                else:
                    continue
                selected = values.loc[idx]
                if selected.notna().any():
                    rows[f'{label} {year}'] = selected
        rows['Verified EBITDA recovery year'] = pd.concat(recovered_years,axis=1).apply(
            lambda line: ', '.join(line.dropna()),axis=1)
        return rows
