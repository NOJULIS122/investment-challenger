"""Cross-checks for the seller plan and one-factor Year 5 FCFF sensitivities."""
from .assessment_fields import display
from .financial_review import cost_effect
from .historical_findings import historical_assessment
from .workbook_review import MEASURES


def analyse_combined_risks(review):
    measures = {row['Assumption']:row for row in review['metrics']}
    actual = [row for row in review['kpis'] if row['Period']=='Actual']
    forecast = [row for row in review['kpis'] if row['Period']=='Plan']
    opening, final = actual[-1], forecast[-1]
    revenue = final['Revenue']
    risks = []
    statuses = {}

    def measure(key):
        row = measures[MEASURES[key][0]]
        return row['History'],row['Seller plan']

    def shift(key):
        history, plan = measure(key)
        return plan-history if history is not None and plan is not None else None

    def review_risk(title, detail, question):
        risks.append({'Relationship':title,'Status':'Review','Finding':detail,'Ask the seller':question})

    for key in ('growth','margin','staff','materials','other_costs','productivity','capex','nwc'):
        statuses[key] = historical_assessment(key,review,{})[0]
    growth = measure('growth')[1]
    productivity_before, productivity_after = measure('productivity')
    productivity_gain = (100*(productivity_after/productivity_before-1)
                         if productivity_before and productivity_after is not None else None)
    if growth is not None and growth>0:
        if 'Review' in (statuses['growth'],statuses['capex'],statuses['productivity']):
            observations = [f'Sales grow {growth:.2f}% annually']
            if statuses['growth']=='Review':
                observations[0] += f' versus {measure("growth")[0]:.2f}% historically'
            if statuses['capex']=='Review':
                capex_before, capex_after = measure('capex')
                observations.append(f'CAPEX falls from {capex_before:.2f}% to {capex_after:.2f}% of sales')
            if statuses['productivity']=='Review':
                observations.append(f'Revenue per employee rises {productivity_gain:.1f}%')
            review_risk('Growth, capacity and CAPEX','. '.join(observations)+'.',
                        'What utilisation, order coverage, spare capacity and maintenance spending support the plan?')
        if statuses['nwc']=='Review':
            nwc = historical_assessment('nwc',review,{})[1]
            review_risk('Growth and working capital',nwc,
                        'What inventory, payment terms and financing support the higher sales?')
    staff_shift = shift('staff')
    if statuses['productivity']=='Review' and staff_shift is not None and staff_shift<=-2:
        review_risk('Productivity and personnel expenses',
                    f'Revenue per employee rises {productivity_gain:.1f}% as the staff-cost share falls {-staff_shift:.2f} pp.',
                    'What headcount, wage, pricing and automation assumptions explain both changes?')
    costs = [cost_effect(*measure(key),revenue) for key in ('staff','materials','other_costs')]
    margin_shift = shift('margin')
    if margin_shift is not None and margin_shift>=3 and any(
        statuses[key]=='Review' for key in ('staff','materials','other_costs')
    ):
        impact = (f' The three cost-share changes add {display(sum(costs),"€k")} at fixed Year 5 sales.'
                  if None not in costs and sum(costs)>0 else '')
        review_risk('Operating costs and EBITDA margin',
                    f'EBITDA margin rises {margin_shift:.2f} pp as selected costs fall as a share of sales.'+impact,
                    'Which documented productivity gains, purchasing terms or economies of scale support the savings?')

    baseline = final.get('FCFF')
    sensitivities = []
    if baseline is not None and revenue is not None and revenue>0:
        margin_before, margin_plan = measure('margin')
        tax = final.get('Operating tax rate (%)')
        capex_before, _ = measure('capex')
        capex = final.get('CAPEX (€k)')
        nwc_before, _ = measure('nwc')
        prior_revenue = (forecast[-2] if len(forecast)>1 else opening)['Revenue']
        planned_trade = final.get('Annual change in trade NWC (€k)')

        def sensitivity(assumption, basis, impact):
            sensitivities.append({'Historical sensitivity':assumption,'Basis':basis,
                                  'Change in FCFF (€k)':float(impact),'Year 5 FCFF (€k)':float(baseline+impact)})

        if None not in (margin_before,margin_plan,tax) and margin_before<margin_plan:
            sensitivity('Lower EBITDA margin',f'Use latest actual margin of {margin_before:.2f}%. Hold D&A and the tax rate constant.',
                        (margin_before-margin_plan)*revenue/100*(1-tax/100))
        if None not in (capex_before,capex) and capex_before*revenue/100>capex:
            sensitivity('Higher CAPEX',f'Use latest actual CAPEX intensity of {capex_before:.2f}% at Year 5 sales.',
                        capex-capex_before*revenue/100)
        if None not in (nwc_before,prior_revenue,planned_trade) and 0<prior_revenue<revenue and nwc_before>=0:
            incremental_trade = nwc_before*(revenue-prior_revenue)/100-planned_trade
            if incremental_trade>0:
                sensitivity('Higher working-capital investment',
                            f'Apply the actual trade NWC ratio of {nwc_before:.2f}% to Year 5 incremental sales. '
                            'Add only the excess over the planned trade movement to the existing operating NWC outflow.',
                            -incremental_trade)
    driver_labels = {'growth':'revenue growth','margin':'EBITDA margin','staff':'personnel expenses',
                     'materials':'materials costs','other_costs':'other operating expenses','capex':'CAPEX',
                     'nwc':'trade working capital'}
    cash_drivers = [label for key,label in driver_labels.items() if statuses[key]=='Review']
    if baseline is None:
        plausibility = {'Status':'Insufficient information','Finding':'Independent FCFF is unavailable. Review any supported operating risks separately.'}
    elif cash_drivers:
        plausibility = {'Status':'Review','Finding':'Year 5 cash flow depends on assumptions flagged above for '
                        +', '.join(cash_drivers)+'. Validate the operating and cash requirements together.'}
        review_risk('Operating assumptions and cash flow',
                    plausibility['Finding'],
                    'How would cash generation change if margins disappoint or additional investment is required?')
    elif sum(statuses[key]!='Insufficient historical data' for key in ('growth','margin','capex','nwc'))<4:
        plausibility = {'Status':'Insufficient information','Finding':'Comparable history is missing for at least one key growth, margin, CAPEX or working-capital driver.'}
    else:
        plausibility = {'Status':'No additional concern identified','Finding':'The available growth, margin, CAPEX and working-capital inputs did not trigger a combined review.'}
    return {'risks':risks,'cash_plausibility':plausibility,'cash_sensitivities':sensitivities}
