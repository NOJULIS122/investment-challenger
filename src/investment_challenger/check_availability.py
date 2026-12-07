"""Availability and reliability rules for the seven investor checks."""
from math import isfinite

CHECK_INPUTS = {
    'growth': ('Revenue growth', 'Positive latest actual and Year 5 revenue'),
    'margin': ('EBITDA margin', 'Year 5 EBITDA and positive revenue'),
    'staff': ('Staff costs', 'Year 5 staff costs and positive revenue'),
    'materials': ('Material costs', 'Year 5 material costs and positive revenue'),
    'other_costs': ('Other operating expenses', 'Year 5 other operating expenses and positive revenue'),
    'productivity': ('Staff productivity', 'Year 5 headcount and positive revenue'),
    'capex': ('Investment', 'Year 5 CAPEX and positive revenue'),
    'nwc': ('Working capital', 'Opening trade balances, annual movements and positive Year 5 revenue'),
    'cash_flow': ('Cash flow', 'Comparable seller FCFF and the inputs for independent FCFF'),
}


def inconsistent_inputs(case):
    """Apply the existing workbook reconciliations to affected forecast inputs."""
    final = case.plan.index[-1]
    opening = case.actuals.index[-1]
    reconciliations = [line for line in case.source.findings if ': rebuilt ' in line]
    failures = {}
    if any(line.startswith(f'{opening} Plan opening Revenue:') for line in reconciliations):
        failures['growth'] = 'Opening revenue in the plan does not reconcile to historical revenue.'
    if any(line.startswith(f'{final} Forecast EBITDA:') for line in reconciliations):
        failures.update(margin='Year 5 EBITDA does not reconcile to its components.',
                        cash_flow='Year 5 EBITDA does not reconcile to its components.')
    if any(line.startswith((f'{final} Forecast EBIT:',f'{final} Forecast simple FCF:'))
           for line in reconciliations):
        failures['cash_flow'] = 'Year 5 EBIT or seller cash flow does not reconcile to its components.'
    return failures


def missing_fields(case, key):
    """Identify missing or unusable inputs for an unavailable core check."""
    opening, closing = case.actuals.iloc[-1],case.plan.iloc[-1]
    actual_year, year = case.actuals.index[-1],case.plan.index[-1]
    required = [(closing,'Revenue',f'{year} forecast revenue',lambda v: v>0)]
    if key=='growth':
        required.append((opening,'Revenue',f'{actual_year} actual revenue',lambda v: v>0))
    elif key in ('margin','staff','materials','other_costs','productivity','capex'):
        field,label,valid = {
            'margin':('EBITDA','EBITDA',lambda v: True),
            'staff':('Staff costs','staff costs',lambda v: v>=0),
            'materials':('Material costs','material costs',lambda v: v>=0),
            'other_costs':('Other costs','other operating expenses',lambda v: v>=0),
            'productivity':('Employees','year-end headcount',lambda v: v>0),
            'capex':('CAPEX','CAPEX',lambda v: v>=0),
        }[key]
        required.append((closing,field,f'{year} forecast {label}',valid))
    elif key=='nwc':
        required.extend((opening,field,f'{actual_year} actual {field.lower()}',lambda v: True)
                        for field in ('Inventory','Trade receivables','Trade payables'))
        required.extend((row,'Change in trade NWC',f'{yr} forecast change in trade NWC',lambda v: True)
                        for yr,row in case.plan.iterrows())
    elif key=='cash_flow':
        required = [(closing,field,f'{year} forecast {field}',valid) for field,valid in (
            ('Seller FCFF',lambda v: True),('EBIT',lambda v: True),('Tax rate',lambda v: 0<=v<=1),
            ('D&A',lambda v: v>=0),('CAPEX',lambda v: v>=0),('Change in operating NWC',lambda v: True))]
    return [label for row,field,label,valid in required
            if (value:=row.get(field)) is None or not isfinite(value) or not valid(value)]


def availability(case, actual, planned, final_kpis, failures, working_capital_review):
    """Determine assessment eligibility from the workbook alone, before peer results."""
    results = {}
    for key,(name,required) in CHECK_INPUTS.items():
        gap = failures.get(key)
        if gap:
            status = 'Unsupported'
        elif key=='cash_flow' and final_kpis['FCFF difference'] is None:
            status = 'Partial' if any(final_kpis.get(field) is not None for field in
                                      ('Seller simple FCF','Seller FCFF','FCFF','FCFF using trade NWC proxy')) else 'Unsupported'
            gap = ('A comparable difference requires the seller’s FCFF and an independent calculation using '
                   'after-tax EBIT, full D&A, CAPEX and the change in operating working capital.')
        elif planned[key] is None:
            status = 'Partial' if key=='nwc' and working_capital_review else 'Unsupported'
            gap = required + ' are required.'
        elif key=='capex' and actual[key] is None:
            status = 'Partial'
            gap = 'Historical CAPEX / revenue is needed to assess the change in investment intensity.'
        else:
            status = 'Available'
        if gap and (fields:=missing_fields(case,key)):
            gap = 'Missing or unsuitable workbook inputs · ' + ', '.join(fields) + '.'
            if key in failures or key=='cash_flow':
                reason = failures.get(key,'A comparable difference requires the same FCFF definition.')
                gap = reason + ' ' + gap
        results[key] = {'Check':name,'Status':status,'Gap':gap,'Scored':status=='Available'}
    return results
