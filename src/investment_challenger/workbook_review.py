"""Comparable financial measures and transparent, workbook-based review findings."""
import json
import sqlite3
import re
from dataclasses import asdict
from math import isfinite
from pathlib import Path

from . import calculations as calc
from .research_orbis import case_catalog
from .universal_orbis import SCHEMA, configured_catalog, load_catalog
from .benchmarks import AggregateBenchmark, classify
from .supplied_inflation import FILENAME, supplied_references
from .check_availability import availability, inconsistent_inputs
from .peer_groups import candidate_hierarchy, draft2_hierarchy, preceding_five_year_window, select_peer_group
from .financial_review import year_kpis, detailed_checks, profile_amount
from .deal_review import deal_check_rows, deal_results

# Stable questionnaire keys, units as displayed and direction of favourable risk.
MEASURES = {
    'growth': ('Annual revenue growth', '%', 'high'),
    'margin': ('Year 5 EBITDA margin', '%', 'high'),
    'staff': ('Year 5 staff costs / revenue', '%', 'low'),
    'materials': ('Year 5 material costs / revenue', '%', 'low'),
    'other_costs': ('Year 5 other operating costs / revenue', '%', 'low'),
    'productivity': ('Year 5 revenue per employee', 'EUR thousand / employee', 'high'),
    'capex': ('Year 5 CAPEX / revenue', '%', 'low'),
    'capex_depreciation': ('Year 5 CAPEX / depreciation', '×', 'low'),
    'nwc': ('Year 5 trade NWC / revenue', '%', 'low'),
    'cash_flow': ('Year 5 seller cash flow', 'EUR thousand', 'high'),
}


PEER_MEASURES = {**MEASURES, "margin_change": ("Five-year EBITDA margin change", "pp", "high"),
                 "real_growth": ("Real annual revenue growth", "%", "high")}

def numeric(value):
    return float(value) if value is not None and isfinite(value) else None


def percent(result):
    return None if result.value is None else 100 * result.value


def financial_metrics(case):
    a, p = case.actuals, case.plan
    base, end = a.iloc[-1], p.iloc[-1]
    def measures(row):
        rev = row['Revenue']
        return {
            'margin': percent(calc.ebitda_margin(row['EBITDA'], rev)),
            'staff': percent(calc.staff_cost_ratio(row['Staff costs'], rev)),
            'materials': percent(calc.material_cost_ratio(row['Material costs'], rev)),
            'other_costs': percent(calc.staff_cost_ratio(row.get('Other costs'), rev)),
            'capex_depreciation': calc.capex_depreciation_ratio(row.get('CAPEX'), row.get('Depreciation')).value,
            'cash_flow': numeric(row.get('Seller FCFF')) if numeric(row.get('Seller FCFF')) is not None
                         else numeric(row.get('Seller simple FCF')),
            'productivity': calc.revenue_per_employee(rev, row.get('Employees')).value,
            'capex': percent(calc.capex_revenue_ratio(row['CAPEX'], rev)),
        }
    actual, plan = measures(base), measures(end)
    actual['growth'] = percent(calc.revenue_cagr(a['Revenue'].iloc[0], base['Revenue'], len(a)-1))
    plan['growth'] = percent(calc.revenue_cagr(base['Revenue'], end['Revenue'], len(p)))
    trade = base['Inventory'] + base['Trade receivables'] - base['Trade payables']
    actual['nwc'] = percent(calc.trade_working_capital_ratio(
        base['Inventory'], base['Trade receivables'], base['Trade payables'], base['Revenue']))
    # Start at the actual balance and apply each seller-supplied increase.
    total = trade + p['Change in trade NWC'].sum(skipna=False)
    plan['nwc'] = percent(calc.trade_working_capital_ratio(total, 0, 0, end['Revenue'])) if numeric(total) is not None else None
    return actual, plan


def flat_working_capital_during_growth(case, growth):
    changes = case.plan['Change in trade NWC']
    return bool(growth is not None and growth > 0 and len(changes)
                and changes.notna().all() and changes.eq(0).all())


def assessment_inputs(case):
    """Workbook-only preflight for the independent assessment."""
    actual, planned = financial_metrics(case)
    failures = inconsistent_inputs(case)
    return availability(case, actual, planned, year_kpis(case)[-1], failures,
                        flat_working_capital_during_growth(case, None if 'growth' in failures else planned['growth']))


PEER_GAPS = {
    'other_costs': 'The master has staff and materials costs but no separately defined other operating costs.',
    'productivity': 'Employee figures exist in Orbis. A comparable year-end headcount definition is unverified.',
    'capex': 'The master has no explicit comparable CAPEX field.',
    'capex_depreciation': 'Depreciation exists in the master. Comparable CAPEX is missing.',
    'nwc': 'Orbis debtor and creditor fields do not establish trade receivables and payables.',
    'cash_flow': 'The master lacks the inputs to build a comparable FCFF distribution.',
}


def peer_rows(case_id, planned, thresholds, catalog, context=None, *, draft2=False):
    """Researcher-supplied, approved aggregate catalog. Missing matches stay unavailable."""
    result = []
    context = context or {}
    requests = catalog.get('cases', {}).get(case_id, {})
    universal = catalog.get('schema') == SCHEMA
    rows = catalog.get('aggregates', [])
    if universal:
        periods = {period for request in requests.values() for period in (
            request['period'], preceding_five_year_window(request['period']))}
        scopes = {(industry, band) for request in requests.values() for industry, band, _ in
                  candidate_hierarchy(request['industry'], request['revenue_group'], catalog.get('fallbacks'))}
        rows = [row for row in rows if row['period'] in periods
                and (row['industry'], row['revenue_group']) in scopes]
    fields = AggregateBenchmark.__dataclass_fields__
    groups = [AggregateBenchmark(**{k:v for k,v in row.items() if k in fields and k!='percentiles'},
                                  percentiles={int(k):v for k,v in row['percentiles'].items()})
              for row in rows]
    for key, (label, unit, tail) in PEER_MEASURES.items():
        record = {'Key':key, 'Assumption':label, 'Status':'Cannot check',
                  **context, 'Industry match':'Unavailable', 'Band match':'Unavailable',
                  'Period match':'Unavailable', 'Available peers':None, 'Valid peers':None,
                  'Fallback level':None, 'Reason':PEER_GAPS.get(key,'No benchmark was requested for this metric.')}
        request = requests.get(key)
        if request:
            request = dict(request)
            metric = 'growth' if key == 'real_growth' else key
            price = request.pop('price_basis', 'Nominal')
            requested_basis = request.pop('accounting_basis')
            bases = (('Consolidated','Unconsolidated') if requested_basis=='Consolidated'
                     else (requested_basis,) if requested_basis else ('Unconsolidated','Consolidated'))
            industry = request['industry']
            fallback = catalog.get('fallbacks', {})
            hierarchy = draft2_hierarchy if draft2 else candidate_hierarchy
            attempts = list(hierarchy(industry,request['revenue_group'],fallback))
            keys = {(code,band) for code,band,_ in attempts}
            labels = catalog.get('industry_labels',{})
            records = []
            for basis in bases:
                eligible = [b for b in groups if b.metric == metric and b.units == unit and
                            b.price_basis == price and b.definition == request['definition'] and
                            b.accounting_basis == basis]
                exact = [b for b in eligible if any(b.industry==code for code,_,_ in attempts)]
                band = [b for b in exact if (b.industry,b.revenue_group) in keys]
                window = [b for b in band if b.period == request['period']]
                item = {**record, 'Comparison basis':basis,
                        'Industry match':'Yes' if exact else 'No','Band match':'Yes' if band else 'No','Period match':'Yes' if window else 'No',
                        'Available peers':max((b.sample_size for b in window), default=None)}
                selected = select_peer_group(window, metric=metric, units=unit, price_basis=price,
                                             accounting_basis=basis, fallback_mapping=fallback, draft2=draft2, **request)
                b = selected.benchmark
                below = {(r['industry'],r['revenue_group']):r['sample_size'] for r in catalog.get('coverage_below_minimum',[])
                         if r['metric']==metric and r['price_basis']==price and r['accounting_basis']==basis
                         and r['period']==request['period'] and (r['industry'],r['revenue_group']) in keys}
                available = {**below, **{(r.industry,r.revenue_group):r.sample_size for r in window}}
                item['Hierarchy counts'] = ' → '.join(
                    f"{code}: {available.get((code,band), '<30 / unavailable' if universal else 0)}" if level in (1,2) else
                    f"{code} ({band}): {available.get((code,band), '<30 / unavailable' if universal else 0)}"
                    for code,band,level in attempts) if groups else None
                if window:
                    item['Sensitivity comparisons'] = ' | '.join(
                        f"{candidate.industry}, {candidate.revenue_group}, n={candidate.sample_size}: " +
                        ', '.join(f"P{p} {candidate.percentiles[p]:.2f}" for p in (10,25,75,90)
                                  if p in candidate.percentiles)
                        for code,band,level in attempts for candidate in window
                        if (candidate.industry,candidate.revenue_group)==(code,band))
                if b is None and selected.explanation == 'Cannot check — insufficient comparable companies.':
                    previous = preceding_five_year_window(request['period'])
                    if previous:
                        selected = select_peer_group(
                            band, metric=metric, units=unit, price_basis=price,
                            accounting_basis=basis, fallback_mapping=fallback, draft2=draft2,
                            **{**request,'period':previous})
                        b = selected.benchmark
                if b:
                    older = b.period != request['period']
                    industry_level = next(level for code, band, level in attempts
                                          if (code,band)==(b.industry,b.revenue_group))
                    comparable = basis == requested_basis and industry_level != 4 and not older
                    level = industry_level if not older and (basis==requested_basis or not requested_basis) else 4
                    outcome = classify(planned[key], b, thresholds, tail=tail)
                    amber, red = ((thresholds.high_amber, thresholds.high_red) if tail == 'high'
                                  else (thresholds.low_amber, thresholds.low_red))
                    item.update({'Status':outcome.value if comparable else 'Review',
                                 'Reference warning':outcome.value if not comparable else None,
                                 'Group':b.industry, 'Fallback':selected.fallback_used or level==4,
                                 'Benchmark period':b.period,
                                 'Period match':'Previous five-year window' if older else 'Yes',
                                 'Level':level, 'Selected revenue bands':b.revenue_group,
                                 'Revenue composition':b.revenue_composition,
                                 'Industry description':labels.get(b.industry,b.industry.removeprefix('Related: ').capitalize()),
                                 'Distribution':{f'P{p}':b.percentiles[p] for p in (10,25,50,75,90) if p in b.percentiles},
                                 'Standard percentiles':', '.join(f'P{p}: {b.percentiles[p]:.2f}'
                                                                  for p in (10,25,75,90) if p in b.percentiles),
                                 'Accounting comparability':'Formal' if comparable else 'Indicative',
                                 'Fallback level':('Indicative prior-period reference' if older else {1:'NACE class',2:'NACE division',3:'Adjacent revenue bands',4:'Indicative broader reference'}[level]),
                                 'Valid peers':b.sample_size,'Source':b.source,
                                 f'P{amber}':b.percentiles.get(amber),f'P{red}':b.percentiles.get(red),
                                 'Units':unit,'Reason':'Comparable peer group selected.'})
                    reason = []
                    if older:
                        current_count = max(available.values(),default=0)
                        item['Available peers'] = current_count
                        if universal:
                            reason.append(f'{request["period"]} has no qualifying cohort on this basis. '
                                          f'Using the separate {b.period} cohort for context.')
                        else:
                            reason.append(f'{request["period"]} has at most {current_count} peers on this basis '
                                      f'(minimum 30). Using the separate {b.period} cohort for context.')
                    if basis!=requested_basis:
                        reason.append('The workbook does not confirm its consolidation basis.' if not requested_basis
                                      else 'The qualifying group uses an alternative accounting basis.')
                    if industry_level==4:
                        reason.append('The class and division groups were too small. This uses a broader related industry.')
                    if industry_level==3:
                        reason.append('Same division. The target’s revenue band was expanded to include adjacent bands.')
                    if reason:
                        item['Reason'] = ('Reference only. ' if not comparable else '') + ' '.join(reason)
                    if outcome.value == 'Cannot check':
                        if key == 'real_growth' and planned[key] is None:
                            item['Reason'] += ' Real forecast growth needs an explicit inflation assumption.'
                        elif planned[key] is None:
                            item['Reason'] += ' The seller metric is unavailable.'
                        elif universal:
                            item['Reason'] += ' This cohort does not include the configured percentile cuts.'
                        else:
                            item['Reason'] += ' The configured percentile is unavailable.'
                else:
                    best = max(below.items(),key=lambda entry:entry[1],default=None)
                    item['Reason'] = ('The local Orbis catalog is unavailable.' if not groups and not universal else
                                      'No qualifying distribution with at least 30 companies for this metric, basis, band and period, including related-industry fallback.')
                    if best:
                        n = best[1]
                        item['Available peers'] = n
                        source_group = f'group {best[0][0]}, €{best[0][1]}'
                        item['Reason'] = f'Insufficient peers: {n} in the largest eligible cohort ({source_group}). Minimum 30.'
                records.append(item)
                if b and basis == requested_basis:
                    break
            result.extend(records)
            continue
        if key not in PEER_GAPS and context.get('Selection gap'):
            record['Reason'] = context['Selection gap']
        result.append(record)
    return result


def analyse(case, case_id, thresholds, catalog_path, scenario_overrides=None, *, draft2=False, research_db=None):
    actual, planned = financial_metrics(case)
    failures = inconsistent_inputs(case)
    for key in failures:
        planned[key] = None
    margin = lambda row: percent(calc.ebitda_margin(row['EBITDA'], row['Revenue']))
    opening = margin(case.actuals.iloc[0])
    actual['margin_change'] = actual['margin']-opening if None not in (actual['margin'],opening) else None
    planned['margin_change'] = planned['margin']-actual['margin'] if None not in (actual['margin'],planned['margin']) else None
    inflation = profile_amount(case,'Forecast inflation (%)')
    planned['real_growth'] = ((1+planned['growth']/100)/(1+inflation/100)-1)*100 if None not in (planned['growth'],inflation) and inflation>-100 else None
    cpi = json.loads((Path(__file__).resolve().parents[2]/'config/cpi.json').read_text())['index']
    first, last = case.actuals.index[[0,-1]]
    actual['real_growth'] = ((1+actual['growth']/100)*(cpi[str(first)]/cpi[str(last)])**(1/(last-first))-1)*100 if actual['growth'] is not None and str(first) in cpi and str(last) in cpi else None
    catalog = {}
    issue = None
    references = []
    requests = {}
    try:
        selected_catalog = configured_catalog()
        if selected_catalog or Path(catalog_path).exists():
            catalog = load_catalog(selected_catalog or catalog_path)
        if selected_catalog and catalog.get('schema') != SCHEMA:
            raise ValueError('The configured aggregate catalog uses an unsupported schema.')
        requests, context = automatic_requests(case)
        if research_db is not None and requests and catalog.get('schema') != SCHEMA:
            catalog = case_catalog(research_db,catalog,requests)
        catalog = {**catalog, 'cases': {**catalog.get('cases', {}),
                                      case_id: catalog.get('cases', {}).get(case_id, requests)}}
        peers = peer_rows(case_id, planned, thresholds, catalog, context, draft2=draft2)
        if draft2:
            identities = {(r['Key'],r.get('Group'),r.get('Selected revenue bands'),r.get('Benchmark period'),
                           r.get('Comparison basis')) for r in peers}
            for record in peer_rows(case_id,planned,thresholds,catalog,context):
                identity = (record['Key'],record.get('Group'),record.get('Selected revenue bands'),
                            record.get('Benchmark period'),record.get('Comparison basis'))
                if (identity not in identities and record.get('Valid peers')
                        and record['Selected revenue bands']!=record['Size']):
                    peers.append({**record,'Status':'Review','Reference warning':record['Reference warning'] or record['Status'],
                                  'Accounting comparability':'Indicative','Fallback level':'Adjacent revenue bands · sensitivity',
                                  'Reason':'Reference only. This cohort expands the starting revenue band and is available for sensitivity only. '
                                           +record['Reason'].removeprefix('Reference only. ')})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
        issue = ('Cannot check peer comparisons. The local Orbis research database could not be read.'
                 if research_db is not None and not configured_catalog() else 'Cannot check peer comparisons. The approved aggregate catalog could not be read.')
        peers = peer_rows(case_id, planned, thresholds, {})
    try:
        references = supplied_references(Path(catalog_path).with_name(FILENAME), requests.get('growth'),
                                         catalog.get('fallbacks', {}), planned['growth'], planned['real_growth'])
    except (OSError,ValueError,TypeError,KeyError):
        issue = (issue+' ' if issue else '')+'The supplied inflation reference could not be read.'
    a, p = case.actuals, case.plan
    rows = [{'Assumption': label, 'Unit': unit, 'History': actual[k], 'Seller plan': planned[k]}
            for k,(label,unit,_) in PEER_MEASURES.items()]
    findings = list(case.source.findings)
    working_capital_review = flat_working_capital_during_growth(case, planned['growth'])
    if planned['growth'] is not None and planned['growth'] > 0:
        if planned['capex'] is not None and actual['capex'] is not None and planned['capex'] < actual['capex']:
            findings.append('Review capacity. Revenue grows while final-year CAPEX falls as a share of revenue versus the latest actual. What spare capacity or prior investment supports expansion?')
    if working_capital_review:
        findings.append('Review working capital. Each forecast year assumes zero additional trade working capital during growth. Validate inventory needs, customer payment timing, supplier terms and financing.')
    if planned['productivity'] is None:
        findings.append('Cannot check forecast productivity. A positive year-end headcount and revenue are required.')
    kpis = year_kpis(case)
    if 'margin' in failures:
        kpis[-1]['EBITDA margin (%)'] = None
        kpis[-1]['Recalculated simple FCF'] = None
    if 'cash_flow' in failures:
        for field in ('FCFF','FCFF using trade NWC proxy','FCFF difference'):
            kpis[-1][field] = None
    checks = detailed_checks(case,actual,planned,peers,kpis,
                                       working_capital_review=working_capital_review,
                                       inconsistent_cash_flow='cash_flow' in failures)
    deal = deal_results(case,scenario_overrides)
    checks.extend(deal_check_rows(deal))
    assessment = availability(case,actual,planned,kpis[-1],failures,working_capital_review)
    findings.extend(r['Check'] + '. ' + r['Explanation'] for r in checks if r['Status']=='Cannot check')
    if issue:
        findings.append(issue)
    return {'case_id': case_id, 'peer_policy':'draft2' if draft2 else 'extended', 'thresholds': asdict(thresholds), 'metrics': rows,
            'historical_years': [int(a.index[0]), int(a.index[-1])], 'forecast_years': [int(p.index[0]), int(p.index[-1])],
            'peers': peers, 'assessment_availability':assessment, 'working_capital_review':working_capital_review, 'supplied_growth_references':references, 'kpis': kpis, 'checks': checks, 'scenario':deal['scenario'], 'deal':deal, 'findings': findings, 'missing_inputs': list(case.unavailable)}

def automatic_requests(case):
    profile = case.source.profile
    code = str(profile.get('NACE') or profile.get('NACE industry') or '').strip()
    match = re.fullmatch(
        r'[A-Z]?\s*([0-9]{2})(?:[. ]?([0-9]{2}))?(?:\s*[-–—:]\s+.+)?', code, re.I)
    activity = str(profile.get('Business','')).lower()
    inferred = not code and re.search(r'\bmanufactur\w*\s+(?:of\s+)?conveyor\b', activity)
    industry = (match[1]+(match[2] or '')) if match else ('2822' if inferred else None)
    country = profile.get('Country')
    location_match = not country and re.search(r'\bGermany\b', str(profile.get('Location','')), re.I)
    german = str(country).strip().lower() in ('germany','de','deutschland') or location_match
    basis = str(profile.get('Accounting basis','')).strip().capitalize()
    basis = basis if basis in ('Consolidated','Unconsolidated') else None
    revenue = numeric(case.actuals.iloc[-1]['Revenue'])
    band = None
    if revenue is not None and 2000 <= revenue <= 200000:
        band = '2–10m' if revenue < 10000 else '10–50m' if revenue < 50000 else '50–200m'
    close = case.actuals.index[-1]
    context = {'Country match':'Germany (from Location)' if location_match else ('Germany' if german else 'Germany not established'),
               'Original industry':industry, 'NACE evidence':'Inferred from conveyor manufacture (Eurostat 28.22)' if inferred else ('Reported' if match else 'Unavailable'),
               'Size':band, 'Period':f'{close-5}–{close}',
               'Accounting-basis status':basis or 'Unconfirmed. Reference cohorts shown separately.'}
    gaps = []
    if not german:
        gaps.append('German location is not established')
    if not industry:
        gaps.append('NACE division is missing or unsupported')
    if not band:
        gaps.append('Starting revenue is missing or outside the covered bands')
    if gaps:
        context['Selection gap'] = '. '.join(gaps) + '.'
        return {}, context
    definitions = {'growth':'five-year CAGR','real_growth':'five-year CAGR','margin':'reported EBITDA',
                   'margin_change':'reported EBITDA change','staff':'staff costs','materials':'material costs'}
    return {k:dict(industry=industry, accounting_basis=basis, revenue_group=band,
                   period=context['Period'],definition=d,price_basis='Real' if k=='real_growth' else 'Nominal')
            for k,d in definitions.items()}, context
