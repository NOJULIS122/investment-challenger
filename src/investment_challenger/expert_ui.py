"""Single assessment grid with read-only seller and comparison columns."""
import os
from hashlib import sha256
from pathlib import Path

import pandas as pd
import streamlit as st

from .assessment_validation import downside_prefill, downside_warnings, range_attention, range_error
from .benchmarks import numerical_signal
from .deal_review import deal_results
from .deal_ui import (
    adjusted_details, price_details, scenario_evidence, scenario_inputs, scenario_mapping,
    scenario_results, scenario_snapshot_rows,
)
from .evaluation import EvaluationStore
from .financial_review import FIVE_YEAR_INPUTS, five_year_defaults
from .peer_explorer import selected_cohorts, show_metric_peers
from .review_presentation import attention_queue, benchmark_scale, review_overview, status_badge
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
    ('Review', 'Company history, financial consistency or supporting evidence warrants a closer look without a formal peer warning.'),
    ('Cannot check', 'Insufficient reliable data to assess this assumption.'),
)
RATING = ['1','2','3','4','5','N/A']
INVESTIGATE = {
    'growth': 'Faster growth requires enough demand and production capacity.',
    'margin': 'Higher margins increase projected earnings and valuation.',
    'staff': 'The check asks whether a lower staff cost share makes planned margins look more attainable.',
    'productivity': 'Higher sales per employee may require hiring, automation or higher prices.',
    'capex': 'Growth with lower investment relies on spare capacity or past investment.',
    'nwc': 'Growth can tie up cash in inventory and customer receivables.',
    'cash_flow': 'Reconcile seller cash flow with the recalculation and verify which working-capital definition was used.',
    'adjusted_ebitda': 'Ask for evidence that add-backs are exceptional and that recurring costs are included.',
    'asking_price': 'Check normalised EBITDA and the scope and date of any comparable transaction.',
    'downside': 'Check how sponsor equity, entry financing and exit debt explain the returns.',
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


def result_legend():
    with st.expander('How to interpret tool findings'):
        for status, explanation in LEGEND:
            tag, text = st.columns([1,4],gap='small')
            with tag:
                status_badge(status)
            text.caption(explanation)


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
    with st.expander('Year 5 cash-flow figures'):
        st.dataframe(figures,hide_index=True,width='stretch',
                     column_config={'Year 5 (€k)':st.column_config.NumberColumn(format='%.2f')})
        reported, rebuilt = final.get('Seller simple FCF'),final.get('Recalculated simple FCF')
        if reported is not None and rebuilt is not None:
            st.caption('Recalculated simple FCF less seller simple FCF · '+display(rebuilt-reported,'€k'))
        if not availability['Scored']:
            st.caption(availability['Gap'])
    return True


def scenario_summary(snapshot):
    if not snapshot:
        return '—'
    growth,margin = (snapshot['inputs'].get(label) for label in tuple(FIVE_YEAR_INPUTS)[:2])
    return f'{display(growth,"%")} growth / {display(margin,"%")} margin'


@st.fragment
def assessment_table(case, expert, digest, db, first, review, second, deal=None, *, peer_review=None, evidence=None):
    if peer_review is None:
        peer_review = review
    availability = (review or {}).get('assessment_availability') or assessment_inputs(case)
    deal = deal if deal is not None else deal_results(case)
    deal_rows, deal_flags = deal_assessment_rows(deal,first,second)
    availability = {**availability,**deal_flags}
    rows = comparison_rows(case,first,review,second)+deal_rows
    lookup = dict(rows)
    stage = 2 if first else 1
    key = f'assessment-{expert}-{digest}-{stage}'
    initial_scenario = (first or {}).get('downside')
    scenario = (second or {}).get('downside')
    saved_draft = db.load_after_ranges(expert,digest) if first and not second else None
    ratings = {k:v for k,v in (first or {}).get('ratings',{}).items()
               if k not in availability or not availability[k]['Scored']}
    ranges = {k:v for k,v in (first or {}).get('ranges',{}).items() if k in ratings}
    errors, missing_controls = [], []
    range_notes, revision_notes, attention = {}, {}, {}
    history, seller = financial_metrics(case)
    history['adjusted_ebitda'] = deal['seller']['reported']
    seller.update(adjusted_ebitda=deal['seller']['total'],asking_price=deal['ev'],downside=deal['scenario']['moic'])
    investor_peers = {}
    if first:
        for peer in sorted(selected_cohorts(peer_review),
                           key=lambda record: record.get('Accounting comparability')!='Formal'):
            investor_peers.setdefault(peer['Key'],peer)
    groups = (*GROUPS,*DEAL_GROUPS)
    titles = {metric:f'{i:02d} · {title}' for i,(title,metric,_) in enumerate(groups,1)}
    checks = {r['Check'].split(' · ',1)[-1]:r for r in (review or {}).get('checks',[])}
    if first:
        overview = st.container()
        comparison_header = st.container()
        with comparison_header:
            st.subheader('Investor assessment comparison')
            st.caption('BEFORE is locked. Tool findings evaluate the seller’s workbook. Input attention reviews your own range.')
            if second:
                st.success('Final assessment saved. The BEFORE and AFTER answers are locked.')
                if peer_review is not review:
                    st.caption('Peer panels use the catalog added after this assessment was saved.')
        queue = st.container()
    else:
        st.subheader('Independent investor assessment')
        st.caption('Enter your ranges in the displayed units. Ratings run from 1 (no concern) to 5 (very serious), or N/A.')

    def assess(metric, bounds, rating):
        return range_attention(FIELDS[metric][1],bounds,rating,seller.get(metric),history.get(metric),
                               investor_peers.get(metric))

    def show_attention(result, stage_label=''):
        if result['level']=='Normal':
            return
        if stage_label:
            st.caption(stage_label)
        status_badge(result['level'],attention=True)
        st.caption(result['message'])
        if result['confirm_rating']:
            st.caption('Confirm your rating of 1 (no concern) given the gap from the seller’s figure.')

    def investor_fields(metric):
        widget = f'{key}-{metric}'
        original = (first or {}).get('ranges',{}).get(metric)
        draft = (saved_draft or {}).get(metric)
        keep_default = saved_draft is None or original==draft
        keep_range = bool(original and st.checkbox('Keep first range',value=keep_default,key=widget+'-keep-range'))
        min_col,max_col,concern = st.columns([1,1,1.4],gap='small')
        label,unit,_ = FIELDS[metric]
        values = []
        for column,field,label_text,index in ((min_col,'minimum','Min',0),(max_col,'maximum','Max',1)):
            with column, st.container(key=f'{widget}-{label_text.lower()}-field'):
                values.append(st.number_input(f'{label_text} ({unit})',value=draft[index] if draft else None,
                                              key=f'{widget}-{field}',format='%.3f',disabled=keep_range))
        with concern, st.container(key=widget+'-rating-field'):
            selection = st.selectbox('Concern rating',['Keep original',*RATING] if first else RATING,
                                     index=0 if first else None,placeholder='1–5 or N/A',key=widget+'-concern')
        if selection is None:
            missing_controls.append(widget+'-rating-field')
            errors.append(f'{label} requires a concern rating or N/A.')
        rating = (first['ratings'][metric] if selection=='Keep original' else
                  None if selection in (None,'N/A') else int(selection))
        ratings[metric] = rating
        bounds = original if keep_range else None
        if not keep_range and any(value is not None for value in values):
            if problem:=range_error(metric,*values):
                for i,field in enumerate(('min','max')):
                    if values[i] is None or values[1-i] is not None:
                        missing_controls.append(f'{widget}-{field}-field')
                errors.append(f'{label} ({unit}) · {problem}')
            else:
                bounds = values
        if bounds is not None:
            ranges[metric] = bounds
        return widget,bounds,rating

    def reason_input(widget):
        return st.text_input('What supports this range? (optional)',key=widget+'-rationale',max_chars=500).strip()

    def seller_finding(metric, row):
        status_badge(row['Warning'])
        if row.get('Numerical signal'):
            st.caption('Numerical signal · '+row['Numerical signal'])
        if row.get('Comparability'):
            st.caption('Comparability · '+row['Comparability'])
        question = row.get('Seller question') or INVESTIGATE.get(metric)
        if question and (availability[metric]['Scored'] or row['Warning']=='Review'):
            st.caption(question)
        if metric=='staff':
            st.caption('The seller benchmark tests unusually low staff costs. High staff costs can put pressure on margins.')
        if metric=='nwc' and seller.get(metric) is not None and history.get(metric) is not None and seller[metric]>history[metric]:
            st.caption('A higher working-capital share can tie up cash. Check how it will be funded.')
        if metric=='nwc' and review.get('working_capital_review'):
            st.caption('The plan shows growing sales and assumes zero additional trade working capital.')
        if metric=='capex' and any(message.startswith('Review capacity.') for message in review['findings']):
            st.caption('Sales grow while CAPEX falls as a share of revenue.')

    def metric_details(metric, row):
        before_bounds = first.get('ranges',{}).get(metric) if first else None
        before_rating = first['ratings'].get(metric) if first else None
        supported = availability[metric]['Scored']
        editable = supported and not second and (not first or metric in first['ratings'])
        unit = FIELDS[metric][1]
        if first:
            seller_col,before_col,finding_col = st.columns([1,1.2,2.2],gap='medium')
            seller_col.markdown('**Seller assumption**')
            seller_col.write(row['Seller plan'])
            before_col.markdown('**Investor BEFORE**')
            before_col.write(row['Investor BEFORE'])
            if rationale := first.get('range_notes',{}).get(metric):
                before_col.caption(rationale)
            with finding_col:
                st.markdown('**Tool finding**')
                seller_finding(metric,row)
        else:
            st.caption(f"{row['Financial assumption']} · Seller {row['Seller plan']}")
        after_bounds = (second or {}).get('ranges',{}).get(metric)
        after_rating = (second or {}).get('ratings',{}).get(metric)
        widget = f'{key}-{metric}'
        if editable:
            if first:
                st.markdown('**Investor AFTER**')
            widget,bounds,rating = investor_fields(metric)
            if first:
                after_bounds,after_rating = bounds,rating
            else:
                before_bounds,before_rating = bounds,rating
        elif first:
            if not supported:
                st.caption('Excluded from scoring · '+(availability[metric].get('Gap') or 'Required inputs unavailable.'))
            elif second:
                st.markdown(f"**Investor AFTER** · {row['Investor AFTER']} · "
                            + ('Revised' if row['Changed']=='Yes' else 'Unchanged'))
                if note:=second.get('revision_notes',{}).get(metric):
                    st.caption(note)
            elif metric not in first['ratings']:
                st.caption('This metric was not collected in the original submission.')
        before_attention = assess(metric,before_bounds,before_rating)
        after_attention = assess(metric,after_bounds,after_rating)
        if first and supported:
            if before_attention!=after_attention:
                show_attention(before_attention,'Investor BEFORE input')
            if after_attention['level']!='Normal':
                show_attention(after_attention,'Investor AFTER input' if before_attention!=after_attention else 'Investor range')
                if editable:
                    if note:=reason_input(widget):
                        range_notes[metric] = note
                elif second and (note:=second.get('range_notes',{}).get(metric)):
                    st.caption(note)
            if editable and (before_bounds!=after_bounds or before_rating!=after_rating):
                if note:=st.text_input('Reason for revision (optional)',key=widget+'-revision',max_chars=500).strip():
                    revision_notes[metric] = note
        elif not first and st.session_state.get(key+'-pending'):
            show_attention(before_attention)
            if before_attention['level']!='Normal' and (note:=reason_input(widget)):
                range_notes[metric] = note
        if supported:
            attention[metric] = (before_attention,after_attention,before_bounds,after_bounds)
        if first and metric not in ('downside','adjusted_ebitda','asking_price'):
            benchmark_scale(metric,unit,seller.get(metric),history.get(metric),investor_peers.get(metric),
                            before_bounds,after_bounds)
        if first and metric!='downside':
            with st.expander('Supporting financial evidence'):
                if row.get('Tool benchmark') not in ('Unavailable','Cannot check'):
                    st.write(row['Tool benchmark'])
                if row.get('Peer context'):
                    st.caption(row['Peer context'])
                check = checks.get(CHECKS.get(metric),{})
                if check.get('Explanation'):
                    st.caption(check['Explanation'])
                if row.get('Availability') and supported:
                    st.caption(row['Availability'])
                if metric=='cash_flow':
                    supplemental_cash_flow(review,availability[metric])
            show_metric_peers(peer_review,metric,label='View peer companies')

    form = st.container() if first else st.form(key,border=False)
    with form:
        for _,metric,_ in groups[:-1]:
            if first:
                with st.expander(titles[metric]):
                    metric_details(metric,lookup[metric])
            elif availability[metric]['Scored'] or metric in deal_flags:
                st.markdown(f'**{titles[metric]}**')
                metric_details(metric,lookup[metric])
        if first:
            with st.expander('EBITDA adjustments and valuation evidence'):
                normalised = adjusted_details(deal,key)
                price_details(deal,normalised)
        if first:
            st.subheader('Downside investment case')
        else:
            st.markdown(f"**{titles['downside']}**")
        metric_details('downside',lookup['downside'])
        if not second:
            if first:
                valid_inputs = {k:v for k,v in ranges.items() if k in ('growth','margin')}
                save_col,prefill_col = st.columns([1,1.4],gap='small')
                if save_col.button('Save AFTER ranges for this scenario',disabled=bool(errors) or not valid_inputs,
                                   key=key+'-save-ranges'):
                    try:
                        db.save_after_ranges(expert,digest,ranges)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        saved_draft = ranges.copy()
                saved_values = downside_prefill(saved_draft or {})
                if prefill_col.button('Prefill from saved AFTER assessment',disabled=not saved_values,key=key+'-prefill'):
                    for index,label in enumerate(FIVE_YEAR_INPUTS):
                        if label in saved_values:
                            st.session_state[f'{key}-five-year-input-{index}'] = float(saved_values[label])
                    st.session_state[key+'-prefill-source'] = saved_values
                if saved_values:
                    st.caption('Saved AFTER minima · '+' · '.join(f'{label} {value:g}%' for label,value in saved_values.items()))
                else:
                    st.caption('Save an AFTER growth or margin range to copy its minimum into the scenario.')
            prefill = st.session_state.get(key+'-prefill-source')
            scenario = scenario_inputs(case,key,initial_scenario,prefill)
            scenario_cautions = []
            if scenario:
                if prefill:
                    scenario['prefill'] = prefill
                gap = scenario['results']['gap'] or ''
                if gap.startswith('Invalid scenario inputs'):
                    errors.append(gap)
                scenario_cautions = downside_warnings(scenario,seller,five_year_defaults(case),deal['ev'],
                                                      deal['price']['multiple'])
                if scenario_cautions and (first or st.session_state.get(key+'-pending')):
                    if note:=st.text_input('What supports this downside scenario? (optional)',
                                          key=key+'-scenario-rationale',max_chars=500).strip():
                        scenario['rationale'] = note
        else:
            scenario_cautions = downside_warnings(scenario,seller,five_year_defaults(case),deal['ev'],
                                                  deal['price']['multiple']) if scenario else []
        if scenario_cautions and (first or st.session_state.get(key+'-pending')):
            status_badge('Attention',attention=True)
            st.caption(' '.join(scenario_cautions))
        if first:
            if scenario and scenario.get('prefill'):
                st.caption('Imported AFTER minima · '+' · '.join(
                    f"{label} {value:g}%"+(' (edited)' if scenario['inputs'].get(label)!=value else '')
                    for label,value in scenario['prefill'].items()))
            if scenario and scenario.get('source'):
                st.caption(scenario['source'])
            scenario_results(scenario,saved=bool(second))
            with st.expander('Downside assumptions and supporting evidence'):
                if initial_scenario or scenario:
                    st.dataframe(scenario_snapshot_rows(initial_scenario,scenario),hide_index=True,width='stretch')
                    for stage_label,saved_scenario in (('BEFORE',initial_scenario),('AFTER',scenario)):
                        if saved_scenario and saved_scenario.get('rationale'):
                            st.caption(f"{stage_label} scenario rationale · {saved_scenario['rationale']}")
                scenario_evidence(peer_review,initial_scenario,scenario)
                scenario_mapping()
            show_metric_peers(peer_review,'downside',label='View peer companies')
        gaps = [item for item in availability.values() if item.get('Gap') and not item['Scored']]
        if gaps:
            with st.expander('Data gaps'):
                st.markdown('**Data gaps**')
                for item in gaps:
                    st.caption(f"{item['Check']} · {item['Gap']}")
        flagged = {metric:after if first else before for metric,(before,after,*_) in attention.items()
                   if (after if first else before)['level']!='Normal'}
        if first:
            with overview:
                summary = []
                for metric,row in rows:
                    entry = attention.get(metric)
                    before,after,_,bounds = entry if entry else ({'level':'—'},{'level':'—'},None,None)
                    levels = ('Normal','Attention','High attention','Possible input error')
                    overall = max((before['level'],after['level']),key=lambda level: levels.index(level)
                                  if level in levels else -1)
                    if metric=='downside' and scenario_cautions and overall in ('—','Normal'):
                        overall = 'Attention'
                    if second:
                        revised = row['Investor AFTER'] if row['Changed']=='Yes' else 'Unchanged'
                    elif metric in ratings and metric in first['ratings']:
                        revised = (answer({'ratings':ratings,'ranges':ranges},metric)
                                   if bounds!=first.get('ranges',{}).get(metric) or ratings[metric]!=first['ratings'][metric]
                                   else 'Unchanged')
                    else:
                        revised = '—'
                    before_label, finding = row['Investor BEFORE'], row['Warning']
                    if metric=='downside':
                        before_label = scenario_summary(initial_scenario)
                        revised = ('Unchanged' if scenario and initial_scenario
                                   and scenario['inputs']==initial_scenario['inputs']
                                   and scenario.get('financing')==initial_scenario.get('financing')
                                   else scenario_summary(scenario))
                        if scenario and scenario['results'].get('moic') is not None:
                            finding = 'Review'
                    summary.append({'Check':titles[metric],'Seller assumption':row['Seller plan'],
                                    'Investor BEFORE':before_label,'Tool finding':finding,
                                    'Input attention':overall,'Investor AFTER':revised})
                    row['Investor input attention'] = overall
                    if second:
                        row['Revision reason'] = second.get('revision_notes',{}).get(metric,'')
                        row['BEFORE range rationale'] = first.get('range_notes',{}).get(metric,'')
                        row['AFTER range rationale'] = second.get('range_notes',{}).get(metric,'')
                review_overview(summary)
                result_legend()
            with queue:
                attention_queue([(item['Check'],item['Input attention']) for item in summary
                                 if item['Input attention'] not in ('—','Normal')])
            if evidence:
                evidence(review)
        if second:
            with st.expander('Final feedback'):
                for label,rating in zip(W['feedback'],second['feedback']):
                    st.caption(f'{rating}/5 · {label}')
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
        confirmation = [(metric,ranges[metric],ratings[metric]) for metric in flagged]
        if scenario_cautions:
            confirmation.append(('downside',scenario['inputs'],scenario.get('financing')))
        signature = sha256(repr(confirmation).encode()).hexdigest()
        confirmed = False
        if confirmation and (first or st.session_state.get(key+'-pending')==signature):
            confirmed = st.checkbox('I verified the units, ranges and concern ratings',key=key+'-confirm-'+signature)
        submit = st.button('Save final assessment',type='primary',key=key+'-save') if first else (
            st.form_submit_button('Confirm independent assessment',type='primary'))
        if submit:
            if errors:
                if missing_controls:
                    selectors = ','.join(f'.st-key-{field} {selector}' for field in missing_controls for selector in
                        ('[data-testid="stSelectbox"] [role="group"]','[data-testid="stNumberInput"] input'))
                    st.html(f'<style>{selectors}{{outline:2px solid #b42318;outline-offset:1px;border-radius:6px;}}</style>')
                st.error(' '.join(errors))
            elif confirmation and not confirmed:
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
