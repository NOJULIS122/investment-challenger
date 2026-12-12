"""Research stages, validation and historical results without a qualifying peer."""
import pytest

from investment_challenger.assessment_validation import assessment_warnings, range_error
from investment_challenger.evaluation import EvaluationStore
from investment_challenger.historical_findings import historical_assessment


def test_feedback_requires_locked_after_and_explicit_downside_disposition(tmp_path):
    store = EvaluationStore(tmp_path/'study.sqlite3')
    ratings = {'growth':2,'staff':1,'materials':3,'other_costs':4,'downside':None}
    ranges = {'growth':[3,5],'staff':[20,23],'materials':[40,45],'other_costs':[15,22]}
    store.save_draft('x','y',1,{'ranges':ranges})
    assert store.load_draft('x','y',1)['ranges']==ranges
    store.submit('x','y',1,ratings,ranges=ranges)
    assert store.load_draft('x','y',1)=={}
    with pytest.raises(ValueError):
        store.submit('x','y',2,ratings,[5]*4,ranges=ranges)
    changed = {**ratings,'materials':5}
    updated = {**ranges,'materials':[42,46]}
    decisions = {'growth':'Keep','staff':'Keep','materials':'Revise','other_costs':'Keep','downside':'Keep'}
    scenario = {'disposition':'Unable to assess','reason':'Exit financing unavailable'}
    with pytest.raises(ValueError):
        store.submit('x','y',2,changed,feedback=[4,5,4,5],ranges=updated,decisions={**decisions,'materials':'Keep'},scenario_decision=scenario)
    with pytest.raises(ValueError):
        store.submit('x','y',2,changed,feedback=[4,5,4,5],ranges=updated,decisions=decisions)
    with pytest.raises(ValueError):
        store.submit('x','y',2,changed,feedback=[4,5,4,5],ranges=updated,decisions=decisions,scenario_decision={'disposition':'Keep'})
    with pytest.raises(ValueError):
        store.submit('x','y',2,changed,feedback=[4,5,4,5],ranges=updated,decisions=decisions,scenario_decision={**scenario,'reason':' '})
    with pytest.raises(ValueError,match='four usefulness'):
        store.submit('x','y',2,changed,feedback=[4,5,None,5],ranges=updated,decisions=decisions,scenario_decision=scenario)
    assert store.load('x','y',2) is None and store.load('x','y',3) is None
    store.submit('x','y',2,changed,feedback=[4,5,4,5],ranges=updated,decisions=decisions,scenario_decision=scenario)
    resumed = EvaluationStore(store.path)
    assert resumed.final_feedback('x','y')==[4,5,4,5]
    assert resumed.load('x','y',1)['ratings']==ratings
    assert resumed.load('x','y',2)['ratings']==changed
    assert resumed.load('x','y',2)['ranges']==updated
    assert resumed.load('x','y',2)['scenario_decision']['reason']=='Exit financing unavailable'
    assert resumed.load('x','y',3) is None and resumed.load('x','y',4) is None


def test_validation_detects_suspicious_width_endpoints_scale_and_rating():
    for metric,maximum in (('capex',11111),('nwc',1111)):
        warnings = assessment_warnings(metric,'%',[1,maximum],2,10,12)
        assert any('endpoint' in item for item in warnings) and any('spans' in item for item in warnings)
        assert not range_error(metric,1,maximum)
    warnings = assessment_warnings('adjusted_ebitda','€k',[1,2],1,3395,None)
    assert any('unit or decimal' in item for item in warnings)
    assert any('3,395.00 €k' in item for item in warnings)
    assert any('concern rating of 1' in item for item in warnings)
    assert range_error('capex',10,1)


def test_historical_margin_is_independent_of_missing_peer_data():
    metrics = [{'Assumption':'Year 5 EBITDA margin','History':15.29,'Seller plan':19.30},
               {'Assumption':'Annual revenue growth','History':7.75,'Seller plan':6.80}]
    assert historical_assessment('margin',{'metrics':metrics,'peers':[]},{})[0]=='Review'
    assert historical_assessment('growth',{'metrics':metrics,'peers':[]},{})[0]=='No historical concern identified'


def test_before_validation_contains_no_seller_history_peer_or_rating_comparison():
    peer = {'Valid peers':30,'Distribution':{'P10':10}}
    args = ('capex','%',[1,11111],2,5,8,peer)
    assert assessment_warnings(*args,blind=True)==assessment_warnings(
        'capex','%',[1,11111],None,None,None,blind=True)
    assert assessment_warnings('adjusted_ebitda','€k',[1,2],1,3395,None,blind=True)==[]
    assert any('€k per employee' in item for item in
               assessment_warnings('productivity','EUR thousand / employee',[25,9000],None,None,None,blind=True))
    assert assessment_warnings('growth','%',[1,2],2,9.59,3.82,peer,blind=True)==[]
    assert any('P10' in item for item in assessment_warnings('growth','%',[1,2],2,9.59,3.82,peer))


def test_keep_copies_the_locked_scenario_on_after_submission(tmp_path):
    store = EvaluationStore(tmp_path/'study.sqlite3')
    initial = {'inputs':{'Annual revenue growth (%)':3},'results':{'moic':1.5}}
    changed = {'inputs':{'Annual revenue growth (%)':9},'results':{'moic':2.5}}
    store.submit('x','y',1,{'growth':2},downside=initial)
    store.submit('x','y',2,{'growth':2},decisions={'growth':'Keep'},feedback=[5]*4,
                 scenario_decision={'disposition':'Keep','scenario':changed})
    assert store.load('x','y',2)['scenario_decision']['downside']==initial
    assert store.load('x','y',1)['downside']==initial


def test_margin_width_validation_remains_neutral_before_submission():
    warnings = assessment_warnings('margin','%',[1,22],1,19.3,15.29,blind=True)
    assert any('spans' in warning for warning in warnings)
    assert all('seller' not in warning and 'peer' not in warning for warning in warnings)


@pytest.mark.parametrize('metric,unit,bounds,seller,expected',[
    ('cash_flow','EUR thousand',(4,5),4722.20,'€4,000.00–5,000.00k'),
    ('adjusted_ebitda','€k',(2,3),2476,'€2,000.00–3,000.00k'),
    ('asking_price','€k',(20,21),20000,'€20,000.00–21,000.00k'),
])
def test_thousandfold_input_warning_keeps_original_values(metric,unit,bounds,seller,expected):
    warnings = assessment_warnings(metric,unit,bounds,3,seller,None,blind=True)
    assert len(warnings)==1 and expected in warnings[0]
    assert not range_error(metric,*bounds)


@pytest.mark.parametrize('metric,tail',[
    ('growth','high'),('real_growth','high'),('margin','high'),('margin_change','high'),
    ('staff','low'),('materials','low'),('other_costs','low'),('productivity','high'),
    ('capex','low'),('capex_depreciation','low'),('nwc','low'),
])
def test_metric_percentile_direction(metric,tail):
    from investment_challenger.benchmarks import benchmark_severity
    from investment_challenger.workbook_review import PEER_MEASURES

    direction = PEER_MEASURES[metric][2]
    assert direction==tail
    peer = {'Distribution':{'P10':10,'P25':25,'P75':75,'P90':90}}
    assert benchmark_severity(95 if tail=='high' else 5,peer,{},direction)=='Red'
    assert benchmark_severity(5 if tail=='high' else 95,peer,{},direction)=='No warning'


def test_complete_legacy_after_in_place(tmp_path):
    import json
    import sqlite3

    store = EvaluationStore(tmp_path/'study.sqlite3')
    store.submit('x','y',1,{'growth':2})
    with sqlite3.connect(store.path) as db:
        db.execute('INSERT INTO submissions (expert,case_id,stage,payload) VALUES(?,?,?,?)',
                   ('x','y',2,json.dumps({'ratings':{'growth':4},'feedback':None})))
    store.finish_legacy_after('x','y',[4]*4,{'disposition':'Unable to assess','reason':'No financing'})
    assert store.load('x','y',1)['ratings']=={'growth':2}
    assert store.load('x','y',2)['ratings']=={'growth':4}
    assert store.final_feedback('x','y')==[4]*4
    assert store.load('x','y',3) is None
    with pytest.raises(ValueError):
        store.finish_legacy_after('x','y',[5]*4)
