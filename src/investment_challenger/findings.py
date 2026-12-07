"""Decision-focused summary of the checks supported by the workbook."""
from .financial_review import fcff_reconciliation

def key_findings(review):
    metrics = {r['Assumption']:r for r in review['metrics']}
    checks = {r['Check'].split(' · ',1)[-1]:r for r in review['checks']}
    rows = []

    def add(section, title, assumption, result, why, check):
        rows.append({'Section':section,'Check':title,'Seller assumption':assumption,'Finding':result,
                     'Why it matters':why,'Question':checks.get(check,{}).get('Question for the seller')})

    for key,section,title,check,why in (
        ('growth','Revenue growth','Growth','Revenue growth','A faster growth plan depends on customer demand and capacity.'),
        ('margin','Profitability','EBITDA margin','EBITDA margin','The forecast margin affects projected earnings and valuation.'),
        ('staff','Profitability','Staff costs','Staff costs','A lower staff cost share can make planned margins look more attainable.'),
    ):
        for peer in review['peers']:
            if peer['Key']!=key or not peer.get('Valid peers'):
                continue
            status = peer.get('Reference warning') if peer['Status']=='Review' else peer['Status']
            value = metrics[peer['Assumption']]['Seller plan']
            if value is None or status not in ('Amber','Red'):
                continue
            possible = [int(k[1:]) for k,v in peer.items() if k.startswith('P') and k[1:].isdigit() and v is not None]
            if not possible:
                continue
            cutoff = (min(possible) if status=='Red' else max(possible)) if key=='staff' else (
                max(possible) if status=='Red' else min(possible))
            label = 'indicative reference' if peer['Status']=='Review' else 'matched cohort'
            if peer.get('Benchmark period'):
                label += f" ({peer['Benchmark period']})"
            add(section,title,f'{value:.2f}%',
                f"{'Below' if key=='staff' else 'Above'} P{cutoff} of {peer[f'P{cutoff}']:.2f}% in the {label}.",
                why,check)
            break

    growth = metrics.get('Annual revenue growth',{}).get('Seller plan')
    capex = metrics.get('Year 5 CAPEX / revenue',{})
    spending, historic = capex.get('Seller plan'), capex.get('History')
    if growth is not None and growth>0 and spending is not None and historic is not None and spending<historic:
        add('Investment and capacity','Investment',f'CAPEX at {spending:.2f}% of revenue in Year 5.',
            f'Review. CAPEX falls from {historic:.2f}% to {spending:.2f}% of revenue while sales grow.',
            'Expansion may require more spending unless spare capacity or past investment can support it.','Investment')
    if review.get('working_capital_review',any('zero additional trade working capital' in x for x in review['findings'])):
        add('Working capital and cash flow','Working capital','Zero additional trade working capital in every forecast year.',
            'Review. The plan assumes zero additional trade working capital despite growth.',
            'Faster sales can tie up cash in inventory and customer receivables.','Trade working capital')
    cash = checks.get('Cash flow',{})
    if cash.get('Data availability')=='Like-for-like FCFF available':
        final = review['kpis'][-1]
        delta = final.get('FCFF difference')
        if fcff_reconciliation(final)['status']=='Review':
            add('Working capital and cash flow','Cash flow',f"Seller FCFF of €{final['Seller FCFF']:,.2f}k.",
                f"Independent FCFF is €{final['FCFF']:,.2f}k, a difference of €{delta:,.2f}k.",
                'The difference changes how much cash the business is expected to generate.','Cash flow')
    return rows
