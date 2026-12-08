"""Company-history review rules independent of Orbis benchmark availability."""
from .assessment_fields import display
from .financial_review import fcff_reconciliation
from .workbook_review import MEASURES


PERCENTAGE_RULES = {
    'growth':(1,3,'Check the contracts, customer demand and capacity behind the acceleration.'),
    'margin':(1,3,'Check the pricing, mix and operating savings needed to deliver the improvement.'),
    'staff':(-1,2,'Check staffing, wage assumptions and the productivity plan.'),
    'materials':(-1,2,'Check supplier contracts, product mix, prices and production yields.'),
    'other_costs':(-1,2,'Check recurring overhead, outsourcing and any expense reclassifications.'),
}


def historical_assessment(metric, review, deal):
    metrics = {row['Assumption']:row for row in review.get('metrics',[])}
    measure = metrics.get(MEASURES.get(metric,('',))[0],{})
    history,forecast = measure.get('History'),measure.get('Seller plan')
    unavailable = 'Insufficient historical data'
    quiet = 'No historical concern identified'
    if metric in PERCENTAGE_RULES or metric in ('productivity','capex','nwc'):
        if metric=='nwc' and review.get('working_capital_review'):
            return 'Review','Revenue grows while the seller assumes zero additional trade working capital. Verify inventory needs and payment terms.'
        if history is None or forecast is None:
            return unavailable,'A comparable historical and seller forecast figure is required.'
        if metric in PERCENTAGE_RULES:
            direction,threshold,question = PERCENTAGE_RULES[metric]
            change = forecast-history
            flagged = direction*change>=threshold
            detail = f'{display(history,"%")} historical to {display(forecast,"%")} forecast ({change:+.2f} pp).'
            return ('Review',f'{detail} {question}') if flagged else (quiet,detail)
        if metric=='productivity':
            if history<=0:
                return unavailable,'A positive historical revenue-per-employee figure is needed.'
            change = forecast/history-1
            detail = f'Revenue per employee changes by {change:+.1%} from the latest actual.'
            return ('Review',detail+' Verify staffing and capacity assumptions.') if change>=.2 else (quiet,detail)
        growth = metrics.get(MEASURES['growth'][0],{}).get('Seller plan')
        change = forecast-history
        detail = f'{display(history,"%")} historical to {display(forecast,"%")} forecast ({change:+.2f} pp).'
        if growth is None:
            return unavailable,detail+' Forecast growth is needed to test the plan’s consistency.'
        if growth>0 and change<=(-1 if metric=='capex' else -3):
            question = ('Check spare capacity and maintenance needs.' if metric=='capex'
                        else 'Check inventory and payment terms under the higher revenue plan.')
            return 'Review',detail+' Sales are forecast to grow. '+question
        return quiet,detail
    if metric=='cash_flow':
        final = review['kpis'][-1]
        historical = next((row.get('FCFF') for row in reversed(review['kpis']) if row['Period']=='Actual'),None)
        outcome = fcff_reconciliation(final)
        if historical is None or outcome['independent'] is None:
            return unavailable,'Comparable historical and forecast FCFF are needed. The Year 5 reconciliation is a separate check.'
        change = outcome['independent']-historical
        detail = f'Independent forecast FCFF is {display(outcome["independent"],"€k")} versus {display(historical,"€k")} in the latest actual.'
        return ('Review',detail+' Verify the cash drivers behind the increase.') if change>=max(1.,abs(historical)*.5) else (quiet,detail)
    if metric=='adjusted_ebitda':
        bridge = deal['seller']
        if not bridge['reconciles']:
            return unavailable,'A reconciled seller EBITDA bridge is required.'
        change = bridge['calculated']-bridge['reported']
        detail = f'The seller bridge changes reported EBITDA by {display(change,"€k")}.'
        if change and any(item['Amount (€k)'] for item in bridge['items']):
            return 'Review',detail+' Check evidence for nonrecurring or replacement costs.'
        return quiet,detail
    if metric=='downside':
        scenario = deal['scenario']['assumptions']
        growth = metrics.get(MEASURES['growth'][0],{}).get('History')
        margin = metrics.get(MEASURES['margin'][0],{}).get('History')
        assumed_growth = scenario.get('Downside revenue growth (%)')
        assumed_margin = scenario.get('Downside EBITDA margin (%)')
        if None in (growth,margin):
            return unavailable,'Comparable historical growth and EBITDA margin are required.'
        if None in (assumed_growth,assumed_margin):
            return unavailable,f'Historical revenue growth is {growth:.2f}% and EBITDA margin is {margin:.2f}%. Downside scenario growth and margin are needed for comparison.'
        if assumed_growth-growth>=3 or assumed_margin-margin>=3:
            return 'Review','The seller downside still assumes materially higher growth or margin than history.'
        return quiet,'The seller downside shows no material acceleration over historical growth or margin.'
    return unavailable,'The workbook contains no comparable historical acquisition price.'
