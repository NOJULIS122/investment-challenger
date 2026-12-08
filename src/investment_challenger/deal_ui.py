"""Expandable detail for the three deal rows in the assessment table."""
import pandas as pd
import streamlit as st

from .deal_review import REVIEW_DECISIONS, adjustment_totals, asking_price, normalisation_difference, reviewed_ebitda, valuation_bases
from .peer_explorer import explorer_rows
from .financial_review import (
    ENTRY_CASH, ENTRY_DEBT, ENTRY_EXISTING_DEBT, ENTRY_FEES, ENTRY_VALUE, FIVE_YEAR_INPUTS, HOLDING_PERIOD,
    OPTIONAL_SCENARIO_INPUTS, SPONSOR_EQUITY,
    five_year_defaults, five_year_downside, profile_amount,
)

SCENARIO_HELP = {
    'Annual revenue growth (%)':'Enter 4 for 4% annual growth. Must be greater than −100%.',
    'Year 5 EBITDA margin (%)':'Enter 12 for a 12% EBITDA margin. Must be zero or higher.',
    'Exit EBITDA multiple (×)':'Enter 6 for a 6× exit multiple. Must be positive.',
    'Initial equity investment (€m)':'Enter 9 for €9,000,000 of initial equity. Must be positive.',
    'Exit debt (€m)':'Enter 2 for €2,000,000 of debt at exit. Enter 0 if none.',
    'Exit cash (€m)':'Enter 0.5 for €500,000 of cash at exit. Enter 0 if none.',
    'Annual interim distributions (€m)':'Enter 0.25 for €250,000 distributed at each year-end. Enter 0 if none.',
    'Required return (%)':'Enter 15 for a 15% annual IRR target.',
}

def amount(value, suffix=' €k'):
    return 'Unavailable' if value is None else f'{value:,.2f}{suffix}'


def show_bridge(bridge, key, saved=None, *, seller=False, locked=False):
    st.write(f"Reported EBITDA {amount(bridge['reported'])} · Recalculated bridge {amount(bridge['calculated'])} "
             f"· Workbook total {amount(bridge['total'])}")
    if bridge['gap']:
        st.caption(bridge['gap'])
    if not bridge['items']:
        return {'ebitda':reviewed_ebitda(bridge,{}),'lines':[]}
    table = pd.DataFrame(bridge['items'])
    table['Workbook explanation'] = table['Workbook explanation'].replace('','Not provided')
    if seller:
        amounts = table['Amount (€k)']
        if amounts.notna().all():
            st.caption(f'Seller add-backs {amount(amounts[amounts>0].sum())} · signed net adjustments {amount(amounts.sum())}.')
    lines = (saved or {}).get('lines',[])
    table['Decision'] = [lines[i]['Decision'] if i<len(lines) and lines[i]['Decision'] in REVIEW_DECISIONS
                         else REVIEW_DECISIONS[0] for i in table.index]
    table['Supporting evidence'] = [lines[i]['Supporting evidence'] if i<len(lines) else '' for i in table.index]
    if not locked:
        st.caption('Enter supporting evidence to accept a line. An acceptance with no evidence remains unverified.')
        table = st.data_editor(table,hide_index=True,width='stretch',key=key,
                               disabled=list(bridge['items'][0]),
                               column_config={'Decision':st.column_config.SelectboxColumn(options=REVIEW_DECISIONS),
                                              'Workbook explanation':st.column_config.TextColumn('Seller explanation' if seller else 'Workbook explanation')})
    else:
        st.dataframe(table,hide_index=True,width='stretch')
    decisions,lines = {},[]
    for i,row in table.iterrows():
        raw_evidence = row['Supporting evidence']
        evidence = raw_evidence.strip() if isinstance(raw_evidence,str) else ''
        decision = row['Decision'] if isinstance(row['Decision'],str) else REVIEW_DECISIONS[0]
        if decision==REVIEW_DECISIONS[2] or (decision==REVIEW_DECISIONS[1] and evidence):
            decisions[int(i)] = decision
        lines.append({'Decision':decisions.get(int(i),REVIEW_DECISIONS[0]),'Supporting evidence':evidence})
    result = reviewed_ebitda(bridge,decisions)
    totals = adjustment_totals(bridge,decisions)
    st.dataframe(totals,hide_index=True,width='stretch')
    if result is None:
        st.caption('Accept with evidence or reject every nonzero line to calculate the evidence-reviewed EBITDA.')
    else:
        st.write(f'EBITDA after your evidence review · {amount(result)}')
    return {'ebitda':result,'lines':lines,'totals':totals}


def adjusted_details(deal,key,saved=None,*,locked=False):
    with st.expander('Review EBITDA adjustments'):
        review = {}
        for role,tab in zip(('seller','buyer'),st.tabs(['Seller adjustments','Buyer normalisation'])):
            with tab:
                review[role] = show_bridge(deal[role],key+'-'+role,(saved or {}).get(role),seller=role=='seller',locked=locked)
        rows = normalisation_difference(deal,review['buyer'])
        if rows:
            basis = 'evidence-reviewed buyer' if review['buyer']['ebitda'] is not None else 'indicative workbook buyer'
            change = sum(row['Change (€k)'] for row in rows)
            st.markdown(f'**Seller-adjusted to {basis} EBITDA · {amount(change)}**')
            st.caption('Both bridges start from reported EBITDA. Lines with the same label are shown side by side. '
                       'Buyer-only and seller-only lines show where the normalisation differs.')
            st.dataframe(rows,hide_index=True,width='stretch')
    return review


def price_details(deal,normalised):
    with st.expander('Review asking price and comparables'):
        references = deal['references']
        references = [row for row in references if str(row['Type']).lower().strip()=='transaction'] or references
        bases = valuation_bases(deal,normalised)
        st.dataframe(bases,hide_index=True,width='stretch')
        main = bases[-1]
        st.write(f"**Main valuation · {amount(main['EV / EBITDA (×)'],'×')}** using "
                 f"{main['Denominator']} of {amount(main['EBITDA (€k)'])}.")
        st.caption('The buyer basis incorporates recurring replacement and operating costs to estimate maintainable earnings. '
                   'The workbook figure is indicative until the buyer reviews the supporting evidence.')
        price = (deal['price'] if normalised is None else
                 asking_price(deal['ev'],normalised,references,deal['reference_gap']))
        if price['gap']:
            st.caption(price['gap'])
        if price['benchmark'] is not None:
            low = min(row['EV / normalised EBITDA'] for row in references)
            st.write(f"Supplied comparable range · {amount(low,'×')} to {amount(price['benchmark'],'×')} "
                     f"({len(references)} references)")
            if price['above']:
                st.warning('Review · The asking multiple exceeds the supplied comparable range.')
            st.dataframe(references,hide_index=True,width='stretch')


def scenario_inputs(case,key,initial=None):
    st.caption('9 in a €m field means €9,000,000.')
    defaults = initial['inputs'] if initial is not None else {
        label:value for label,value in five_year_defaults(case).items() if label not in tuple(FIVE_YEAR_INPUTS)[:2]
    }
    prior = (initial or {}).get('financing',{})
    inputs = {}

    def field(label, default, suffix):
        widget = f'{key}-{suffix}'
        memory = widget+'-draft'
        if widget not in st.session_state:
            remembered = st.session_state.get(memory,default)
            if remembered is not None:
                st.session_state[widget] = float(remembered)
        value = st.number_input(label,value=None,format='%.3f',help=SCENARIO_HELP.get(label),key=widget)
        st.session_state[memory] = value
        return value

    for index,label in enumerate(tuple(FIVE_YEAR_INPUTS)[:3]):
        inputs[label] = field(label,defaults.get(label),f'five-year-input-{index}')
    saved_hold = (initial or {}).get('results',{}).get('assumptions',{}).get(HOLDING_PERIOD)
    inputs[HOLDING_PERIOD] = field(HOLDING_PERIOD,defaults.get(HOLDING_PERIOD,saved_hold if initial else profile_amount(case,HOLDING_PERIOD)),
                                 'holding-period')
    with st.expander('Acquisition financing',expanded=True):
        st.caption('Enter the debt being settled and the cash acquired at closing. Enter zero explicitly if either is absent. '
                   'Acquired cash can be retained or used at closing. Enter exit debt separately.')
        options = ('Enter sponsor equity','Enter acquisition debt')
        mode = st.radio('Funding input',options,index=int(prior.get('mode')=='debt'),
                        horizontal=True,key=key+'-financing-mode')
        raw_ev = profile_amount(case,'Asking price, EV (EUR thousand)')
        raw_fees = profile_amount(case,'Transaction costs (EUR thousand)')
        financing = {'mode':'debt' if mode==options[1] else 'equity',
                     ENTRY_VALUE:field(ENTRY_VALUE,prior.get(ENTRY_VALUE,raw_ev/1000 if raw_ev is not None else None),'entry-ev'),
                     ENTRY_FEES:field(ENTRY_FEES,prior.get(ENTRY_FEES,raw_fees/1000 if raw_fees is not None else None),'entry-fees'),
                     ENTRY_EXISTING_DEBT:field(ENTRY_EXISTING_DEBT,prior.get(ENTRY_EXISTING_DEBT),'entry-existing-debt'),
                     ENTRY_CASH:field(ENTRY_CASH,prior.get(ENTRY_CASH),'entry-cash'),
                     'apply_entry_cash':st.checkbox('Use acquired cash at closing',value=prior.get('apply_entry_cash',False),
                                                    key=key+'-entry-cash-used')}
        if financing['mode']=='equity':
            financing[SPONSOR_EQUITY] = field(SPONSOR_EQUITY,prior.get(SPONSOR_EQUITY,defaults.get(SPONSOR_EQUITY)),
                                             'five-year-input-3')
        else:
            financing[ENTRY_DEBT] = field(ENTRY_DEBT,prior.get(ENTRY_DEBT),'entry-debt')
    with st.expander('Exit adjustments and return target'):
        st.caption('Enter zero explicitly for any exit debt, cash or annual distribution you expect to be zero.')
        for index,label in enumerate(OPTIONAL_SCENARIO_INPUTS):
            inputs[label] = field(label,defaults.get(label),f'five-year-optional-{index}')
    entry_ev = financing[ENTRY_VALUE]
    if raw_ev and entry_ev is not None and .5*raw_ev<=entry_ev<=2*raw_ev:
        st.warning(f'Possible 1,000× unit error. The workbook asking EV is €{raw_ev/1000:,.2f}m. '
                   'Verify the entry EV in millions.')
    result = five_year_downside(case,inputs,financing=financing)
    inputs[SPONSOR_EQUITY] = result['acquisition_bridge']['sponsor_equity']
    return {'inputs':inputs,'financing':financing,'results':result}


def scenario_headline(snapshot):
    if snapshot is None:
        return
    result = snapshot['results']
    if ENTRY_EXISTING_DEBT not in snapshot.get('financing',{}):
        st.caption('Archived return from the earlier financing model. Revise the scenario to specify debt and cash at entry.')
    if result['moic'] is not None:
        irr = None if result['irr'] is None else 100*result['irr']
        st.caption('Investor scenario')
        st.markdown(f"**MOIC {amount(result['moic'],'×')} · IRR {amount(irr,'%')}**")
        years = result['assumptions']['Holding period (years)']
        st.caption(f"Year 5 revenue {amount(result.get('year5_revenue',result['exit_revenue'])/1000,' €m')} · EBITDA "
                   f"{amount(result.get('year5_ebitda',result['exit_ebitda'])/1000,' €m')}")
        st.caption(f"Year {years:g} exit EV {amount(result['exit_ev']/1000,' €m')}.")
        st.caption(f"Exit equity {amount(result['exit_equity']/1000,' €m')} · initial sponsor equity "
                   f"{amount(result['assumptions']['Invested equity (EUR thousand)']/1000,' €m')}")
    if result['gap']:
        if result['gap'].startswith('Invalid scenario inputs'):
            st.error(result['gap'])
        else:
            st.caption(result['gap'])
    if result['gap_pp'] is not None:
        target = result['assumptions']['Required return (%)']
        message = f"IRR vs {target:.2f}% target · {result['gap_pp']:+.2f} percentage points"
        if result['gap_pp'] < 0:
            st.warning(message)
        else:
            st.caption(message)


def scenario_details(case,snapshot):
    if snapshot is None:
        return
    result = snapshot['results']
    if (bridge:=result.get('acquisition_bridge')) and bridge['total_uses'] is not None:
        with st.expander('Acquisition financing bridge'):
            names = [('Entry enterprise value','entry_ev')]
            if 'seller_equity_price' in bridge:
                names += [('Entry net debt','entry_net_debt'),('Seller equity purchase price','seller_equity_price'),
                          ('Entry debt settled','entry_debt'),('Entry cash acquired','entry_cash')]
            names += [('Transaction costs','fees'),('Total uses','total_uses')]
            if 'cash_used' in bridge:
                names.append(('Acquired cash applied','cash_used'))
            names += [('Acquisition debt','acquisition_debt'),('Initial sponsor equity','sponsor_equity')]
            st.dataframe([{'Funding bridge':label,'Amount (€m)':bridge[field]} for label,field in names],
                         hide_index=True,width='stretch')
            if 'cash_used' in bridge:
                st.caption('Uses are seller equity purchase price, settlement of entry debt and fees. '
                           'Sources are sponsor equity, new acquisition debt and any acquired cash applied.')
            else:
                st.caption('This earlier bridge funded entry EV plus fees on a cash-free, debt-free basis.')
    if result['moic'] is None:
        return
    assumptions = result['assumptions']
    context = result['workbook_context']
    asking = context.get('Asking EV')
    entry_equity = assumptions['Invested equity (EUR thousand)']
    breakdown = (('Latest actual revenue',context['Latest revenue']),
                 ('Initial equity investment',entry_equity),
                 ('Exit enterprise value',result['exit_ev']),
                 ('Exit debt',assumptions['Exit debt (EUR thousand)']),
                 ('Exit cash',assumptions['Exit cash (EUR thousand)']),
                 ('Exit equity proceeds',result['exit_equity']),
                 ('Total equity proceeds, including distributions',result['total_proceeds']))
    with st.expander('Return breakdown and annual cash flows'):
        if 'financing' not in snapshot and asking is not None and asking>entry_equity:
            st.caption(f'Asking EV {amount(asking/1000," €m")} less sponsor equity {amount(entry_equity/1000," €m")} '
                       f'leaves {amount((asking-entry_equity)/1000," €m")} to explain before closing adjustments and fees.')
        st.caption('Year 5 revenue compounds starting revenue for five years. Year 5 EBITDA applies the margin to that '
                   'revenue. Exit enterprise value multiplies EBITDA at the selected holding period by the exit multiple. '
                   'The entered margin is held constant and the growth rate is extended if the hold exceeds five years.')
        st.caption('Exit equity proceeds equal exit enterprise value plus cash less debt, floored at zero. '
                   'MOIC divides total proceeds by initial equity. IRR uses the annual equity cash flows.')
        st.dataframe([{'Return breakdown':label,'Amount (€m)':value/1000} for label,value in breakdown],
                     hide_index=True,width='stretch')
        distributions = assumptions['Annual interim distributions (EUR thousand)']
        cash_flows = []
        for year,value in enumerate(result['annual_cash_flows']):
            if year==0:
                description = 'Initial equity outflow'
            elif year==len(result['annual_cash_flows'])-1:
                description = 'Exit equity proceeds plus year-end distribution' if distributions else 'Exit equity proceeds'
            else:
                description = 'Year-end distribution' if distributions else 'No distribution assumed'
            cash_flows.append({'Year':year,'Investor cash flow (€m)':value/1000,'Description':description})
        st.dataframe(cash_flows,hide_index=True,width='stretch')
    if ENTRY_EXISTING_DEBT in snapshot.get('financing',{}):
        with st.expander('Return sensitivity to growth and margin'):
            scenario_sensitivity(case,snapshot['inputs'],financing=snapshot['financing'])


def scenario_sensitivity(case, inputs, *, financing=None):
    st.caption('Each row changes one operating assumption by 2 percentage points. Financing, exit terms and distributions stay fixed.')
    rows = []
    for field in ('Annual revenue growth (%)','Year 5 EBITDA margin (%)'):
        for delta in (-2,2):
            values = {**inputs,field:inputs[field]+delta}
            outcome = five_year_downside(case,values,financing=financing)
            rows.append({'Change':f'{field} {delta:+d} pp','Growth (%)':values['Annual revenue growth (%)'],
                         'Margin (%)':values['Year 5 EBITDA margin (%)'],'MOIC (×)':outcome['moic'],
                         'IRR (%)':outcome['irr']*100 if outcome['irr'] is not None else None,
                         'Note':outcome['gap']})
    st.dataframe(rows,hide_index=True,width='stretch')


def assessment_range(submission, metric):
    if submission is None:
        return 'Not submitted'
    if (bounds:=submission.get('ranges',{}).get(metric)) is None:
        return 'Range not provided'
    return f'{bounds[0]:g}% to {bounds[1]:g}%'


def scenario_evidence(review, before, after):
    """Show comparable growth and margin evidence without changing investor inputs."""
    st.markdown('**Downside comparison**')
    metrics = {row['Assumption']:row for row in review.get('metrics',[])}
    historical = review.get('historical_years',[])
    forecast = review.get('forecast_years',[])
    series = (
        ('Revenue growth','Annual revenue growth','Annual revenue growth (%)','growth'),
        ('EBITDA margin','Year 5 EBITDA margin','Year 5 EBITDA margin (%)','margin'),
    )
    comparisons, peer_rows, references = [], [], []
    for metric, assumption, _, key in series:
        values = metrics.get(assumption,{})
        history,seller = values.get('History'),values.get('Seller plan')
        period = ''
        if historical:
            period = '–'.join(map(str,historical)) if key=='growth' else str(historical[-1])
        horizon = ''
        if forecast:
            horizon = f'{historical[-1]}–{forecast[-1]}' if key=='growth' and historical else str(forecast[-1])
        comparisons.append({
            'Assumption':metric,
            'Target history (%)':history,
            'Historical period':period,
            'Seller forecast (%)':seller,
            'Forecast period':horizon,
            'Investor BEFORE range':assessment_range(before,key),
            'Investor AFTER range':assessment_range(after,key),
        })
        cohorts = [row for row in explorer_rows(review,key) if row['Metric']==assumption]
        for cohort in cohorts:
            peer_rows.append({
                'Assumption':metric,'Group':cohort['NACE or related group'],
                'Revenue band':cohort['Starting revenue band'],'Accounting basis':cohort['Accounting basis'],
                'Period':cohort['Historical period'],'Companies':cohort['Companies'],
                'Role':cohort['Role'],'Comparability':cohort['Comparison'],'Source':cohort['Source'],
                'Median (%)':cohort['P50'],'P75 (%)':cohort['P75'],'P90 (%)':cohort['P90'],
            })
        selected = next((row for row in cohorts if row['Role']=='Primary' and row['P50'] is not None),None)
        median = selected['P50'] if selected else None
        candidates = [value for value in (history,median) if value is not None]
        sources = []
        if history is not None:
            sources.append(f'workbook actuals {period}'.strip())
        if selected:
            sources.append(f"{(selected['Comparison'] or 'indicative').lower()} Orbis median "
                           f"({selected['Accounting basis']}, {selected['Historical period']}, "
                           f"n={selected['Companies']})")
        references.append({'Assumption':metric,'Conservative reference (%)':min(candidates,default=None),
                           'Evidence':' and '.join(sources) or 'No reliable history or peer median'})
    st.caption('BEFORE and AFTER are the ranges in your submitted assessment. Growth is nominal annual CAGR. '
               'Historical margin is the latest actual and forecast margin is Year 5.')
    st.dataframe(comparisons,hide_index=True,width='stretch')
    if peer_rows:
        primary = [row for row in peer_rows if row['Role']=='Primary']
        sensitivity = [row for row in peer_rows if row['Role']=='Sensitivity']
        if primary:
            st.dataframe(primary,hide_index=True,width='stretch')
        if sensitivity:
            with st.expander('Supplementary downside peer sensitivity'):
                st.dataframe(sensitivity,hide_index=True,width='stretch')
    available = {row['Assumption'] for row in peer_rows}
    for metric, *_ in series:
        if metric not in available:
            st.caption(f'{metric} · No qualifying Orbis peer group available.')
    st.caption('The reference uses the lower of target history and the primary peer median. '
               'When only one is available, it uses that figure. Your scenario inputs control the calculation.')
    st.dataframe(references,hide_index=True,width='stretch')


def scenario_mapping():
    with st.expander('How assessment ranges feed the downside case'):
        st.caption('The scenario estimates investment returns from growth, EBITDA margin, exit terms and equity invested.')
        uses = (
            ('1 · Revenue growth','The AFTER minimum can fill annual downside growth.'),
            ('2 · EBITDA margin','The AFTER minimum can fill Year 5 margin.'),
            ('3 · Operating costs','Use as evidence for margin. Do not count the costs twice.'),
            ('4 · Staff productivity','Use as evidence for operating performance and margin.'),
            ('5 · CAPEX','Review investment needs and cash flow separately from the simplified return model.'),
            ('6 · Working capital','Use as evidence for cash flow and financing requirements.'),
            ('7 · Cash flow','Use as evidence for cash generation.'),
            ('8 · Adjusted EBITDA','Use as evidence for normalised earnings and valuation.'),
            ('9 · Asking price','Use as valuation evidence. Enter initial equity separately.'),
            ('10 · Downside case','Edit the scenario and review its investment returns.'),
        )
        st.dataframe([{'Assessment':name,'Downside treatment':use} for name,use in uses],
                     hide_index=True,width='stretch')


def scenario_snapshot_rows(before,after, *, show_status=False, after_submitted=False):
    """Summarize saved scenario inputs and results for comparison and export."""
    metrics = {'Year 5 revenue (€m)':('year5_revenue',.001),'Year 5 EBITDA (€m)':('year5_ebitda',.001),
               'Exit enterprise value (€m)':('exit_ev',.001),'Exit equity proceeds (€m)':('exit_equity',.001),
               'Downside MOIC (×)':('moic',1),
               'Downside IRR (%)':('irr',100)}
    rows = []
    entry = {ENTRY_VALUE:'entry_ev',ENTRY_FEES:'fees',ENTRY_EXISTING_DEBT:'entry_debt',ENTRY_CASH:'entry_cash',
             'Entry net debt (€m)':'entry_net_debt','Acquired cash used (€m)':'cash_used',ENTRY_DEBT:'acquisition_debt'}
    for label in (*FIVE_YEAR_INPUTS,HOLDING_PERIOD,*entry,*OPTIONAL_SCENARIO_INPUTS,*metrics):
        row = {'Item':label}
        numbers = {}
        for stage,snapshot in (('Investor BEFORE',before),('Investor AFTER',after)):
            value = None
            if snapshot:
                if label in metrics:
                    field,scale = metrics[label]
                    result = snapshot['results'].get(field)
                    if result is None and field in ('year5_revenue','year5_ebitda'):
                        result = snapshot['results'].get(field.replace('year5','exit'))
                    value = result*scale if result is not None else None
                elif label==HOLDING_PERIOD:
                    value = snapshot['results'].get('assumptions',{}).get(HOLDING_PERIOD)
                elif label in entry:
                    value = (snapshot['results'].get('acquisition_bridge') or {}).get(entry[label])
                else:
                    value = snapshot['inputs'].get(label)
            numbers[stage] = value
            row[stage] = ('Not submitted' if show_status and stage=='Investor AFTER' and not after_submitted else
                          ('Not provided' if value is None else f'{value:,.2f}') if show_status else value)
        left,right = numbers['Investor BEFORE'],numbers['Investor AFTER']
        row['Change (AFTER − BEFORE)'] = right-left if isinstance(left,(int,float)) and isinstance(right,(int,float)) else None
        rows.append(row)
    return rows
