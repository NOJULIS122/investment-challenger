"""Single assessment grid with read-only seller and comparison columns."""
import os
from hashlib import sha256
from pathlib import Path

import pandas as pd
import streamlit as st

from .assessment_fields import DEAL_GROUPS, FIELDS, GROUPS, answer, display
from .assessment_validation import downside_prefill, downside_warnings, range_error, range_warnings
from .benchmarks import numerical_signal
from .deal_review import deal_results
from .deal_ui import (
    scenario_evidence, scenario_inputs, scenario_mapping,
    scenario_results, scenario_snapshot_rows,
)
from .evaluation import EvaluationStore
from .financial_review import FIVE_YEAR_INPUTS, five_year_defaults
from .peer_explorer import selected_cohorts
from .text import WORKFLOW as W
from .seller_review_ui import result_legend, seller_findings, show_check_summary, show_check_evidence
from .workbook_review import assessment_inputs, financial_metrics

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


@st.fragment
def assessment_table(case, expert, digest, db, first, review, second, deal=None, *, peer_review=None):
    availability = (review or {}).get('assessment_availability') or assessment_inputs(case)
    rows = comparison_rows(case,first,review,second)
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
    cautions = []
    caution_inputs = []
    revision_notes = {}
    range_notes = {}
    missing_controls = []
    initial_scenario = first.get('downside') if first else None
    scenario = second.get('downside') if second else None
    history, seller = financial_metrics(case)
    history['adjusted_ebitda'] = deal['seller']['reported']
    seller.update(adjusted_ebitda=deal['seller']['total'],asking_price=deal['ev'],
                  downside=deal['scenario']['moic'])
    investor_peers = {}
    if first:
        for peer in sorted(selected_cohorts(peer_review),
                           key=lambda record: record.get('Accounting comparability')!='Formal'):
            investor_peers.setdefault(peer['Key'],peer)

    def metric(metric_key, title, columns):
        row = lookup[metric_key]
        label,unit,_ = FIELDS[metric_key]
        with columns[0]:
            st.markdown(f'**{title}**')
            st.caption(row['Financial assumption'])
        with columns[1]:
            st.write(inline_findings[metric_key][0]['Seller assumption'] if first else row['Seller plan'])
        if first:
            with columns[2]:
                st.write(row['Investor BEFORE'])
                if rationale := first.get('range_notes',{}).get(metric_key):
                    st.caption(rationale)
            with columns[3]:
                show_check_summary(metric_key,inline_findings[metric_key])
        with columns[4] if first else columns[2]:
            if not availability[metric_key]['Scored']:
                if metric_key!='downside':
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
            if first:
                choice = st.radio(f'Answer for {label}',('Keep first answer','Revise answer'),
                                  horizontal=True,key=widget+'-choice',label_visibility='collapsed')
                if choice=='Keep first answer':
                    ratings[metric_key] = first['ratings'][metric_key]
                    if saved is not None:
                        ranges[metric_key] = saved
                    return
            left,right,concern = st.columns([1,1,1.4],gap='small')
            with left:
                with st.container(key=widget+'-min-field'):
                    lo = st.number_input('Min',value=float(saved[0]) if saved else None,key=widget+'-minimum',format='%.3f',
                                         help=f'Realistic minimum in {unit}')
            with right:
                with st.container(key=widget+'-max-field'):
                    hi = st.number_input('Max',value=float(saved[1]) if saved else None,key=widget+'-maximum',format='%.3f',
                                         help=f'Realistic maximum in {unit}')
            with concern:
                with st.container(key=widget+'-rating-field'):
                    selection = st.selectbox('Concern rating', ['Keep original',*RATING] if first else RATING,
                                             index=0 if first else None,placeholder='1–5 or N/A',key=widget+'-concern')
            if selection is None:
                missing_controls.append(widget+'-rating-field')
                errors.append(f'{label}: choose a concern rating or N/A.')
            ratings[metric_key] = (first['ratings'][metric_key] if selection=='Keep original' else
                                   None if selection in (None,'N/A') else int(selection))
            if lo is not None or hi is not None:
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

    headers = ('Financial assumption','Seller’s figure','Investor BEFORE','Tool finding','Investor AFTER') if first else (
               'Financial assumption','Seller’s figure','Investor BEFORE')
    widths = [1.35,1.25,1.2,2.7,2.3] if first else [1.7,1,2.2]
    st.html(f'<style>[class*="st-key-{key}-row-"]{{border-top:1px solid rgba(120,130,140,.35);padding-top:.75rem;}}</style>')
    form = st.container() if first else st.form(key,border=False)
    with form:
        for column, heading in zip(st.columns(widths,gap='small'),headers):
            column.markdown(f'**{heading}**')
        normalised = None
        for number,(title,metric_key,_) in enumerate((*GROUPS,*DEAL_GROUPS),1):
            with st.container(key=f'{key}-row-{metric_key}',gap='small'):
                metric(metric_key,f'{number:02d} · {title}',st.columns(widths,gap='small'))
                if first:
                    normalised = show_check_evidence(peer_review,deal,metric_key,inline_findings[metric_key],key,normalised)
                if metric_key=='downside':
                    if first and initial_scenario:
                        units = ('%','%','×','€m')
                        values = [display(initial_scenario['inputs'].get(label),unit)
                                  for label,unit in zip(FIVE_YEAR_INPUTS,units)]
                        st.caption('Investor BEFORE · '+ ' · '.join(
                            f'{name} {value}' for name,value in zip(('growth','margin','exit multiple','equity'),values)))
                    keep_scenario = False
                    if first and not second and initial_scenario:
                        choice = st.radio('Downside assumptions',('Keep first scenario','Revise scenario'),
                                          horizontal=True,key=key+'-scenario-choice')
                        keep_scenario = choice=='Keep first scenario'
                    if keep_scenario:
                        scenario = initial_scenario
                    elif not second:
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
                        with st.expander('Downside references and assumptions'):
                            scenario_evidence(peer_review,initial_scenario,scenario)
                            scenario_mapping()
                        if initial_scenario is None:
                            st.caption('This Stage 1 submission predates the downside inputs.')
                        if initial_scenario or scenario:
                            with st.expander('Before and after downside inputs and returns'):
                                st.dataframe(scenario_snapshot_rows(initial_scenario,scenario),
                                             hide_index=True,width='stretch')
                                for stage_label,saved_scenario in (('BEFORE',initial_scenario),('AFTER',scenario)):
                                    if saved_scenario and saved_scenario.get('rationale'):
                                        st.caption(f"{stage_label} scenario rationale · {saved_scenario['rationale']}")
                        scenario_results(scenario or initial_scenario,case=case)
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
        signature = sha256(repr(caution_inputs).encode()).hexdigest()
        confirmed = False
        if cautions and (first or st.session_state.get(key+'-pending')==signature):
            warning = ('Review these estimates before submitting. You can keep an intentional assumption.\n\n'
                       + '\n\n'.join(cautions))
            if first:
                with st.expander('Investor input attention'):
                    st.warning(warning)
            else:
                st.warning(warning)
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
