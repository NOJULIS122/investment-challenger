"""Read the supplied investor layout using saved Excel values in EUR thousands."""
from dataclasses import dataclass
from io import BytesIO
from math import isfinite
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from .workbook_source import SHEETS, WorkbookSource, read_source, reconcile

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


@dataclass
class InvestorFinancials:
    actuals: pd.DataFrame
    plan: pd.DataFrame
    unavailable: tuple[str, ...]
    source: WorkbookSource


# Each source row specifies the signed amount in the supported template.
HISTORY = {
    'P&L': {
        'Revenue (Umsatzerlöse)': ('Revenue', 1),
        'EBITDA (reported)': ('EBITDA', 1), 'EBIT': ('EBIT', 1),
        'Depreciation and amortisation': ('D&A', -1),
        'Cost of materials': ('Material costs', -1),
        'Personnel expenses': ('Staff costs', -1),
        'Other operating expenses': ('Other costs', -1),
        'Employees (year-end headcount)': ('Employees', 1),
    },
    'Fixed assets': {
        'Additions (capex)': ('CAPEX', 1), 'Depreciation': ('Depreciation', -1),
    },
    'Balance sheet': {
        'Inventories': ('Inventory', 1), 'Trade receivables': ('Trade receivables', 1),
        'Trade payables': ('Trade payables', 1),
    },
}

PROJECTION = {
    'Revenue': ('Revenue', 1), 'EBITDA': ('EBITDA', 1), 'EBIT': ('EBIT', 1),
    'Cost of materials': ('Material costs', -1), 'Personnel expenses': ('Staff costs', -1),
    'Other operating expenses': ('Other costs', -1),
    'Depreciation': ('Depreciation', -1), 'Capex': ('CAPEX', -1),
    'Change in trade NWC': ('Change in trade NWC', -1), 'Taxes': ('Seller cash taxes', -1),
    'Simple free cash flow (EBITDA - capex - change in NWC - taxes)': ('Seller simple FCF', 1),
}


def section(sheet, header):
    rows = list(sheet.iter_rows())
    matches = [i for i, row in enumerate(rows) if row[0].value == header]
    if len(matches) != 1:
        raise ValueError(f'Expected one {header} header in {sheet.title}.')
    start = matches[0]
    labels = [cell.value for cell in rows[start][1:]]
    while labels and labels[-1] is None:
        labels.pop()
    labels = [int(v) if isinstance(v, str) and len(v) == 4 and v.isdecimal() else v for v in labels]
    return labels, rows[start+1:]


def copy_fields(frame, rows, mapping, sheet, skip, missing):
    for label, (field, sign) in mapping.items():
        frame[field] = float('nan')
        matches = [row for row in rows if row[0].value == label]
        if len(matches) > 1:
            raise ValueError(f'Ambiguous row for {field} in {sheet}.')
        if not matches:
            missing.append(f'{sheet} / {field}')
            continue
        for year, cell in zip(frame.index, matches[0][skip:]):
            value = cell.value
            if type(value) in (int, float) and isfinite(value):
                frame.loc[year, field] = sign * value
            else:
                missing.append(f'{sheet} / {field} / {year}')


def read_investor_workbook(content: bytes) -> InvestorFinancials:
    """Validate the currency and annual axes before mapping named rows."""
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 32_000_000:
                raise ValueError('Workbook exceeds the supported template size.')
        book = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, KeyError, InvalidFileException, OSError, ParseError) as exc:
        raise ValueError('Please select a valid Excel workbook (.xlsx).') from exc
    try:
        absent = [name for name in SHEETS if name not in book.sheetnames]
        if absent:
            raise ValueError('Required worksheets missing: ' + ', '.join(absent))
        for name in (*HISTORY, 'Business plan'):
            if name not in book.sheetnames:
                raise ValueError(f'Required worksheet missing: {name}.')
            units = str(book[name]['A3'].value).partition('.')[0].strip().lower()
            if units != 'eur thousand':
                raise ValueError(f'Expected EUR thousand units in {name}.')
        years, _ = section(book['P&L'], 'Financial year')
        if not 2 <= len(years) <= 6 or any(type(y) is not int for y in years):
            raise ValueError('Expected two to six annual historical columns.')
        if years != list(range(years[0], years[0]+len(years))):
            raise ValueError('Historical years must be consecutive and ascending.')
        actuals = pd.DataFrame(index=years, dtype=float)
        missing = []
        for name, mapping in HISTORY.items():
            header = '31 December' if name == 'Balance sheet' else 'Financial year'
            labels, rows = section(book[name], header)
            if labels != years:
                raise ValueError(f'Historical years differ on {name}.')
            copy_fields(actuals, rows, mapping, name, 1, missing)
        final = years[-1]
        plan = pd.DataFrame(index=range(final+1, final+6), dtype=float)
        expected = [f'{final}A', *(f'{year}P' for year in plan.index)]
        sheet = book['Business plan']
        labels, rows = section(sheet, 'Projection')
        if labels != expected:
            raise ValueError('Expected the latest actual followed by five consecutive plan years.')
        optional = {label: (label, 1) for label in ('Employees','D&A','Change in operating NWC','Seller FCFF')
                    if any(row[0].value == label for row in rows)}
        copy_fields(plan, rows, {**PROJECTION, **optional}, sheet.title, 2, missing)
        labels, rows = section(sheet, 'Assumptions')
        if labels != expected:
            raise ValueError('Plan assumptions and projections have different years.')
        copy_fields(plan, rows, {'Tax rate': ('Tax rate', 1)}, sheet.title, 2, missing)
        for name, header, expected_years in (
            ('Cash flow', 'Financial year', [None, *years[1:]]),
            ('Net debt & NWC', '31 December', years), ('KPIs', 'Financial year', years),
        ):
            axis, _ = section(book[name], header)
            if axis != expected_years:
                raise ValueError(f'Unexpected financial periods on {name}.')
        for label in ('A. As presented by the seller (information memorandum)',
                      "B. Normalised view of a buyer's financial due diligence (illustrative)"):
            axis, _ = section(book['EBITDA adjustments'], label)
            if axis and axis[-1] == 'Explanation':
                axis.pop()
            if not axis or axis != years[-len(axis):]:
                raise ValueError('EBITDA adjustment periods must align with the latest actuals.')
        for name in ('Cash flow', 'EBITDA adjustments', 'Net debt & NWC'):
            if str(book[name]['A3'].value).lower().split('.')[0].split(',')[0].strip() != 'eur thousand':
                raise ValueError(f'Expected EUR thousand units in {name}.')
        formula_book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            source = read_source(book, formula_book)
        finally:
            formula_book.close()
        reconcile(source, years)
        return InvestorFinancials(actuals, plan, tuple(missing), source)
    finally:
        book.close()
