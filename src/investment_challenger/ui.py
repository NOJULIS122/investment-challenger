"""One investor workflow from workbook upload to locked before/after assessment."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

import pandas as pd
import streamlit as st

from .admin import admin_page, assignments, case_digests
from .combined_risks import analyse_combined_risks
from .config import EVALUATION_THRESHOLDS, Thresholds
from .expert_ui import ASSESSMENT_GUIDE, assessment_table, store
from .deal_ui import scenario_snapshot_rows
from .deal_review import deal_check_rows, deal_results, valuation_bases
from .investor_workbook import read_investor_workbook
from .text import TEXT as T, WORKFLOW as W
from .workbook_review import analyse
from .findings import key_findings
from .seller_review_ui import seller_findings
from .financial_chart import show_financial_chart
from .reporting import excel_report, pdf_report, records_table
from .working_copy import working_copy
from .spreadsheet import spreadsheet_workspace

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / 'data/processed/orbis_peers.json'


def sheets(case,digest):
    src = case.source
    st.subheader('Review financials')
    st.write(str(src.profile.get('Company','Company financial package')))
    options = ['P&L','Business plan','Balance sheet','Fixed assets','Cash flow',
               'EBITDA adjustments','Net debt & NWC','KPIs','Company profile','Read me','Data room index']
    if 'Valuation references' in src.rows:
        options.append('Valuation references')
    name = st.selectbox('Worksheet',options)
    display_rows = src.display[name]
    header_text = {'Business plan':'Projection','P&L':'Financial year','Fixed assets':'Financial year',
                   'Balance sheet':'31 December','Cash flow':'Financial year',
                   'Net debt & NWC':'31 December','KPIs':'Financial year'}
    if name in header_text:
        header = next(i for i,row in enumerate(display_rows) if row[0]==header_text[name])
        if name == 'Business plan':
            view = st.radio('Business plan section',['Projections','Assumptions'],horizontal=True)
            if view == 'Assumptions':
                opening = next(i for i,row in enumerate(display_rows) if row[0]=='Assumptions')
                display_rows = display_rows[opening:header]
                header = 0
        if name != 'KPIs':
            st.caption('Amounts in EUR thousands unless the row indicates otherwise.')
        headers = display_rows[header]
        cols = ['Line item',*[value or chr(66+i) for i,value in enumerate(headers[1:])]]
        rows = display_rows[header+1:]
    else:
        rows = display_rows
        cols = ['Workbook row',*map(chr,range(66,65+len(rows[0])))] if rows else ['Workbook row']
    st.dataframe(pd.DataFrame(rows,columns=cols),hide_index=True,width='stretch',height=325,
                 column_config={cols[0]:st.column_config.TextColumn(width=430,pinned=True)})
    st.caption('Select cells and copy them with ⌘C. The Excel copy keeps the original precision and formulas.')
    show_financial_chart(case,digest)
    gaps = []
    if 'Employees' not in case.plan or case.plan['Employees'].isna().any():
        gaps.append('forecast headcount')
    if 'Change in operating NWC' not in case.plan or case.plan['Change in operating NWC'].isna().any():
        gaps.append('full operating working-capital movements')
    if gaps:
        st.caption('Workbook gaps: ' + ', '.join(gaps) + '.')
    if case.unavailable:
        with st.expander('Import notes'):
            st.write('\n\n'.join(case.unavailable))


def setup_participant():
    research = st.query_params.get('mode') == 'evaluation'
    expert = st.query_params.get('expert') if research else st.query_params.get('investor')
    if not expert or not re.fullmatch('[a-f0-9]{32}',expert):
        expert = uuid4().hex
        st.query_params['expert' if research else 'investor'] = expert
    return research,expert


def reveal(case,digest,expert,research,second):
    if second and (saved := second.get('review')) and saved.get('checks'):
        if saved.get('peer_policy')=='draft2' and not any(
            'catalog is unavailable' in item.get('Reason','') for item in saved['peers']
        ):
            prior_deal = saved.get('deal')
            if prior_deal and all('Workbook source' in item for role in ('seller','buyer')
                                  for item in prior_deal.get(role,{}).get('items',[])):
                return saved
            deal = deal_results(case)
            checks = [row for row in saved['checks'] if int(row['Check'].split()[0])<=7]
            return {**saved,'deal':deal,'checks':[*checks,*deal_check_rows(deal)]}
        st.caption('Financial findings below use the original workbook and current catalog. Your saved assessment is unchanged.')
        return analyse(case,digest,Thresholds(**saved['thresholds']),CATALOG,draft2=True)
    prefix = f'{expert}-{digest}'
    thresholds = EVALUATION_THRESHOLDS
    if not research:
        with st.expander('Percentile settings'):
            defaults = asdict(EVALUATION_THRESHOLDS)
            cols = st.columns(4)
            values = {k:col.number_input(T[k],1,99,v,key=f'{prefix}-{k}')
                      for col,(k,v) in zip(cols,defaults.items())}
            try:
                thresholds = Thresholds(**values)
            except ValueError as exc:
                st.error(str(exc))
                st.stop()
    return analyse(case,digest,thresholds,CATALOG,draft2=True)


def core_review(review):
    """Limit the investor's view and export to the seven current Draft 2 checks."""
    return {**{k:v for k,v in review.items() if k not in ('scenario','deal')},
            'checks':[c for c in review['checks'] if int(c['Check'].split()[0]) <= 7],
            'findings':[message for message in review['findings']
                        if not re.match(r'^(8|9|10) ·',message)]}


def details(review):
    with st.expander('Year-by-year trade working capital'):
        st.caption('Balance = inventory + trade receivables − trade payables. Positive changes require '
                   'cash. Negative changes release it. Forecast balances apply the seller’s annual changes '
                   'to the latest actual balance.')
        balances = []
        for row in review['kpis']:
            balance, change = row.get('Trade NWC balance (€k)'),row.get('Annual change in trade NWC (€k)')
            balances.append({'Year':row['Year'],'Period':row['Period'],
                             'Closing trade NWC (€)':None if balance is None else balance*1000,
                             'Annual change (€)':None if change is None else change*1000,
                             'Additional cash required (€)':None if change is None else max(change,0)*1000,
                             'Cash released (€)':None if change is None else max(-change,0)*1000})
        st.dataframe(balances,hide_index=True,width='stretch')
    with st.expander('Annual calculations and workbook validation'):
        annual = pd.DataFrame(review['kpis']).dropna(axis=1,how='all')
        st.caption('Historical trade NWC changes use consecutive balance sheets. Operating NWC is shown separately where supplied.')
        st.dataframe(annual,hide_index=True,width='stretch')
        for message in review['findings']:
            if not message.startswith(('Review capacity.','Review working capital.','Cannot check')):
                st.caption(message)


def render_app():
    st.set_page_config(page_title=T['title'],layout='wide')
    st.title(T['title'])
    st.caption(T['intro'])
    if st.query_params.get('mode')=='admin':
        admin_page()
        return

    st.markdown(
        '1. **Upload the financial package.** Read the worksheets as provided, or turn on '
        '**Calculate in browser** to edit a working copy and run your own calculations.\n'
        '2. **Make your independent assessment.** Use your calculations to enter realistic ranges '
        'and rate your concern for the assumptions supported by the workbook. Choose N/A if you cannot assess one.\n'
        '3. **Review the tool’s results.** After you submit, the tool checks the original upload '
        'and flags figures that deserve attention. Keep or revise your answers, then tell us at '
        'the bottom of the form whether the tool helped.'
    )

    st.subheader('Upload financial package')
    file = st.file_uploader('Excel financial package',type=['xlsx'], label_visibility='collapsed')
    if file is None:
        st.caption('Choose one Excel workbook to review its financials and assess the seller’s plan.')
        return
    content = file.getvalue()
    digest = sha256(content).hexdigest()
    research,expert = setup_participant()
    db = store(research)
    assigned = assignments(db,expert) if research else None
    if assigned is not None:
        allowed = case_digests(assigned)
        progress = ' · '.join(f'Case {label}: '+('Complete' if db.final_feedback(expert,key) is not None else
                            'Stage 4 · Feedback' if db.load(expert,key,3) else
                            'Stage 3 · Downside' if db.load(expert,key,2) else
                            'Stage 2 · AFTER' if db.load(expert,key,1) else 'Stage 1 · BEFORE')
                            for key,label in allowed.items())
        st.caption(progress)
        if digest not in allowed:
            st.error('Upload one of the original workbooks assigned to this participant.')
            return
    try:
        if st.session_state.get('source_digest')!=digest:
            case = read_investor_workbook(content)
            st.session_state.update(source_case=case,source_digest=digest,excel_copy=None)
        case = st.session_state.source_case
    except (ValueError,OSError,KeyError,IndexError,TypeError,SyntaxError) as exc:
        st.error(f'Workbook import failed. {exc}')
        return
    first,second = [db.load(expert,digest,stage) for stage in (1,2)]
    scenario_stage = db.load(expert,digest,3)
    saved_feedback = db.final_feedback(expert,digest)
    if first:
        st.caption(f'{file.name} · {len(case.source.rows)} worksheets imported')
    else:
        st.success(f'{file.name} · {len(case.source.rows)} worksheets imported')
    edit_workbook = st.toggle('Calculate in browser',key=f'edit-workbook-{digest}',
                              help='Open an editable copy with Excel-style formulas and sheet tabs.')
    if not edit_workbook:
        sheets(case,digest)
    try:
        if st.session_state.excel_copy is None:
            st.session_state.excel_copy = working_copy(content,case.actuals.index,case.plan.index)
        if edit_workbook:
            st.subheader('Workbook editor')
            spreadsheet_workspace(st.session_state.excel_copy,digest,file.name,case)
            show_financial_chart(case,digest)
        st.download_button('Download Excel working copy',st.session_state.excel_copy,
                           f'{Path(file.name).stem}-working.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                           on_click='ignore')
    except (ValueError,KeyError,OSError) as exc:
        st.warning(f'Excel working copy unavailable. {exc}')
    st.divider()
    st.caption('Stage 1 · Independent assessment' if first is None else
               'Stage 2 · Compare, review downside and submit AFTER' if second is None else
               'Assessment complete' if saved_feedback is not None else
               'Stage 3 · Downside scenario' if scenario_stage is None else 'Stage 4 · Final evaluation')
    if first is None:
        st.write('Assess the seller’s assumptions first. Confirm your answers to reveal the comparison in this table.')
    else:
        st.caption('Your original answers are locked. Tool findings appear alongside them.')
    revealed = reveal(case,digest,expert,research,second) if first else None
    if revealed and 'combined_risks' not in revealed:
        revealed = {**revealed,'combined_risks':analyse_combined_risks(revealed)}
    review = core_review(revealed) if revealed else None
    if review:
        with st.expander('Workbook checks and annual calculations'):
            details(review)
    rows = assessment_table(case,expert,digest,db,first,review,second,(revealed or {}).get('deal'),
                            peer_review=revealed,scenario_stage=scenario_stage,feedback=saved_feedback)
    if saved_feedback is not None:
        findings = key_findings(review)
        gaps = [item for item in review.get('assessment_availability',{}).values() if item['Gap']]
        comparison = [r for _,r in rows]
        feedback = [['Statement','Rating'],*zip(W['feedback'],saved_feedback)]
        headlines = [summary for _,summary,*_ in seller_findings(revealed,revealed['deal'],first,second)]
        reviewed = second.get('ebitda_review',{}).get('buyer',{}).get('ebitda')
        valuation = records_table(valuation_bases(revealed['deal'],reviewed))
        tables = {'Seller financial analysis':records_table(headlines),'Assessment':records_table(comparison),
                  'Valuation multiples':valuation,
                  'Final feedback':feedback,'Key findings':records_table(findings)}
        tables = {'How to read the assessment':[['Section','What it shows'],*ASSESSMENT_GUIDE.items()],**tables}
        final_scenario = (scenario_stage or {}).get('downside') or second.get('downside')
        if first.get('downside') or final_scenario:
            tables['Downside scenarios'] = records_table(scenario_snapshot_rows(first.get('downside'),final_scenario))
        if scenario_stage:
            tables['Downside decision'] = [['Decision','Reason'],[scenario_stage['disposition'],scenario_stage['reason']]]
        validation = [{'Stage':name,'Assumption':metric,'Range':str(check['range']),'Concern':check['rating'],
                       'Confirmed':submission['validation']['confirmed'],'Warnings':' '.join(check['warnings'])}
                      for name,submission in (('BEFORE',first),('AFTER',second))
                      for metric,check in submission.get('validation',{}).get('checks',{}).items()]
        if validation:
            tables['Input validation'] = records_table(validation)
        combined = revealed['combined_risks']
        for title,rows_ in (('Combined financial risks',combined['risks']),('FCFF sensitivities',combined['cash_sensitivities'])):
            if rows_:
                tables[title] = records_table(rows_)
        if gaps:
            tables['Data gaps'] = records_table(gaps)
        if review.get('supplied_growth_references'):
            tables['Supplied growth references'] = records_table(review['supplied_growth_references'])
        left,right = st.columns(2)
        left.download_button('Download assessment (Excel)',excel_report(tables),'investment-assessment.xlsx',
                             mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',on_click='ignore')
        right.download_button('Download assessment (PDF)',pdf_report(tables),'investment-assessment.pdf',
                              mime='application/pdf',on_click='ignore')
        if not research:
            with st.expander('Detailed analysis export'):
                st.download_button('Download detailed financial review',json.dumps(review, indent=2,allow_nan=False),
                                   'financial-review.json',mime='application/json',on_click='ignore')
