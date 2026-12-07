"""Single assessment grid with read-only seller and comparison columns."""
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from .assessment_fields import DEAL_GROUPS, FIELDS, GROUPS, answer, display
from .assessment_validation import downside_prefill, downside_warnings, range_error, range_warnings
from .benchmarks import benchmark_severity, numerical_signal
from .deal_review import deal_results
from .deal_ui import (
    scenario_details, scenario_evidence, scenario_headline, scenario_inputs, scenario_snapshot_rows,
)
from .evaluation import EvaluationStore
from .financial_review import FIVE_YEAR_INPUTS, HOLDING_PERIOD, five_year_defaults
from .peer_explorer import primary_peer_record, selected_cohorts
from .text import WORKFLOW as W
from .seller_review_ui import result_legend, seller_findings, show_check_summary, show_check_evidence
from .workbook_review import assessment_inputs, financial_metrics, numeric

CHECKS = {key: check for _, key, check in GROUPS}
SHORT_LABELS = {'productivity':'Year 5 revenue / employee (€k)',
                'cash_flow':'Year 5 seller cash flow (€k)'}
RATING = ['1','2','3','4','5','N/A']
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
            peer = primary_peer_record(peers) or {}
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
            if peer:
                level = benchmark_severity(metrics.get(label,{}).get('Seller plan'),peer,review.get('thresholds',{}),tail)
                basis = 'Formal' if peer.get('Accounting comparability')=='Formal' else 'Indicative'
                status = f'{basis} {level}' if level in ('Red','Amber') else level
            elif key in ('growth','margin','staff'):
                status = 'Cannot check'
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
                indicative = peer.get('Accounting comparability')!='Formal'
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


@st.fragment
def assessment_table(case, expert, digest, db, first, review, second, deal=None, *, peer_review=None):
    availability = (review or {}).get('assessment_availability') or assessment_inputs(case)
    rows = comparison_rows(case,first,review,second)
    deal = deal if deal is not None else deal_results(case)
    deal_rows, deal_flags = deal_assessment_rows(deal,first,second)
    availability = {**availability,**deal_flags}
    rows.extend(deal_rows)
    lookup = dict(rows)
    if peer_review is None:
        peer_review = review
    st.subheader('Investor assessment')
    inline_findings = {}
    if first:
        inline_findings = {metric:evidence for metric,*evidence in seller_findings(peer_review,deal,first,second)}
        st.caption('Review the finding in each row, then keep your first answer or revise it.')
        result_legend()
    if second:
        st.success('Final assessment saved. The BEFORE and AFTER answers are locked.')
    else:
        st.caption('1 No concern · 2 Minor · 3 Moderate · 4 Serious · 5 Very serious · N/A Unable to assess.')
        if not first:
            st.caption('Ranges are optional. Use the units beside each check. For example, 2000 in a €k field means €2 million.')
    stage = 2 if first else 1
    key = f'assessment-{expert}-{digest}-{stage}'
    # Previously locked submissions may contain retired items. Carry those
    # answers forward without showing them or asking the investor to rate them again.
    ratings = {k:v for k,v in (first or {}).get('ratings',{}).items()
               if k not in lookup or not availability[k]['Scored']}
    ranges = {k:v for k,v in (first or {}).get('ranges',{}).items() if k in ratings}
    errors = []
    missing_controls = []
    after_draft = db.load_after_ranges(expert,digest) if first and not second else {}
    initial_scenario = first.get('downside') if first else None
    scenario = second.get('downside') if second else None
    history, seller = financial_metrics(case)
    history['cash_flow'] = numeric(case.actuals.iloc[-1].get('Seller FCFF'))
    seller.update(adjusted_ebitda=deal['seller']['total'],asking_price=deal['ev'],
                  downside=deal['scenario']['moic'])
    investor_peers = {}
    if first:
        for peer in sorted(selected_cohorts(peer_review),
                           key=lambda record: record.get('Accounting comparability')!='Formal'):
            investor_peers.setdefault(peer['Key'],peer)

    def show_range_warning(metric_key,bounds,rating):
        if not first or bounds is None:
            return
        _,unit,tail = FIELDS[metric_key]
        warnings = range_warnings(unit,bounds,rating,seller.get(metric_key),history.get(metric_key),
                                  investor_peers.get(metric_key),seller_risk=tail)
        if warnings:
            st.warning('Investor input · '+' '.join(warnings))

    def assumption_inputs(metric_key):
        if not availability[metric_key]['Scored']:
            if metric_key!='downside':
                st.caption('Assessment unavailable')
            return
        row = lookup[metric_key]
        label,unit,_ = FIELDS[metric_key]
        if second:
            st.write(row['Investor AFTER'])
            st.caption('Revised' if row['Changed']=='Yes' else 'Unchanged')
            show_range_warning(metric_key,second.get('ranges',{}).get(metric_key),second['ratings'].get(metric_key))
            return
        if first and metric_key not in first['ratings']:
            st.caption('This metric was not collected in the original submission.')
            return

        widget = f'{key}-{metric_key}'
        saved = first.get('ranges',{}).get(metric_key) if first else None
        draft = after_draft.get(metric_key)
        if first:
            choice = st.radio(f'Answer for {label}',('Keep first answer','Revise answer'),
                              index=int(draft is not None and draft!=saved),
                              horizontal=True,key=widget+'-choice',label_visibility='collapsed')
            if choice=='Keep first answer':
                ratings[metric_key] = first['ratings'][metric_key]
                if saved is not None:
                    ranges[metric_key] = saved
                show_range_warning(metric_key,saved,ratings[metric_key])
                return
        editable_range = draft if draft is not None else saved
        left,right,concern = st.columns([1,1,1.4],gap='small')
        with left, st.container(key=widget+'-min-field'):
            lo = st.number_input('Min',value=float(editable_range[0]) if editable_range else None,key=widget+'-minimum',format='%.3f',
                                 help=f'Realistic minimum in {unit}')
        with right, st.container(key=widget+'-max-field'):
            hi = st.number_input('Max',value=float(editable_range[1]) if editable_range else None,key=widget+'-maximum',format='%.3f',
                                 help=f'Realistic maximum in {unit}')
        with concern, st.container(key=widget+'-rating-field'):
            selection = st.selectbox('Concern rating', ['Keep original',*RATING] if first else RATING,
                                     index=0 if first else None,placeholder='1–5 or N/A',key=widget+'-concern')
        if selection is None:
            missing_controls.append(widget+'-rating-field')
            errors.append(f'{label}: choose a concern rating or N/A.')
        ratings[metric_key] = (first['ratings'][metric_key] if selection=='Keep original' else
                               None if selection in (None,'N/A') else int(selection))
        if lo is None and hi is None:
            return
        if problem:=range_error(metric_key,lo,hi):
            if lo is None or hi is not None:
                missing_controls.append(widget+'-min-field')
            if hi is None or lo is not None:
                missing_controls.append(widget+'-max-field')
            errors.append(f'{label} ({unit}) · {problem}')
            return
        ranges[metric_key] = [lo,hi]
        show_range_warning(metric_key,ranges[metric_key],ratings[metric_key])

    def scenario_assumptions(snapshot):
        if snapshot is None:
            st.caption('Scenario not provided.')
            return
        labels = ('Growth','EBITDA margin','Exit multiple','Invested equity')
        for label,field,unit in zip(labels,FIVE_YEAR_INPUTS,('%','%','×','€m')):
            st.caption(f"{label} · {display(snapshot['inputs'].get(field),unit)}")
        years = snapshot['results']['assumptions'].get(HOLDING_PERIOD)
        st.caption(f"Hold · {f'{years:g} years' if years is not None else 'Not provided'}")

    def scenario_controls():
        nonlocal after_draft
        if second:
            scenario_assumptions(scenario)
            return scenario
        if first and initial_scenario:
            choice = st.radio('Downside assumptions',('Keep first scenario','Revise scenario'),
                              horizontal=True,key=key+'-scenario-choice')
            if choice=='Keep first scenario':
                return {field:value for field,value in initial_scenario.items() if field!='rationale'}
        if first:
            operating = {metric:bounds for metric,bounds in ranges.items() if metric in ('growth','margin')}
            if st.button('Save AFTER ranges for this scenario',disabled=not operating or bool(errors),key=key+'-save-ranges'):
                try:
                    db.save_after_ranges(expert,digest,operating)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    after_draft = operating
            values = downside_prefill(after_draft)
            if st.button('Prefill from saved AFTER ranges',disabled=not values,key=key+'-prefill'):
                for index,label in enumerate(FIVE_YEAR_INPUTS):
                    if label in values:
                        st.session_state[f'{key}-five-year-input-{index}'] = float(values[label])
                st.session_state[key+'-prefill-source'] = values
            if values:
                st.caption('Saved minima · '+' · '.join(f'{label} {value:g}%' for label,value in values.items()))
        edited = scenario_inputs(case,key,initial_scenario)
        if first and key+'-prefill-source' in st.session_state:
            prefilled = st.session_state[key+'-prefill-source']
            if prefilled:
                edited['prefill'] = prefilled
                st.caption('Imported AFTER minima · '+' · '.join(f'{label} {value:g}%' for label,value in prefilled.items()))
            else:
                st.caption('Enter an AFTER growth or margin range to use its minimum.')
        gap = edited['results']['gap'] or ''
        if gap.startswith('Invalid scenario inputs'):
            errors.append(gap)
        elif not first and gap.startswith('Missing scenario inputs'):
            st.caption(gap)
        return edited

    def show_scenario_warnings(snapshot):
        if snapshot is None:
            return
        warnings = downside_warnings(snapshot,seller,five_year_defaults(case),deal['ev'],deal['price']['multiple'])
        for field,metric in zip(FIVE_YEAR_INPUTS,('growth','margin')):
            value = snapshot['inputs'].get(field)
            if value is not None:
                peer_notes = range_warnings('%',(value,value),None,None,None,investor_peers.get(metric))
                warnings.extend(f'{field} · {note}' for note in peer_notes)
        if warnings:
            st.warning('Downside inputs · '+' '.join(warnings))

    def metric(metric_key, title, columns, normalised):
        nonlocal scenario
        row = lookup[metric_key]
        label,is_downside = row['Financial assumption'],metric_key=='downside'
        with columns[0]:
            st.markdown(f'**{title}**')
            st.caption('Downside scenario' if is_downside else label)
        with columns[1]:
            if is_downside:
                for name,metric in (('Seller growth','growth'),('Seller EBITDA margin','margin')):
                    st.caption(f'{name} · {display(seller[metric],"%")}')
                ev = seller['asking_price']
                st.caption('Asking EV · '+display(ev/1000 if ev is not None else None,'€m'))
            else:
                st.write(inline_findings[metric_key][0]['Seller assumption'] if first else row['Seller plan'])
        if first:
            with columns[2]:
                if is_downside:
                    scenario_assumptions(initial_scenario)
                else:
                    st.write(row['Investor BEFORE'])
            with columns[3]:
                show_check_summary(metric_key,inline_findings[metric_key],deal=deal,normalised=normalised)
        with columns[4] if first else columns[2]:
            assumption_inputs(metric_key)
            if is_downside:
                scenario = scenario_controls()
                if first:
                    show_scenario_warnings(scenario)
        if first and is_downside:
            with columns[3]:
                scenario_headline(scenario)

    headers = ('Financial assumption','Seller’s figure','Investor BEFORE','Tool finding','Investor AFTER') if first else (
               'Financial assumption','Seller’s figure','Investor BEFORE')
    widths = [1.35,1.25,1.2,2.7,2.3] if first else [1.7,1,2.2]
    st.html(f'<style>[class*="st-key-{key}-row-"]{{border-top:1px solid rgba(120,130,140,.35);padding-top:.75rem;}}</style>')
    form = st.container() if first else st.form(key,border=False)
    with form:
        for column, heading in zip(st.columns(widths,gap='small'),headers):
            column.markdown(f'**{heading}**')
        ebitda_review = {}
        for number,(title,metric_key,_) in enumerate((*GROUPS,*DEAL_GROUPS),1):
            with st.container(key=f'{key}-row-{metric_key}',gap='small'):
                normalised = ebitda_review.get('buyer',{}).get('ebitda')
                metric(metric_key,f'{number:02d} · {title}',st.columns(widths,gap='small'),normalised)
                if first:
                    ebitda_review = show_check_evidence(peer_review,deal,metric_key,inline_findings[metric_key],
                                                        key,ebitda_review,(second or {}).get('ebitda_review'))
                    if metric_key=='downside':
                        with st.expander('Downside assumptions and benchmarks'):
                            scenario_evidence(peer_review,first,second)
                            if initial_scenario or scenario:
                                st.dataframe(scenario_snapshot_rows(initial_scenario,(second or {}).get('downside'),
                                                                         show_status=True,after_submitted=second is not None),
                                             hide_index=True,width='stretch')
                        scenario_details(case,scenario)
        gaps = [item for key,item in availability.items() if item['Gap']
                and (key!='cash_flow' or not first) and key!='downside'
                and (key not in deal_flags or not item['Scored'])]
        if gaps:
            st.markdown('**Data gaps**')
            for item in gaps:
                st.caption(f"{item['Check']} · {item['Gap']}")
        if second:
            with st.expander('Saved feedback'):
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
            else:
                try:
                    snapshot = {**review,'assessment_availability':availability} if first else None
                    db.submit(expert,digest,stage,ratings,feedback,ranges=ranges,review=snapshot,
                              thresholds=review['thresholds'] if review else None,downside=scenario,
                              ebitda_review=ebitda_review if first else None)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
    return rows
