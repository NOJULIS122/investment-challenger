"""Expandable detail for the three deal rows in the assessment table."""
import pandas as pd
import streamlit as st

from .deal_review import REVIEW_DECISIONS, asking_price, reviewed_ebitda
from .peer_explorer import explorer_rows

from .financial_review import (
    ENTRY_BRIDGE_FIELDS, FIVE_YEAR_INPUTS, OPTIONAL_SCENARIO_INPUTS, entry_financing, five_year_defaults,
    five_year_downside, profile_amount,
)

ENTRY_HELP = (
    'Use the enterprise value expected at closing. Asking EV is shown as a starting point.',
    'Use net debt expected at closing. Enter a negative value for net cash.',
    'Enter transaction fees and other closing costs, including zero if none are assumed.',
    'Enter new acquisition debt drawn at closing. Enter the projected debt at exit separately.',
)

SCENARIO_HELP = {
    'Annual revenue growth (%)':'Enter 4 for 4% annual growth. Must be greater than −100%.',
    'Year 5 EBITDA margin (%)':'Enter 12 for a 12% EBITDA margin. Must be zero or higher.',
    'Exit EBITDA multiple (×)':'Enter 6 for a 6× exit multiple. Must be positive.',
    'Initial equity investment (€m)':'Enter 9 for €9,000,000 of initial equity. Must be positive.',
    'Exit debt (€m)':'Enter 2 for €2,000,000 of debt at exit. Blank assumes €0.',
    'Exit cash (€m)':'Enter 0.5 for €500,000 of cash at exit. Blank assumes €0.',
    'Annual interim distributions (€m)':'Enter 0.25 for €250,000 distributed at each year-end. Blank assumes €0.',
    'Required return (%)':'Enter 15 for a 15% annual IRR target.',
}

def amount(value, suffix=' €k'):
    return 'Unavailable' if value is None else f'{value:,.2f}{suffix}'


def show_bridge(bridge, key):
    st.write(f"Reported EBITDA {amount(bridge['reported'])} · Recalculated bridge {amount(bridge['calculated'])} "
             f"· Workbook total {amount(bridge['total'])}")
    if bridge['gap']:
        st.caption(bridge['gap'])
    if not bridge['items']:
        return reviewed_ebitda(bridge,{})
    table = pd.DataFrame(bridge['items'])
    table['Decision'] = REVIEW_DECISIONS[0]
    table['Evidence or rationale'] = ''
    reviewed = st.data_editor(table,hide_index=True,width='stretch',key=key,
                              disabled=list(bridge['items'][0]),
                              column_config={'Decision':st.column_config.SelectboxColumn(options=REVIEW_DECISIONS)})
    decisions = {int(i):row['Decision'] for i,row in reviewed.iterrows()
                 if str(row['Evidence or rationale'] or '').strip()}
    result = reviewed_ebitda(bridge,decisions)
    if result is None:
        st.caption('Add a decision and supporting rationale for each nonzero line to calculate reviewed EBITDA.')
    else:
        st.write(f'EBITDA after your evidence review · {amount(result)}')
    return result


def adjusted_details(deal,key):
    with st.expander('Review EBITDA adjustments'):
        seller, buyer = st.tabs(['Seller adjustments','Buyer normalisation'])
        with seller:
            show_bridge(deal['seller'],key+'-seller')
        with buyer:
            return show_bridge(deal['buyer'],key+'-buyer')


def price_details(deal,normalised):
    with st.expander('Review asking price and comparables'):
        references = deal['references']
        references = [row for row in references if str(row['Type']).lower().strip()=='transaction'] or references
        if normalised is None:
            price = deal['price']
        else:
            price = asking_price(deal['ev'],normalised,references,deal['reference_gap'])
            st.write(f"EV / evidence-reviewed EBITDA · {amount(price['multiple'],'×')}")
        if price['gap']:
            st.caption(price['gap'])
        if price['benchmark'] is not None:
            low = min(row['EV / normalised EBITDA'] for row in references)
            st.write(f"Supplied comparable range · {amount(low,'×')} to {amount(price['benchmark'],'×')} "
                     f"({len(references)} references)")
            if price['above']:
                st.warning('Review · The asking multiple exceeds the supplied comparable range.')
            st.dataframe(references,hide_index=True,width='stretch')


def scenario_inputs(case,key,initial=None,prefill=None):
    st.caption('Five-year hold · 4 means 4% · 9 in a €m field means €9,000,000.')
    baseline = five_year_defaults(case)
    defaults = initial['inputs'] if initial is not None else baseline
    old_bridge = (initial or {}).get('financing') or {}
    options = ['Manual sponsor equity','Acquisition financing bridge']
    mode = st.radio('Entry financing',options,index=int(old_bridge.get('mode')=='bridge'),
                    horizontal=True,key=key+'-financing-mode')
    inputs = {}
    bridge_mode = mode==options[1]
    core = list(FIVE_YEAR_INPUTS)[:3 if bridge_mode else 4]
    for index,(column,label) in enumerate(zip(st.columns(len(core)),core)):
        with column:
            widget = f'{key}-five-year-input-{index}'
            default = defaults.get(label)
            if prefill and label in prefill and widget in st.session_state:
                default = None
            inputs[label] = st.number_input(label,value=default,format='%.3f',help=SCENARIO_HELP[label],key=widget)
    ev = profile_amount(case,'Asking price, EV (EUR thousand)')
    entry_ev = ev/1000 if ev is not None else None
    financing = {'mode':'manual','entry_ev':entry_ev,'manual_equity':inputs.get('Initial equity investment (€m)')}
    if bridge_mode:
        baseline_bridge = dict(zip(ENTRY_BRIDGE_FIELDS,[entry_ev,None,None,None]))
        bridge_inputs = {}
        for column,label,help_text in zip(st.columns(2),ENTRY_BRIDGE_FIELDS[:2],ENTRY_HELP[:2]):
            with column:
                bridge_inputs[label] = st.number_input(label,value=old_bridge.get('inputs',baseline_bridge).get(label),
                                                       format='%.3f',help=help_text,key=f'{key}-bridge-{label}')
        for column,label,help_text in zip(st.columns(2),ENTRY_BRIDGE_FIELDS[2:],ENTRY_HELP[2:]):
            with column:
                bridge_inputs[label] = st.number_input(label,value=old_bridge.get('inputs',baseline_bridge).get(label),
                                                       min_value=0.,format='%.3f',help=help_text,key=f'{key}-bridge-{label}')
        refinance = st.checkbox('Settle entry net debt at closing',value=old_bridge.get('refinance',True),
                                help='If unchecked, entry debt and cash stay with the company. Enter the expected debt at exit separately.',
                                key=key+'-refinance')
    with st.expander('Exit adjustments and return target'):
        st.caption('Enter expected debt at exit separately from acquisition debt. Blank cash and interim distributions assume €0.')
        for index,(column,label) in enumerate(zip(st.columns(4),OPTIONAL_SCENARIO_INPUTS)):
            with column:
                help_text = ('Enter the expected debt at exit, including zero if fully repaid.' if index==0 and bridge_mode
                             else SCENARIO_HELP[label])
                inputs[label] = st.number_input(label,value=defaults.get(label),format='%.3f',help=help_text,
                                                key=f'{key}-five-year-optional-{index}')
    if bridge_mode:
        financing = entry_financing(bridge_inputs,refinance,inputs['Exit debt (€m)'])
        inputs['Initial equity investment (€m)'] = financing['sponsor_equity']
        financing_table(financing)
    else:
        manual = financing['manual_equity']
        if entry_ev is not None and manual is not None:
            unbridged = entry_ev-manual
            financing['headline_ev_equity_difference'] = unbridged
            st.caption(f'Asking EV {amount(entry_ev," €m")} · manual sponsor equity {amount(manual," €m")}.')
            if unbridged>0:
                st.caption(f'{amount(unbridged," €m")} separates asking EV and sponsor equity before entry adjustments and fees. '
                           'Use the bridge to show how the acquisition is funded.')
    has_workbook_defaults = initial is None and not bridge_mode and not prefill and inputs==baseline
    adopted = not has_workbook_defaults
    if not adopted:
        adopted = st.checkbox('Use these illustrative assumptions for my scenario',key=key+'-adopt-defaults')
    gap = financing.get('gap')
    model_inputs = {**inputs,'Initial equity investment (€m)':None} if gap else inputs
    result = five_year_downside(case,model_inputs)
    if gap:
        result['gap'] = gap
    if not adopted:
        st.caption('Illustrative workbook defaults. Edit an input or select “Use these illustrative assumptions” to record a scenario.')
        return None
    if prefill:
        source = 'Saved AFTER range minima, with editable inputs'
    elif has_workbook_defaults:
        source = 'Illustrative workbook defaults adopted by the investor'
    elif initial and initial['inputs']==inputs and old_bridge==financing:
        source = 'BEFORE scenario retained'
    else:
        source = 'Investor scenario inputs'
    return {'inputs':inputs,'results':result,'financing':financing,'source':source}


def financing_table(financing):
    inputs = financing['inputs']
    items = [('Entry enterprise value',inputs.get(ENTRY_BRIDGE_FIELDS[0])),
             ('Entry net debt',inputs.get(ENTRY_BRIDGE_FIELDS[1])),
             ('Seller equity purchase price',financing.get('equity_purchase_price')),
             ('Entry net debt settled at closing',financing.get('net_debt_settlement')),
             ('Transaction costs',inputs.get(ENTRY_BRIDGE_FIELDS[2])),
             ('Total funding required',financing.get('total_uses')),
             ('Acquisition debt financing',inputs.get(ENTRY_BRIDGE_FIELDS[3])),
             ('Initial sponsor equity',financing.get('sponsor_equity'))]
    with st.expander('Acquisition sources and uses'):
        st.dataframe([{'Acquisition bridge':label,'Amount (€m)':value} for label,value in items],
                     hide_index=True,width='stretch')
        st.caption('Seller equity purchase price equals entry EV less entry net debt. Sponsor equity covers '
                   'the purchase price, closing debt settlement and fees after acquisition debt financing.')


def scenario_results(snapshot,*,saved=False):
    if snapshot is None:
        st.caption('No investor scenario recorded for this stage.')
        return
    result = snapshot['results']
    financing = snapshot.get('financing') or {}
    if financing.get('mode')=='bridge':
        if saved:
            financing_table(financing)
    else:
        st.caption('Illustrative returns on manually supplied equity. Acquisition funding and the exit debt balance need verification.')
        if saved and (difference:=financing.get('headline_ev_equity_difference',0))>0:
            st.caption(f'{amount(difference," €m")} separates asking EV and sponsor equity before entry adjustments and fees.')
    if result['moic'] is not None:
        equity = result['assumptions']['Invested equity (EUR thousand)']
        forecast = (('Year 5 revenue',result['exit_revenue']/1000,' €m'),
                    ('Year 5 EBITDA',result['exit_ebitda']/1000,' €m'),
                    ('Exit enterprise value',result['exit_ev']/1000,' €m'),
                    ('Exit equity proceeds',result['exit_equity']/1000,' €m'),
                    ('Initial sponsor equity',equity/1000,' €m'),
                    ('Downside MOIC',result['moic'],'×'),
                    ('Downside IRR',None if result['irr'] is None else 100*result['irr'],'%'))
        for batch in (forecast[:4],forecast[4:]):
            for column,(label,value,unit) in zip(st.columns(len(batch)),batch):
                column.metric(label, amount(value,unit))
        with st.expander('Return calculations and annual cash flows'):
            start = result['workbook_context']['Latest revenue']/1000
            st.caption(f'Starting revenue from latest actuals {amount(start," €m")}. Year 5 revenue compounds annual growth '
                       'for five years. Year 5 EBITDA applies the margin. Exit enterprise value multiplies EBITDA by the exit multiple.')
            st.caption('Exit equity proceeds equal exit enterprise value plus cash less debt, floored at zero. '
                       'MOIC divides total proceeds by initial equity. IRR uses the annual equity cash flows.')
            assumptions = result['assumptions']
            breakdown = (('Initial equity investment',equity),('Exit enterprise value',result['exit_ev']),
                         ('Exit debt',assumptions['Exit debt (EUR thousand)']),
                         ('Exit cash',assumptions['Exit cash (EUR thousand)']),
                         ('Exit equity proceeds',result['exit_equity']),
                         ('Total equity proceeds, including distributions',result['total_proceeds']))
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
            st.write(message)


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
    for metric, assumption, input_label, key in series:
        values = metrics.get(assumption,{})
        history,seller = values.get('History'),values.get('Seller plan')
        period = ''
        if historical:
            period = '–'.join(map(str,historical)) if key=='growth' else str(historical[-1])
        horizon = ''
        if forecast:
            horizon = f'{historical[-1]}–{forecast[-1]}' if key=='growth' and historical else str(forecast[-1])
        initial = before['inputs'].get(input_label) if before else None
        revised = after['inputs'].get(input_label) if after else None
        comparisons.append({
            'Assumption':metric,
            'Target history (%)':history,
            'Historical period':period,
            'Seller forecast (%)':seller,
            'Forecast period':horizon,
            'Investor BEFORE (%)':initial,
            'Investor AFTER (%)':revised,
            'AFTER minus seller (pp)':revised-seller if revised is not None and seller is not None else None,
        })
        cohorts = [row for row in explorer_rows(review,key) if row['Metric']==assumption]
        for cohort in cohorts:
            peer_rows.append({
                'Assumption':metric,'Group':cohort['NACE or related group'],
                'Revenue band':cohort['Starting revenue band'],'Accounting basis':cohort['Accounting basis'],
                'Period':cohort['Historical period'],'Companies':cohort['Companies'],
                'Comparability':cohort['Comparison'],'Source':cohort['Source'],
                'Median (%)':cohort['P50'],'P75 (%)':cohort['P75'],'P90 (%)':cohort['P90'],
            })
        median_groups = [row for row in cohorts if row['P50'] is not None]
        selected = min(median_groups,key=lambda row: (
            row['Comparison']!='Formal',
            row['Fallback level']=='Indicative prior-period reference',
            row['Level'] or 4,
        ),default=None)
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
    st.caption('Source for seller and target figures is the uploaded workbook. Growth is nominal annual '
               'CAGR. Historical margin is the latest actual and forecast margin is Year 5.')
    st.dataframe(comparisons,hide_index=True,width='stretch')
    if peer_rows:
        st.dataframe(peer_rows,hide_index=True,width='stretch')
    available = {row['Assumption'] for row in peer_rows}
    for metric, *_ in series:
        if metric not in available:
            st.caption(f'{metric} · No qualifying Orbis peer group available.')
    st.caption('Conservative reference uses the lower of target history and the selected peer median. '
               'When only one is available, it uses that figure. Formal matches take priority, and '
               'indicative cohorts are labelled. These are reference points. Your inputs control the calculation.')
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


def scenario_snapshot_rows(before,after):
    """Summarize saved scenario inputs and results for comparison and export."""
    metrics = {'Year 5 revenue (€m)':('exit_revenue',.001),'Year 5 EBITDA (€m)':('exit_ebitda',.001),
               'Exit enterprise value (€m)':('exit_ev',.001),'Exit equity proceeds (€m)':('exit_equity',.001),
               'Downside MOIC (×)':('moic',1),
               'Downside IRR (%)':('irr',100)}
    rows = []
    for label in (*FIVE_YEAR_INPUTS,*ENTRY_BRIDGE_FIELDS,*OPTIONAL_SCENARIO_INPUTS,*metrics):
        row = {'Item':label}
        for stage,snapshot in (('Investor BEFORE',before),('Investor AFTER',after)):
            value = None
            if snapshot:
                if label in metrics:
                    field,scale = metrics[label]
                    result = snapshot['results'].get(field)
                    value = result*scale if result is not None else None
                elif label in ENTRY_BRIDGE_FIELDS:
                    value = (snapshot.get('financing') or {}).get('inputs',{}).get(label)
                else:
                    value = snapshot['inputs'].get(label)
            row[stage] = value
        left,right = row['Investor BEFORE'],row['Investor AFTER']
        row['Change (AFTER − BEFORE)'] = right-left if left is not None and right is not None else None
        rows.append(row)
    return rows
