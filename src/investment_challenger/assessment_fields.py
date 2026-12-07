"""Shared labels, units and answer formatting for the assessment."""
from .workbook_review import MEASURES

GROUPS = (
    ('Revenue growth', 'growth', 'Revenue growth'),
    ('EBITDA margin', 'margin', 'EBITDA margin'),
    ('Operating costs', 'staff', 'Staff costs'),
    ('Staff productivity', 'productivity', 'Staff productivity'),
    ('Investment', 'capex', 'Investment'),
    ('Working capital', 'nwc', 'Trade working capital'),
    ('Cash flow', 'cash_flow', 'Cash flow'),
)
DEAL_GROUPS = (
    ('Adjusted EBITDA','adjusted_ebitda','Adjusted EBITDA'),
    ('Asking price','asking_price','Asking price'),
    ('Downside case','downside','Downside case'),
)
COST_SUBGROUPS = (
    ('Materials costs / revenue','materials','Material costs'),
    ('Other operating expenses / revenue','other_costs','Other operating costs'),
)
ASSESSED_GROUPS = (*GROUPS,*COST_SUBGROUPS)
FIELDS = {key:MEASURES[key] for _,key,_ in ASSESSED_GROUPS}
FIELDS.update(adjusted_ebitda=('Seller-adjusted EBITDA','€k','high'),
              asking_price=('Asking enterprise value','€k','high'),
              downside=('Downside MOIC','×','low'))

def display(value, unit=''):
    if value is None:
        return 'Unavailable'
    return f'{value:,.2f}{unit}' if unit in ('%','×') else f'{value:,.2f} {unit}'.strip()


def answer(submission, key):
    if key not in submission['ratings']:
        return 'Not collected'
    rating = submission['ratings'][key]
    bounds = submission.get('ranges',{}).get(key)
    return f'{display(bounds[0],FIELDS[key][1])} – {display(bounds[1],FIELDS[key][1])} / {rating or "N/A"}' if bounds else f'Rating {rating or "N/A"}'
