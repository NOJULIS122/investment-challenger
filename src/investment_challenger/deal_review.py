"""Evidence-based Stage 2 deal checks, separate from the scored questionnaire."""
from collections import Counter
from datetime import date, datetime
from math import isclose

from openpyxl.utils import get_column_letter

from . import calculations
from .financial_review import clean, downside, profile_amount

SHEET = 'EBITDA adjustments'
REFERENCES = 'Valuation references'
REVIEW_DECISIONS = ('Unverified','Accept with evidence','Exclude')
REFERENCE_COLUMNS = ('Source','Date','Type','Company or transaction','EV / normalised EBITDA',
                     'EBITDA period','Comparability notes','Comparable')
REPORTED = 'Reported EBITDA'
BRIDGES = {
    'Seller':('A. As presented by the seller (information memorandum)','Management-adjusted EBITDA'),
    'Buyer':("B. Normalised view of a buyer's financial due diligence (illustrative)",'Normalised EBITDA'),
}


def statement_bridge(case, view):
    """Extract the original signed lines for the latest historical year."""
    header, total = BRIDGES[view]
    rows = case.source.rows[SHEET]
    bounds = next(((i,list(record)) for i,record in enumerate(rows) if record[0]==header),None)
    result = {'reported':None,'total':None,'calculated':None,'reconciles':False,'items':[],'gap':None}
    year = str(case.actuals.index[-1])
    if bounds is None or year not in [str(cell) for cell in bounds[1]]:
        result['gap'] = f'{view} bridge for {year} is missing.'
        return result
    start, headings = bounds
    col = next(i for i,cell in enumerate(headings) if str(cell)==year)
    year_columns = [i for i,cell in enumerate(headings) if str(cell).isdecimal() and len(str(cell))==4]
    explanation = headings.index('Explanation') if 'Explanation' in headings else None
    source_rows = case.source.row_numbers.get(SHEET,[])
    for i,row in enumerate(rows[start+1:],start+1):
        label = str(row[0] or '')
        amount = clean(row[col]) if col<len(row) and type(row[col]) in (int,float) else None
        if label == total:
            result['total'] = amount
            break
        if label.startswith(('A. ','B. ')):
            break
        if label == REPORTED:
            result['reported'] = amount
        elif label:
            repeats = sum(type(row[i]) in (int,float) and clean(row[i]) not in (None,0)
                          for i in year_columns if i<len(row))>1
            recurring = repeats or any(term in label.lower()
                                       for term in ('salary','salaries','rent','ceo cost','staff','payroll'))
            source = f"'{SHEET}'!{get_column_letter(col+1)}{source_rows[i]}" if i<len(source_rows) else f'{SHEET} · {year}'
            result['items'].append({'Adjustment':label,'Amount (€k)':amount,'Workbook source':source,
                                    'Evidence review':('Verify ongoing cost or replacement cost' if recurring else
                                                       'Verify amount and why it will not recur'),
                                    'Workbook explanation':str(row[explanation] or '') if explanation is not None and explanation<len(row) else ''})
    reported = clean(case.actuals.iloc[-1]['EBITDA'])
    if reported is None or result['reported'] is None:
        result['gap'] = f'Reported EBITDA is required in the {year} P&L and {view.lower()} bridge.'
    elif not isclose(reported,result['reported'],abs_tol=.001):
        result['gap'] = f'The {view.lower()} bridge opening EBITDA does not reconcile to the {year} P&L.'
    elif any(item['Amount (€k)'] is None for item in result['items']):
        missing = [item['Adjustment'] for item in result['items'] if item['Amount (€k)'] is None]
        result['gap'] = f'Missing {view.lower()} adjustment amounts for {year} · ' + ', '.join(missing)
    else:
        result['calculated'] = reported+sum(item['Amount (€k)'] for item in result['items'])
        result['reconciles'] = result['total'] is not None and isclose(result['calculated'],result['total'],abs_tol=.001)
        if not result['reconciles']:
            result['gap'] = f'The {view.lower()} bridge total is missing or differs from the sum of its lines.'
    return result


def reviewed_ebitda(bridge, decisions):
    """Use only the amounts the investor explicitly accepts. Exclusions must be explicit."""
    if not bridge['reconciles']:
        return None
    items = [(i,item['Amount (€k)']) for i,item in enumerate(bridge['items']) if item['Amount (€k)']!=0]
    if any(decisions.get(i) not in REVIEW_DECISIONS[1:] for i,_ in items):
        return None
    return bridge['reported']+sum(amount for i,amount in items if decisions[i]==REVIEW_DECISIONS[1])


def adjustment_totals(bridge, decisions):
    """Show signed accepted, rejected and pending lines, with counts."""
    items = [(index,item['Amount (€k)']) for index,item in enumerate(bridge['items'])
             if item['Amount (€k)'] not in (0,None)]
    totals = []
    for label,decision in zip(('Accepted','Rejected','Pending'),(REVIEW_DECISIONS[1],REVIEW_DECISIONS[2],None)):
        amounts = [amount for index,amount in items if decisions.get(index)==decision]
        totals.append({'Decision':label,'Lines':len(amounts),'Amount (€k)':sum(amounts)})
    return totals


def normalisation_difference(deal, buyer_review):
    """Match identically labelled lines, leaving replacements and unmatched items explicit."""
    seller,buyer = deal['seller'],deal['buyer']
    if not seller['reconciles'] or not buyer['reconciles']:
        return []
    buyer_review = buyer_review or {}
    reviewed = buyer_review.get('ebitda') is not None
    lines = buyer_review.get('lines',[])
    rows = {}
    statuses = {REVIEW_DECISIONS[0]:'Unverified',REVIEW_DECISIONS[1]:'Accepted',REVIEW_DECISIONS[2]:'Rejected'}
    for role,bridge in (('Seller',seller),('Buyer',buyer)):
        seen = Counter()
        for index,item in enumerate(bridge['items']):
            label = item['Adjustment']
            normalized = label.casefold().strip()
            key = normalized,seen[normalized]
            seen[normalized] += 1
            row = rows.setdefault(key,{'Adjustment':label,'Seller (€k)':None,'Buyer (€k)':None,
                                       'Seller source':None,'Buyer source':None,'Buyer status':'No buyer line'})
            row[f'{role} source'] = item.get('Workbook source')
            amount = item['Amount (€k)']
            if role=='Buyer':
                decision = lines[index]['Decision'] if index<len(lines) else REVIEW_DECISIONS[0]
                row['Buyer status'] = statuses.get(decision,'Unverified')
                if reviewed and decision!=REVIEW_DECISIONS[1]:
                    amount = 0
            row[f'{role} (€k)'] = amount
    for row in rows.values():
        row['Change (€k)'] = (row['Buyer (€k)'] or 0)-(row['Seller (€k)'] or 0)
    return list(rows.values())


def valuation_bases(deal, reviewed=None):
    """Calculate all like-for-like latest-year EV multiples from the same asking EV."""
    seller,buyer = deal['seller'],deal['buyer']
    rows = (('Reported EBITDA',deal.get('reported',seller['reported'])),
            ('Seller-adjusted EBITDA',seller['calculated'] if seller['reconciles'] else None),
            ('Buyer-normalised EBITDA · evidence-reviewed' if reviewed is not None else
             'Buyer-normalised EBITDA · workbook indicative',
             reviewed if reviewed is not None else buyer['calculated'] if buyer['reconciles'] else None))
    ev = deal['ev']
    return [{'Denominator':label,'EBITDA (€k)':amount,'Asking EV (€k)':ev,
             'EV / EBITDA (×)':calculations.ev_normalised_ebitda(ev,amount).value if ev is not None and ev>0 else None}
            for label,amount in rows]


def valuation_references(case):
    """Accept documented, explicitly confirmed like-for-like workbook comparables."""
    rows = case.source.rows.get(REFERENCES,[])
    header = next(((i,r) for i,r in enumerate(rows) if set(REFERENCE_COLUMNS)<=set(r)),None)
    if header is None:
        return [],'No documented comparable transaction or market multiples were supplied.'
    position, names = header
    accepted = []
    for line in rows[position+1:]:
        record = {field:line[names.index(field)] if names.index(field)<len(line) else None
                  for field in REFERENCE_COLUMNS}
        multiple = record['EV / normalised EBITDA']
        when = record['Date']
        if isinstance(when,(date,datetime)):
            when = when.isoformat()[:10]
        try:
            when = date.fromisoformat(str(when))
        except ValueError:
            continue
        if (str(record['Comparable']).strip().lower()!='yes'
                or str(record['Type']).strip().lower() not in ('transaction','market')
                or type(multiple) not in (int,float) or clean(multiple) is None or multiple<=0
                or str(record['EBITDA period']).strip().lower() not in ('ltm','latest annual')
                or not all(str(record[field] or '').strip() for field in ('Source','Company or transaction','Comparability notes'))):
            continue
        record['Date'] = when.isoformat()
        accepted.append(record)
    return accepted,None if accepted else ('Supplied references lack a valid date, source, positive multiple, '
                                          'historical normalised EBITDA basis or confirmation of comparability.')


def asking_price(ev, normalised, references, reference_gap):
    multiple = calculations.ev_normalised_ebitda(ev,normalised).value if ev is not None and ev>0 else None
    gaps = []
    if ev is None or ev<=0:
        gaps.append('A positive asking enterprise value in EUR thousands is required from Company profile.')
    if normalised is None or normalised<=0:
        gaps.append('A reliable positive latest-year normalised EBITDA is required.')
    if reference_gap:
        gaps.append(reference_gap)
    if multiple is None or not references:
        return {'multiple':multiple,'benchmark':None,'above':False,'gap':' '.join(gaps)}
    limit = max(record['EV / normalised EBITDA'] for record in references)
    return {'multiple':multiple,'benchmark':limit,'above':multiple>limit,'gap':None}


def deal_results(case, scenario_overrides=None):
    seller, buyer = (statement_bridge(case,view) for view in BRIDGES)
    ev = profile_amount(case,'Asking price, EV (EUR thousand)')
    references, reference_gap = valuation_references(case)
    # The original buyer bridge is an indicative denominator until line evidence is reviewed.
    baseline = buyer['calculated'] if buyer['reconciles'] else None
    price = asking_price(ev,baseline,[],reference_gap or 'Confirm the buyer bridge evidence before using the comparables.')
    scenario = downside(case,scenario_overrides)
    adjustments_gap = ' '.join(filter(None,(seller['gap'],buyer['gap']))) or 'Evidence decisions are required for nonzero adjustments.'
    return {'seller':seller,'buyer':buyer,'reported':clean(case.actuals.iloc[-1]['EBITDA']),'ev':ev,'references':references,'reference_gap':reference_gap,
            'price':price,'scenario':scenario,'adjustments_gap':adjustments_gap}


def deal_check_rows(deal):
    scenario, price = deal['scenario'],deal['price']
    data = (
        ('8 · Adjusted EBITDA',deal['buyer']['calculated'],deal['adjustments_gap']),
        ('9 · Asking price',price['multiple'],price['gap']),
        ('10 · Downside case',scenario['moic'],scenario['gap']),
    )
    return [{'Check':name,'Seller assumption / metric':metric,
             'Status':('Review' if metric is not None else 'Cannot check'),
             'Data availability':gap or 'Available','Explanation':gap or 'See the deal review for the assumptions.'}
            for name,metric,gap in data]
