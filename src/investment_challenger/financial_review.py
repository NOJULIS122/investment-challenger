"""Workbook-backed detail for the ten Draft 2 checks."""
from math import isfinite

from . import calculations as c


def year_kpis(case):
    rows = []
    prior = None
    trade = None
    for kind, frame in [('Actual', case.actuals), ('Plan', case.plan)]:
        for year, row in frame.iterrows():
            rev = row.get('Revenue')
            if kind == 'Actual':
                prior_trade = clean(trade)
                trade = row.get('Inventory') + row.get('Trade receivables') - row.get('Trade payables')
                change = trade - prior_trade if prior_trade is not None else None
            else:
                change = row.get('Change in trade NWC', float('nan'))
                if trade is not None:
                    trade += change
            def pct(result):
                return None if result.value is None else 100*result.value
            rows.append({'Year':int(year),'Period':kind,'Revenue':clean(rev),'EBITDA':clean(row.get('EBITDA')),
                         'Revenue growth (%)':pct(c.revenue_cagr(prior,rev,1)),
                         'CAPEX (€k)':clean(row.get('CAPEX')),'Depreciation (€k)':clean(row.get('Depreciation')),
                         'EBIT (€k)':clean(row.get('EBIT')),'D&A (€k)':clean(row.get('D&A')),
                         'Operating NWC change (€k)':clean(row.get('Change in operating NWC')),
                         'Operating tax rate (%)':None if clean(row.get('Tax rate')) is None else 100*row['Tax rate'],
                         'EBITDA margin (%)':pct(c.ebitda_margin(row.get('EBITDA'),rev)),
                         'EBIT margin (%)':pct(c.ebitda_margin(row.get('EBIT'),rev)),
                         'Staff costs (%)':pct(c.staff_cost_ratio(row.get('Staff costs'),rev)),
                         'Other operating costs (%)':pct(c.staff_cost_ratio(row.get('Other costs'),rev)),
                         'Material costs (%)':pct(c.material_cost_ratio(row.get('Material costs'),rev)),
                         'CAPEX (%)':pct(c.capex_revenue_ratio(row.get('CAPEX'),rev)),
                         'CAPEX / depreciation':c.capex_depreciation_ratio(row.get('CAPEX'),row.get('Depreciation')).value,
                         'Revenue per employee':c.revenue_per_employee(rev,row.get('Employees')).value,
                         'Trade NWC balance (€k)':clean(trade),
                         'Annual change in trade NWC (€k)':clean(change),
                         'Trade NWC (%)':100*trade/rev if clean(trade) is not None and clean(rev) and rev>0 else None,
                         'Seller simple FCF':clean(row.get('Seller simple FCF')),
                         'Seller FCFF':clean(row.get('Seller FCFF')),
                         'FCFF':c.fcff(row.get('EBIT'),row.get('Tax rate'),row.get('D&A'),row.get('CAPEX'),
                                       row.get('Change in operating NWC')).value})
            da = clean(row.get('D&A'))
            rows[-1]['FCFF using trade NWC proxy'] = c.fcff(
                row.get('EBIT'), row.get('Tax rate'),
                row.get('Depreciation') if da is None else da, row.get('CAPEX'),
                row.get('Change in trade NWC')).value
            independent, seller = rows[-1]['FCFF'], rows[-1]['Seller FCFF']
            rows[-1]['FCFF difference'] = independent-seller if None not in (independent,seller) else None
            simple = [clean(row.get(field)) for field in ('EBITDA','CAPEX','Change in trade NWC','Seller cash taxes')]
            rows[-1]['Recalculated simple FCF'] = simple[0]-sum(simple[1:]) if None not in simple else None
            prior=rev
    return rows


def clean(value):
    return float(value) if value is not None and isfinite(value) else None


def fcff_reconciliation(final):
    """Compare like-for-like cash flow and separate rounding from a material gap."""
    seller,independent = final.get('Seller FCFF'),final.get('FCFF')
    difference = independent-seller if seller is not None and independent is not None else None
    percentage = 100*difference/abs(seller) if difference is not None and seller else None
    threshold = max(1.,abs(seller)*.01) if difference is not None else None
    status = ('Cannot check' if difference is None else 'Review' if abs(difference)>threshold else 'No warning')
    return {'seller':seller,'independent':independent,'difference':difference,'percentage':percentage,
            'threshold':threshold,'status':status}


def cost_effect(history, forecast, revenue):
    """Isolate a cost-ratio movement on the same Year 5 revenue base."""
    if history is None or forecast is None or revenue is None or revenue<=0:
        return None
    return (history-forecast)*revenue/100


def profile_amount(case, label):
    try:
        return clean(float(case.source.profile.get(label)))
    except (TypeError,ValueError):
        return None


FIVE_YEAR_INPUTS = {
    'Annual revenue growth (%)':'Downside revenue growth (%)',
    'Year 5 EBITDA margin (%)':'Downside EBITDA margin (%)',
    'Exit EBITDA multiple (×)':'Exit multiple',
    'Initial equity investment (€m)':'Invested equity (EUR thousand)',
}
OPTIONAL_SCENARIO_INPUTS = {
    'Exit debt (€m)':'Exit debt (EUR thousand)',
    'Exit cash (€m)':'Exit cash (EUR thousand)',
    'Annual interim distributions (€m)':'Annual interim distributions (EUR thousand)',
    'Required return (%)':'Required return (%)',
}


def five_year_defaults(case):
    """Use seller forecasts for operating assumptions and explicit workbook deal inputs."""
    opening,closing = case.actuals.iloc[-1],case.plan.iloc[-1]
    growth = c.revenue_cagr(opening['Revenue'],closing['Revenue'],5).value
    margin = c.ebitda_margin(closing['EBITDA'],closing['Revenue']).value
    defaults = {}
    for label,field in {**FIVE_YEAR_INPUTS,**OPTIONAL_SCENARIO_INPUTS}.items():
        value = profile_amount(case,field)
        defaults[label] = value/1000 if value is not None and label.endswith('(€m)') else value
    if growth is not None:
        defaults['Annual revenue growth (%)'] = growth*100
    if margin is not None:
        defaults['Year 5 EBITDA margin (%)'] = margin*100
    return defaults


ENTRY_VALUE = 'Entry enterprise value (€m)'
ENTRY_FEES = 'Transaction costs (€m)'
ENTRY_DEBT = 'Acquisition debt financing (€m)'
SPONSOR_EQUITY = 'Initial equity investment (€m)'
ENTRY_EXISTING_DEBT = 'Entry debt to settle (€m)'
ENTRY_CASH = 'Entry cash acquired (€m)'
HOLDING_PERIOD = 'Holding period (years)'


def acquisition_bridge(financing):
    """Reconcile the equity purchase, debt settlement, fees and sources in euros millions."""
    ev,fees,debt,cash = (financing.get(field) for field in (ENTRY_VALUE,ENTRY_FEES,ENTRY_EXISTING_DEBT,ENTRY_CASH))
    equity_mode = financing.get('mode')=='equity'
    source = SPONSOR_EQUITY if equity_mode else ENTRY_DEBT
    amount = financing.get(source)
    bridge = {'entry_ev':ev,'fees':fees,'entry_debt':debt,'entry_cash':cash,'entry_net_debt':None,
              'seller_equity_price':None,'cash_used':None,'total_uses':None,'acquisition_debt':None,
              'sponsor_equity':None,'gap':None}
    values = ((ENTRY_VALUE,ev),(ENTRY_FEES,fees),(ENTRY_EXISTING_DEBT,debt),(ENTRY_CASH,cash),(source,amount))
    missing = [field for field,value in values if value is None]
    if missing:
        return {**bridge,'gap':'Missing scenario inputs · '+', '.join(missing)+'.'}
    if not all(isfinite(value) and value>=0 for _,value in values) or ev<=0:
        return {**bridge,'gap':'Invalid scenario inputs · Entry EV must be positive and transaction costs, debt, cash and funding must be nonnegative.'}
    net_debt = debt-cash
    price = ev-net_debt
    uses = price+debt+fees
    cash_used = cash if financing.get('apply_entry_cash',False) else 0
    external = uses-cash_used
    equity,loan = (amount,external-amount) if equity_mode else (external-amount,amount)
    if not isfinite(uses) or price<0 or equity<=0 or loan < -1e-9:
        return {**bridge,'gap':'Invalid scenario inputs · The equity purchase price and acquisition debt must be nonnegative, and sponsor equity must be positive.'}
    return {**bridge,'entry_net_debt':net_debt,'seller_equity_price':price,'cash_used':cash_used,
            'total_uses':uses,'acquisition_debt':max(0,loan),'sponsor_equity':equity}


def five_year_downside(case, inputs, *, financing=None):
    """Convert editable euro millions to the existing model's euro thousands."""
    fields = {**FIVE_YEAR_INPUTS,**OPTIONAL_SCENARIO_INPUTS}
    overrides = {HOLDING_PERIOD:inputs.get(HOLDING_PERIOD,5)}
    bridge = acquisition_bridge(financing) if financing is not None else None
    for label,field in fields.items():
        value = bridge['sponsor_equity'] if bridge is not None and label==SPONSOR_EQUITY else inputs.get(label)
        overrides[field] = value*1000 if value is not None and label.endswith('(€m)') else value
    result = downside(case,overrides,replace_inputs=True)
    if bridge is not None:
        result['acquisition_bridge'] = bridge
        if bridge['gap']:
            result['gap'] = bridge['gap']
    if result['gap']:
        for label,field in fields.items():
            if label!=field:
                result['gap'] = result['gap'].replace(field,label)
        if overrides['Required return (%)'] is None and result['irr'] is not None:
            result['gap'] = None
    return result


def downside(case, overrides=None, *, replace_inputs=False):
    """Apply explicit deal inputs from the workbook, keeping exit assumptions visible."""
    keys = ['Invested equity (EUR thousand)','Holding period (years)','Exit multiple',
            'Exit debt (EUR thousand)','Exit cash (EUR thousand)','Annual interim distributions (EUR thousand)',
            'Downside revenue growth (%)','Downside EBITDA margin (%)','Required return (%)']
    assumptions = dict.fromkeys(keys) if replace_inputs else {key:profile_amount(case,key) for key in keys}
    assumptions.update({k:v for k,v in (overrides or {}).items()
                        if k in assumptions and type(v) in (int,float) and isfinite(v)})
    equity, years, multiple, debt, cash, distributions, growth, margin, target = assumptions.values()
    result = dict(assumptions=assumptions, scenario_overrides=overrides or {}, moic=None, irr=None, gap_pp=None, gap=None,
                  workbook_context={'Asking EV':profile_amount(case,'Asking price, EV (EUR thousand)'),
                                    'Latest revenue':clean(case.actuals.iloc[-1]['Revenue']),
                                    'Buyer-normalised EBITDA':case.source.number('EBITDA adjustments','Normalised EBITDA',len(case.source.line('EBITDA adjustments','Normalised EBITDA'))-1),
                                    'Latest net debt including debt-like items':case.source.number('Net debt & NWC','Net debt incl. debt-like items',len(case.actuals)-1),
                                    'Final forecast revenue':clean(case.plan.iloc[-1]['Revenue'])},
                  data_status='Requires equity, holding period, exit multiple, exit debt and cash, distributions, growth and margin.')
    revenue = clean(case.actuals.iloc[-1]['Revenue'])
    missing = [key for key,value in assumptions.items() if value is None and key!='Required return (%)']
    if revenue is None:
        missing.append('Latest reported revenue')
    rules = {
        'Holding period (years)': years is None or (0<years<=30 and float(years).is_integer()),
        'Invested equity (EUR thousand)': equity is None or equity>0,
        'Exit multiple': multiple is None or multiple>0,
        'Downside revenue growth (%)': growth is None or growth>-100,
        'Downside EBITDA margin (%)': margin is None or margin>=0,
        'Annual interim distributions (EUR thousand)': distributions is None or distributions>=0,
        'Exit debt (EUR thousand)': debt is None or debt>=0,
        'Exit cash (EUR thousand)': cash is None or cash>=0,
        'Required return (%)': target is None or target>-100,
        'Latest reported revenue': revenue is None or revenue>0,
    }
    invalid = [key for key,valid in rules.items() if not valid]
    if invalid:
        result['gap'] = 'Invalid scenario inputs · ' + ', '.join(invalid) + '.'
        return result
    if missing:
        result['gap'] = 'Missing scenario inputs · ' + ', '.join(missing) + '.'
        return result
    try:
        year5_revenue = revenue*(1+growth/100)**5
        year5_ebitda = year5_revenue*margin/100
        exit_revenue = revenue*(1+growth/100)**years
        exit_ebitda = exit_revenue*margin/100
        exit_ev = exit_ebitda*multiple
        exit_equity = max(0,exit_ev-debt+cash)
        flows = [-equity]+[distributions]*int(years)
        flows[-1] += exit_equity
        proceeds = sum(flows[1:])
        if not all(isfinite(x) for x in (year5_revenue,year5_ebitda,exit_revenue,exit_ebitda,exit_ev,proceeds)):
            raise OverflowError
    except OverflowError:
        result['gap'] = 'Scenario values exceed a supported numerical range. Check growth and exit assumptions.'
        return result
    result.update(moic=c.moic(proceeds,equity).value,irr=c.irr(flows).value,
                  year5_revenue=year5_revenue,year5_ebitda=year5_ebitda,
                  exit_revenue=exit_revenue,exit_ebitda=exit_ebitda,exit_ev=exit_ev,
                  exit_equity=exit_equity,total_proceeds=proceeds,annual_cash_flows=flows,
                  data_status='Calculated from explicit scenario inputs.')
    if result['irr'] is None:
        result['gap'] = 'IRR requires a positive cash inflow. This scenario returns no equity proceeds.'
    elif target is None:
        result['gap'] = 'A valid Required return (%) is needed to compare scenario IRR to the investor target.'
    else:
        result['gap_pp']=result['irr']*100-target
    return result


def detailed_checks(case, actual, planned, peers, kpis, *, working_capital_review=False, inconsistent_cash_flow=False):
    peer_map = {}
    for candidate in peers:
        key = candidate['Key']
        if (key not in peer_map or candidate.get('Accounting comparability')=='Formal'
                or (not peer_map[key].get('Valid peers') and candidate.get('Valid peers'))):
            peer_map[key] = candidate
    def row(name, key, start, end, explanation, question, *, status=None):
        peer = peer_map.get(key)
        return {'Check':name,'Historical result':start,'Seller assumption / metric':end,
                'Status':status or (peer['Status'] if peer and peer['Status']!='Cannot check'
                                    else ('Review' if end is not None else 'Cannot check')),
                'Peer source':peer.get('Source') if peer else None,
                'Valid peers':peer.get('Valid peers') if peer else None,
                'Peer basis':peer.get('Comparison basis') if peer else None,
                'Peer period':peer.get('Benchmark period',peer.get('Period')) if peer else None,
                'Peer interpretation':peer.get('Reason') if peer else None,
                'Peer cutoffs':', '.join(f'{name} {value:.3f}' for name,value in (peer or {}).items()
                                       if name[0:1]=='P' and name[1:].isdigit() and value is not None) or None,
                'Data availability':'Missing required metric' if end is None else 'Metric available',
                'Explanation':explanation,'Question for the seller':question}
    rows = [
        row('1 · Revenue growth','growth',actual['growth'],planned['growth'],
            'Nominal annual growth. The historical period is displayed above the comparisons.',
            'What contracts, customers and capacity support the growth plan?'),
        row('2 · EBITDA margin','margin',actual['margin'],planned['margin'],
            f"Planned margin change: {planned['margin_change']:.2f} percentage points." if planned['margin_change'] is not None else 'Margin change requires both endpoint values.',
            'What evidence supports the pricing and cost assumptions behind the improvement?'),
        *[row('3 · '+label,key,actual[key],planned[key],'Compare the final-year cost share with actuals and the peer lower tail where available.',
              'Which operating changes support the planned cost share?')
          for key,label in [('staff','Staff costs'),('materials','Material costs')]],
        row('4 · Staff productivity','productivity',actual['productivity'],planned['productivity'],
            'Revenue per year-end employee. An absent forecast headcount prevents a comparison.',
            'What year-end headcount is planned for each forecast year, and what hiring or automation supports the implied revenue per employee?'),
        row('5 · Investment','capex',actual['capex'],planned['capex'],
            f"CAPEX/depreciation from latest actual to final plan: {kpis[len(case.actuals)-1]['CAPEX / depreciation']} → {kpis[-1]['CAPEX / depreciation']}.",
            'Which investments or existing spare capacity support the expansion?'),
        row('6 · Trade working capital','nwc',actual['nwc'],planned['nwc'],
            'Sales grow while the plan assumes zero additional trade working capital in every year.'
            if working_capital_review else 'Uses the opening trade balance and supplied annual movements.',
            ('What inventory levels, customer payment days and supplier terms support flat working capital? '
             if working_capital_review else 'What inventory levels, customer payment days and supplier terms support the planned balance? ')
            +
            'How will you finance seasonal or incremental needs? Can you share a monthly cash plan, '
            'ageing schedules and contract terms?',
            status='Review' if working_capital_review else None),
    ]
    first_year = kpis[len(case.actuals)-1]
    rows.insert(4,row('3 · Other operating costs',None,first_year['Other operating costs (%)'],kpis[-1]['Other operating costs (%)'],
                      'Compare the final-year cost share with historical operating costs.',
                      'Which operating changes support the planned cost share?'))
    last = case.plan.iloc[-1]
    seller_fcff = clean(last.get('Seller FCFF'))
    independent = kpis[-1]['FCFF']
    diff = independent-seller_fcff if independent is not None and seller_fcff is not None else None
    proxy = kpis[-1]['FCFF using trade NWC proxy']
    seller_simple = kpis[-1]['Seller simple FCF']
    display = lambda x: 'unavailable' if x is None else f'{x:,.3f}'
    if inconsistent_cash_flow:
        independent,proxy,diff = None,None,None
    rows.append(row('7 · Cash flow','cash_flow',None,independent if independent is not None else proxy,
                    f'Final-year seller simple FCF: {display(seller_simple)}. Independent full FCFF: {display(independent)}. '
                    f'FCFF using trade NWC and, where needed, planned depreciation as a D&A proxy: {display(proxy)}. '
                    + ('Comparable seller FCFF was not supplied. ' if seller_fcff is None else f'Seller FCFF: {display(seller_fcff)}. ')
                    + (f'Comparable FCFF difference: {display(diff)}. ' if diff is not None else '')
                    + 'Seller simple FCF uses the seller’s tax and trade NWC assumptions. The proxy uses operating tax and trade NWC. Amounts are EUR thousands.',
                    'Can you supply comparable seller FCFF and the full operating working-capital movements?',
                    status=fcff_reconciliation(kpis[-1])['status']))
    if diff is not None:
        rows[-1]['Data availability'] = 'Like-for-like FCFF available'
    return rows
