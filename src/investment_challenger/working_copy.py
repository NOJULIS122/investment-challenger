"""Append a calculation sheet while retaining the original worksheet XML and caches."""
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter, quote_sheetname

MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def working_copy(content, actual_years, forecast_years):
    original = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        names = original.sheetnames
        rows = {name:list(original[name].values) for name in ('P&L','Fixed assets','Balance sheet','Business plan','Cash flow')}
        title = 'Investment Analysis'
        index = 2
        while title in names:
            title = f'Investment Analysis {index}'
            index += 1
    finally:
        original.close()

    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.column_dimensions['A'].width = 39
    years = [*actual_years,*forecast_years]
    sheet.append(['Working calculations · EUR thousands unless indicated'])
    sheet.append(['Original worksheets are preserved. Blank results signal missing inputs or an invalid denominator.'])
    sheet.append(['Add your own Excel calculations below this table.'])
    sheet.append(['Financial year',*map(int,years)])
    sheet.append(['Period',*(['Actual']*len(actual_years)),*(['Forecast']*len(forecast_years))])
    history = [('P&L','Revenue (Umsatzerlöse)',1),('P&L','EBITDA (reported)',1),
               ('P&L','Personnel expenses',-1),('P&L','Cost of materials',-1),
               ('P&L','Other operating expenses',-1),('Fixed assets','Additions (capex)',1),
               ('Fixed assets','Depreciation',-1)]
    forecast = [('Revenue',1),('EBITDA',1),('Personnel expenses',-1),('Cost of materials',-1),
                ('Other operating expenses',-1),('Capex',-1),('Depreciation',-1)]
    labels = ['Revenue','EBITDA','Staff costs','Material costs','Other operating costs','CAPEX','Depreciation']
    projection = next(i for i,r in enumerate(rows['Business plan']) if r[0]=='Projection')+1

    def ref(name, label, col, start=0):
        number = next((i for i in range(start,len(rows[name])) if rows[name][i][0]==label), None)
        return None if number is None else f"{quote_sheetname(name)}!{get_column_letter(col)}{number+1}"

    def formula(refs, expression, condition=None):
        if any(x is None for x in refs):
            return None
        required = [f'ISNUMBER({x})' for x in refs]
        if condition:
            required.append(condition)
        return f'=IFERROR(IF(AND({",".join(required)}),{expression},""),"")'

    for i,(name,label,sign) in enumerate(history):
        forecast_label,factor = forecast[i]
        actual_refs = [ref(name,label,j+2) for j in range(len(actual_years))]
        forecast_refs = [ref('Business plan',forecast_label,j+3,projection) for j in range(len(forecast_years))]
        sheet.append([labels[i],*[formula([r],f'{sign}*{r}') for r in actual_refs],
                      *[formula([r],f'{factor}*{r}') for r in forecast_refs]])

    trade = []
    for j in range(len(years)):
        col = get_column_letter(j+2)
        if j < len(actual_years):
            values = [ref('Balance sheet',name,j+2) for name in ('Inventories','Trade receivables','Trade payables')]
            inv,rec,pay = values
            trade.append(formula(values,f'{inv}+{rec}-{pay}'))
        else:
            previous = f'{get_column_letter(j+1)}13'
            delta = ref('Business plan','Change in trade NWC',j-len(actual_years)+3,projection)
            trade.append(formula([previous,delta],f'{previous}-{delta}'))
        sheet.column_dimensions[col].width = 15
    sheet.append(['Trade working capital',*trade])
    for label,numerator,denominator,multiplier in (
        ('EBITDA margin (%)',7,6,100),('Staff costs / revenue (%)',8,6,100),
        ('Material costs / revenue (%)',9,6,100),('Other costs / revenue (%)',10,6,100),
        ('CAPEX / revenue (%)',11,6,100),('CAPEX / depreciation (×)',11,12,1),
        ('Trade working capital / revenue (%)',13,6,100),
    ):
        cells = []
        for j in range(len(years)):
            col = get_column_letter(j+2)
            top,bottom = f'{col}{numerator}',f'{col}{denominator}'
            cells.append(formula([top,bottom],f'{multiplier}*{top}/{bottom}',f'{bottom}>0'))
        sheet.append([label,*cells])
    opening_growth = [None]
    for j in range(1,len(years)):
        prev, curr = f'{get_column_letter(j+1)}6',f'{get_column_letter(j+2)}6'
        opening_growth.append(formula([prev,curr],f'100*({curr}/{prev}-1)',f'{prev}>0'))
    sheet.append(['Year-on-year revenue growth (%)',*opening_growth])
    ebit_margin, productivity, simple_fcf, full_fcff, proxy_fcff = [], [], [], [], []
    for j in range(len(years)):
        col = get_column_letter(j+2)
        revenue, capex, depreciation = f'{col}6', f'{col}11', f'{col}12'
        historical = j < len(actual_years)
        source_col = j+2 if historical else j-len(actual_years)+3
        source = 'P&L' if historical else 'Business plan'
        offset = 0 if historical else projection
        ebit = ref(source,'EBIT',source_col,offset)
        headcount = ref(source,'Employees (year-end headcount)' if historical else 'Employees',source_col,offset)
        ebit_margin.append(formula([ebit,revenue],f'100*{ebit}/{revenue}',f'{revenue}>0'))
        productivity.append(formula([revenue,headcount],f'{revenue}/{headcount}',f'{headcount}>0'))
        if historical:
            cash = ref('Cash flow','Free cash flow (CFO + CFI)',source_col)
            simple_fcf.append(formula([cash],cash))
            full_fcff.append(None)
            proxy_fcff.append(None)
            continue
        cash = ref(source,'Simple free cash flow (EBITDA - capex - change in NWC - taxes)',source_col,offset)
        simple_fcf.append(formula([cash],cash))
        tax = ref(source,'Tax rate',source_col)
        da = ref(source,'D&A',source_col,offset)
        nwc = ref(source,'Change in operating NWC',source_col,offset)
        trade_delta = ref(source,'Change in trade NWC',source_col,offset)
        condition = f'AND({tax}>=0,{tax}<=1)'
        full_fcff.append(formula([ebit,tax,da,capex,nwc],f'{ebit}*(1-{tax})+{da}-{capex}-{nwc}',condition))
        proxy_da = da or depreciation
        proxy_fcff.append(formula([ebit,tax,proxy_da,capex,trade_delta],
                                  f'{ebit}*(1-{tax})+{proxy_da}-{capex}+{trade_delta}',condition))
    sheet.append(['EBIT margin (%)',*ebit_margin])
    sheet.append(['Revenue / employee (EUR thousand)',*productivity])
    sheet.append(['Simple FCF (source definition)',*simple_fcf])
    sheet.append(['Independent FCFF',*full_fcff])
    sheet.append(['FCFF with trade NWC proxy',*proxy_fcff])
    sheet.append(['FCFF proxy uses trade NWC and uses depreciation as D&A if the plan omits a separate D&A row.'])
    sheet.append(["Add your own formulas below. For example: =100*'Business plan'!C24/'Business plan'!C19"])
    sheet.freeze_panes = 'B6'
    temp = BytesIO()
    book.save(temp)
    with ZipFile(temp) as addition:
        worksheet = addition.read('xl/worksheets/sheet1.xml')
    return append_sheet(content,title,worksheet)


def append_sheet(content, title, worksheet):
    output = BytesIO()
    workbook, relations, types = 'xl/workbook.xml','xl/_rels/workbook.xml.rels','[Content_Types].xml'
    with ZipFile(BytesIO(content)) as src, ZipFile(output,'w',compression=8) as dst:
        roots = {name:ET.fromstring(src.read(name)) for name in (workbook,relations,types)}
        sheets = roots[workbook].find(f'{{{MAIN}}}sheets')
        new_id = max(int(s.attrib['sheetId']) for s in sheets)+1
        relation_id = f'rId{max([0,*[int(r.attrib["Id"][3:]) for r in roots[relations] if r.attrib["Id"][3:].isdigit()]])+1}'
        target = f'worksheets/icCalculation{new_id}.xml'
        while 'xl/'+target in src.namelist():
            new_id += 1
            target = f'worksheets/icCalculation{new_id}.xml'
        ET.SubElement(sheets,f'{{{MAIN}}}sheet',{'name':title,'sheetId':str(new_id),f'{{{OFFICE}}}id':relation_id})
        ET.SubElement(roots[relations],f'{{{REL}}}Relationship',
                      {'Id':relation_id,'Type':OFFICE+'/worksheet','Target':target})
        ET.SubElement(roots[types],f'{{{CT}}}Override',{'PartName':'/xl/'+target,
                      'ContentType':'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'})
        calc = roots[workbook].find(f'{{{MAIN}}}calcPr')
        if calc is None:
            calc = ET.SubElement(roots[workbook],f'{{{MAIN}}}calcPr')
        calc.set('fullCalcOnLoad','1')
        for name in src.namelist():
            dst.writestr(name,ET.tostring(roots[name]) if name in roots else src.read(name))
        dst.writestr('xl/'+target,worksheet)
    return output.getvalue()
