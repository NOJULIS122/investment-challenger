"""Section 6 seller analysis and supporting evidence for Stage 2."""
from html import escape

import pandas as pd
import streamlit as st

from .deal_review import valuation_bases
from .combined_risks import analyse_combined_risks
from .financial_review import cost_effect, fcff_reconciliation
from .historical_findings import historical_assessment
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


def preferred_cohort(cohorts, metric):
    return next((row for row in cohorts if row['Metric key']==metric and row['Role']=='Primary'),None)


def operating_cost_comparisons(cohorts):
    rows = []
    for metric,label in COST_LABELS.items():
        matches = [peer for peer in cohorts if peer['Metric key']==metric]
        rows.extend({'Cost category':label,**peer} for peer in matches)
        if not preferred_cohort(matches,metric):
            rows.append({'Cost category':label,'Warning':'Cannot check','Comparison':'Unavailable',
                         'Comparison reason':('The Orbis source has no comparable other operating expenses field.'
                                              if metric=='other_costs' else 'No qualifying primary Orbis cohort for this cost ratio.')})
    return rows


def operating_cost_bridge(metrics, cohorts, revenue, *, history_revenue=None):
    values = {row['Assumption']:row for row in metrics}
    explanations = {
        'staff':'Check headcount, pay and productivity. Automation or mix can support a lower ratio.',
        'materials':'Check supplier terms, yields and product mix. Lower input prices or waste can support savings.',
        'other_costs':'Check recurring overhead, leases and outsourcing. Confirm that costs were not moved to another line.',
    }
    rows = []
    for metric,label in COST_LABELS.items():
        row = values[PEER_MEASURES[metric][0]]
        history, forecast = row['History'],row['Seller plan']
        primary = preferred_cohort(cohorts,metric)
        change = forecast-history if history is not None and forecast is not None else None
        actual_spend = history*history_revenue/100 if history is not None and history_revenue is not None else None
        forecast_spend = forecast*revenue/100 if forecast is not None and revenue is not None else None
        interpretation = 'Historical or forecast ratio missing.'
        if change is not None and change>=0:
            interpretation = 'The plan assumes no reduction in this cost share.'
        elif change is not None and actual_spend is not None and forecast_spend is not None:
            if forecast_spend>actual_spend:
                interpretation = 'Spending rises more slowly than revenue.'
            elif forecast_spend<actual_spend:
                interpretation = 'Absolute spending falls.'
            else:
                interpretation = 'Absolute spending is unchanged.'
        elif change is not None:
            interpretation = 'Lower cost share. Absolute spending cannot be compared.'
        rows.append({'Cost category':label, 'Latest actual (%)':history,'Year 5 forecast (%)':forecast,
                     'Latest actual spend (€k)':actual_spend,'Year 5 spend (€k)':forecast_spend,
                     'Change (pp)':change,'EBITDA effect at Year 5 revenue (€k)':cost_effect(history,forecast,revenue),
                     'Primary peers':primary['Companies'] if primary else None,
                     'Peer finding':primary['Warning'] if primary else 'Cannot check',
                     'Cost interpretation':interpretation,'Evidence to review':explanations[metric]})
    return rows


def show_cash_reconciliation(final):
    result = fcff_reconciliation(final)
    row = {'Seller FCFF (€k)':result['seller'],'Independent FCFF (€k)':result['independent'],
           'Difference (€k)':result['difference'],'Difference (%)':result['percentage'],
           'EBIT (€k)':final.get('EBIT (€k)'),'Operating tax rate (%)':final.get('Operating tax rate (%)'),
           'D&A (€k)':final.get('D&A (€k)'),'CAPEX (€k)':final.get('CAPEX (€k)'),
           'Change in operating NWC (€k)':final.get('Operating NWC change (€k)')}
    st.dataframe([row],hide_index=True,width='stretch')
    st.caption('Independent FCFF uses the change in operating NWC once. The separate trade NWC movement is not deducted again.')
    if result['difference'] is None:
        st.caption('A like-for-like difference requires seller FCFF and all independent inputs. Simple FCF and the trade-NWC proxy appear in the detail.')
    elif result['difference']==0:
        st.caption('The seller and independent FCFF reconcile.')
    else:
        st.caption(f"Review threshold · {display(result['threshold'],'€k')} (the larger of €1k and 1% of absolute seller FCFF). "
                   'Check the seller’s tax, depreciation, CAPEX and operating NWC assumptions to isolate the difference.')
    if result['seller']==0 and result['difference'] is not None:
        st.caption('The percentage difference is undefined when seller FCFF is zero.')


def seller_findings(review, deal, before, after):
    """Build the ten headline rows directly from seller analysis and locked answers."""
    metrics = {row['Assumption']:row for row in review['metrics']}
    checks = {row['Check'].split(' · ',1)[-1]:row for row in review['checks']}
    final = review['kpis'][-1]
    combined = review.get('combined_risks') or analyse_combined_risks(review)
    result = []
    for index,(title,key,check) in enumerate((*GROUPS,*DEAL_GROUPS),1):
        keys = METRICS.get(key,())
        evidence = [metrics[PEER_MEASURES[metric][0]] for metric in keys]
        cohorts = [row for metric in keys for row in explorer_rows(review,metric) if row['Metric']==PEER_MEASURES[metric][0]]
        check_row = checks.get(check,{})
        availability = review.get('assessment_availability',{}).get(key,{})
        primary = preferred_cohort(cohorts,key)
        status = check_row.get('Status','Cannot check')
        if primary:
            status = primary['Warning']
        elif status=='No percentile warning':
            status = 'No warning'
        numeric_history = [display(row['History'],row['Unit']) for row in evidence]
        numeric_plan = [display(row['Seller plan'],row['Unit']) for row in evidence]
        if (key in ('growth','margin','staff') and not primary) or (availability.get('Status')=='Unsupported' and key!='staff'):
            status = 'Cannot check'
        if key=='staff' and all(row['Seller plan'] is None for row in evidence):
            status = 'Cannot check'
        if key=='cash_flow':
            status = calculation_consistency(final)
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
            peer_text = f"Primary · {group} · €{primary['Starting revenue band']} · {primary['Historical period']} · {primary['Accounting basis']} · n={primary['Companies']} · {primary['Numerical signal']}"
        history_status,history_finding = historical_assessment(key,review,deal)
        peer_status = primary['Warning'] if primary else 'Cannot check'
        name = f'{index:02d} · {title}'
        summary = {'Check':name,'Seller assumption':' · '.join(numeric_plan) or '—',
                   'Company history':' · '.join(numeric_history) or '—','Orbis peer comparison':peer_text,
                   'Tool finding':status,'Peer benchmark':peer_status,'Historical assessment':history_status,
                   'Historical finding':history_finding,'Peer comparability':primary['Comparison'] if primary else 'Unavailable',
                   'Investor BEFORE':answer(before,key),
                   'Investor AFTER':answer(after,key) if after else 'Pending'}
        if key=='cash_flow':
            reconciliation = fcff_reconciliation(final)
            summary['Independent FCFF (€k)'] = reconciliation['independent']
            summary['FCFF difference (€k)'] = reconciliation['difference']
            summary['Calculation consistency'] = status
            summary['Underlying assumption plausibility'] = combined['cash_plausibility']['Status']
            summary['Cash-flow plausibility finding'] = combined['cash_plausibility']['Finding']
        result.append((key,summary,evidence,cohorts,check_row,availability))
    return result


def badge(status, *, palette_status=None):
    palettes = {'Red':('#fce7e7','#8c2525'),'Amber':('#fff0d6','#81530a'),
                'Cannot check':('#eef0f3','#455364'),'Reference only':('#e4f0ff','#1e5298'),
                'No warning':('#f1f5f4','#334b48'),'Review':('#f1f5f4','#334b48')}
    style = palette_status or status
    bg,fg = palettes.get(style.split()[-1] if style.endswith(('Red','Amber')) else style,palettes['Review'])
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


def calculation_consistency(final):
    return {'No warning':'Passed','Review':'Difference identified',
            'Cannot check':'Cannot check'}[fcff_reconciliation(final)['status']]


def show_combined_risks(review):
    st.markdown('**Combined financial risks**')
    combined = review.get('combined_risks') or analyse_combined_risks(review)
    if not combined['risks']:
        st.caption('The available workbook inputs did not trigger a combined review.')
    categories = {
        'Growth and operational capacity': ('Growth, capacity and CAPEX','Productivity and personnel expenses'),
        'Profitability and operating costs': ('Operating costs and EBITDA margin',),
        'Cash generation and working capital': ('Growth and working capital','Operating assumptions and cash flow'),
    }
    for title, relationships in categories.items():
        findings = [row for row in combined['risks'] if row['Relationship'] in relationships]
        if findings:
            st.markdown(f'**Review · {title}**')
            for row in findings:
                st.caption(row['Finding']+' '+row['Ask the seller'])



def show_check_summary(key, finding, *, deal=None, normalised=None):
    summary,_,cohorts,check,available = finding
    alternative = next((row for row in cohorts if row['Metric key']==key),None)
    if key=='cash_flow':
        st.markdown(f"**Calculation consistency · {summary['Calculation consistency']}**")
        if summary['FCFF difference (€k)'] is not None:
            st.caption(f"Independent FCFF {display(summary['Independent FCFF (€k)'],'€k')} · "
                       f"difference {display(summary['FCFF difference (€k)'],'€k')}")
        st.markdown(f"**Underlying assumption plausibility · {summary['Underlying assumption plausibility']}**")
        st.caption(summary['Cash-flow plausibility finding'])
    elif key in ('adjusted_ebitda','asking_price','downside'):
        badge(summary['Tool finding'])
        if key in ('adjusted_ebitda','downside'):
            st.caption(summary['Historical finding'])
    else:
        if not alternative or preferred_cohort(cohorts,key):
            badge('Peer benchmark · '+summary['Peer benchmark'],palette_status=summary['Peer benchmark'])
        st.markdown(f"**Historical assessment · {summary['Historical assessment']}**")
        st.caption(summary['Historical finding'])
        if summary['Tool finding']!=summary['Peer benchmark']:
            badge('Workbook finding · '+summary['Tool finding'],palette_status=summary['Tool finding'])
        if summary['Orbis peer comparison']!='No qualifying comparison':
            st.caption(summary['Orbis peer comparison'])
    if cohorts and not preferred_cohort(cohorts,key):
        if alternative:
            st.caption(f"Primary benchmark unavailable. {alternative['Warning']} · "
                       f"median {display(alternative['P50'])} · P75 {display(alternative['P75'])} · "
                       f"P90 {display(alternative['P90'])} · {alternative['Historical period']} · "
                       f"{alternative['Accounting basis']} · n={alternative['Companies']}.")
            st.caption(alternative['Comparison reason'])

    if summary['Tool finding']=='Cannot check' and (gap:=available.get('Gap')):
        st.caption(gap)
    elif key in ('nwc','margin') and check.get('Explanation'):
        st.caption(check['Explanation'])
    elif key=='downside' and summary['Tool finding']=='Cannot check':
        st.caption('The workbook lacks a complete seller downside case. Use the investor inputs to calculate scenario returns.')
    elif key=='asking_price' and deal is not None:
        main = valuation_bases(deal,normalised)[-1]
        st.write(f"**Main EV / EBITDA · {display(main['EV / EBITDA (×)'],'×')}**")
        st.caption(f"{main['Denominator']} · {display(main['EBITDA (€k)'],'€k')}")
        if deal['reference_gap']:
            st.caption(deal['reference_gap'])
    question = check.get('Question for the seller') or DEAL_QUESTIONS.get(key)
    if question:
        st.markdown(f'**Ask the seller** · {question}')


def show_cost_assessment(metric, review, deal):
    cohorts = explorer_rows(review,metric)
    primary = preferred_cohort(cohorts,metric)
    alternative = next((row for row in cohorts if row['Metric key']==metric),None)
    group = primary or alternative
    status = primary['Warning'] if primary else 'Cannot check'
    if primary or not group:
        badge('Peer benchmark · '+status,palette_status=status)
    if group:
        label = 'Primary' if primary else 'Indicative reference'
        st.caption(f"{label} · {group['Warning']} · {group['Numerical signal']} · n={group['Companies']}")
    elif metric=='other_costs':
        st.caption('Orbis has no comparable other operating expenses field.')
    historical, finding = historical_assessment(metric,review,deal)
    st.markdown(f'**Historical assessment · {historical}**')
    st.caption(finding)
    final = review['kpis'][-1]
    actual = next(row for row in reversed(review['kpis']) if row['Period']=='Actual')
    measures = [row for row in review['metrics'] if row['Assumption'] in
                {PEER_MEASURES[cost][0] for cost in COST_LABELS}]
    costs = operating_cost_bridge(measures,cohorts,final['Revenue'],history_revenue=actual['Revenue'])
    cost = next(row for row in costs if row['Cost category']==COST_LABELS[metric])
    effect = cost['EBITDA effect at Year 5 revenue (€k)']
    if effect is not None:
        st.caption(f"Year 5 EBITDA effect · {display(effect,'€k')}. {cost['Cost interpretation']}")


def show_check_evidence(review, deal, key, finding, key_prefix, ebitda_review, saved_ebitda=None, *, locked=False):
    summary,metrics,cohorts,_,available = finding
    if key=='cash_flow':
        with st.expander('Year 5 FCFF reconciliation and sensitivities'):
            show_cash_reconciliation(review['kpis'][-1])
            combined = review.get('combined_risks') or analyse_combined_risks(review)
            if combined['cash_sensitivities']:
                st.caption('Historical sensitivities change one assumption at a time and hold other inputs fixed.')
                st.dataframe(combined['cash_sensitivities'],hide_index=True,width='stretch')
    if key=='staff':
        revenue = review['kpis'][-1].get('Revenue')
        history_revenue = next((row.get('Revenue') for row in reversed(review['kpis']) if row['Period']=='Actual'),None)
        costs = operating_cost_bridge(metrics,cohorts,revenue,history_revenue=history_revenue)
        with st.expander('Operating-cost bridge'):
            st.dataframe(costs,hide_index=True,width='stretch')
            st.caption('The bridge holds Year 5 revenue fixed. Check documented automation, spare capacity, purchasing gains or economies of scale.')
        effects = [row['EBITDA effect at Year 5 revenue (€k)'] for row in costs]
        if all(value is not None for value in effects):
            st.markdown(f'**Combined EBITDA effect at Year 5 revenue · {display(sum(effects)/1000,"€m")}**')
        else:
            st.caption('The combined effect requires comparable historical and forecast ratios for all three categories.')
        st.caption('Ask the seller what documented operating changes support the forecast cost ratios.')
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
                       'Historical period','Price basis','Role','Companies','P10','P25','P50','P75','P90',
                       'Numerical signal','Percentile position','Warning','Comparison','Comparison reason','Fallback level','Source']
            if key=='staff':
                rows = operating_cost_comparisons(cohorts)
                columns[0] = 'Cost category'
            else:
                rows = cohorts
            primary = [row for row in rows if row.get('Role')!='Sensitivity']
            sensitivity = [row for row in rows if row.get('Role')=='Sensitivity']
            if primary:
                st.caption('Primary peer comparisons')
                st.dataframe(pd.DataFrame(primary).reindex(columns=columns),hide_index=True,width='stretch')
            if sensitivity:
                with st.expander('Supplementary peer sensitivity comparisons'):
                    st.dataframe(pd.DataFrame(sensitivity).reindex(columns=columns),hide_index=True,width='stretch')
        cols = HISTORICAL_COLUMNS.get(key)
        if cols:
            annual = pd.DataFrame(review['kpis']).reindex(columns=['Year','Period',*cols]).dropna(axis=1,how='all')
            if key=='cash_flow':
                supplemental_cash_flow(review,available)
                if any(row['Period']=='Actual' and row.get('FCFF') is None for row in review['kpis']):
                    st.caption('Historical FCFF is unavailable in years with missing inputs such as the operating tax rate or operating NWC movement.')
            st.dataframe(annual,hide_index=True,width='stretch')
        if key=='adjusted_ebitda':
            st.caption(deal['adjustments_gap'])
            ebitda_review = adjusted_details(deal,key_prefix,saved_ebitda,locked=locked)
        if key=='asking_price':
            price_details(deal,ebitda_review.get('buyer',{}).get('ebitda'))
    return ebitda_review
