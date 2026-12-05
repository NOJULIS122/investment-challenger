"""Regression cases for investor attention and the acquisition financing bridge."""
from pathlib import Path

import pytest

from investment_challenger.assessment_validation import range_attention
from investment_challenger.evaluation import EvaluationStore
from investment_challenger.financial_review import ENTRY_BRIDGE_FIELDS, entry_financing, five_year_downside
from investment_challenger.investor_workbook import read_investor_workbook


def test_attention_compares_entire_range_and_labels_indicative_peers():
    peer = {'Distribution':{'P10':-1.,'P25':.3,'P50':4.71,'P75':7.87,'P90':13.54},
            'Accounting comparability':'Indicative'}
    low = range_attention('%',(1,2),1,6.8,7.75,peer)
    assert low['level']=='Attention'
    assert low['confirm_rating'] and 'indicative peer median' in low['message']
    high = range_attention('%',(30,40),1,6.8,7.75,peer)
    assert high['level']=='High attention' and 'above' in high['message']
    assert range_attention('%',(1,15),1,6.8,7.75,peer)['level']=='Normal'
    assert range_attention('EUR thousand / employee',(1,2),1,252,205)['level']=='Possible input error'
    assert range_attention('€k',(1,2),1,18500,None)['level']=='Possible input error'


def test_entry_financing_and_equity_cash_flows():
    root = Path(__file__).parents[1]
    case = read_investor_workbook((root/'examples/synthetic-investor-package.xlsx').read_bytes())
    entry = dict(zip(ENTRY_BRIDGE_FIELDS,(18.5,2.,.5,10.)))
    assert 'Enter exit debt explicitly' in entry_financing(entry,True,None)['gap']
    refinanced = entry_financing(entry,True,2.)
    assert refinanced['equity_purchase_price']==16.5
    assert refinanced['net_debt_settlement']==2
    assert refinanced['sponsor_equity']==9
    assert entry_financing(entry,False,2.)['sponsor_equity']==7
    assert 'Invalid scenario inputs' in entry_financing({**entry,'Acquisition debt financing (€m)':19.},True,0.)['gap']
    revenue = float(case.actuals.iloc[-1]['Revenue'])
    inputs = {'Annual revenue growth (%)':0.,'Year 5 EBITDA margin (%)':20.,
              'Exit EBITDA multiple (×)':45900/(revenue*.2),'Initial equity investment (€m)':refinanced['sponsor_equity'],
              'Exit debt (€m)':2.}
    results = five_year_downside(case,inputs)
    assert results['annual_cash_flows']==pytest.approx([-9000,0,0,0,0,43900])
    assert results['moic']==pytest.approx(43.9/9)
    assert results['irr']==pytest.approx((43.9/9)**.2-1)


def test_draft_ranges_do_not_overwrite_locked_assessments(tmp_path):
    store = EvaluationStore(tmp_path/'review.sqlite3')
    store.submit('a','c',1,{'growth':1},ranges={'growth':[1,2]})
    store.save_after_ranges('a','c',{'growth':[3,4]})
    assert store.load_after_ranges('a','c')=={'growth':[3,4]}
    assert store.load('a','c',1)['ranges']=={'growth':[1,2]}
    assert store.load('a','c',2) is None
    store.submit('a','c',2,{'growth':2},feedback=[4]*4,ranges={'growth':[3,4]})
    assert store.load_after_ranges('a','c') is None
    with pytest.raises(ValueError):
        store.save_after_ranges('a','c',{'growth':[8,9]})
