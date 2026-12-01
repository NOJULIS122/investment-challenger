"""Expandable detail for the three deal rows in the assessment table."""
import pandas as pd
import streamlit as st

from .deal_review import REVIEW_DECISIONS, asking_price, reviewed_ebitda
from .financial_review import downside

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


def scenario_details(case,deal,key):
    with st.expander('Calculate a downside scenario'):
        st.caption('Use lower growth, lower margin or both. Starting revenue comes from the latest actuals. '
                   'Annual distributions are received at year-end and any exit proceeds are received in the final year. '
                   'Enter zero explicitly for debt, cash or distributions if none are assumed.')
        defaults = deal['scenario']['assumptions']
        with st.form(key+'-scenario'):
            inputs = {}
            columns = st.columns(3)
            for i,(label,value) in enumerate(defaults.items()):
                with columns[i%3]:
                    inputs[label] = st.number_input(label,value=value,format='%.2f',key=f'{key}-scenario-{i}')
            submitted = st.form_submit_button('Calculate downside')
        if submitted:
            # Empty values remain missing, including deliberately cleared workbook inputs.
            st.session_state[key+'-downside'] = downside(case,inputs,replace_inputs=True)
        result = st.session_state.get(key+'-downside',deal['scenario'])
        if result['moic'] is not None:
            st.write(f"MOIC {amount(result['moic'],'×')} · IRR "
                     f"{amount(None if result['irr'] is None else 100*result['irr'],'%')}")
            st.caption(f"Exit revenue {amount(result['exit_revenue'])} · Exit EBITDA {amount(result['exit_ebitda'])} · "
                       f"Exit EV {amount(result['exit_ev'])} · Total equity proceeds {amount(result['total_proceeds'])}")
            st.dataframe([{'Year':year,'Investor cash flow (€k)':value}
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
