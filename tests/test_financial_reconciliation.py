from pathlib import Path

import pytest

from investment_challenger.benchmarks import benchmark_severity
from investment_challenger.deal_review import REVIEW_DECISIONS, adjustment_totals, deal_results, reviewed_ebitda, valuation_bases
from investment_challenger.evaluation import EvaluationStore
from investment_challenger.financial_review import ENTRY_DEBT, ENTRY_FEES, ENTRY_VALUE, SPONSOR_EQUITY, acquisition_bridge, five_year_downside
from investment_challenger.investor_workbook import read_investor_workbook
from investment_challenger.peer_explorer import explorer_rows, primary_peer_record
from investment_challenger.financial_review import cost_effect, fcff_reconciliation

ROOT = Path(__file__).parents[1]


def example():
    return read_investor_workbook((ROOT/'examples/synthetic-investor-package.xlsx').read_bytes())


def test_indicative_numerical_severity_uses_tail_and_strict_thresholds():
    peer = {'Accounting comparability':'Indicative',
            'Distribution':{'P10':2.,'P25':4.,'P75':7.,'P90':10.}}
    assert benchmark_severity(11.,peer,{},'high')=='Red'
    assert benchmark_severity(10.,peer,{},'high')=='Amber'
    assert benchmark_severity(7.,peer,{},'high')=='No warning'
    assert benchmark_severity(1.,peer,{},'low')=='Red'
    assert benchmark_severity(2.,peer,{},'low')=='Amber'
    assert benchmark_severity(None,peer,{},'low')=='Cannot check'


def test_scenario_reconciles_entry_sources_and_cash_flows_and_requires_explicit_values():
    case = example()
    entry = {'mode':'debt',ENTRY_VALUE:18.5,ENTRY_FEES:.5,ENTRY_DEBT:10.}
    bridge = acquisition_bridge(entry)
    assert bridge['total_uses']==19. and bridge['sponsor_equity']==9.
    assert acquisition_bridge({'mode':'equity',ENTRY_VALUE:18.5,ENTRY_FEES:.5,SPONSOR_EQUITY:9.})==bridge
    inputs = {'Annual revenue growth (%)':4.,'Year 5 EBITDA margin (%)':15.,'Exit EBITDA multiple (×)':6.,
              'Exit debt (€m)':2.,'Exit cash (€m)':.4,'Annual interim distributions (€m)':.2}
    result = five_year_downside(case,inputs,financing=entry)
    revenue = float(case.actuals.iloc[-1]['Revenue'])*1.04**5
    proceeds = revenue*.15*6-2000+400
    assert result['exit_revenue']==pytest.approx(revenue)
    assert result['exit_ebitda']==pytest.approx(revenue*.15)
    assert result['exit_ev']==pytest.approx(revenue*.15*6)
    assert result['exit_equity']==pytest.approx(proceeds)
    assert result['annual_cash_flows']==pytest.approx([-9000,200,200,200,200,200+proceeds])
    assert result['moic']==pytest.approx((1000+proceeds)/9000)
    assert sum(value/(1+result['irr'])**i for i,value in enumerate(result['annual_cash_flows']))==pytest.approx(0,abs=1e-8)
    manual = five_year_downside(case,{**inputs,SPONSOR_EQUITY:9.,'Exit cash (€m)':None})
    assert manual['moic'] is None and 'Exit cash (€m)' in manual['gap']
    incomplete = five_year_downside(case,{**inputs,'Exit debt (€m)':None},financing=entry)
    assert incomplete['moic'] is None and 'Exit debt (€m)' in incomplete['gap']
    incomplete = five_year_downside(case,inputs,financing={**entry,ENTRY_FEES:None})
    assert incomplete['irr'] is None and 'Transaction costs' in incomplete['gap']
    assert acquisition_bridge({**entry,ENTRY_DEBT:20})['gap'].startswith('Invalid scenario inputs')


def test_multiples_reconcile_with_reported_adjusted_and_reviewed_buyer_ebitda():
    deal = deal_results(example())
    rows = valuation_bases(deal)
    assert [row['EBITDA (€k)'] for row in rows]==[2011,2476,2096]
    for row in rows:
        assert row['EV / EBITDA (×)']==pytest.approx(20000/row['EBITDA (€k)'])
    decisions = dict.fromkeys(range(len(deal['buyer']['items'])),REVIEW_DECISIONS[1])
    decisions[1] = REVIEW_DECISIONS[2]
    totals = adjustment_totals(deal['buyer'],decisions)
    assert totals[1]=={'Decision':'Rejected','Lines':1,'Amount (€k)':95}
    reviewed = reviewed_ebitda(deal['buyer'],decisions)
    assert reviewed==2011+totals[0]['Amount (€k)']==2001
    assert valuation_bases(deal,reviewed)[-1]['EV / EBITDA (×)']==pytest.approx(20000/2001)


def test_saved_after_ranges_do_not_replace_locked_submissions(tmp_path):
    store = EvaluationStore(tmp_path/'study.sqlite3')
    with pytest.raises(ValueError):
        store.save_after_ranges('a','c',{'growth':[2,4]})
    store.submit('a','c',1,{'growth':2},ranges={'growth':[1,2]})
    store.save_after_ranges('a','c',{'growth':[2,4]})
    assert store.load_after_ranges('a','c')=={'growth':[2,4]}
    assert store.load('a','c',1)['ranges']=={'growth':[1,2]}
    assert store.load('a','c',2) is None
    store.submit('a','c',2,{'growth':3},[4]*4,ranges={'growth':[2,4]})
    assert store.load_after_ranges('a','c')=={}
    assert store.load('a','c',2)['ranges']=={'growth':[2,4]}

def test_formal_and_indicative_cohorts_keep_independent_signals():
    peer = {'Key':'growth','Assumption':'Annual revenue growth','Valid peers':30,
            'Distribution':{'P75':20.,'P90':25.}}
    review = {'metrics':[{'Assumption':peer['Assumption'],'Seller plan':18.}],
              'peers':[{**peer,'Accounting comparability':'Formal'},
                       {**peer,'Accounting comparability':'Indicative',
                        'Distribution':{'P75':10.,'P90':15.}}]}
    rows = explorer_rows(review,'growth')
    assert [row['Comparison'] for row in rows]==['Formal','Indicative']
    assert [row['Warning'] for row in rows]==['No warning','Indicative Red']
    assert rows[-1]['Numerical signal']=='Above P90 (18.00% vs 15.00%)'
    assert [row['Percentile position'] for row in rows]==['Below P75','Above P90']


def test_primary_keeps_scope_even_if_sensitivity_signals_red():
    strict = {'Key':'growth','Period':'2020–2025','Benchmark period':'2020–2025','Size':'10–50m',
              'Selected revenue bands':'10–50m','Accounting-basis status':'Unconsolidated',
              'Comparison basis':'Unconsolidated','Accounting comparability':'Formal'}
    older = {**strict,'Benchmark period':'2019–2024','Accounting comparability':'Indicative'}
    wider = {**strict,'Selected revenue bands':'2–200m'}
    assert primary_peer_record([older,wider,strict]) is strict
    assert primary_peer_record([older,wider]) is None


def test_fcff_materiality_and_fixed_revenue_cost_effect():
    assert fcff_reconciliation({'Seller FCFF':4722.2,'FCFF':4722.2})['status']=='No warning'
    assert fcff_reconciliation({'Seller FCFF':4722.2,'FCFF':4710.})['status']=='No warning'
    assert fcff_reconciliation({'Seller FCFF':4722.2,'FCFF':4600.})['status']=='Review'
    assert fcff_reconciliation({'Seller FCFF':0,'FCFF':10.})['percentage'] is None
    assert fcff_reconciliation({'Seller FCFF':4722.2,'FCFF':None})['status']=='Cannot check'
    assert cost_effect(20.,18.,45_000.)==pytest.approx(900.)
    assert cost_effect(20.,None,45_000.) is None
