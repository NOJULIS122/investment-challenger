"""Editable copies of financial workbooks. The assessment always uses the upload."""
from datetime import date, time
from io import BytesIO
from math import isfinite
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.exceptions import IllegalCharacterError
import streamlit as st
import streamlit.components.v1 as components

from .financial_review import clean, year_kpis

EDITOR = components.declare_component(
    'investment_workbook_editor', path=str(Path(__file__).with_name('spreadsheet_assets')))
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MAX_ROWS, MAX_COLUMNS = 500, 100
MAX_PATCHES = 10000


def editor_sheets(content: bytes, analysis_values=None) -> list[dict]:
    """Read both source formulas and cached values without shifting cell addresses."""
    source = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    try:
        cached = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = []
            for i, sheet in enumerate(source):
                if sheet.max_row > MAX_ROWS or sheet.max_column > MAX_COLUMNS:
                    raise ValueError(f'{sheet.title} exceeds the browser editor size limit.')
                cells, formulas = [], []
                for r, (row, cached_row) in enumerate(zip(sheet.rows, cached[sheet.title].values, strict=True)):
                    for c, (original, saved) in enumerate(zip(row, cached_row, strict=True)):
                        value = original.value
                        if value is None:
                            continue
                        if isinstance(value, (date,time)):
                            value = value.isoformat()
                        if type(value) not in (str,int,float,bool):
                            value = saved if type(saved) in (str,int,float,bool) else None
                            if value is None:
                                continue
                        cell = {'v':value,'m':str(value)}
                        if original.data_type=='f' and isinstance(value,str):
                            if isinstance(saved,(date,time)):
                                saved = saved.isoformat()
                            if saved is None and sheet.title.startswith('Investment Analysis'):
                                saved = (analysis_values or {}).get((r,c))
                            cell = {'f':value,'v':saved,'m':'' if saved is None else str(saved)}
                            formulas.append({'id':str(i+1),'r':r,'c':c})
                        if type(cell['v']) in (int,float):
                            number = cell['v']
                            if '%' in original.number_format:
                                cell.update(m=f'{number:.2%}',ct={'fa':'0.00%','t':'n'})
                            elif sheet.title.startswith('Investment Analysis') and r>=5:
                                cell.update(m=f'{number:,.2f}',ct={'fa':'#,##0.00','t':'n'})
                            elif isinstance(number,float) and not number.is_integer():
                                cell['m'] = f'{number:,.2f}'
                        cells.append({'r':r,'c':c,'v':cell})
                sheets.append({'name':sheet.title,'id':str(i+1),'order':i,'celldata':cells,
                               'calcChain':formulas,'row':MAX_ROWS,'column':MAX_COLUMNS,
                               'status':1 if sheet.title=='P&L' else 0,
                               'config':{'columnlen':{'0':320}}})
            return sheets
        finally:
            cached.close()
    finally:
        source.close()


def starting_calculations(case):
    """Populate the added sheet's uncached formulas for initial browser display."""
    cells = {}
    kpis = year_kpis(case)
    trade = None
    index = 0
    for forecast, frame in ((False,case.actuals),(True,case.plan)):
        for year,row in frame.iterrows():
            if forecast:
                delta = clean(row.get('Change in trade NWC'))
                trade = trade + delta if trade is not None and delta is not None else None
            else:
                trade = clean(row['Inventory']+row['Trade receivables']-row['Trade payables'])
            kpi = kpis[index]
            source_rows = ('Revenue','EBITDA','Staff costs','Material costs','Other costs','CAPEX','Depreciation')
            values = [clean(row.get(key)) for key in source_rows]+[trade]
            values += [kpi[key] for key in (
                'EBITDA margin (%)','Staff costs (%)','Material costs (%)','Other operating costs (%)',
                'CAPEX (%)','CAPEX / depreciation','Trade NWC (%)','Revenue growth (%)',
                'EBIT margin (%)','Revenue per employee')]
            historical_cash = case.source.number('Cash flow','Free cash flow (CFO + CFI)',index)
            values += [kpi['Seller simple FCF'] if forecast else historical_cash,
                       kpi['FCFF'],kpi['FCFF using trade NWC proxy']]
            for r,value in enumerate(values,5):
                if value is not None:
                    cells[r,index+1] = value
            index += 1
    return cells


def apply_edits(content: bytes, patches: list[dict]) -> bytes:
    """Save changes to a separate XLSX with Excel recalculation enabled."""
    if not isinstance(patches,list) or len(patches)>MAX_PATCHES:
        raise ValueError(f'Export supports up to {MAX_PATCHES:,} cell edits.')
    if not patches:
        return content
    book = load_workbook(BytesIO(content))
    try:
        for patch in patches:
            if not isinstance(patch,dict):
                raise ValueError('Invalid edited cell.')
            sheet, row, column, value = (patch.get(k) for k in ('sheet','r','c','value'))
            if (not isinstance(sheet,str) or sheet not in book.sheetnames or
                    type(row) is not int or not 0 <= row < MAX_ROWS or
                    type(column) is not int or not 0 <= column < MAX_COLUMNS):
                raise ValueError('An edited cell is outside the supported workbook area.')
            if type(value) not in (str,int,float,bool,type(None)) or (
                type(value) is float and not isfinite(value)
            ) or (isinstance(value,str) and len(value)>32767):
                raise ValueError('An edited cell contains an unsupported value.')
            target = book[sheet].cell(row+1,column+1)
            if isinstance(target,MergedCell):
                raise ValueError(f'Edit the top-left cell in the merged area on {sheet}.')
            target.value = value
            if patch.get('literal') is True and isinstance(value,str):
                target.data_type = 's'
        book.calculation.fullCalcOnLoad = True
        output = BytesIO()
        book.save(output)
        return output.getvalue()
    except IllegalCharacterError as error:
        raise ValueError('An edited cell contains unsupported characters.') from error
    finally:
        book.close()


def spreadsheet_workspace(content: bytes, digest: str, filename: str, case) -> None:
    st.caption("Select or paste cells, or type a formula starting with =. For example, "
               "`='Business plan'!C24/'Business plan'!C19` calculates the first forecast EBITDA margin. "
               "To pick references with your mouse, select a destination and use Build cross-sheet formula. "
               "Your changes affect the working copy only. Prepare and download your copy before closing the editor.")
    try:
        if st.session_state.get('spreadsheet_digest')!=digest:
            sheets = editor_sheets(content,starting_calculations(case))
            st.session_state.update(spreadsheet_digest=digest, spreadsheet_sheets=sheets,
                                    prepared_workbook=None, prepared_patch=None)
        result = EDITOR(sheets=st.session_state.spreadsheet_sheets,
                        revision=digest, key=f'workbook-editor-{digest}', default=None)
        if isinstance(result,dict) and result.get('revision')==digest:
            patches = result.get('patches')
            if patches!=st.session_state.prepared_patch:
                st.session_state.prepared_workbook = apply_edits(content,patches)
                st.session_state.prepared_patch = patches
        if st.session_state.prepared_workbook is not None:
            st.download_button('Download edited Excel copy',st.session_state.prepared_workbook,
                               f'{Path(filename).stem}-edited.xlsx',mime=MIME,on_click='ignore')
    except ValueError as error:
        st.warning(str(error))
