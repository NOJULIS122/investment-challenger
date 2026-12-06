"""Single assessment grid with read-only seller and comparison columns."""
import os
from hashlib import sha256
from pathlib import Path

import pandas as pd
from html import escape
import streamlit as st

from .assessment_validation import downside_prefill, downside_warnings, range_error, range_warnings
from .benchmarks import numerical_signal
from .deal_review import deal_results
from .deal_ui import (
    adjusted_details, price_details, scenario_evidence, scenario_inputs, scenario_mapping,
    scenario_results, scenario_snapshot_rows,
)
from .evaluation import EvaluationStore
from .financial_review import FIVE_YEAR_INPUTS, five_year_defaults
from .peer_explorer import selected_cohorts, show_metric_peers
from .text import WORKFLOW as W
from .workbook_review import MEASURES, assessment_inputs, financial_metrics

GROUPS = (
    ('Revenue growth', 'growth', 'Revenue growth'),
    ('EBITDA margin', 'margin', 'EBITDA margin'),
    ('Operating costs', 'staff', 'Staff costs'),
    ('Staff productivity', 'productivity', 'Staff productivity'),
    ('Investment', 'capex', 'Investment'),
    ('Working capital', 'nwc', 'Trade working capital'),
    ('Cash flow', 'cash_flow', 'Cash flow'),
)
DEAL_GROUPS = (
    ('Adjusted EBITDA','adjusted_ebitda','Adjusted EBITDA'),
    ('Asking price','asking_price','Asking price'),
    ('Downside case','downside','Downside case'),
)
FIELDS = {key:MEASURES[key] for _,key,_ in GROUPS}
FIELDS.update(adjusted_ebitda=('Seller-adjusted EBITDA','€k','high'),
              asking_price=('Asking enterprise value','€k','high'),
              downside=('Downside MOIC','×','low'))
CHECKS = {key: check for _, key, check in GROUPS}
SHORT_LABELS = {'productivity':'Year 5 revenue / employee (€k)',
                'cash_flow':'Year 5 seller cash flow (€k)'}
LEGEND = (
    ('Red', 'The plan crosses the more extreme peer threshold. Ask what evidence supports it.'),
    ('Amber', 'The plan crosses the first peer threshold. Give this assumption a closer look.'),
    ('No warning', 'The plan did not cross a peer threshold. This does not establish that it is realistic.'),
    ('Reference only', 'The peer figures provide context. The group’s scope, accounting basis or period limits comparability.'),
    ('Review', 'Check the company’s history or the consistency of the plan. There is no formal peer warning.'),
    ('Cannot check', 'The tool lacks a reliable input or comparison. Data gaps lists items excluded from scoring.'),
)
RATING = ['1','2','3','4','5','N/A']
WHY = {
    'growth': 'Faster growth requires enough demand and production capacity.',
    'margin': 'Higher margins increase projected earnings and valuation.',
    'staff': 'The check asks whether a lower staff cost share makes planned margins look more attainable.',
    'productivity': 'Higher sales per employee may require hiring, automation or higher prices.',
    'capex': 'Growth with lower investment relies on spare capacity or past investment.',
    'nwc': 'Growth can tie up cash in inventory and customer receivables.',
    'cash_flow': 'The cash flow reconciliation tests how much cash the business is expected to generate.',
}
ASSESSMENT_GUIDE = {
    'Investor BEFORE':'Your independent range and concern rating. Locked after the first submission.',
    'Tool findings':'Compares the seller’s original workbook figures with available history and peer benchmarks.',
    'Investor AFTER':'Your revised range and concern rating. Saved separately.',
}


def store(research=True):
    variable, default = ('IC_EVALUATION_DB','outputs/evaluations.sqlite3') if research else (
        'IC_INVESTOR_DB','outputs/investor-assessments.sqlite3')
    path = Path(os.environ.get(variable, default))
    path.parent.mkdir(parents=True, exist_ok=True)
    return EvaluationStore(path)


def display(value, unit=''):
    if value is None:
        return 'Unavailable'
    return f'{value:,.2f}{unit}' if unit in ('%','×') else f'{value:,.2f} {unit}'.strip()


def answer(submission, key):
    if key not in submission['ratings']:
        return 'Not collected'
    rating = submission['ratings'][key]
    bounds = submission.get('ranges',{}).get(key)
    return f'{display(bounds[0],FIELDS[key][1])} – {display(bounds[1],FIELDS[key][1])} / {rating or "N/A"}' if bounds else f'Rating {rating or "N/A"}'


def comparison_rows(case, before, review, after=None):
    _, planned = financial_metrics(case)
    metrics = {r['Assumption']:r for r in (review or {}).get('metrics',[])}
    checks = {r['Check'].split(' · ',1)[-1]:r for r in (review or {}).get('checks',[])}
    rows = []
    for _,key,_ in GROUPS:
        label,unit,tail = FIELDS[key]
        value = planned[key]
        if key == 'cash_flow' and value is not None and not pd.notna(case.plan.iloc[-1].get('Seller FCFF')):
            shown_label = 'Year 5 seller simple FCF (€k)'
        else:
            shown_label = SHORT_LABELS.get(key,f'{label} ({unit})')
        entry = {'Financial assumption':shown_label,'Seller plan':display(value,unit)}
        if before:
            entry['Investor BEFORE'] = answer(before,key)
            check = checks.get(CHECKS[key],{})
            diagnostics = [r for r in review['peers'] if r['Key']==key]
            peers = [r for r in diagnostics if (r.get('Valid peers') or 0) >= 30]
            peer = next((r for r in peers if r['Status']!='Review'),peers[0] if peers else {})
            cuts = ', '.join(f'{k}: {display(v,unit)}' for k,v in peer.items()
                             if k.startswith('P') and k[1:].isdigit() and v is not None)
            history = metrics.get(FIELDS[key][0],{}).get('History')
            benchmark = 'Own history: '+display(history,unit) if history is not None else ''
            if cuts:
                group = peer.get('Group','')
                if len(group)==4 and group.isdecimal():
                    group = f'{group[:2]}.{group[2:]}'
                if group and group.replace('.','').isdecimal():
                    group = 'NACE '+group
                benchmark = ' · '.join(part for part in (group,peer.get('Benchmark period'),peer.get('Comparison basis'),cuts) if part)
                benchmark += f" · n={peer['Valid peers']}"
                if history is not None:
                    benchmark += ' · History '+display(history,unit)
            if key == 'cash_flow':
                result = check.get('Seller assumption / metric')
                if result is not None:
                    benchmark = 'Independent cash flow (see definition): '+display(result,unit)
            status = peer.get('Status',check.get('Status','Cannot check'))
            if peer and peer['Status']=='Review':
                status = 'Reference only'
            if status == 'No percentile warning':
                status = 'No warning'
            note = peer.get('Reason') or ' '.join(dict.fromkeys(r['Reason'] for r in diagnostics))
            if peer.get('Reference warning') in ('Amber','Red'):
                basis = peer['Comparison basis'].lower()
                note += f" Against the {basis} reference ({peer['Valid peers']} peers), the forecast would be {peer['Reference warning'].lower()}."
            if peer:
                for alternative in diagnostics:
                    if alternative is not peer and alternative.get('Period match')=='Previous five-year window':
                        note += (f" {alternative['Comparison basis']}: {alternative['Available peers']} in the current window "
                                 f"(minimum 30). Older reference: {alternative['Valid peers']} in "
                                 f"{alternative['Benchmark period']} · {alternative['Standard percentiles']}. "
                                 'No formal warning from the older group.')
                    elif not alternative.get('Valid peers') and alternative.get('Available peers') is not None:
                        count = alternative['Available peers']
                        noun = 'peer' if count == 1 else 'peers'
                        note += f" {alternative['Comparison basis']}: {count} {noun} (minimum 30). No warning calculated for this group."

            if key=='cash_flow':
                note = check.get('Explanation','')+' '+note
            if not note.strip():
                note = 'Required workbook inputs are missing.' if value is None else 'Uses company financials.'
            data = review.get('assessment_availability',{}).get(key,{})
            if data.get('Status')=='Unsupported':
                status = 'Cannot check'
                benchmark = 'Own history: '+display(history,unit) if history is not None else ''
                note = ''
            elif data.get('Status')=='Partial':
                status = 'Review' if key=='nwc' and review.get('working_capital_review') else 'Cannot check'
            if data.get('Gap'):
                note = ('Partial check. ' if data['Status']=='Partial' else '') + (
                    note if key=='cash_flow' and data['Status']=='Partial' else data['Gap'])
            if key=='productivity' and pd.isna(case.plan.iloc[-1].get('Employees')):
                note = 'Forecast headcount is missing. ' + note
            if data.get('Scored') is False:
                note += ' Excluded from scoring.'
            entry.update({'Tool benchmark':benchmark or 'Unavailable','Warning':status,
                          'Availability':note.strip(),'Seller question':check.get('Question for the seller','')})
            if peer:
                entry['Numerical signal'] = numerical_signal(metrics.get(label,{}).get('Seller plan'),peer,
                                                             review.get('thresholds',{}),tail,unit)
                indicative = status=='Reference only'
                entry['Comparability'] = 'Indicative only' if indicative else 'Formal match'
                entry['Peer context'] = ' · '.join(filter(None,(
                    peer.get('Industry description'),peer.get('Selected revenue bands'),peer.get('Comparison basis'),
                    peer.get('Benchmark period'),peer.get('Source'))))
                if indicative:
                    entry['Comparability'] += ' · ' + peer['Reason'].removeprefix('Reference only. ')
            if after:
                entry['Investor AFTER'] = answer(after,key)
                entry['Changed'] = ('Yes' if answer(before,key)!=answer(after,key) else '—')
        rows.append((key, entry))
    return rows


def deal_assessment_rows(deal, first, second):
    seller,buyer,price,scenario = (deal[key] for key in ('seller','buyer','price','scenario'))
    assumptions = scenario['assumptions']
    raw_scenario = [f"{display(assumptions[key],'%')} {label}" for key,label in
                    (('Downside revenue growth (%)','growth'),('Downside EBITDA margin (%)','margin'))
                    if assumptions[key] is not None]
    metrics = (
        ('adjusted_ebitda',display(seller['total'],'€k'),seller['reconciles'],
         'Recalculated seller bridge · '+display(seller['calculated'],'€k'),
         seller['gap'] or deal['adjustments_gap']),
        ('asking_price',display(deal['ev'],'€k'),price['multiple'] is not None,
         'Indicative EV / workbook buyer EBITDA · '+display(price['multiple'],'×'),price['gap']),
        ('downside',' · '.join(raw_scenario) or '—',scenario['moic'] is not None,
         (f"MOIC {display(scenario['moic'],'×')} · IRR "
          f"{display(None if scenario['irr'] is None else 100*scenario['irr'],'%')}"),scenario['gap']),
    )
    rows, flags = [], {}
    for key,seller_value,available,result,gap in metrics:
        label,unit,_ = FIELDS[key]
        check = next(title for title,k,_ in DEAL_GROUPS if k==key)
        row = {'Financial assumption':f'{label} ({unit})','Seller plan':seller_value}
        flags[key] = {'Check':check,'Scored':available,'Status':'Available' if available else 'Unsupported','Gap':gap}
        if first:
            row.update({'Investor BEFORE':answer(first,key),'Tool benchmark':result if available else 'Cannot check',
                        'Warning':'Review' if available else 'Cannot check','Availability':gap or '',
                        'Seller question':''})
        if second:
            row['Investor AFTER'] = answer(second,key)
            row['Changed'] = 'Yes' if answer(first,key)!=answer(second,key) else '—'
        rows.append((key,row))
    return rows,flags


def badge(status):
    palettes = {'Red':('#fce7e7','#8c2525'),'Amber':('#fff0d6','#81530a'),
                'Cannot check':('#eef0f3','#455364'),'Reference only':('#e4f0ff','#1e5298'),
                'No warning':('#f1f5f4','#334b48'),'Review':('#f1f5f4','#334b48')}
    bg,fg = palettes.get(status,palettes['Review'])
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


@st.fragment
def assessment_table(case, expert, digest, db, first, review, second, deal=None, *, peer_review=None):
    availability = (review or {}).get('assessment_availability') or assessment_inputs(case)
    rows = [(metric,row) for metric,row in comparison_rows(case,first,review,second)
            if availability[metric]['Scored']]
    deal = deal if deal is not None else deal_results(case)
    deal_rows, deal_flags = deal_assessment_rows(deal,first,second)
    availability = {**availability,**deal_flags}
    rows.extend(deal_rows)
    lookup = dict(rows)
    if second:
        for metric,row in rows:
            row['Revision reason'] = second.get('revision_notes',{}).get(metric,'')
            row['BEFORE range rationale'] = first.get('range_notes',{}).get(metric,'')
            row['AFTER range rationale'] = second.get('range_notes',{}).get(metric,'')
    if peer_review is None:
        peer_review = review
    st.subheader('Investor assessment')
    if first:
        st.caption('BEFORE shows your locked first assessment. Tool findings use the original workbook. '
                   'AFTER is your revision after reviewing the findings.')
    if second:
        st.success('Final assessment saved. The BEFORE and AFTER answers are locked.')
        if peer_review is not review:
            st.caption('Peer panels use the catalog added after this assessment was saved.')
    else:
        st.caption('1 No concern · 2 Minor · 3 Moderate · 4 Serious · 5 Very serious · N/A Unable to assess.')
        if first:
            st.caption('Keep original leaves the rating unchanged. Uncheck Keep first range to enter a new range.')
        else:
            st.caption('Use the unit shown for each assumption. For example, enter 2000 for €2 million in a €k field. '
                       'Your first submit click checks unusual assumptions and possible entry mistakes.')
    stage = 2 if first else 1
    key = f'assessment-{expert}-{digest}-{stage}'
    checks = {r['Check'].split(' · ',1)[-1]:r for r in (review or {}).get('checks',[])}
    # Previously locked submissions may contain retired items. Carry those
    # answers forward without showing them or asking the investor to rate them again.
    ratings = {k:v for k,v in (first or {}).get('ratings',{}).items()
               if k not in lookup or not availability[k]['Scored']}
    ranges = {k:v for k,v in (first or {}).get('ranges',{}).items() if k in ratings}
    errors = []
    cautions = []
    caution_inputs = []
    revision_notes = {}
    range_notes = {}
    missing_controls = []
    initial_scenario = first.get('downside') if first else None
    scenario = second.get('downside') if second else None
    capacity_review = bool(review and any(message.startswith('Review capacity.') for message in review['findings']))
    history, seller = financial_metrics(case)
    history['adjusted_ebitda'] = deal['seller']['reported']
    seller.update(adjusted_ebitda=deal['seller']['total'],asking_price=deal['ev'],
                  downside=deal['scenario']['moic'])
    investor_peers = {}
    if first:
        for peer in sorted(selected_cohorts(peer_review),
                           key=lambda record: record.get('Accounting comparability')!='Formal'):
            investor_peers.setdefault(peer['Key'],peer)

    def metric(metric_key, title, columns, check):
        row = lookup[metric_key]
        label,unit,_ = FIELDS[metric_key]
        with columns[0]:
            st.markdown(f'**{title}**')
            st.caption(row['Financial assumption'])
        with columns[1]:
            st.write(row['Seller plan'])
        if first:
            with columns[2]:
                st.write(row['Investor BEFORE'])
                if rationale := first.get('range_notes',{}).get(metric_key):
                    st.caption(rationale)
            with columns[3]:
                if metric_key!='downside':
                    if row.get('Numerical signal'):
                        st.markdown(f"**Numerical signal** · {row['Numerical signal']}")
                    badge(row['Warning'])
                    if row.get('Comparability'):
                        st.caption('Comparability · '+row['Comparability'])
                        if row['Warning']=='Reference only':
                            st.caption('Use this peer comparison as context when reviewing the seller’s assumption.')
                    st.write(row['Tool benchmark'])
                    if row.get('Peer context'):
                        st.caption(row['Peer context'])
                if metric_key == 'margin' and (explanation := check.get('Explanation','')).startswith('Planned margin change'):
                    st.caption(explanation)
                if metric_key == 'capex' and capacity_review:
                    st.write('Sales grow while CAPEX falls as a share of revenue.')
                if metric_key == 'cash_flow':
                    difference = review['kpis'][-1].get('FCFF difference')
                    if difference is not None:
                        st.caption('Difference versus seller FCFF · '+display(difference,unit))
                if metric_key == 'nwc' and review.get('working_capital_review'):
                    st.write('Sales grow while the plan assumes zero additional trade working capital every year.')
                if metric_key in WHY:
                    st.caption(WHY[metric_key])
                if row['Seller question']:
                    st.caption('Ask the seller · '+row['Seller question'])
        with columns[4] if first else columns[2]:
            if not availability[metric_key]['Scored']:
                st.caption('Assessment unavailable')
                return
            if second:
                st.write(row['Investor AFTER'])
                st.caption('Revised' if row['Changed']=='Yes' else 'Unchanged')
                if rationale := second.get('revision_notes',{}).get(metric_key):
                    st.caption(rationale)
                if rationale := second.get('range_notes',{}).get(metric_key):
                    st.caption(rationale)
                return
            if first and metric_key not in first['ratings']:
                st.caption('This metric was not collected in the original submission.')
                return
            widget = f'{key}-{metric_key}'
            saved = first.get('ranges',{}).get(metric_key) if first else None
            keep_range = bool(saved and st.checkbox('Keep first range',value=True,key=widget+'-keep-range'))
            left,right,concern = st.columns([1,1,1.4],gap='small')
            with left:
                with st.container(key=widget+'-min-field'):
                    lo = st.number_input('Min',value=None,key=widget+'-minimum',format='%.3f',
                                         help=f'Realistic minimum in {unit}',disabled=keep_range)
            with right:
                with st.container(key=widget+'-max-field'):
                    hi = st.number_input('Max',value=None,key=widget+'-maximum',format='%.3f',
                                         help=f'Realistic maximum in {unit}',disabled=keep_range)
            with concern:
                with st.container(key=widget+'-rating-field'):
                    selection = st.selectbox('Concern rating', ['Keep original',*RATING] if first else RATING,
                                             index=0 if first else None,placeholder='1–5 or N/A',key=widget+'-concern')
            if selection is None:
                missing_controls.append(widget+'-rating-field')
                errors.append(f'{label}: choose a concern rating or N/A.')
            ratings[metric_key] = (first['ratings'][metric_key] if selection=='Keep original' else
                                   None if selection in (None,'N/A') else int(selection))
            if keep_range:
                ranges[metric_key] = saved
            elif lo is not None or hi is not None:
                if problem:=range_error(metric_key,lo,hi):
                    if lo is None or hi is not None:
                        missing_controls.append(widget+'-min-field')
                    if hi is None or lo is not None:
                        missing_controls.append(widget+'-max-field')
                    errors.append(f'{label} ({unit}) · {problem}')
                else:
                    ranges[metric_key] = [lo,hi]
            bounds = ranges.get(metric_key)
            if bounds is not None:
                row_cautions = range_warnings(unit,bounds,ratings[metric_key],seller.get(metric_key),
                                              history.get(metric_key),investor_peers.get(metric_key))
                if row_cautions and (first or st.session_state.get(key+'-pending')):
                    st.caption('Check your entry · ' + ' '.join(row_cautions))
                    rationale = st.text_input('What supports this range? (optional)',key=widget+'-rationale',max_chars=500).strip()
                    if rationale:
                        range_notes[metric_key] = rationale
                for caution in row_cautions:
                    caution_inputs.append((metric_key,bounds,ratings[metric_key]))
                    reference = f'Seller {display(seller.get(metric_key),unit)}'
                    if history.get(metric_key) is not None:
                        reference += f' · History {display(history[metric_key],unit)}'
                    cautions.append(f'{label} · Entered {display(bounds[0],unit)} to {display(bounds[1],unit)}. '
                                    f'{reference}. {caution}')
            if first and (bounds!=saved or ratings[metric_key]!=first['ratings'][metric_key]):
                rationale = st.text_input('Reason for revision (optional)',key=widget+'-revision',max_chars=500).strip()
                if rationale:
                    revision_notes[metric_key] = rationale

    headers = ('Financial assumption','Seller’s figure','Investor BEFORE',
               'Tool findings','Investor AFTER') if first else (
               'Financial assumption','Seller’s figure','Investor BEFORE')
    widths = [1.35,1,1.25,2.45,2.35] if first else [1.7,1,2.2]
    st.html(f'<style>[class*="st-key-{key}-row-"]{{border-top:1px solid rgba(120,130,140,.35);padding-top:.75rem;}}</style>')
    form = st.container() if first else st.form(key,border=False)
    with form:
        if rows:
            for column, heading in zip(st.columns(widths,gap='small'),headers):
                column.markdown(f'**{heading}**')
                if first and heading in ASSESSMENT_GUIDE:
                    column.caption(ASSESSMENT_GUIDE[heading])
        else:
            st.info('No assumptions have enough reliable data to score.')
        normalised = None
        for number,(title,metric_key,check_name) in enumerate((*GROUPS,*DEAL_GROUPS),1):
            if metric_key not in lookup:
                continue
            check = checks.get(check_name,{})
            with st.container(key=f'{key}-row-{metric_key}',gap='small'):
                metric(metric_key,f'{number:02d} · {title}',st.columns(widths,gap='small'),check)
                if first and metric_key=='adjusted_ebitda':
                    normalised = adjusted_details(deal,key)
                if first and metric_key=='asking_price':
                    price_details(deal,normalised)
                if metric_key=='downside':
                    st.caption('Check 10 uses growth, margin, exit multiple and invested equity. The other assessment '
                               'ranges inform your judgement. You can apply the AFTER growth and margin minima using Prefill.')
                    if not second:
                        if first:
                            if st.button('Prefill downside assumptions from my AFTER assessment',key=key+'-prefill'):
                                values = downside_prefill(ranges)
                                for index,label in enumerate(FIVE_YEAR_INPUTS):
                                    if label in values:
                                        st.session_state[f'{key}-five-year-input-{index}'] = float(values[label])
                                st.session_state[key+'-prefill-source'] = values
                        scenario = scenario_inputs(case,key,initial_scenario)
                        if first and key+'-prefill-source' in st.session_state:
                            scenario['prefill'] = st.session_state[key+'-prefill-source']
                        gap = scenario['results']['gap'] or ''
                        if gap.startswith('Invalid scenario inputs'):
                            errors.append(gap)
                        scenario_cautions = downside_warnings(scenario,seller,five_year_defaults(case),deal['ev'],
                                                              deal['price']['multiple'])
                        if scenario_cautions:
                            caution_inputs.append(('downside scenario',scenario['inputs']))
                            cautions.extend('Downside case · '+message for message in scenario_cautions)
                            if first or st.session_state.get(key+'-pending'):
                                st.warning('\n\n'.join(scenario_cautions))
                                rationale = st.text_input('What supports this downside scenario? (optional)',
                                                          key=key+'-scenario-rationale',max_chars=500).strip()
                                if rationale:
                                    scenario['rationale'] = rationale
                    if first:
                        if scenario and 'prefill' in scenario:
                            values = scenario['prefill']
                            for label in tuple(FIVE_YEAR_INPUTS)[:2]:
                                if label in values:
                                    status = ' · subsequently edited' if scenario['inputs'][label]!=values[label] else ''
                                    st.caption(f'{label} · AFTER minimum {values[label]:g}%{status}')
                                elif not second:
                                    st.caption(f'Enter {label} manually or provide the corresponding AFTER range.')
                        scenario_mapping()
                        scenario_evidence(peer_review,initial_scenario,scenario)
                        if initial_scenario is None:
                            st.caption('This Stage 1 submission predates the downside inputs.')
                        if initial_scenario or scenario:
                            with st.expander('Before and after downside inputs and returns'):
                                st.dataframe(scenario_snapshot_rows(initial_scenario,scenario),
                                             hide_index=True,width='stretch')
                                for stage_label,saved_scenario in (('BEFORE',initial_scenario),('AFTER',scenario)):
                                    if saved_scenario and saved_scenario.get('rationale'):
                                        st.caption(f"{stage_label} scenario rationale · {saved_scenario['rationale']}")
                        scenario_results(scenario or initial_scenario)
                if first:
                    show_metric_peers(peer_review,metric_key)
        shown_cash = first and supplemental_cash_flow(review,availability['cash_flow'])
        if first and not availability['nwc']['Scored'] and review.get('working_capital_review'):
            st.caption('Working capital review · Sales grow while the plan assumes zero additional trade working capital. '
                       +checks['Trade working capital']['Question for the seller'])
        gaps = [item for key,item in availability.items() if item['Gap']
                and (key!='cash_flow' or not shown_cash) and key!='downside'
                and (key not in deal_flags or not item['Scored'])]
        if gaps:
            st.markdown('**Data gaps**')
            for item in gaps:
                st.caption(f"{item['Check']} · {item['Gap']}")
        if first:
            for title,metric_key,_ in GROUPS:
                if metric_key not in lookup:
                    show_metric_peers(peer_review,metric_key,label=f'View peers · {title}')
        if second:
            return rows
        feedback = None
        if first:
            st.markdown('**Was the tool helpful?** · 1 strongly disagree to 5 strongly agree')
            feedback = []
            for i,label in enumerate(W['feedback']):
                field = f'{key}-feedback-field-{i}'
                with st.container(key=field):
                    value = st.selectbox(label,[1,2,3,4,5],index=None,key=f'{key}-feedback-{i}')
                feedback.append(value)
                if value is None:
                    missing_controls.append(field)
            if None in feedback:
                errors.append('Answer all four usefulness questions.')
        signature = sha256(repr(caution_inputs).encode()).hexdigest()
        confirmed = False
        if cautions and (first or st.session_state.get(key+'-pending')==signature):
            st.warning('Review these estimates before submitting. You can keep an intentional assumption.\n\n'
                       + '\n\n'.join(cautions))
            confirmed = st.checkbox('I verified the units, ranges and concern ratings',key=key+'-confirm-'+signature)
        submit = st.button('Save final assessment',type='primary',key=key+'-save') if first else (
            st.form_submit_button('Confirm independent assessment',type='primary'))
        if submit:
            if errors:
                if missing_controls:
                    selectors = ','.join(
                        f'.st-key-{field} {selector}' for field in missing_controls for selector in
                        ('[data-testid="stSelectbox"] [role="group"]','[data-testid="stNumberInput"] input'))
                    st.html(f'<style>{selectors}{{outline:2px solid #b42318;outline-offset:1px;border-radius:6px;}}</style>')
                st.error(' '.join(errors))
            elif cautions and not confirmed:
                st.session_state[key+'-pending'] = signature
                if not first:
                    st.rerun()
                st.error('Confirm the flagged estimates before saving.')
            else:
                try:
                    snapshot = {**review,'assessment_availability':availability} if first else None
                    db.submit(expert,digest,stage,ratings,feedback,ranges=ranges,review=snapshot,
                              thresholds=review['thresholds'] if review else None,downside=scenario,
                              revision_notes=revision_notes,range_notes=range_notes)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
    return rows
