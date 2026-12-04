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


def range_warnings(unit,bounds,rating,seller,history):
    """Use conservative scale checks so legitimate downside opinions can be saved."""
    lower,upper = bounds
    anchors = [abs(value) for value in (seller,history) if value is not None and value!=0]
    endpoint = max(abs(lower),abs(upper))
    warnings = []
    if unit.startswith(('€','EUR')) and anchors:
        if endpoint<=min(anchors)/10 or (min(abs(lower),abs(upper))>=max(anchors)*10 and lower*upper>0):
            warnings.append('Possible unit or decimal error.')
    if rating==1 and seller is not None:
        distance = max(lower-seller,seller-upper,0)
        floor = 10 if unit=='%' else (0.5 if unit=='×' else None)
        threshold = max(abs(seller)*.5,floor or 0)
        if distance>0 and distance>=threshold:
            warnings.append('Your range differs substantially from the seller figure. Confirm your concern rating of 1.')
    return warnings


def downside_prefill(ranges):
    fields = {'growth':'Annual revenue growth (%)','margin':'Year 5 EBITDA margin (%)'}
    return {field:ranges[metric][0] for metric,field in fields.items() if metric in ranges}
