"""Check production replay audit partitions and publish the strict-rule evidence."""
from pathlib import Path
import json,csv,math
import geopandas as gpd

ROOT=Path(__file__).resolve().parents[1]
base=ROOT/'_work/review_confidence_strict_20261103'
reports=json.loads((base/'production/summary.json').read_text(encoding='utf-8'))
rows=[]
for r in reports:
    root=base/'production'/r['project']/r['pair']/'review'
    a=gpd.read_file(root/'gt_assisted_audit.gpkg',layer='all_review_candidates').set_index('change_id')
    low=gpd.read_file(root/'gt_assisted_audit.gpkg',layer='low_confidence_candidates').set_index('change_id')
    chosen=gpd.read_file(root/'review_candidates.shp').set_index('change_id')
    decisions=json.loads((root/'review_selection.json').read_text(encoding='utf-8'))['objects']
    assert a.index.is_unique and low.index.is_unique and chosen.index.is_unique
    assert set(a.index)==set(low.index)|set(chosen.index)
    assert not set(low.index)&set(chosen.index)
    assert set(low.index)=={d['change_id'] for d in decisions if not d['selected']}
    assert set(chosen.index)=={d['change_id'] for d in decisions if d['selected']}
    for frame in [low,chosen]:
        for i,row in frame.iterrows():
            original=a.loc[i]
            assert ((math.isnan(row.confidence) and math.isnan(original.confidence))
                    or abs(row.confidence-original.confidence)<1e-12)
            assert row.geometry.equals(original.geometry)
    for before,after in zip(r['keep_before'],r['keep_after']):
        c=after['area_coverage']
        rows.append(dict(project=r['project'],pair=r['pair'],reference_id=after['reference_id'],before=before['area_coverage'],after=c,
            coverage='full' if c>=.99 else 'partial' if c>1e-9 else 'zero',damaged=c<before['area_coverage']-1e-6))
with (ROOT/'tests/REVIEW_CONFIDENCE_STRICT_OBJECTS.csv').open('w',newline='',encoding='utf-8-sig') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
summary=dict(status='strict_rules_tested_awaiting_chat_review_then_package',audit_and_original_confidence_checked=True,
    tests_this_round=dict(grading=11,gt=8,review=19,ui=26),snapshot_files=153,projects={})
for project in ['othertest','plugtest']:
    rr=[r for r in reports if r['project']==project];pr=[r for r in rows if r['project']==project]
    before=sum(r['before_count'] for r in rr);after=sum(r['after_count'] for r in rr)
    summary['projects'][project]=dict(before=before,after=after,reduction=1-after/before,
        full=sum(r['coverage']=='full' for r in pr),partial=sum(r['coverage']=='partial' for r in pr),zero=sum(r['coverage']=='zero' for r in pr),
        damaged=[r for r in pr if r['damaged']])
summary['pairs']=reports
(ROOT/'tests/REVIEW_CONFIDENCE_STRICT_RESULTS.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
review='''# Stricter confidence selection: Chat review

The selected rule removes source-period probability-only support. High = existing strong_change; medium = existing Confirmed/Probable (and width/reference protections); other graded presence proposals are low. Missing both source grading inputs remains medium, and old/invalid grade metadata remains reviewable. Whole components remain intact. confidence is never rewritten. Grade version 2; Auto cache v16.

Fixed-cache production replay: othertest 84 -> 33 (60.7%), 14 full / 0 partial / 4 zero; lost IDs 0,2,39,41. plugtest GT-assisted 606 -> 195 (67.8%), 3 full / 27 partial / 0 zero. Pair1 ID8 coverage .836568 -> .772430; pair3 ID4 .645176 -> .642892; other coverage unchanged. Full means >=99%, partial >0 and <99%. This is local tuning, not held-out validation or fresh extraction. GT-assisted coverage is not Auto recall.

64 tests rerun successfully: confidence11, GT8, manual review19, Qt UI26 (including empty queue). Both project audits checked for unique IDs, exact selected/low partition, JSON correspondence, unchanged geometry and original confidence (including existing GT nulls). Snapshot153 matches. Packaging pending this Chat review.

The sensitivity comparison is `_work/review_confidence_strict_20261103/totals.json`; selected production outputs are under its `production` child. Previous reports are historical v1 results, not this final selection.

## Complete new module

```python
'''
review+=(ROOT/'code/engine/review_confidence.py').read_text(encoding='utf-8')+'\n```\n\n## Complete grading tests\n\n```python\n'+(ROOT/'tests/check_review_confidence.py').read_text(encoding='utf-8')+'\n```\n'
(ROOT/'tests/REVIEW_CONFIDENCE_STRICT_CHAT_REVIEW.md').write_text(review,encoding='utf-8')
print(json.dumps({k:v for k,v in summary.items() if k!='pairs'},ensure_ascii=False))
