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
        store.submit_feedback('x','y',[5]*4)
    with pytest.raises(ValueError):
        store.submit('x','y',2,ratings,[5]*4,ranges=ranges)
    with pytest.raises(ValueError):
        store.submit_scenario('x','y','Unable to assess',reason='No financing')
    changed = {**ratings,'materials':5}
    updated = {**ranges,'materials':[42,46]}
    decisions = {'growth':'Keep','staff':'Keep','materials':'Revise','other_costs':'Keep'}
    with pytest.raises(ValueError):
        store.submit('x','y',2,changed,ranges=updated,decisions={**decisions,'materials':'Keep'})
    store.submit('x','y',2,changed,ranges=updated,decisions=decisions)
    with pytest.raises(ValueError):
        store.submit_feedback('x','y',[5]*4)
    with pytest.raises(ValueError):
        store.submit_scenario('x','y','Unable to assess',reason=' ')
    store.submit_scenario('x','y','Unable to assess',reason='Exit financing unavailable')
    store.submit_feedback('x','y',[4,5,4,5])
    resumed = EvaluationStore(store.path)
    assert resumed.final_feedback('x','y')==[4,5,4,5]
    assert resumed.load('x','y',1)['ratings']==ratings
    assert resumed.load('x','y',2)['ratings']==changed
    assert resumed.load('x','y',2)['ranges']==updated
    assert resumed.load('x','y',3)['reason']=='Exit financing unavailable'
    with pytest.raises(ValueError):
        resumed.submit_feedback('x','y',[1]*4)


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
