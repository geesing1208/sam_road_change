"""Summarize the fixed-input GT-review experiment; never report it as Auto recall."""
from pathlib import Path
import csv
import hashlib
import json
import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / '_work/review_reduction_20261102'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    baseline = read(BASE / 'round3/gt_baseline/summary.json')
    production = read(BASE / 'round3/gt_complete_production/summary.json')
    experiment = read(BASE / 'round3/gt_complete_review/summary.json')
    pairs, objects = [], []
    for before, after, direct in zip(baseline, production, experiment):
        assert before['pair'] == after['pair'] == direct['pair']
        assert before['input_json_sha256'] == after['input_json_sha256']
        assert after['review_count'] == direct['review_count']
        assert after['positive_coverage'] == direct['positive_coverage']
        output = BASE / 'round3/gt_complete_production' / after['pair'] / 'review'
        formal = len(gpd.read_file(output / 'road_changes.shp'))
        assert formal == 0
        pairs.append(dict(pair=after['pair'],baseline_review_count=before['review_count'],
            modified_review_count=after['review_count'],formal_count=formal,
            input_json_sha256=after['input_json_sha256'],
            baseline_explicit_reject_coverage=before['explicit_reject_coverage'],
            modified_explicit_reject_coverage=after['explicit_reject_coverage']))
        old = {r['reference_id']: r for r in before['positive_coverage']}
        family = {r['reference_id']: r for r in direct['width_family_coverage']}
        for row in after['positive_coverage']:
            rid = row['reference_id']
            objects.append(dict(pair=after['pair'],reference_id=rid,kind=row['kind'],
                baseline_same_kind_coverage=old[rid]['area_coverage'],
                modified_same_kind_coverage=row['area_coverage'],
                modified_same_kind_coverage_3m=row['area_coverage_3m'],
                modified_width_family_coverage=family[rid]['area_coverage']))
    signatures = {}
    paths = [BASE / 'safety_verified/othertest/20171101_to_20250209/benchmark.json']
    paths += list((BASE / 'round2/baseline_refreshed').glob('*/benchmark.json'))
    for path in paths:
        signatures.update(read(path).get('reference_signatures', {}))
    changed = []
    for name, signature in signatures.items():
        path = Path(name)
        if (not path.is_file() or path.stat().st_mtime_ns != signature['mtime_ns']
                or hashlib.sha256(path.read_bytes()).hexdigest() != signature['sha256']):
            changed.append(name)
    snapshot = read(ROOT / 'resources/backend_snapshot.json')
    mismatches = [name for name, digest in snapshot.items()
                  if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest]
    integrity = dict(reference_checks=len(signatures),changed=changed,
                     snapshot_files=len(snapshot),snapshot_mismatch=mismatches)
    assert not changed and not mismatches, integrity
    result = dict(task_status='not_achieved_no_final_package',
        workflow='GT-assisted manual review; truth is a generation input, not independent Auto recall',
        validation_scope='Development comparison on supplied projects; no independent generalization claim',
        baseline_review_count=sum(p['baseline_review_count'] for p in pairs),
        modified_review_count=sum(p['modified_review_count'] for p in pairs),
        keep_objects=len(objects),
        baseline_keep_nonzero=sum(r['baseline_same_kind_coverage'] > 1e-9 for r in objects),
        modified_keep_nonzero=sum(r['modified_same_kind_coverage'] > 1e-9 for r in objects),
        baseline_keep_at_least_half=sum(r['baseline_same_kind_coverage'] >= .5 for r in objects),
        modified_keep_at_least_half=sum(r['modified_same_kind_coverage'] >= .5 for r in objects),
        modified_keep_nearly_full=sum(r['modified_same_kind_coverage'] >= .99 for r in objects),
        integrity=integrity,pairs=pairs,keep_coverage=objects)
    target = ROOT / 'tests/REVIEW_REDUCTION_ROUND3_RESULTS.json'
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with target.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(objects[0]));writer.writeheader();writer.writerows(objects)
    (BASE / 'round3/final_integrity.json').write_text(json.dumps(integrity,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('pairs','keep_coverage')},ensure_ascii=False))


if __name__ == '__main__':
    main()
