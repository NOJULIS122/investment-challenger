"""Read verified research accounts locally and calculate metric-specific cohorts."""
from collections import Counter
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd

from .config import MIN_PEERS
from .peer_groups import ADJACENT_BANDS, candidate_hierarchy, preceding_five_year_window

ROOT = Path(__file__).resolve().parents[2]
DATABASE = ROOT/'outputs/orbis_database/orbis_financial_research.sqlite3'
SOURCE = 'Orbis reconciled research SQLite'
BANDS = ('2–10m','10–50m','50–200m')
ACCOUNTING = {'C1':'Consolidated','C2':'Consolidated','U1':'Unconsolidated','U2':'Unconsolidated'}
METRICS = {'growth':'Nominal revenue CAGR (%)','real_growth':'Real revenue CAGR (%)',
           'margin':'ebitda_margin','margin_change':'margin_change_pp',
           'staff':'staff_ratio','materials':'materials_ratio'}


def database_path():
    configured = os.environ.get('IC_ORBIS_RESEARCH_DB')
    path = Path(configured).expanduser() if configured else DATABASE
    # An explicit legacy master selection remains available for local recovery.
    if not configured and os.environ.get('IC_ORBIS_MASTER'):
        return None
    return path if path.is_file() else None


def readonly(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)


@lru_cache(maxsize=6)
def accounts(path, version, period):
    first,last = map(int,period.split('–'))
    cpi = json.loads((ROOT/'config/cpi.json').read_text())['index']
    with closing(readonly(path)) as db:
        data = pd.read_sql_query("""
            SELECT * FROM research_metrics
            WHERE country='DE' AND months=12 AND basis='Local GAAP'
            AND closing_date>=? AND closing_date<?
            AND consolidation IN ('C1','C2','U1','U2')
            """,db,params=(f'{last}-01-01',f'{last+1}-01-01'))
    data['account_basis'] = data.consolidation.map(ACCOUNTING)
    # Quarantine ambiguous alternatives within a company and accounting basis before any filters.
    data = data.loc[~data.duplicated(['bvd_id','account_basis'],keep=False)].copy()
    for field in ('starting_revenue', 'five_year_revenue_multiple'):
        data[field] = pd.to_numeric(data[field], errors='coerce')
    data['revenue_group'] = pd.cut(data.starting_revenue,
                                   [2000,10000,50000,np.nextafter(200000.,np.inf)],labels=BANDS,right=False)
    multiple = data.five_year_revenue_multiple.where(data.five_year_revenue_multiple.gt(0))
    data[METRICS['growth']] = (multiple.pow(1/5)-1)*100
    data[METRICS['real_growth']] = ((multiple*cpi[str(first)]/cpi[str(last)]).pow(1/5)-1)*100 if (
        str(first) in cpi and str(last) in cpi) else np.nan
    return data


def cohort(path, period, industry, band, basis, metric, catalog):
    data = accounts(path,path.stat().st_mtime_ns,period)
    prefixes = catalog.get('related_members',{}).get(industry)
    if prefixes is None and industry.startswith('Related:'):
        prefixes = [division for division,groups in catalog.get('fallbacks',{}).items() if industry in groups]
    field = METRICS[metric]
    if prefixes == []:
        return data.iloc[:0]
    bands = next((parts for label,parts in ADJACENT_BANDS.values() if label==band),(band,))
    nace = data.nace.astype('string').str.replace('.','',regex=False)
    scope = nace.str.startswith(tuple(prefixes or (industry,)),na=False)
    return data.loc[scope & data.account_basis.eq(basis) & data.revenue_group.isin(bands)
                    & np.isfinite(pd.to_numeric(data[field],errors='coerce'))]


def case_catalog(path, catalog, requests):
    aggregates, coverage = [], []
    for key,request in requests.items():
        period = request['period']
        prior = preceding_five_year_window(period)
        for group,band,_ in candidate_hierarchy(request['industry'],request['revenue_group'],catalog.get('fallbacks')):
            for window in (p for p in (period,prior) if p):
                for basis in ('Consolidated','Unconsolidated'):
                    peers = cohort(path,window,group,band,basis,key,catalog)
                    count = len(peers)
                    record = dict(metric='growth' if key=='real_growth' else key,industry=group,
                                  revenue_group=band,period=window,accounting_basis=basis,
                                  price_basis=request['price_basis'],sample_size=count)
                    if count>=MIN_PEERS:
                        aggregates.append({**record,'source':SOURCE,'units':'%','definition':request['definition'],
                                           'revenue_composition':dict(Counter(peers.revenue_group)),
                                           'percentiles':{str(i):float(v) for i,v in enumerate(
                                               np.percentile(peers[METRICS[key]],range(1,100)),1)}})
                    else:
                        coverage.append(record)
    return {**catalog,'aggregates':aggregates,'coverage_below_minimum':coverage}


def peer_details(path, peer, catalog):
    metric = peer['Key']
    period = peer['Benchmark period']
    peers = cohort(path,period,peer['Group'],peer['Selected revenue bands'],peer['Comparison basis'],metric,catalog)
    observations = peers[METRICS[metric]]
    saved = peer.get('Distribution') or {}
    if len(peers)!=peer['Valid peers'] or any(
        not np.isclose(np.percentile(observations,int(p[1:])),value,rtol=0,atol=1e-8) for p,value in saved.items()
    ):
        return None
    fields = ('tangible_fixed_assets','intangible_assets','cash','short_term_loans','long_term_debt')
    with closing(readonly(path)) as db:
        names = pd.read_sql_query(f'''
            SELECT p.bvd_id,MIN(json_extract(r.data,'$.company')) AS "Company name"
            FROM periods p JOIN source_rows r USING(source_id,source_row)
            JOIN sources s ON s.id=p.source_id
            WHERE p.bvd_id IN ({','.join('?' for _ in peers.bvd_id)})
              AND s.path LIKE '%/Orbis_Investment_Challenger_Master_65096_LOCAL_ONLY.csv'
            GROUP BY p.bvd_id
            ''',db,params=tuple(peers.bvd_id))
        evidence = pd.read_sql_query(f"""
            SELECT bvd_id,closing_date,consolidation,field,value FROM reconciled_values
            WHERE bvd_id IN ({','.join('?' for _ in peers.bvd_id)}) AND closing_date>=? AND closing_date<?
            AND months=12 AND basis='Local GAAP' AND conflict=0 AND currency='EUR' AND unit='thousand'
            AND field IN ({','.join('?' for _ in fields)})
            """,db,params=(*peers.bvd_id,f'{period[-4:]}-01-01',f'{int(period[-4:])+1}-01-01',*fields))
    index = ['bvd_id','closing_date','consolidation']
    frame = peers.assign(**{'Benchmark observation':observations}).set_index(index)
    if not evidence.empty:
        frame = frame.join(evidence.pivot(index=index,columns='field',values='value'))
    financials = {'revenue':'Revenue','ebitda':'EBITDA','ebit':'EBIT','income_tax':'Income tax expense',
                  'da':'D&A','employee_costs':'Employee costs','material_costs':'Materials costs',
                  'capex':'CAPEX','inventory':'Inventories','debtors':'Debtors','creditors':'Creditors',
                  'cfo':'Operating cash flow','cfi':'Investing cash flow','tangible_fixed_assets':'Tangible fixed assets',
                  'intangible_assets':'Intangible fixed assets','cash':'Cash','short_term_loans':'Short-term loans',
                  'long_term_debt':'Long-term debt'}
    labels = {field:f'{title} (€k)' for field,title in financials.items() if field in frame and frame[field].notna().any()}
    output = frame[['Benchmark observation','nace','months','basis','employees',*labels]].rename(columns={
        **labels,'nace':'NACE','months':'Months','basis':'Accounting standard','employees':'Employees (source definition)'})
    output = output.reset_index().merge(names,how='left',on='bvd_id',validate='one_to_one')
    output['Company name'] = output['Company name'].fillna('Name unavailable in the application master')
    cuts = [(label,saved[label]) for label in ('P25','P75','P90') if label in saved]
    if cuts:
        output['Closest to'] = output['Benchmark observation'].map(
            lambda value: min(cuts,key=lambda cut:abs(value-cut[1]))[0])
    leading = ['Company name','Benchmark observation','Closing date','Consolidation code']
    output = output.rename(columns={'bvd_id':'BvD ID','closing_date':'Closing date',
                                    'consolidation':'Consolidation code'})
    remaining = [column for column in output if column not in leading]
    return output[[*leading,*remaining]].sort_values('Benchmark observation',ignore_index=True)
