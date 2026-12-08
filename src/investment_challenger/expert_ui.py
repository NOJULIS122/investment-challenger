"""Single assessment grid with read-only seller and comparison columns."""
import os
from hashlib import sha256
from pathlib import Path

import pandas as pd
import streamlit as st

from .assessment_fields import ASSESSED_GROUPS, COST_SUBGROUPS, DEAL_GROUPS, FIELDS, GROUPS, answer, display
from .assessment_validation import assessment_warnings, downside_prefill, downside_warnings, range_error, range_warnings
from .benchmarks import benchmark_severity, numerical_signal
from .deal_review import deal_results
from .deal_ui import (
    scenario_details, scenario_evidence, scenario_headline, scenario_inputs, scenario_snapshot_rows,
)
from .evaluation import EvaluationStore
from .financial_review import FIVE_YEAR_INPUTS, HOLDING_PERIOD, five_year_defaults
from .peer_explorer import primary_peer_record, selected_cohorts
from .text import WORKFLOW as W
from .seller_review_ui import (calculation_consistency, result_legend, seller_findings, show_check_summary,
                               show_check_evidence, show_cost_assessment, show_combined_risks)
from .workbook_review import assessment_inputs, financial_metrics, numeric

CHECKS = {key: check for _, key, check in ASSESSED_GROUPS}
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
    for _,key,_ in ASSESSED_GROUPS:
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
            elif key in ('growth','margin','staff','materials','other_costs'):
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
                status = calculation_consistency(review['kpis'][-1])
                plausibility = review.get('combined_risks',{}).get('cash_plausibility')
                note = check.get('Explanation','')+' '+note
                if plausibility:
                    status = f"Calculation {status} · Plausibility {plausibility['Status']}"
                    note = ' '.join((note,plausibility['Finding']))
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


def assessment_table(case, expert, digest, db, first, review, second, deal=None, *,
                     peer_review=None, scenario_stage=None, feedback=None):
    availability = {**assessment_inputs(case),**(review or {}).get('assessment_availability',{})}
    rows = comparison_rows(case,first,review,second)
    deal = deal if deal is not None else deal_results(case)
    deal_rows, deal_flags = deal_assessment_rows(deal,first,second)
    availability.update(deal_flags)
    rows.extend(deal_rows)
    lookup = dict(rows)
    peer_review = peer_review or review
    stage = 1 if first is None else 2 if second is None else 3 if scenario_stage is None and feedback is None else 4
    key = f'assessment-{expert}-{digest}-{stage}'
    draft = db.load_draft(expert,digest,stage) if feedback is None else {}
    if stage==2 and not draft and (older:=db.load_after_ranges(expert,digest)):
        draft = {'entered_bounds':older,'decisions':dict.fromkeys(older,'Revise answer')}
    first_ratings = (first or {}).get('ratings',{})
    first_ranges = (first or {}).get('ranges',{})
    ratings, ranges = first_ratings.copy(), first_ranges.copy()
    decisions = {metric:'Keep' for metric in first_ratings if metric not in lookup}
    entered_bounds, entered_ratings, validation = {},{},{}
    errors, missing_controls = [],[]
    initial_scenario = (first or {}).get('downside')
    saved_scenario = (scenario_stage or {}).get('downside') or (second or {}).get('downside')
    scenario, disposition, reason = saved_scenario,None,''
    history,seller = financial_metrics(case)
    history['cash_flow'] = numeric(case.actuals.iloc[-1].get('Seller FCFF'))
    seller.update(adjusted_ebitda=deal['seller']['total'],asking_price=deal['ev'],downside=deal['scenario']['moic'])
    investor_peers = {}
    if first:
        for metric in FIELDS:
            cohorts = [peer for peer in selected_cohorts(peer_review,metric) if peer['Key']==metric]
            investor_peers[metric] = primary_peer_record(cohorts) or (
                {**cohorts[0],'Accounting comparability':'Indicative'} if cohorts else None)
    inline_findings = {metric:detail for metric,*detail in seller_findings(peer_review,deal,first,second)} if first else {}
    st.subheader('Investor assessment')
    if first:
        result_legend()
    if feedback is not None:
        st.success('Final assessment saved. The BEFORE and AFTER answers are locked.')
    elif stage in (1,2):
        st.caption('Concern ratings run from 1 (no concern) to 5 (very serious). Use N/A if you cannot assess an assumption. Ranges are optional.')
    if stage==2 and st.button('Keep all first answers',key=key+'-keep-all'):
        for metric in (first_ratings.keys() & lookup.keys())-{'downside'}:
            st.session_state[f'{key}-{metric}-choice'] = 'Keep first answer'

    def check_range(metric,bounds,rating):
        if bounds is None:
            return
        _,unit,tail = FIELDS[metric]
        warnings = assessment_warnings(metric,unit,bounds,rating,seller.get(metric),history.get(metric),
                                       investor_peers.get(metric),seller_risk=tail,blind=stage==1)
        if warnings:
            validation[metric] = {'range':bounds,'rating':rating,'warnings':warnings}
            if stage==2 or st.session_state.get(key+'-pending'):
                st.warning('Investor input · '+' '.join(warnings))

    def assumption_inputs(metric):
        row = lookup[metric]
        label,unit,_ = FIELDS[metric]
        if second:
            st.write(row['Investor AFTER'])
            return
        if stage==2 and metric not in first_ratings:
            st.caption('Separate assessment not collected in the locked BEFORE submission.')
            return
        widget = f'{key}-{metric}'
        saved = first_ranges.get(metric)
        if stage==2:
            if metric=='downside':
                st.caption('Confirm your downside decision below before saving AFTER.')
                return
            options = ('Keep first answer','Revise answer') if availability[metric]['Scored'] else ('Keep first answer',)
            prior = draft.get('decisions',{}).get(metric)
            choice = st.radio(f'Answer for {label}',options,index=options.index(prior) if prior in options else None,
                              horizontal=True,key=widget+'-choice',label_visibility='collapsed')
            if choice is None:
                errors.append(f'{label}: choose Keep or Revise.')
                return
            decisions[metric] = 'Keep' if choice=='Keep first answer' else 'Revise'
            if decisions[metric]=='Keep':
                check_range(metric,saved,ratings[metric])
                return
        if not availability[metric]['Scored']:
            ratings[metric] = None
            st.caption('N/A · Required workbook information is unavailable.')
            return
        editable_range = draft.get('entered_bounds',{}).get(metric,saved or [None,None])
        left,right,concern = st.columns([1,1,1.4],gap='small')
        bounds = []
        for index,(column,name) in enumerate(((left,'Min'),(right,'Max'))):
            field = f'{widget}-{"minimum" if index==0 else "maximum"}'
            memory = field+'-draft'
            if field not in st.session_state:
                default = st.session_state.get(memory,editable_range[index])
                if default is not None:
                    st.session_state[field] = float(default)
            with column, st.container(key=f'{widget}-{name.lower()}-field'):
                bounds.append(st.number_input(name,value=None,key=field,format='%.3f',
                                              help=f'Realistic {name.lower()} in {unit}'))
            st.session_state[memory] = bounds[-1]
        options = ('Keep original',*RATING) if first else tuple(RATING)
        prior = draft.get('entered_ratings',{}).get(metric,
                    (str(first_ratings[metric]) if first_ratings.get(metric) is not None else 'N/A') if first else None)
        prior = st.session_state.get(widget+'-rating-draft',prior)
        with concern, st.container(key=widget+'-rating-field'):
            selection = st.selectbox('Concern rating', options,index=options.index(prior) if prior in options else None,
                                     placeholder='1–5 or N/A',key=widget+'-concern')
        st.session_state[widget+'-rating-draft'] = selection
        entered_bounds[metric],entered_ratings[metric] = bounds,selection
        if selection is None:
            missing_controls.append(widget+'-rating-field')
            errors.append(f'{label}: choose a concern rating or N/A.')
        ratings[metric] = (first_ratings[metric] if selection=='Keep original' else
                           None if selection in (None,'N/A') else int(selection))
        ranges.pop(metric,None)
        lo,hi = bounds
        if lo is None and hi is None:
            return
        if problem:=range_error(metric,lo,hi):
            missing_controls.extend(f'{widget}-{name}-field' for name in ('min','max'))
            errors.append(f'{label} ({unit}) · {problem}')
            return
        ranges[metric] = bounds
        check_range(metric,bounds,ratings[metric])

    def scenario_assumptions(snapshot):
        if snapshot is None:
            st.caption('Scenario not provided.')
            return
        for label,field,unit in zip(('Growth','EBITDA margin','Exit multiple','Invested equity'),
                                    FIVE_YEAR_INPUTS,('%','%','×','€m')):
            st.caption(f"{label} · {display(snapshot['inputs'].get(field),unit)}")
        years = snapshot['results']['assumptions'].get(HOLDING_PERIOD)
        st.caption(f"Hold · {f'{years:g} years' if years is not None else 'Not provided'}")

    def scenario_controls():
        nonlocal disposition,reason
        if stage==4:
            if scenario_stage and scenario_stage['disposition']=='Unable to assess':
                st.caption('Unable to assess · '+scenario_stage['reason'])
            else:
                scenario_assumptions(saved_scenario)
            return saved_scenario
        if stage in (2,3):
            complete_before = initial_scenario and initial_scenario['results'].get('moic') is not None
            options = ('Keep first scenario','Revise scenario','Unable to assess')
            prior = draft.get('disposition')
            disposition = st.radio('Downside assumptions',options,index=options.index(prior) if prior in options else None,
                                   horizontal=True,key=key+'-scenario-choice')
            if disposition=='Keep first scenario':
                if not complete_before:
                    errors.append('The first downside scenario is incomplete. Revise it or explain why it is unavailable.')
                    st.warning(errors[-1])
                return initial_scenario
            if disposition=='Unable to assess':
                reason = st.text_input('Why is the downside scenario unavailable?',value=draft.get('reason',''),
                                       max_chars=500,key=key+'-reason')
                if not reason.strip():
                    errors.append('Explain why the downside scenario is unavailable.')
                return None
            if disposition is None:
                errors.append('Choose a downside scenario decision before submitting.')
                return None
            operating_ranges = second['ranges'] if second else {metric:ranges[metric]
                for metric in ('growth','margin') if metric in decisions and metric in ranges}
            values = downside_prefill(operating_ranges)
            if st.button('Prefill from AFTER ranges',disabled=not values,key=key+'-prefill'):
                for index,label in enumerate(FIVE_YEAR_INPUTS):
                    if label in values:
                        st.session_state[f'{key}-five-year-input-{index}'] = float(values[label])
                st.session_state[key+'-prefill-source'] = values
            if values:
                st.caption('AFTER minima · '+' · '.join(f'{label} {value:g}%' for label,value in values.items()))
        edited = scenario_inputs(case,key,draft.get('downside') or initial_scenario)
        prefilled = st.session_state.get(key+'-prefill-source') or (draft.get('downside') or {}).get('prefill')
        if prefilled:
            edited['prefill'] = prefilled
            st.caption('Imported AFTER minima · '+' · '.join(
                f"{label} {value:g}%"+(' (edited)' if edited['inputs'].get(label)!=value else '') for label,value in prefilled.items()))
        gap = edited['results']['gap'] or ''
        if gap.startswith('Invalid scenario inputs'):
            errors.append(gap)
        elif gap.startswith('Missing scenario inputs'):
            if stage!=1:
                errors.append(gap)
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

    def render_metric(metric_key,title,columns,normalised=None):
        nonlocal scenario
        row = lookup[metric_key]
        is_downside = metric_key=='downside'
        is_cost = metric_key in ('staff','materials','other_costs')
        with columns[0]:
            st.markdown(f'**{title}**')
            st.caption('Downside scenario' if is_downside else row['Financial assumption'])
        with columns[1]:
            if is_downside:
                for name,metric in (('Seller growth','growth'),('Seller EBITDA margin','margin')):
                    st.caption(f'{name} · {display(seller[metric],"%")}')
                ev = seller['asking_price']
                st.caption('Asking EV · '+display(ev/1000 if ev is not None else None,'€m'))
            else:
                st.write(inline_findings[metric_key][0]['Seller assumption'] if first and not is_cost else row['Seller plan'])
        if first:
            with columns[2]:
                if is_downside:
                    scenario_assumptions(initial_scenario)
                else:
                    st.write(row['Investor BEFORE'])
            with columns[3]:
                if is_cost:
                    show_cost_assessment(metric_key,peer_review,deal)
                else:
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
    form = st.form(key,border=False) if stage==1 else st.container()
    with form:
        for column, heading in zip(st.columns(widths,gap='small'),headers):
            column.markdown(f'**{heading}**')
        ebitda_review = {}
        for number,(title,metric_key,_) in enumerate((*GROUPS,*DEAL_GROUPS),1):
            with st.container(key=f'{key}-row-{metric_key}',gap='small'):
                normalised = ebitda_review.get('buyer',{}).get('ebitda')
                row_title = f'{number:02d} · {title}'
                if metric_key=='staff':
                    row_title += ' · Staff costs / revenue'
                    if first and not all(metric in first_ratings for _,metric,_ in COST_SUBGROUPS):
                        st.caption('The earlier submission lacks separate operating-cost answers. Its original answers remain locked.')
                render_metric(metric_key,row_title,st.columns(widths,gap='small'),normalised)
                if metric_key=='staff':
                    for cost_title,cost_key,_ in COST_SUBGROUPS:
                        with st.container(key=f'{key}-row-{cost_key}',gap='small'):
                            render_metric(cost_key,cost_title,st.columns(widths,gap='small'))
                if first:
                    ebitda_review = show_check_evidence(peer_review,deal,metric_key,inline_findings[metric_key],
                                                        key,ebitda_review,(second or {}).get('ebitda_review') or draft.get('ebitda_review'),
                                                        locked=second is not None)
                    if metric_key=='downside':
                        with st.expander('Downside assumptions and benchmarks'):
                            draft_after = {'ranges':ranges,'ratings':ratings} if stage==2 else second
                            if stage==2:
                                st.caption('AFTER ranges shown below are a draft until submitted.')
                            scenario_evidence(peer_review,first,draft_after)
                            if initial_scenario or scenario:
                                st.dataframe(scenario_snapshot_rows(initial_scenario,scenario if stage==2 else saved_scenario,
                                                                         show_status=True,after_submitted=scenario_stage is not None or feedback is not None),
                                             hide_index=True,width='stretch')
                        scenario_details(case,scenario)
        if first:
            show_combined_risks(peer_review)
        gaps = [item for name,item in availability.items() if item['Gap']
                and (name!='cash_flow' or not first) and name!='downside'
                and (name not in deal_flags or not item['Scored'])]
        if gaps:
            st.markdown('**Data gaps**')
            for item in gaps:
                st.caption(f"{item['Check']} · {item['Gap']}")
        if feedback is not None:
            with st.expander('Saved feedback'):
                for label,rating in zip(W['feedback'],feedback):
                    st.caption(f'{rating}/5 · {label}')
            return rows

        ratings_feedback = []
        if stage==4:
            st.markdown('**Was the tool helpful?** · 1 strongly disagree to 5 strongly agree')
            defaults = draft.get('feedback',[None]*4)
            for i,label in enumerate(W['feedback']):
                rating = defaults[i]
                ratings_feedback.append(st.selectbox(label,[1,2,3,4,5],index=rating-1 if rating else None,
                                                     key=f'{key}-feedback-{i}'))

        confirmation = sha256(repr(sorted(validation.items())).encode()).hexdigest() if validation else None
        confirmed = False
        if confirmation and (stage==2 or st.session_state.get(key+'-pending')):
            confirmed = st.checkbox('I verified the flagged ranges, units and concern ratings',
                                    key=f'{key}-confirm-{confirmation}')
        option = st.form_submit_button if stage==1 else st.button
        submit = option({1:'Confirm independent assessment',2:'Save AFTER assessment',3:'Save downside decision',
                         4:'Save final assessment'}[stage],type='primary')
        draft_button = option('Save progress')
        if draft_button:
            try:
                db.save_draft(expert,digest,stage,dict(entered_bounds=entered_bounds,entered_ratings=entered_ratings,
                    decisions={metric:('Keep first answer' if choice=='Keep' else 'Revise answer')
                               for metric,choice in decisions.items()},downside=scenario if stage in (1,2,3) else None,
                    disposition=disposition,reason=reason,feedback=ratings_feedback,ebitda_review=ebitda_review))
                st.success('Progress saved. Reopen this link and upload the same workbook to resume.')
            except ValueError as error:
                st.error(str(error))
        if submit:
            if errors:
                if missing_controls:
                    selectors = ','.join(
                        f'.st-key-{field} {selector}' for field in missing_controls for selector in
                        ('[data-testid="stSelectbox"] [role="group"]','[data-testid="stNumberInput"] input'))
                    st.html(f'<style>{selectors}{{outline:2px solid #b42318;outline-offset:1px;border-radius:6px;}}</style>')
                st.error(' '.join(errors))
            elif stage in (1,2) and confirmation and not confirmed:
                st.session_state[key+'-pending'] = True
                if stage==1:
                    st.rerun()
                st.error('Correct or explicitly confirm the flagged inputs before saving.')
            else:
                try:
                    if stage in (1,2):
                        if stage==2:
                            decisions.pop('downside',None)
                        snapshot = {**review,'assessment_availability':availability} if stage==2 else None
                        choice = {'Keep first scenario':'Keep','Revise scenario':'Revise'}.get(disposition,disposition)
                        scenario_decision = dict(disposition=choice,scenario=scenario,reason=reason) if stage==2 else None
                        db.submit(expert,digest,stage,ratings,ranges=ranges,review=snapshot,
                                  thresholds=review['thresholds'] if review else None,
                                  downside=scenario if stage==1 else None,
                                  ebitda_review=ebitda_review if stage==2 else None,decisions=decisions,
                                  scenario_decision=scenario_decision,
                                  validation={'confirmed':True,'checks':validation} if validation else None)
                    elif stage==3:
                        choice = {'Keep first scenario':'Keep','Revise scenario':'Revise'}.get(disposition,disposition)
                        db.submit_scenario(expert,digest,choice,scenario=scenario,reason=reason)
                    else:
                        db.submit_feedback(expert,digest,ratings_feedback)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
    return rows
