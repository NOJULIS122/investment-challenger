"""Review possible entry mistakes separately from hard input constraints."""
from math import isfinite

NONNEGATIVE = {'staff','productivity','capex','asking_price','downside'}


def range_error(metric, lower, upper):
    if lower is None or upper is None or not all(isfinite(x) for x in (lower,upper)):
        return 'Enter both minimum and maximum as finite numbers.'
    if lower>upper:
        return 'Minimum must be at or below maximum.'
    if metric in NONNEGATIVE and lower<0:
        return 'Use a nonnegative range for this measure.'
    if metric=='growth' and lower<=-100:
        return 'Annual revenue growth must be greater than −100%.'
    return ''


def range_warnings(unit,bounds,rating,seller,history,peer=None):
    """Use conservative scale checks so legitimate downside opinions can be saved."""
    lower,upper = bounds
    anchors = [abs(value) for value in (seller,history) if value is not None and value!=0]
    endpoint = max(abs(lower),abs(upper))
    warnings = []
    if unit.startswith(('€','EUR')) and anchors:
        if endpoint<=min(anchors)/10 or (min(abs(lower),abs(upper))>=max(anchors)*10 and lower*upper>0):
            warnings.append('Possible unit or decimal error.')
    low = False
    if unit=='%' and seller is not None and seller>0 and seller-upper>=3 and upper<=seller/2:
        low = True
        warnings.append(f'Even the top of your range ({upper:g}%) is {seller-upper:.2f} percentage points '
                        'below the seller forecast. What evidence supports this lower assumption?')
    if unit=='%' and peer:
        p25 = (peer.get('Distribution') or {}).get('P25')
        if p25 is None:
            p25 = peer.get('P25')
        if p25 is not None and p25-upper>=3:
            low = True
            basis = 'indicative peer group' if peer.get('Accounting comparability')!='Formal' else 'matched peer group'
            warnings.append(f'Your whole range is below P25 ({p25:.2f}%) for the {basis} '
                            f'(n={peer["Valid peers"]}). What explains the difference?')
    if rating==1 and seller is not None:
        distance = max(lower-seller,seller-upper,0)
        floor = 10 if unit=='%' else (0.5 if unit=='×' else None)
        threshold = max(abs(seller)*.5,floor or 0)
        if distance>0 and (distance>=threshold or low):
            warnings.append('Your range differs substantially from the seller figure. Confirm your concern rating of 1.')
    return warnings


def downside_prefill(ranges):
    fields = {'growth':'Annual revenue growth (%)','margin':'Year 5 EBITDA margin (%)'}
    return {field:ranges[metric][0] for metric,field in fields.items() if metric in ranges}


def downside_warnings(scenario,seller,workbook_defaults,asking_ev,entry_multiple=None):
    """Review case-specific inconsistencies without overriding a scenario."""
    inputs, results = scenario['inputs'],scenario['results']
    if (results.get('gap') or '').startswith('Invalid scenario inputs'):
        return []
    warnings = []
    comparisons = [('Annual revenue growth (%)','growth','Revenue growth'),
                   ('Year 5 EBITDA margin (%)','margin','Year 5 EBITDA margin')]
    operating = []
    for label,key,description in comparisons:
        value,base = inputs.get(label),seller.get(key)
        if value is not None and base is not None:
            operating.append((value,base))
            if value>base+.05:
                warnings.append(f'{description} is above the seller forecast ({value:g}% vs {base:.2f}%). '
                                'What makes this a downside assumption?')
            elif base>0 and value<=base/2 and base-value>=3:
                warnings.append(f'{description} is substantially below the seller forecast ({value:g}% vs {base:.2f}%). '
                                'What stress or evidence supports it?')
    if results.get('moic') is not None and len(operating)==2 and all(abs(v-b)<=.05 for v,b in operating):
        warnings.append('Growth and margin match the seller forecast. Which input is intended to stress the case?')
    multiple = 'Exit EBITDA multiple (×)'
    if inputs.get(multiple) is not None and workbook_defaults.get(multiple) is not None:
        if inputs[multiple]>workbook_defaults[multiple]:
            warnings.append(f'The exit multiple exceeds the workbook assumption ({inputs[multiple]:g}× vs '
                            f'{workbook_defaults[multiple]:g}×). What supports the higher exit valuation?')
    elif inputs.get(multiple) is not None and entry_multiple and inputs[multiple]>=entry_multiple*2:
        warnings.append(f'The exit multiple is at least twice the indicative asking multiple ({entry_multiple:.2f}×). '
                        'What supports that higher valuation in a downside case?')
    equity = inputs.get('Initial equity investment (€m)')
    if equity is not None and equity>0 and asking_ev is not None and asking_ev>0 and equity*1000<asking_ev*.01:
        warnings.append('Initial equity is below 1% of the asking enterprise value. Verify the €m input and explain funding.')
    if results.get('exit_equity')==0:
        warnings.append('The scenario leaves zero equity proceeds at exit. Check the operating and financing assumptions.')
    return warnings
