"""Review possible entry mistakes separately from hard input constraints."""
from math import isfinite

from .config import MIN_PEERS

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


def range_warnings(unit,bounds,rating,seller,history,peer=None,*,seller_risk='high'):
    """Flag entire ranges that depart materially from like-for-like references."""
    lower,upper = bounds
    references = [(label,value) for label,value in (('seller figure',seller),('company history',history))
                  if value is not None and isfinite(value)]
    anchors = [abs(value) for _,value in references if value]
    warnings = []
    money = unit.startswith(('€','EUR'))
    if money and anchors and lower*upper>=0 and (lower or upper):
        if max(abs(lower),abs(upper))<=min(anchors)/10 or min(abs(lower),abs(upper))>=max(anchors)*10:
            warnings.append(f'Possible unit or decimal error. Verify that you entered the amount in {unit}.')

    def value_label(value):
        return f'{value:,.2f}{unit}' if unit in ('%','×') else f'{value:,.2f} {unit}'

    seller_differs = False
    for direction,endpoint,sign in (('below',upper,1),('above',lower,-1)):
        floor = 3 if unit=='%' else .5 if unit=='×' else .01
        divergent = [(label,value) for label,value in references
                     if sign*(value-endpoint)>=max(floor,abs(value)*.5)]
        if divergent:
            points = ' and '.join(f'{label} ({value_label(value)})' for label,value in divergent)
            warnings.append(f'Your entire range is materially {direction} the {points}.')
            risk_direction = 'below' if seller_risk=='high' else 'above'
            seller_differs |= direction==risk_direction and any(label=='seller figure' for label,_ in divergent)
        if not peer or (peer.get('Valid peers') or 0)<MIN_PEERS:
            continue
        extreme,quartile = ('P10','P25') if sign==1 else ('P90','P75')
        cuts = peer.get('Distribution') or {}
        for percentile,absolute,relative in ((extreme,1,.05),(quartile,3,.25)):
            cutoff = cuts.get(percentile,peer.get(percentile))
            if cutoff is None or not isfinite(cutoff):
                continue
            floor = absolute if unit=='%' else .5 if unit=='×' else .01
            if sign*(cutoff-endpoint)>=max(floor,abs(cutoff)*relative):
                basis = 'indicative peer group' if peer.get('Accounting comparability')!='Formal' else 'matched peer group'
                warnings.append(f'Your entire range is {direction} {percentile} ({value_label(cutoff)}) for the {basis} '
                                f'(n={peer["Valid peers"]}).')
                break
    if rating==1 and seller_differs:
        warnings.append('Verify your concern rating of 1 given the difference from the seller figure.')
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
                                'This assumption increases projected returns.')
            elif base>0 and value<=base/2 and base-value>=3:
                warnings.append(f'{description} is substantially below the seller forecast ({value:g}% vs {base:.2f}%). '
                                'Check that this is the intended stress case.')
    if results.get('moic') is not None and len(operating)==2 and all(abs(v-b)<=.05 for v,b in operating):
        warnings.append('Growth and margin match the seller forecast. Verify that another assumption stresses the case.')
    multiple = 'Exit EBITDA multiple (×)'
    if inputs.get(multiple) is not None and workbook_defaults.get(multiple) is not None:
        if inputs[multiple]>workbook_defaults[multiple]:
            warnings.append(f'The exit multiple exceeds the workbook assumption ({inputs[multiple]:g}× vs '
                            f'{workbook_defaults[multiple]:g}×). This assumption increases projected returns.')
    elif inputs.get(multiple) is not None and entry_multiple and inputs[multiple]>=entry_multiple*2:
        warnings.append(f'The exit multiple is at least twice the indicative asking multiple ({entry_multiple:.2f}×). '
                        'Check the exit valuation assumption.')
    equity = inputs.get('Initial equity investment (€m)')
    if equity is not None and equity>0 and asking_ev is not None and asking_ev>0 and equity*1000<asking_ev*.01:
        warnings.append('Initial equity is below 1% of the asking enterprise value. Verify the €m input and how the purchase will be funded.')
    if equity is not None and asking_ev is not None and asking_ev>0 and equity*1000>asking_ev*1.5:
        warnings.append('Initial equity exceeds 150% of the asking enterprise value. Verify the €m input and any additional funding needs.')
    if results.get('exit_equity')==0:
        warnings.append('The scenario leaves zero equity proceeds at exit. Check the operating and financing assumptions.')
    return warnings
