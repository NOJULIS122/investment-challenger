"""Serialize check results only; company identity is not in the result schema."""
import json
from dataclasses import asdict

def results_json(results) -> str:
    """Export structured financial checks, preserving null missing values."""
    return json.dumps([asdict(result) for result in results], indent=2, allow_nan=False)


def excel_report(tables):
    """Export source values as inert cells, together with calculated results."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    book.remove(book.active)
    for title, rows in tables.items():
        sheet = book.create_sheet(title[:31])
        for row in rows:
            cells = [json.dumps(v,ensure_ascii=False) if isinstance(v,(list,tuple,dict)) else v for v in row]
            sheet.append(cells)
            for cell in sheet[sheet.max_row]:
                if cell.data_type == 'f':
                    cell.data_type = 's'
        for cell in sheet[1]:
            cell.font=Font(bold=True,color='176B78')
        sheet.freeze_panes='B2'
    output=BytesIO()
    book.save(output)
    return output.getvalue()


def pdf_report(tables):
    """Readable portrait report with wrapped labels and available findings."""
    from html import escape
    from io import BytesIO
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer

    styles=getSampleStyleSheet()
    content=[Paragraph('Investment Challenger',styles['Title'])]
    for title, rows in tables.items():
        content.append(Paragraph(escape(title),styles['Heading2']))
        if not rows:
            continue
        header,*records=rows
        for row in records:
            fields=[f'<b>{escape(str(k))}</b> {escape(str(v))}' for k,v in zip(header,row) if v is not None]
            content.append(Paragraph(' &nbsp; '.join(fields),styles['BodyText']))
            content.append(Spacer(1,6))
    output=BytesIO()
    SimpleDocTemplate(output,title='Investment Challenger').build(content)
    return output.getvalue()


def records_table(records):
    keys=list(dict.fromkeys(k for record in records for k in record))
    return [keys,*[[r.get(k) for k in keys] for r in records]]
