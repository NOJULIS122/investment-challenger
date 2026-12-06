"""Append-only local evaluation foundation; no live expert workflow yet."""
import json
import sqlite3
from dataclasses import asdict
from .data_validation import validate_numbers
from .config import EVALUATION_THRESHOLDS

class EvaluationStore:
    """SQLite submissions keyed by pseudonymous expert, case and stage."""
    def __init__(self, path):
        self.path = str(path)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS submissions (expert TEXT, case_id TEXT, stage INTEGER, payload TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(expert, case_id, stage))")
            db.execute("CREATE TABLE IF NOT EXISTS after_range_drafts (expert TEXT, case_id TEXT, "
                       "payload TEXT NOT NULL, PRIMARY KEY(expert,case_id))")

    def save_after_ranges(self, expert, case_id, ranges):
        """Save Stage 2 operating ranges for scenario prefill without submitting the assessment."""
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            rows = dict(db.execute("SELECT stage,payload FROM submissions WHERE expert=? AND case_id=?",
                                   (expert,case_id)))
            if set(rows)!={1}:
                raise ValueError('AFTER ranges can only be saved between the two assessment stages.')
            rated = json.loads(rows[1])['ratings']
            if not ranges or not ranges.keys() <= rated.keys() & {'growth','margin'}:
                raise ValueError('Save at least one valid AFTER growth or margin range.')
            for lo,hi in ranges.values():
                if validate_numbers(lower=lo,upper=hi) or lo>hi:
                    raise ValueError('AFTER ranges must be finite and ordered.')
            db.execute("INSERT INTO after_range_drafts VALUES(?,?,?) ON CONFLICT(expert,case_id) "
                       "DO UPDATE SET payload=excluded.payload",(expert,case_id,json.dumps(ranges,allow_nan=False)))

    def load_after_ranges(self, expert, case_id):
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM after_range_drafts WHERE expert=? AND case_id=?",
                             (expert,case_id)).fetchone()
        return json.loads(row[0]) if row else {}

    def submit(self, expert: str, case_id: str, stage: int, ratings: dict, feedback=None, *,
               ranges=None, review=None, thresholds=None, downside=None, revision_notes=None, range_notes=None, ebitda_review=None):
        """Stage 1 is immutable; Stage 2 must cover the same assumptions."""
        if not expert.strip() or not case_id.strip() or type(stage) is not int or stage not in (1,2) or not isinstance(ratings,dict):
            raise ValueError("Expert, case, stage and a ratings mapping are required.")
        if any(not isinstance(k,str) or not k or (v is not None and (type(v) is not int or not 1 <= v <= 5)) for k,v in ratings.items()):
            raise ValueError("Concern ratings must be 1–5 or None (N/A).")
        if stage == 2 and (not isinstance(feedback, (list,tuple)) or len(feedback) != 4 or any(type(v) is not int or not 1 <= v <= 5 for v in feedback)):
            raise ValueError("Stage 2 requires four feedback ratings, each 1–5.")
        if stage == 1 and feedback is not None:
            raise ValueError("Final feedback belongs to Stage 2.")
        ranges = {} if ranges is None else ranges
        if not isinstance(ranges, dict) or not ranges.keys() <= ratings.keys():
            raise ValueError("Each optional range must reference a rated assumption.")
        for pair in ranges.values():
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError("Use a lower and upper bound in the assumption's units.")
            if validate_numbers(lower=pair[0], upper=pair[1]) or pair[0] > pair[1]:
                raise ValueError("Range bounds must be finite and ordered.")
        record = dict(ratings=ratings, ranges=ranges, feedback=feedback, review=review if stage == 2 else None,
                      thresholds=thresholds if thresholds is not None else asdict(EVALUATION_THRESHOLDS))
        if downside is not None:
            record['downside'] = downside
        if stage==2 and ebitda_review:
            record['ebitda_review'] = ebitda_review
        if revision_notes:
            if stage!=2 or not revision_notes.keys()<=ratings.keys():
                raise ValueError('Revision reasons belong to rated Stage 2 assumptions.')
            record['revision_notes'] = revision_notes
        if range_notes:
            if not range_notes.keys()<=ranges.keys():
                raise ValueError('Range rationales require a saved range.')
            record['range_notes'] = range_notes
        payload = json.dumps(record,allow_nan=False)
        with sqlite3.connect(self.path) as db:
            if stage == 2:
                first = db.execute("SELECT payload FROM submissions WHERE expert=? AND case_id=? AND stage=1", (expert,case_id)).fetchone()
                if first is None or set(json.loads(first[0])["ratings"]) != set(ratings):
                    raise ValueError("Locked Stage 1 with matching assumptions required.")
            try:
                db.execute("INSERT INTO submissions(expert,case_id,stage,payload) VALUES(?,?,?,?)", (expert,case_id,stage,payload))
                if stage==2:
                    db.execute("DELETE FROM after_range_drafts WHERE expert=? AND case_id=?",(expert,case_id))
            except sqlite3.IntegrityError as exc:
                raise ValueError("Submission is locked and cannot be overwritten.") from exc

    def load(self, expert, case_id, stage):
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM submissions WHERE expert=? AND case_id=? AND stage=?", (expert,case_id,stage)).fetchone()
        return None if row is None else json.loads(row[0])


def compare_submissions(first, second, planted=()):
    """Summarize paired ratings and compare initial judgments to each threshold."""
    review = second.get('review') or {}
    records = review.get('peers',[])
    peers = {row.get('Key'):row for row in records}
    if review.get('peer_policy')=='draft2':
        peers = {}
        for row in sorted(records,key=lambda item:item.get('Accounting comparability')!='Formal'):
            peers.setdefault(row.get('Key'),row)
    availability = (second.get('review') or {}).get('assessment_availability',{})
    changes, agreement = [], []
    for key, before in first['ratings'].items():
        after = second['ratings'][key]
        initial = first.get('ranges', {}).get(key)
        revised = second.get('ranges', {}).get(key)
        scored = availability.get(key,{}).get('Scored',True)
        additional = scored and before in (1,2) and after in (3,4,5)
        changes.append(dict(metric=key, initial_rating=before,revised_rating=after,
                            rating_change=after-before if before is not None and after is not None else None,
                            initial_range=initial,revised_range=revised,range_changed=initial!=revised,
                            additional_concern=additional, planted_weakness=key in planted,
                            scored=scored))
        if not scored or key in ('adjusted_ebitda','asking_price','downside'):
            continue
        peer = peers.get(key,{})
        status = peer.get('Status','Cannot check')
        low = key in ('staff','materials','other_costs','capex','capex_depreciation','nwc')
        for cutoff, flagged in ((25 if low else 75,status in ('Amber','Red')),
                                (10 if low else 90,status=='Red')):
            boundary = peer.get(f'P{cutoff}')
            if before is None:
                outcome='N/A'
            elif status not in ('Amber','Red','No percentile warning') or boundary is None:
                outcome='Cannot check'
            elif flagged==(before>=3):
                outcome='Match'
            else:
                outcome='Possible false alarm' if flagged else 'Missed concern'
            bound = initial[0 if low else 1] if initial else None
            agreement.append(dict(metric=key,percentile=cutoff,outcome=outcome,cutoff=boundary,
                                  expert_range_boundary=bound,
                                  expert_boundary_minus_cutoff=bound-boundary if bound is not None and boundary is not None else None))
    from collections import Counter
    return dict(changes=changes, agreement=agreement, feedback=second['feedback'],
                agreement_counts=dict(Counter((row['outcome'] for row in agreement))),
                additional_concerns=sum(row['additional_concern'] for row in changes),
                additional_planted_concerns=sum(row['additional_concern'] and row['planted_weakness'] for row in changes))
