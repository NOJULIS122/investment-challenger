"""Section 6 seller analysis and supporting evidence for Stage 2."""
from html import escape

import pandas as pd
import streamlit as st

from .deal_review import valuation_bases
from .deal_ui import adjusted_details, price_details
from .assessment_fields import DEAL_GROUPS, GROUPS, answer, display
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
LEGEND = (
    ('Formal Red', 'The plan crosses the more extreme peer threshold. Ask what evidence supports it.'),
    ('Formal Amber', 'The plan crosses the first peer threshold. Give this assumption a closer look.'),
    ('No warning', 'The plan did not trigger the applicable rule. This does not establish that it is realistic.'),
    ('Indicative Red / Amber', 'The numerical threshold is crossed in a reference cohort. The period, industry, size or accounting basis limits comparability.'),
    ('Review', 'Check the company’s history or the consistency of the plan. There is no formal peer warning.'),
    ('Cannot check', 'The tool lacks a reliable input or comparison. Data gaps lists items excluded from scoring.'),
)


COST_LABELS = {'staff':'Staff costs / revenue','materials':'Materials costs / revenue',
               'other_costs':'Other operating expenses / revenue'}


def preferred_cohort(cohorts):
    priority = {'No warning':0,'Amber':1,'Red':2}
    return max((row for row in cohorts if row['Severity'] in priority),
               key=lambda row:(row['Comparison']=='Formal',priority[row['Severity']]),default=None)


def operating_cost_comparisons(cohorts):
    rows = []
    for metric,label in COST_LABELS.items():
        matches = [peer for peer in cohorts if peer['Metric key']==metric]
        if matches:
            rows.extend({'Cost category':label,**peer} for peer in matches)
        else:
            rows.append({'Cost category':label,'Warning':'Cannot check','Comparison':'Unavailable',
                         'Comparison reason':('The Orbis source has no comparable other operating expenses field.'
                                              if metric=='other_costs' else 'No qualifying Orbis cohort for this cost ratio.')})
    return rows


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
        primary = preferred_cohort(cohorts)
        status = check_row.get('Status','Cannot check')
        if primary:
            status = primary['Warning']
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
            numeric_plan = [display(deal['ev'],'€k')]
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
                   'Tool finding':status,'Peer comparability':primary['Comparison'] if primary else 'Unavailable',
                   'Investor BEFORE':answer(before,key),
                   'Investor AFTER':answer(after,key) if after else 'Pending'}
        result.append((key,summary,evidence,cohorts,check_row,availability))
    return result


def badge(status):
    palettes = {'Red':('#fce7e7','#8c2525'),'Amber':('#fff0d6','#81530a'),
                'Cannot check':('#eef0f3','#455364'),'Reference only':('#e4f0ff','#1e5298'),
                'No warning':('#f1f5f4','#334b48'),'Review':('#f1f5f4','#334b48')}
    bg,fg = palettes.get(status.split()[-1] if status.endswith(('Red','Amber')) else status,palettes['Review'])
    st.markdown(f'<span style="display:inline-block;padding:2px 8px;border-radius:5px;background:{bg};color:{fg}">'
                f'{escape(status)}</span>',unsafe_allow_html=True)


def result_legend():
    with st.expander('What do the tool results mean?'):
        for status, explanation in LEGEND:
            badge(status)
            st.write(explanation)


def supplemental_cash_flow(review, availability):
    final = review['kpis'][-1]
    definitions = {
        'Seller simple FCF':'Uses seller taxes and the change in trade working capital.',
        'Recalculated simple FCF':'Uses the seller’s formula with EBITDA, CAPEX, trade working-capital movement and cash taxes.',
        'Seller FCFF':'Seller’s reported FCFF for the same forecast year.',
        'FCFF':'Recalculated from after-tax EBIT, D&A, CAPEX and the change in operating working capital.',
        'FCFF using trade NWC proxy':'Uses after-tax EBIT and the change in trade NWC in place of full operating NWC. Uses forecast depreciation where full D&A is unavailable.',
    }
    figures = [{'Cash flow':name, 'Year 5 (€k)':final[name], 'Basis':basis}
               for name,basis in definitions.items() if final.get(name) is not None]
    if not figures:
        return False
    with st.expander('Year 5 cash-flow figures',expanded=not availability['Scored']):
        st.dataframe(figures,hide_index=True,width='stretch',
                     column_config={'Year 5 (€k)':st.column_config.NumberColumn(format='%.2f')})
        reported, rebuilt = final.get('Seller simple FCF'),final.get('Recalculated simple FCF')
        if reported is not None and rebuilt is not None:
            st.caption('Recalculated simple FCF less seller simple FCF · '+display(rebuilt-reported,'€k'))
        if not availability['Scored']:
            st.caption(availability['Gap'])
    return True


def show_check_summary(key, finding, *, deal=None, normalised=None):
    summary,_,cohorts,check,available = finding
    badge(summary['Tool finding'])
    if summary['Company history'] not in ('—','Unavailable'):
        st.caption('Company history · '+summary['Company history'])
    if summary['Orbis peer comparison']!='No qualifying comparison':
        st.caption(summary['Orbis peer comparison'])
    if summary['Peer comparability']!='Unavailable':
        primary = preferred_cohort(cohorts)
        st.caption('Comparability · '+primary['Comparison']+' · '+primary['Comparison reason'].removeprefix('Reference only. '))
    if key=='staff':
        for metric,label in COST_LABELS.items():
            peers = [row for row in cohorts if row['Metric key']==metric]
            preferred = preferred_cohort(peers)
            if preferred:
                st.caption(f"{label} · {preferred['Warning']} · {preferred['Numerical signal']} "
                           f"· position {preferred['Percentile position'] or 'unavailable'} · n={preferred['Companies']}")
            else:
                st.caption(f'{label} · Cannot check with Orbis')
    primary = preferred_cohort(cohorts)
    for alternative in cohorts:
        if alternative is not primary and alternative['Severity'] in ('Red','Amber'):
            st.caption(f"{alternative['Metric']} · {alternative['Warning']} · {alternative['Numerical signal']} "
                       f"· {alternative['Historical period']} · n={alternative['Companies']}")
    if summary['Tool finding']=='Cannot check' and (gap:=available.get('Gap')):
        st.caption(gap)
    elif key in ('nwc','margin') and check.get('Explanation'):
        st.caption(check['Explanation'])
    elif key=='cash_flow':
        st.caption('The reconciliation below compares the seller’s cash flow with the independent calculation.')
    elif key=='downside' and summary['Tool finding']=='Cannot check':
        st.caption('The workbook lacks a complete seller downside case. Use the investor inputs to calculate scenario returns.')
    elif key=='asking_price' and deal is not None:
        main = valuation_bases(deal,normalised)[-1]
        st.write(f"**Main EV / EBITDA · {display(main['EV / EBITDA (×)'],'×')}**")
        st.caption(f"{main['Denominator']} · {display(main['EBITDA (€k)'],'€k')}")
        if deal['reference_gap']:
            st.caption(deal['reference_gap'])
    else:
        st.caption(FORMULAS[key])
    question = check.get('Question for the seller') or DEAL_QUESTIONS.get(key)
    if question:
        st.markdown(f'**Ask the seller** · {question}')


def show_check_evidence(review, deal, key, finding, key_prefix, ebitda_review, saved_ebitda=None):
    summary,metrics,cohorts,_,available = finding
    show_metric_peers(review,key,label='View peers' if available.get('Scored',True)
                      else 'View peers · '+summary['Check'].split(' · ',1)[1])
    if key=='downside':
        return ebitda_review
    with st.expander('Calculations and supporting evidence'):
        st.caption(FORMULAS[key])
        if metrics:
            st.dataframe(metrics,hide_index=True,width='stretch')
        if cohorts or key=='staff':
            columns = ['Metric','NACE or related group','Industry','Starting revenue band','Accounting basis',
                       'Historical period','Price basis','Companies','P10','P25','P50','P75','P90',
                       'Numerical signal','Percentile position','Warning','Comparison','Comparison reason','Fallback level','Source']
            if key=='staff':
                rows = operating_cost_comparisons(cohorts)
                columns[0] = 'Cost category'
            else:
                rows = cohorts
            st.dataframe(pd.DataFrame(rows).reindex(columns=columns),hide_index=True,width='stretch')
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
            st.caption(deal['adjustments_gap'])
            ebitda_review = adjusted_details(deal,key_prefix,saved_ebitda)
        if key=='asking_price':
            price_details(deal,ebitda_review.get('buyer',{}).get('ebitda'))
    return ebitda_review
