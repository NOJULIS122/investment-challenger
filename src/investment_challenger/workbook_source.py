"""Read-only evidence retained from the eleven standard worksheets."""
from dataclasses import dataclass, field
from math import isclose, isfinite

SHEETS = ('Read me', 'Company profile', 'P&L', 'Fixed assets', 'Balance sheet',
          'Cash flow', 'EBITDA adjustments', 'Net debt & NWC', 'Business plan',
          'KPIs', 'Data room index')


@dataclass
class WorkbookSource:
    rows: dict[str, list[tuple]]
    display: dict[str, list[list[str]]]
    formulas: list[dict]
    profile: dict
    findings: list[str]
    row_numbers: dict[str, list[int]] = field(default_factory=dict)

    def line(self, sheet, label):
        """Look up a unique original row, preserving its original column positions."""
        hits = [r[1:] for r in self.rows[sheet] if r[0] == label]
        return hits[0] if len(hits) == 1 else ()

    def number(self, sheet, label, index):
        values = self.line(sheet, label)
        value = values[index] if 0 <= index < len(values) else None
        return value if type(value) in (float, int) and isfinite(value) else None


def read_source(values, formulas):
    raw, display, formula_records, issues, row_numbers = {}, {}, [], [], {}
    for name in (*SHEETS, *(('Valuation references',) if 'Valuation references' in values else ())):
        raw[name], display[name], row_numbers[name] = [], [], []
        for number,(row,expressions) in enumerate(zip(values[name].rows,formulas[name].rows,strict=True),1):
            contents = tuple(c.value for c in row)
            formatted = []
            for cell, expr in zip(row, expressions, strict=True):
                v = cell.value
                if expr.data_type == 'f':
                    formula_records.append({'Sheet': name, 'Cell': expr.coordinate, 'Formula': expr.value,
                                            'Saved value': v, 'Excel format': expr.number_format})
                    if '#REF!' in str(expr.value):
                        issues.append(f'{name}!{expr.coordinate}: formula contains an invalid reference.')
                    if v is None:
                        issues.append(f'{name}!{expr.coordinate}: formula has no saved result. Recalculate and save the workbook.')
                if cell.data_type == 'e':
                    issues.append(f'{name}!{cell.coordinate}: Excel reports {v}.')
                if type(v) in (int, float) and '%' in (expr.number_format or ''):
                    formatted.append(f'{v:,.2%}')
                elif type(v) in (int,float):
                    formatted.append(f'{v:,.2f}'.rstrip('0').rstrip('.'))
                else:
                    formatted.append('' if v is None else str(v))
            if any(v is not None for v in contents):
                raw[name].append(contents)
                row_numbers[name].append(number)
                display[name].append(formatted)
    profile = {r[0]: r[1] for r in raw['Company profile'] if len(r) > 1 and r[1] is not None}
    return WorkbookSource(raw, display, formula_records, profile, issues,row_numbers)


def reconcile(source, years):
    """Rebuild statement totals and compare saved results at numeric precision."""
    def check(label, year, components, reported):
        if reported is None or any(v is None for v in components):
            source.findings.append(f'{year} {label}: Cannot check — missing amount.')
        elif not isclose(sum(components), reported, rel_tol=1e-9, abs_tol=1e-6):
            source.findings.append(f'{year} {label}: rebuilt {sum(components):,.4f}, worksheet {reported:,.4f} (EUR thousands).')

    asset_lines = ('Intangible assets', 'Property, plant and equipment', 'Inventories',
                   'Trade receivables', 'Other assets and prepaid expenses', 'Cash and cash equivalents')
    funding_lines = ('Equity', 'Pension provisions', 'Other provisions (incl. tax provisions)',
                     'Liabilities to banks', 'Shareholder loan (owner)', 'Trade payables', 'Other liabilities')
    for i, year in enumerate(years):
        def amount(label, sheet='Balance sheet'):
            return source.number(sheet, label, i)
        assets, funding = amount('Total assets'), amount('Total equity and liabilities')
        check('Asset total', year, [amount(x) for x in asset_lines], assets)
        check('Equity and liabilities total', year, [amount(x) for x in funding_lines], funding)
        check('Balance sheet equality', year, [assets], funding)
        check('Reported balance check', year, [amount('Balance check (must be zero)')], 0)
        check('Historical EBIT', year, [amount(x, 'P&L') for x in ('EBITDA (reported)', 'Depreciation and amortisation')], amount('EBIT','P&L'))
        if i:
            flows = [amount('Cash flow from '+kind+' activities', 'Cash flow') for kind in ('operating','investing','financing')]
            previous = source.number('Balance sheet', 'Cash and cash equivalents', i-1)
            current = amount('Cash and cash equivalents')
            delta = None if previous is None or current is None else current-previous
            check('Cash movement', year, flows, delta)
    for label, pnl in [('Revenue','Revenue (Umsatzerlöse)'), ('EBITDA','EBITDA (reported)'), ('EBIT','EBIT')]:
        check('Plan opening '+label, years[-1], [source.number('P&L', pnl, len(years)-1)],
              source.number('Business plan', label, 0))

    plan = source.rows['Business plan']
    projection_start = next(i for i, row in enumerate(plan) if row[0] == 'Projection')
    projection = {r[0]: r[1:] for r in plan[projection_start + 1:]}
    for index, year in enumerate(range(years[-1]+1, years[-1]+6),1):
        def forecast(label):
            values = projection.get(label, ())
            value = values[index] if index < len(values) else None
            return value if type(value) in (int, float) and isfinite(value) else None
        check('Forecast EBITDA',year,[forecast(x) for x in (
            'Revenue','Other operating income (2025A incl. change in finished goods)',
            'Cost of materials','Personnel expenses','Other operating expenses')],forecast('EBITDA'))
        check('Forecast EBIT',year,[forecast('EBITDA'),forecast('Depreciation')],forecast('EBIT'))
        check('Forecast simple FCF',year,[forecast(x) for x in ('EBITDA','Capex','Change in trade NWC','Taxes')],
              forecast('Simple free cash flow (EBITDA - capex - change in NWC - taxes)'))
