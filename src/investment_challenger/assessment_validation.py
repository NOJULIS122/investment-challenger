"""Review possible entry mistakes separately from hard input constraints."""
import re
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


ATTENTION_LEVELS = ('Normal', 'Attention', 'High attention', 'Possible input error')


def peer_percentiles(peer):
    """Read the exact cutoffs available in the active or saved review."""
    peer = peer or {}
    archived = {key:float(value) for key,value in
                re.findall(r'(P\d+):\s*(-?\d+(?:\.\d+)?)',peer.get('Standard percentiles') or '')}
    values = {**archived,**peer,**(peer.get('Distribution') or {})}
    return {key: values[key] for key in ('P10','P25','P50','P75','P90')
            if values.get(key) is not None and isfinite(values[key])}


def range_attention(unit,bounds,rating,seller,history,peer=None):
    """Compare the nearest end of the range with like-for-like reference values."""
    if bounds is None:
        return {'level':'Normal','message':'','confirm_rating':False}
    lower,upper = bounds
    anchors = {name:value for name,value in (('seller forecast',seller),('company history',history))
               if value is not None and isfinite(value)}
    cuts = peer_percentiles(peer)
    basis = 'indicative peer' if peer and peer.get('Accounting comparability')!='Formal' else 'peer'
    money = unit.startswith(('€','EUR'))
    magnitudes = [abs(value) for value in anchors.values() if value and lower*value>=0 and upper*value>=0]
    scale_error = money and bool(magnitudes) and (
        max(abs(lower),abs(upper))<=min(magnitudes)/10
        or (lower*upper>0 and min(abs(lower),abs(upper))>=max(magnitudes)*10)
    )
    signals = []
    for direction,endpoint,sign,outer,typical in (
        ('below',upper,1,'P10','P25'),('above',lower,-1,'P90','P75')
    ):
        def material(reference, fraction, percentage_floor):
            distance = sign*(reference-endpoint)
            floor = percentage_floor if unit=='%' else .5 if unit=='×' else .01
            return distance >= max(floor,abs(reference)*fraction)

        references = [name for name,value in anchors.items() if material(value,.35,1.5)]
        high = any(material(value,.65,8) for value in anchors.values())
        if outer in cuts and material(cuts[outer],.15,1.5):
            high = True
            references.append(f'{basis} {outer}')
        elif typical in cuts and material(cuts[typical],.05,.5):
            references.append(f'{basis} {typical}')
        elif references and 'P50' in cuts and material(cuts['P50'],.25,1.5):
            references.append(f'{basis} median (P50)')
        if references:
            signals.append((2 if high else 1,direction,references))
    if scale_error:
        level = 'Possible input error'
        message = f'Check the unit or decimal place. The entire range differs in scale from the workbook figures. Enter the amount in {unit}.'
    elif signals:
        severity,direction,references = max(signals,key=lambda item:(item[0],len(item[2])))
        level = ATTENTION_LEVELS[severity]
        sources = ' and '.join(references) if len(references)<3 else ', '.join(references[:-1])+' and '+references[-1]
        qualifier = 'substantially' if severity==2 else 'significantly'
        message = (f'Your entire range is {qualifier} {direction} the {sources}. '
                   'Is this intentional? What evidence supports it?')
    else:
        level,message = 'Normal',''
    seller_differs = 'seller forecast' in {ref for _,_,refs in signals for ref in refs}
    confirm_rating = rating==1 and (scale_error or seller_differs)
    return {'level':level,'message':message,'confirm_rating':confirm_rating}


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
    financing = scenario.get('financing') or {}
    equity = inputs.get('Initial equity investment (€m)')
    if not financing.get('mode')=='bridge' and equity is not None and equity>0 and asking_ev is not None and asking_ev>0 and equity*1000<asking_ev*.10:
        warnings.append('Manually entered sponsor equity is below 10% of asking EV. Verify the €m input and explain the remaining funding.')
    if results.get('exit_equity')==0:
        warnings.append('The scenario leaves zero equity proceeds at exit. Check the operating and financing assumptions.')
    return warnings
