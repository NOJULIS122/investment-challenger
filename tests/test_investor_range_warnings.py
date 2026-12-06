"""Soft review of numeric investor assumptions, separate from seller findings."""
from investment_challenger.assessment_validation import range_warnings


def test_materially_low_and_high_seller_and_history_ranges():
    low = range_warnings('%',[1,2],1,7,8)
    high = range_warnings('%',[19,22],3,7,8)
    assert any('below the seller figure (7.00%) and company history (8.00%)' in note for note in low)
    assert any('concern rating of 1' in note for note in low)
    assert any('above the seller figure (7.00%) and company history (8.00%)' in note for note in high)
    assert not range_warnings('%',[1,19],1,7,8)


def test_peer_tails_apply_to_the_entire_range_and_require_valid_sample():
    peer = {'Valid peers':30,'Accounting comparability':'Indicative',
            'Distribution':{'P10':2,'P25':4,'P75':10,'P90':12}}
    low = range_warnings('%',[-1,0],4,None,None,peer)
    high = range_warnings('%',[15,20],2,None,None,peer)
    assert 'below P10 (2.00%) for the indicative peer group (n=30)' in low[0]
    assert 'above P90 (12.00%)' in high[0]
    assert not range_warnings('%',[0,15],2,None,None,peer)
    assert not range_warnings('%',[15,20],2,None,None,{**peer,'Valid peers':29})


def test_likely_currency_scale_is_flagged_in_both_directions():
    for bounds in ([1,2],[500000,600000]):
        warnings = range_warnings('€k',bounds,2,18500,18000)
        assert any('Possible unit or decimal error' in note for note in warnings)


def test_concern_rating_prompt_follows_the_direction_of_seller_risk():
    high = range_warnings('%',[19,22],1,7,8)
    cost = range_warnings('%',[19,22],1,7,8,seller_risk='low')
    assert all('concern rating of 1' not in note for note in high)
    assert any('concern rating of 1' in note for note in cost)
