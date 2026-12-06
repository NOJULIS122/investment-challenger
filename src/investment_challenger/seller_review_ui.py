"""Section 6 seller analysis and supporting evidence for Stage 2."""
from collections import Counter

import pandas as pd
import streamlit as st

from .deal_ui import adjusted_details, price_details
from .expert_ui import DEAL_GROUPS, GROUPS, answer, display, result_legend, supplemental_cash_flow
from .peer_explorer import explorer_rows, show_metric_peers
from .workbook_review import PEER_MEASURES

METRICS = {
    'growth':('growth','real_growth'), 'margin':('margin','margin_change'),
    'staff':('staff','materials','other_costs'), 'productivity':('productivity',),
    'capex':('capex','capex_depreciation'), 'nwc':('nwc',), 'cash_flow':('cash_flow',),
}
HISTORICAL_COLUMNS = {
    'growth':('Revenue','Revenue growth (%)'),
    'margin':('Revenue','EBITDA','EBITDA margin (%)'),
    'staff':('Staff costs (%)','Material costs (%)','Other operating costs (%)'),
    'productivity':('Revenue','Revenue per employee'),
    'capex':('Revenue','CAPEX (€k)','Depreciation (€k)','CAPEX (%)','CAPEX / depreciation'),
    'nwc':('Trade NWC balance (€k)','Annual change in trade NWC (€k)','Trade NWC (%)'),
    'cash_flow':('EBIT (€k)','Operating tax rate (%)','D&A (€k)','Operating NWC change (€k)','CAPEX (€k)',
                 'Seller simple FCF','Recalculated simple FCF','Seller FCFF','FCFF','FCFF difference',
                 'FCFF using trade NWC proxy'),
}
FORMULAS = {
    'growth':'Revenue CAGR = (ending revenue ÷ opening revenue)^(1 ÷ years) − 1. Forecast growth spans five years and depends on demand and capacity.',
    'margin':'EBITDA margin = EBITDA ÷ revenue. Margin changes are in percentage points and show how much improvement the forecast assumes.',
    'staff':'Each cost ratio uses that cost divided by revenue. Unusually low shares can make forecast margins look more attainable.',
    'productivity':'Revenue per employee = revenue ÷ year-end headcount. A productivity increase needs supporting evidence on hiring, pricing or automation.',
    'capex':'Compare CAPEX ÷ revenue and CAPEX ÷ depreciation. Lower spending during expansion may depend on spare capacity or past investment.',
    'nwc':'Trade working capital = inventory + trade receivables − trade payables. Divide balances by revenue. Positive annual movements tie up cash.',
    'cash_flow':'FCFF = EBIT × (1 − tax rate) + D&A − CAPEX − change in operating NWC. Compare like-for-like cash flows in €k.',
    'adjusted_ebitda':'Reported EBITDA plus justified add-backs less missing normal operating costs. Recurring costs affect maintainable earnings.',
    'asking_price':'The asking multiple divides enterprise value by evidence-reviewed normalised EBITDA. Unsupported adjustments can make the price look cheaper.',
    'downside':'Exit equity equals exit enterprise value plus cash less debt, floored at zero. MOIC divides total proceeds by invested equity. IRR uses the annual equity cash flows.',
}
DEAL_QUESTIONS = {
    'adjusted_ebitda':'Which add-backs are non-recurring, and what evidence supports each adjustment and any missing operating costs?',
    'asking_price':'What supports the price and the EBITDA denominator? Which comparable deals use a similar definition, period and company scope?',
    'downside':'What evidence supports the growth and margin assumptions, entry funding and debt remaining at exit?',
}
CASH_FIELDS = (
    ('Seller FCFF','Seller FCFF'), ('Independent full FCFF','FCFF'),
    ('Independent less seller FCFF','FCFF difference'),
    ('Seller simple FCF','Seller simple FCF'), ('Recalculated simple FCF','Recalculated simple FCF'),
    ('FCFF using trade NWC proxy','FCFF using trade NWC proxy'),
)
STATUSES = ('Red','Amber','Review','No warning','Reference only','Cannot check')


def seller_findings(review, deal, before, after):
    """Build the ten headline rows directly from seller analysis and locked answers."""
    metrics = {row['Assumption']:row for row in review['metrics']}
    checks = {row['Check'].split(' · ',1)[-1]:row for row in review['checks']}
    final = review['kpis'][-1]
    result = []
    for index,(title,key,check) in enumerate((*GROUPS,*DEAL_GROUPS),1):
        keys = METRICS.get(key,())
        evidence = [metrics[PEER_MEASURES[metric][0]] for metric in keys]
        cohorts = [row for metric in keys for row in explorer_rows(review,metric) if row['Metric']==PEER_MEASURES[metric][0]]
        check_row = checks.get(check,{})
        availability = review.get('assessment_availability',{}).get(key,{})
        main = [row for row in cohorts if row['Numerical signal']]
        formal = [row for row in main if row['Comparison']=='Formal']
        priority = ['Reference only','No warning','Amber','Red']
        def peer_status(peer):
            if peer['Comparison']!='Formal':
                return 'Reference only'
            status = peer['Tool status']
            return 'No warning' if status=='No percentile warning' else status
        primary = max(formal or main,key=lambda row:priority.index(peer_status(row))
                      if peer_status(row) in priority else -1,default=None)
        status = check_row.get('Status','Cannot check')
        if primary:
            status = peer_status(primary)
        elif status=='No percentile warning':
            status = 'No warning'
        numeric_history = [display(row['History'],row['Unit']) for row in evidence]
        numeric_plan = [display(row['Seller plan'],row['Unit']) for row in evidence]
        if (key=='growth' and not primary) or (availability.get('Status')=='Unsupported' and key!='staff'):
            status = 'Cannot check'
        if key=='staff' and all(row['Seller plan'] is None for row in evidence):
            status = 'Cannot check'
        if key=='cash_flow':
            difference = final.get('FCFF difference')
            status = 'Cannot check' if difference is None else 'Review' if abs(difference)>1e-6 else 'No warning'
            seller = final.get('Seller FCFF')
            numeric_plan = [display(seller if seller is not None else final.get('Seller simple FCF'),'€k')
                            + (' seller FCFF' if seller is not None else ' seller simple FCF')]
        elif key=='productivity' and evidence and evidence[0]['History'] and evidence[0]['Seller plan'] is not None:
            numeric_plan.append(f"{(evidence[0]['Seller plan']/evidence[0]['History']-1):+.1%} vs latest actual")
        elif key=='adjusted_ebitda':
            numeric_plan = [display(deal['seller']['total'],'€k')+' adjusted']
            numeric_history = [display(deal['seller']['reported'],'€k')+' reported']
            status = 'Review' if deal['seller']['reported'] is not None else 'Cannot check'
        elif key=='asking_price':
            numeric_plan = [display(deal['ev'],'€k'),display(deal['price']['multiple'],'×')]
            status = 'Review' if deal['price']['multiple'] is not None else 'Cannot check'
        elif key=='downside':
            model = deal['scenario']
            numeric_plan = [display(model['assumptions'].get('Downside revenue growth (%)'),'%')+' growth',
                            display(model['assumptions'].get('Downside EBITDA margin (%)'),'%')+' margin']
            status = 'Review' if model['moic'] is not None else 'Cannot check'
        if key=='growth':
            if evidence[1]['Seller plan'] is None:
                numeric_history = numeric_history[:1]
                numeric_plan = numeric_plan[:1]
            else:
                numeric_history = [f'{value} {basis}' for value,basis in zip(numeric_history,('nominal','real'))]
                numeric_plan = [f'{value} {basis}' for value,basis in zip(numeric_plan,('nominal','real'))]
        if key=='staff':
            for index_suffix,suffix in enumerate(('staff','materials','other')):
                if index_suffix<len(numeric_plan):
                    numeric_plan[index_suffix] += f' {suffix}'
                    numeric_history[index_suffix] += f' {suffix}'
        peer_text = 'No qualifying comparison'
        if primary:
            group = primary['NACE or related group']
            peer_text = f"{group} · €{primary['Starting revenue band']} · {primary['Historical period']} · n={primary['Companies']} · {primary['Numerical signal']}"
        name = f'{index:02d} · {title}'
        summary = {'Check':name,'Seller assumption':' · '.join(numeric_plan) or '—',
                   'Company history':' · '.join(numeric_history) or '—','Orbis peer comparison':peer_text,
                   'Tool finding':status,'Investor BEFORE':answer(before,key),
                   'Investor AFTER':answer(after,key) if after else 'Pending'}
        result.append((key,summary,evidence,cohorts,check_row,availability))
    return result


def show_seller_analysis(review, deal, before, after, key_prefix):
    rows = seller_findings(review,deal,before,after)
    st.subheader('Investment review overview')
    counts = Counter(summary['Tool finding'] for _,summary,*_ in rows)
    cards = ''.join(f'<div><strong>{counts[status]}</strong><br>{status}</div>' for status in STATUSES)
    st.html(f'''
        <style>
            .seller-status-counts {{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:8px;}}
            .seller-status-counts div {{padding:8px 10px;border:1px solid rgba(126,135,143,.35);border-radius:6px;}}
            .seller-status-counts strong {{font-size:1.35rem;font-variant-numeric:tabular-nums;}}
        </style>
        <div class="seller-status-counts" aria-label="Tool finding counts">{cards}</div>
    ''')
    st.subheader('Main financial assessment')
    actual_from,actual_to = review['historical_years']
    plan_to = review['forecast_years'][-1]
    st.caption(f'Original seller workbook · history {actual_from}–{actual_to} · forecast through {plan_to}. '
               'Company history uses the latest actual unless a multi-year measure is stated.')
    st.dataframe([summary for _,summary,*_ in rows],hide_index=True,width='stretch',
                 column_config={'Check':st.column_config.TextColumn(pinned=True)})
    result_legend()
    st.subheader('Detailed check analysis')
    normalised = None
    for key,summary,metrics,cohorts,check,available in rows:
        with st.expander(summary['Check']):
            st.write(FORMULAS[key])
            if metrics:
                st.dataframe(metrics,hide_index=True,width='stretch')
            if cohorts:
                columns = ['Metric','NACE or related group','Industry','Starting revenue band','Accounting basis',
                           'Historical period','Price basis','Companies','P10','P25','P50','P75','P90',
                           'Numerical signal','Comparison','Comparison reason','Fallback level','Source']
                st.dataframe(pd.DataFrame(cohorts)[columns],hide_index=True,width='stretch')
                if not any(row['Comparison']=='Formal' and row['Numerical signal'] for row in cohorts):
                    st.caption('Cannot check a formal Orbis benchmark for the requested cohort. Indicative cohorts provide context.')
            elif key in METRICS:
                reasons = dict.fromkeys(row['Reason'] for row in review['peers'] if row['Key'] in METRICS[key])
                if reasons:
                    st.caption(' '.join(reasons))
            show_metric_peers(review,key,label='View peers' if available.get('Scored',True)
                              else 'View peers · '+summary['Check'].split(' · ',1)[1])
            cols = HISTORICAL_COLUMNS.get(key)
            if cols:
                annual = pd.DataFrame(review['kpis']).reindex(columns=['Year','Period',*cols]).dropna(axis=1,how='all')
                if key=='cash_flow':
                    final = review['kpis'][-1]
                    st.dataframe([{'Year 5 cash-flow reconciliation':label,'€k':final.get(field)}
                                  for label,field in CASH_FIELDS], hide_index=True,width='stretch')
                    supplemental_cash_flow(review,available)
                st.dataframe(annual,hide_index=True,width='stretch')
            if key=='adjusted_ebitda':
                st.write(f"Reported {display(deal['seller']['reported'],'€k')} · seller adjusted "
                         f"{display(deal['seller']['total'],'€k')} · buyer bridge {display(deal['buyer']['calculated'],'€k')}.")
                st.caption(deal['adjustments_gap'])
                normalised = adjusted_details(deal,key_prefix)
            if key=='asking_price':
                st.write(f"Asking EV {display(deal['ev'],'€k')} · workbook normalised EBITDA "
                         f"{display(deal['buyer']['calculated'],'€k')} · indicative multiple {display(deal['price']['multiple'],'×')}.")
                if deal['price']['gap']:
                    st.caption(deal['price']['gap'])
                price_details(deal,normalised)
            if key=='downside':
                st.caption('Open the editable downside case below to test assumptions and see the return calculation.')
            if available.get('Gap'):
                st.caption(available['Gap'])
            if check.get('Explanation'):
                st.caption(check['Explanation'])
            if key=='staff':
                st.caption('Staff, material and other operating costs are shown separately in the ratio table.')
            question = check.get('Question for the seller') or DEAL_QUESTIONS.get(key)
            if question:
                st.write(f'**Ask the seller** · {question}')
