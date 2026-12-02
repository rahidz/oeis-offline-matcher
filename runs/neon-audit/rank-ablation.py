import json
import sqlite3
from functools import cache
from pathlib import Path
from scripts import bench_blind as b
from oeis_matcher import explanation_ranking as r

db = Path("data/processed/oeis.db")
conn = sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True)
@cache
def terms(sid):
    row = conn.execute("SELECT terms FROM sequences WHERE id = ?", (sid,)).fetchone()
    return list(map(int,row[0].split(","))) if row else []
fields = dict(linear_pair="combinations", linear_triple="triple_combinations", modclass="modclass_combinations",
              pointwise="pointwise_combinations", convolution="convolution_combinations")
actual = b.analyze_sequence
score = r.evidence_score

for case in b.cases(terms):
    got, emitted = [], []
    def capture(*args, **kw):
        original = kw["on_event"]
        def event(e):
            original(e)
            family = b.STAGES.get(e.stage, e.stage)
            if family not in b.FAMILIES or not e.value:
                return
            if e.kind == "match":
                emitted.append((family, e.value))
            elif e.kind == "stage_end":
                emitted.extend((family, m) for m in ([e.value] if family == "quasipolynomial" else e.value))
        got.append(actual(*args, **{**kw, "on_event": event}))
        return got[0]
    b.analyze_sequence = capture
    base = b.measure(case, db, terms)
    result = got[0]
    prefix = case.truth[:case.visible]
    families = {fam: getattr(result, field) or () for fam, field in fields.items()}
    current = [("transform", m) for m in result.transform_matches] + [
        (fam, m) for fam, matches in families.items() for m in matches]
    all_final = current + [("exact", m) for m in result.exact_matches] + [
        ("affine", m) for m in result.affine_matches] + [("formulas", m) for m in result.formulas]
    if result.quasipolynomial:
        all_final.append(("quasipolynomial", result.quasipolynomial))

    def measure(hits):
        checks = []
        for fam, match in hits:
            identity, prediction = b.predict(fam, match, terms, prefix, len(case.truth))
            available = len(prediction) >= len(case.truth) and prediction[:case.visible] == prefix
            correct = available and prediction[:len(case.truth)] == case.truth
            recovered = correct and fam == case.family and identity == case.identity
            checks.append((available, correct, recovered))
        return dict(recovery=next((i for i, (_, _, recovered) in enumerate(checks, 1) if recovered), None),
                    correct=next((i for i, (_, correct, _) in enumerate(checks, 1) if correct), None),
                    wrong=sum(available and not correct for available, correct, _ in checks), n=len(checks))

    def one_length_penalty(s, ev):
        if ev and ev["comparison_space"] == "transformed_query":
            return s or 0
        return score(s, ev)

    def rank(mode, quota, diversity):
        r.evidence_score = score if mode == "default" else one_length_penalty
        try:
            return measure(r.rerank_explanations(transform_matches=result.transform_matches,
                    family_matches=families, limit=5, default_quota=quota, diversity=diversity)[0])
        finally:
            r.evidence_score = score

    modes = dict(baseline=measure((result.ranked_explanations or [])[:5]),
                 no_quota=rank("default", 0, True),
                 no_diversity=rank("default", 1, False),
                 no_quota_no_diversity=rank("default", 0, False),
                 one_length_penalty=rank("single", 1, True),
                 one_length_penalty_no_quota=rank("single", 0, True),
                 derived_pool=measure(current), full_pool=measure(all_final), emitted_pool=measure(emitted))
    print(json.dumps(dict(name=case.name, fam=case.family, wall=base["wall_s"], modes=modes)), flush=True)
