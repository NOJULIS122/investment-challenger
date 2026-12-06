"""Verify the hosted peer table works with only the files shipped in Git."""
from hashlib import sha256
from pathlib import Path

from streamlit.testing.v1 import AppTest

from investment_challenger import peer_explorer
from investment_challenger.evaluation import EvaluationStore

ROOT = Path(__file__).parents[1]


def test_local_binding_without_external_master_uses_published_peer_financials(tmp_path, monkeypatch):
    monkeypatch.setattr(peer_explorer, 'runs_on_localhost', lambda: True)
    monkeypatch.setattr(peer_explorer, 'HOSTED_MASTER', tmp_path / 'not-uploaded.csv')
    monkeypatch.setenv('IC_ORBIS_MASTER', str(tmp_path / 'missing-local-master.csv'))
    database = tmp_path / 'evaluation.sqlite3'
    monkeypatch.setenv('IC_EVALUATION_DB', str(database))

    workbook = (ROOT / 'examples/synthetic-investor-package.xlsx').read_bytes()
    token = 'a' * 32
    digest = sha256(workbook).hexdigest()
    EvaluationStore(database).submit(token, digest, 1, {'growth': 2})

    app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=45)
    app.query_params.update({'mode': 'evaluation', 'expert': token})
    app.run().file_uploader[0].set_value(('synthetic.xlsx', workbook, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')).run()
    assert not app.exception
    sections = [item.value for item in app.subheader]
    assert sections.index('Main financial assessment') < sections.index('Investor assessment')
    overview = next(item.value for item in app.dataframe if 'Orbis peer comparison' in item.value)
    assert len(overview) == 10
    assert overview.iloc[0]['Tool finding'] == 'Reference only'
    assert overview.iloc[3]['Tool finding'] == 'Cannot check'
    growth = next(panel for panel in app.expander if panel.label == 'View peers (62)')
    named = [element.value for element in growth.dataframe if 'Company name' in element.value]
    assert {len(table) for table in named} >= {62, 59}
    assert all({'Closest to', 'Benchmark observation', 'Revenue (€k) 2024'} <= set(table) for table in named)
    assert all(table['Closest to'].str.len().gt(0).all() for table in named)
    assert all(table['Revenue (€k) 2024'].notna().all() for table in named)
