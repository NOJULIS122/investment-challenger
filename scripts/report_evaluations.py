"""Export completed paired reviews by participant and case from the local database."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from investment_challenger.evaluation import compare_submissions
from investment_challenger.reporting import excel_report, pdf_report, records_table
from investment_challenger.text import WORKFLOW


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,default=ROOT/'outputs/evaluations.sqlite3')
    parser.add_argument('--output',type=Path,default=ROOT/'outputs/evaluation-report')
    args=parser.parse_args()
    if not args.database.is_file():
        parser.error('No evaluation database found.')
    weakness=json.loads((ROOT/'config/case_weaknesses.json').read_text())
    cases={sha256((ROOT/'examples'/f'fictional-case-{k.lower()}.xlsx').read_bytes()).hexdigest():f'Fictional acquisition case {k}' for k in ('A','B')}
    tables = {key:[] for key in ('Summary','Paired answers','Threshold agreement','Feedback')}
    with sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        for expert, digest, first, second, final in db.execute('''
            SELECT a.expert,a.case_id,a.payload,b.payload,c.payload
            FROM submissions a JOIN submissions b USING(expert,case_id)
            LEFT JOIN submissions c ON a.expert=c.expert AND a.case_id=c.case_id AND c.stage=4
            WHERE a.stage=1 AND b.stage=2 ORDER BY a.expert,a.case_id
        '''):
            paired = json.loads(second)
            feedback = json.loads(final)['feedback'] if final else paired.get('feedback')
            if feedback is None:
                continue
            case=cases.get(digest,digest)
            ids={'Expert':sha256(expert.encode()).hexdigest()[:16],'Case':case}
            report=compare_submissions(json.loads(first),paired,weakness.get(case,()),final_feedback=feedback)
            tables['Summary'].append({**ids,**report['agreement_counts'],
                                      'Additional concerns':report['additional_concerns'],
                                      'Additional planted concerns':report['additional_planted_concerns']})
            tables['Paired answers'].extend({**ids,**row} for row in report['changes'])
            tables['Threshold agreement'].extend({**ids,**row} for row in report['agreement'])
            tables['Feedback'].extend({**ids,'Statement':statement,'Rating':rating}
                                      for statement,rating in zip(WORKFLOW['feedback'],report['feedback']))
    book={key:records_table(rows) for key,rows in tables.items()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.with_suffix('.xlsx').write_bytes(excel_report(book))
    args.output.with_suffix('.pdf').write_bytes(pdf_report(book))
    print(f"Exported {len(tables['Summary'])} completed expert/case pairs.")


if __name__=='__main__':
    main()
