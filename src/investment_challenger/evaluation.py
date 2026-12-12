"""Append-only evaluation submissions and resumable assessment progress."""
import json
import sqlite3
from dataclasses import asdict
from .data_validation import validate_numbers
from .config import EVALUATION_THRESHOLDS
from .peer_groups import primary_peer_record

class EvaluationStore:
    """SQLite submissions keyed by pseudonymous expert, case and stage."""
    def __init__(self, path):
        self.path = str(path)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS submissions (expert TEXT, case_id TEXT, stage INTEGER, payload TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(expert, case_id, stage))")
            db.execute("CREATE TABLE IF NOT EXISTS after_range_drafts (expert TEXT, case_id TEXT, "
                       "payload TEXT NOT NULL, PRIMARY KEY(expert,case_id))")
            db.execute("CREATE TABLE IF NOT EXISTS stage_drafts (expert TEXT, case_id TEXT, stage INTEGER, "
                       "payload TEXT NOT NULL, PRIMARY KEY(expert,case_id,stage))")

    def save_draft(self, expert, case_id, stage, draft):
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            records = self._records(db,expert,case_id)
            self._require_stage(records,stage)
            db.execute("INSERT INTO stage_drafts VALUES(?,?,?,?) ON CONFLICT(expert,case_id,stage) "
                       "DO UPDATE SET payload=excluded.payload",(expert,case_id,stage,json.dumps(draft,allow_nan=False)))

    def load_draft(self, expert, case_id, stage):
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM stage_drafts WHERE expert=? AND case_id=? AND stage=?",
                             (expert,case_id,stage)).fetchone()
        return json.loads(row[0]) if row else {}

    @staticmethod
    def _records(db,expert,case_id):
        return {stage:json.loads(payload) for stage,payload in db.execute(
            "SELECT stage,payload FROM submissions WHERE expert=? AND case_id=?",(expert,case_id))}

    @staticmethod
    def _require_stage(records, stage):
        if set(records)!=set(range(1,stage)) or (records.get(2) or {}).get('feedback') is not None:
            raise ValueError('This stage is locked or the preceding stages are incomplete.')

    @staticmethod
    def _insert(db,expert,case_id,stage,record):
        db.execute("INSERT INTO submissions(expert,case_id,stage,payload) VALUES(?,?,?,?)",
                   (expert,case_id,stage,json.dumps(record,allow_nan=False)))
        db.execute("DELETE FROM stage_drafts WHERE expert=? AND case_id=? AND stage=?",(expert,case_id,stage))

    @staticmethod
    def _scenario_record(first, disposition, scenario=None, reason=''):
        if disposition=='Keep':
            scenario = first.get('downside')
        elif disposition=='Unable to assess':
            if not reason.strip():
                raise ValueError('Explain which scenario inputs are unavailable.')
            scenario = None
        elif disposition!='Revise':
            raise ValueError('Choose Keep, Revise or Unable to assess for the downside scenario.')
        results = (scenario or {}).get('results',{})
        if disposition!='Unable to assess' and (
            results.get('moic') is None or
            (results.get('gap') or '').startswith(('Missing','Invalid'))
        ):
            raise ValueError('Complete the downside inputs or explain why the scenario is unavailable.')
        return dict(disposition=disposition,downside=scenario,reason=reason.strip())

    @staticmethod
    def _validate_feedback(feedback):
        if not isinstance(feedback,(list,tuple)) or len(feedback)!=4 or any(type(v) is not int or not 1<=v<=5 for v in feedback):
            raise ValueError('Answer all four usefulness questions.')

    def finish_legacy_after(self, expert, case_id, feedback, scenario_decision=None):
        """Complete an existing AFTER record from the older split workflow."""
        self._validate_feedback(feedback)
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            records = self._records(db,expert,case_id)
            if set(records) not in ({1,2},{1,2,3}) or records[2].get('feedback') is not None:
                raise ValueError('There is no incomplete AFTER submission.')
            scenario = records.get(3)
            if scenario is None:
                scenario = self._scenario_record(records[1],**(scenario_decision or {'disposition':None}))
            record = {**records[2],'feedback':feedback,'scenario_decision':scenario}
            db.execute("UPDATE submissions SET payload=? WHERE expert=? AND case_id=? AND stage=2",
                       (json.dumps(record,allow_nan=False),expert,case_id))
            db.execute("DELETE FROM stage_drafts WHERE expert=? AND case_id=? AND stage IN (3,4)",(expert,case_id))

    def final_feedback(self, expert, case_id):
        legacy = self.load(expert,case_id,2) or {}
        return legacy.get('feedback') or (self.load(expert,case_id,4) or {}).get('feedback')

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
               ranges=None, review=None, thresholds=None, downside=None, revision_notes=None, range_notes=None,
               ebitda_review=None, decisions=None, validation=None, scenario_decision=None):
        """Stage 1 is immutable; Stage 2 must cover the same assumptions."""
        if not expert.strip() or not case_id.strip() or type(stage) is not int or stage not in (1,2) or not isinstance(ratings,dict):
            raise ValueError("Expert, case, stage and a ratings mapping are required.")
        if any(not isinstance(k,str) or not k or (v is not None and (type(v) is not int or not 1 <= v <= 5)) for k,v in ratings.items()):
            raise ValueError("Concern ratings must be 1–5 or None (N/A).")
        if stage==2:
            self._validate_feedback(feedback)
        elif feedback is not None:
            raise ValueError('Feedback belongs to the AFTER submission.')
        if stage==1 and scenario_decision is not None:
            raise ValueError('Confirm the final downside scenario with AFTER.')
        if stage==2 and (downside is not None or scenario_decision is None):
            raise ValueError('Complete the downside decision when submitting AFTER.')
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
        if validation:
            record['validation'] = validation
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
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            records = self._records(db,expert,case_id)
            self._require_stage(records,stage)
            if stage==2:
                first = records[1]
                if set(first['ratings']) != set(ratings):
                    raise ValueError('Locked Stage 1 with matching assumptions required.')
                expected = set(ratings)
                if not isinstance(decisions,dict) or set(decisions)!=expected or any(v not in ('Keep','Revise') for v in decisions.values()):
                    raise ValueError('Choose Keep or Revise for each original financial assessment.')
                for key in expected:
                    if decisions[key]=='Keep' and (ratings[key]!=first['ratings'][key] or
                        ranges.get(key)!=first.get('ranges',{}).get(key)):
                        raise ValueError('A kept answer must match the locked BEFORE answer.')
                record['scenario_decision'] = self._scenario_record(first,**scenario_decision)
                record['decisions'] = decisions
                db.execute("DELETE FROM after_range_drafts WHERE expert=? AND case_id=?",(expert,case_id))
            self._insert(db,expert,case_id,stage,record)

    def load(self, expert, case_id, stage):
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM submissions WHERE expert=? AND case_id=? AND stage=?", (expert,case_id,stage)).fetchone()
        return None if row is None else json.loads(row[0])


def compare_submissions(first, second, planted=(), *, final_feedback=None):
    """Summarize paired ratings and compare initial judgments to each threshold."""
    review = second.get('review') or {}
    records = review.get('peers',[])
    peers = {row.get('Key'):row for row in records}
    if review.get('peer_policy')=='draft2':
        peers = {}
        for key in {row.get('Key') for row in records}:
            peer = primary_peer_record(row for row in records if row.get('Key')==key)
            if peer:
                peers[key] = peer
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
        low = key in ('other_costs','capex','capex_depreciation','nwc')
        if key in ('staff','materials'):
            low = not ('P75' in peer and 'P25' not in peer)  # Read legacy upper-tail results as recorded.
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
    return dict(changes=changes, agreement=agreement, feedback=final_feedback if final_feedback is not None else second.get('feedback'),
                agreement_counts=dict(Counter((row['outcome'] for row in agreement))),
                additional_concerns=sum(row['additional_concern'] for row in changes),
                additional_planted_concerns=sum(row['additional_concern'] and row['planted_weakness'] for row in changes))
