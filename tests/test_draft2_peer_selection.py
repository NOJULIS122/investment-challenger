from investment_challenger.benchmarks import AggregateBenchmark
from investment_challenger.peer_groups import select_peer_group


def test_draft2_starts_at_division_and_preserves_original_revenue_band():
    def benchmark(industry,band,count):
        return AggregateBenchmark('growth',industry,band,'2020–2025','Synthetic',count,
                                  {75:7.,90:10.},units='%')

    request = dict(industry='1084',metric='growth',revenue_group='10–50m',period='2020–2025',
                   price_basis='Nominal',units='%',accounting_basis='Unconsolidated',definition='',
                   fallback_mapping={'10':['Related: food']},draft2=True)
    records = [benchmark('1084','10–50m',35),benchmark('10','10–50m',29),
               benchmark('10','2–200m',120),benchmark('Related: food','10–50m',30)]
    result = select_peer_group(records,**request)
    assert result.benchmark==records[-1]
    result = select_peer_group(records[:-1],**request)
    assert result.benchmark is None
    assert 'insufficient comparable' in result.explanation
