"""Expandable detail for the three deal rows in the assessment table."""
import pandas as pd
import streamlit as st

from .deal_review import REVIEW_DECISIONS, asking_price, reviewed_ebitda
from .financial_review import FIVE_YEAR_INPUTS, OPTIONAL_SCENARIO_INPUTS, five_year_defaults, five_year_downside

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


def scenario_details(case,key):
    with st.expander('Calculate a downside scenario',expanded=True):
        st.caption('Five-year hold. Seller forecasts and deal assumptions are prefilled where available. '
                   'Edit the inputs to recalculate.')
        defaults = five_year_defaults(case)
        inputs = {}
        for index,(column,label) in enumerate(zip(st.columns(4),FIVE_YEAR_INPUTS)):
            with column:
                inputs[label] = st.number_input(label,value=defaults[label],format='%.2f',
                                                key=f'{key}-five-year-input-{index}')
        with st.expander('Exit adjustments and return target'):
            st.caption('Blank exit debt, exit cash and interim distributions assume €0. '
                       'Enter a return target to compare against the scenario IRR.')
            for index,(column,label) in enumerate(zip(st.columns(4),OPTIONAL_SCENARIO_INPUTS)):
                with column:
                    inputs[label] = st.number_input(label,value=defaults[label],format='%.2f',
                                                    key=f'{key}-five-year-optional-{index}')
        result = five_year_downside(case,inputs)
        if result['moic'] is not None:
            starting_revenue = result['workbook_context']['Latest revenue']*1000
            st.caption(f'Starting revenue from latest actuals · {amount(starting_revenue," €")}')
            forecast = (('Year 5 revenue',result['exit_revenue']*1000,' €'),
                        ('Year 5 EBITDA',result['exit_ebitda']*1000,' €'),
                        ('Exit enterprise value',result['exit_ev']*1000,' €'),
                        ('Downside MOIC',result['moic'],'×'),
                        ('Downside IRR',None if result['irr'] is None else 100*result['irr'],'%'))
            for column,(label,value,unit) in zip(st.columns(len(forecast)),forecast):
                column.metric(label, amount(value,unit))
            st.caption('Year 5 revenue compounds starting revenue for five years. Year 5 EBITDA applies the '
                       'margin to that revenue. Exit enterprise value multiplies EBITDA by the exit multiple.')
            st.caption('Exit equity proceeds equal exit enterprise value plus cash less debt, floored at zero. '
                       'MOIC divides total proceeds by initial equity. IRR uses the annual equity cash flows below.')
            st.dataframe([{'Year':year,'Investor cash flow (€)':value*1000}
                          for year,value in enumerate(result['annual_cash_flows'])],hide_index=True,width='stretch')
        if result['gap']:
            st.caption(result['gap'])
        if result['gap_pp'] is not None:
            target = result['assumptions']['Required return (%)']
            message = f"IRR vs {target:.2f}% target · {result['gap_pp']:+.2f} percentage points"
            if result['gap_pp'] < 0:
                st.warning(message)
            else:
                st.write(message)
