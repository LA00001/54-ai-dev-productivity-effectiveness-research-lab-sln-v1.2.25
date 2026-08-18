from __future__ import annotations
import csv, io
from datetime import date
from .models import DevTask
REQUIRED={'task_id','cohort','cycle_minutes'}
def _f(r,k,d=0.0):
    v=(r.get(k) or '').strip(); return float(v) if v else d
def _i(r,k,d=0):
    v=(r.get(k) or '').strip(); return int(float(v)) if v else d
def parse_human_experiment_csv(text):
    rd=csv.DictReader(io.StringIO(text.lstrip('\ufeff'))); fields=set(rd.fieldnames or []); missing=sorted(REQUIRED-fields)
    if missing: raise ValueError('CSV missing required columns: '+', '.join(missing))
    out=[]
    for n,r in enumerate(rd,1):
        cohort=(r.get('cohort') or '').strip().lower()
        if cohort not in {'control','ai'}: raise ValueError(f'row {n}: cohort must be control or ai')
        cycle=_f(r,'cycle_minutes')
        if cycle<=0: raise ValueError(f'row {n}: cycle_minutes must be > 0')
        out.append(DevTask((r.get('task_id') or f'import-{n:06d}').strip(),(r.get('event_date') or date.today().isoformat()).strip(),(r.get('developer_id') or f'dev-{n:04d}').strip(),(r.get('team') or 'unknown').strip(),(r.get('task_type') or 'unknown').strip(),(r.get('complexity') or 'unknown').strip(),cohort,(r.get('ai_tool') or ('imported-ai' if cohort=='ai' else 'none')).strip(),_f(r,'pre_cycle_minutes',cycle),cycle,_f(r,'review_minutes'),_f(r,'rework_minutes'),_i(r,'defects_7d'),_i(r,'tests_failed'),_i(r,'pr_size_lines'),_f(r,'ai_active_minutes'),_i(r,'ai_suggestions'),_i(r,'ai_suggestions_accepted'),_f(r,'ai_cost_usd'),_f(r,'satisfaction')))
    counts={'control':sum(x.cohort=='control' for x in out),'ai':sum(x.cohort=='ai' for x in out)}
    if len(out)<10 or min(counts.values())<5: raise ValueError('At least 10 rows and 5 rows in each cohort are required')
    return out, {'rows':len(out),'cohorts':counts,'source':'REAL_HUMAN_IMPORT'}
