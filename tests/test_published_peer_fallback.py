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
    store = EvaluationStore(database)
    before_ratings = {'growth': 2, 'margin': 3}
    before_ranges = {'growth': [1, 2], 'margin': [17, 20]}
    store.submit(token, digest, 1, before_ratings, ranges=before_ranges)

    app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=45)
    app.query_params.update({'mode': 'evaluation', 'expert': token})
    app.run().file_uploader[0].set_value(('synthetic.xlsx', workbook, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')).run()
    assert not app.exception
    assert [item.value for item in app.subheader].count('Investor assessment') == 1
    assert len(app.get('plotly_chart')) == 1
    rows = {block.proto.id.rsplit('-row-',1)[-1]:block for block in app.get('flex_container')
            if '-row-' in block.proto.id}
    assert len(rows) == 10
    growth_row = rows['growth']
    assert any('Indicative Amber' in el.value for el in growth_row.markdown)
    assert any('Comparability · Indicative' in el.value for el in growth_row.caption)
    assert any('Ask the seller' in el.value for el in growth_row.markdown)
    assert any('Cannot check' in el.value for el in rows['productivity'].markdown)
    assert growth_row.radio[0].value == 'Keep first answer'
    assert any('Investor input' in el.value and 'below the seller' in el.value for el in growth_row.warning)
    growth = next(panel for panel in growth_row.expander if panel.label == 'View peers (62)')
    named = [element.value for element in growth.dataframe if 'Company name' in element.value]
    assert {len(table) for table in named} == {62}
    supplementary = next(panel for panel in growth_row.expander if panel.label=='Supplementary peer companies')
    assert {len(element.value) for element in supplementary.dataframe if 'Company name' in element.value} == {59}
    comparison = next(element.value for element in rows['downside'].dataframe if 'Investor BEFORE range' in element.value)
    assert comparison['Investor BEFORE range'].tolist() == ['1% to 2%', '17% to 20%']
    assert comparison['Investor AFTER range'].tolist() == ['Not submitted', 'Not submitted']
    assert all({'Closest to', 'Benchmark observation', 'Revenue (€k) 2024'} <= set(table) for table in named)
    assert all(table['Closest to'].str.len().gt(0).all() for table in named)
    assert all(table['Revenue (€k) 2024'].notna().all() for table in named)


    rows['margin'].radio[0].set_value('Revise answer').run()
    next(item for item in app.number_input if item.key.endswith('-margin-minimum')).set_value(35.)
    next(item for item in app.number_input if item.key.endswith('-margin-maximum')).set_value(42.)
    app.run()
    assert any('Investor input' in el.value and 'above the seller' in el.value for el in app.warning)
    assert not app.text_input
    for question in app.selectbox[-4:]:
        question.set_value(4)
    next(button for button in app.button if button.label == 'Save final assessment').click().run()
    assert not app.exception
    assert store.load(token,digest,1)['ranges'] == before_ranges
    after = store.load(token,digest,2)
    assert after['ranges'] == {'growth':[1,2],'margin':[35,42]}
    assert after['ratings'] == before_ratings
    assert after['feedback'] == [4]*4
    assert 'range_notes' not in after and 'revision_notes' not in after

    comparison = next(element.value for element in app.dataframe if 'Investor BEFORE range' in element.value)
    assert comparison['Investor BEFORE range'].tolist() == ['1% to 2%', '17% to 20%']
    assert comparison['Investor AFTER range'].tolist() == ['1% to 2%', '35% to 42%']
