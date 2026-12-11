"""Compare review benchmarks without conflating existing misses with new losses."""
import argparse
import csv
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def compare(baseline, revised):
    old, new = read(baseline/'benchmark.json'), read(revised/'benchmark.json')
    assert old['inputs_sha256'] == new['inputs_sha256'], 'Different period inputs'
    assert old.get('temporal_inputs', {}) == new.get('temporal_inputs', {}), 'Different temporal context'
    assert old['reference_review_record'] == new['reference_review_record']
    rows = []
    for key, label in [('positive_coverage', 'keep'), ('explicit_reject_coverage', 'reject')]:
        after = {r['reference_id']: r for r in new[key]}
        for before in old[key]:
            current = after[before['reference_id']]
            rows.append(dict(reference_id=before['reference_id'], label=label, kind=before['kind'],
                before_coverage=before['area_coverage'], after_coverage=current['area_coverage'],
                before_coverage_3m=before['area_coverage_3m'], after_coverage_3m=current['area_coverage_3m'],
                new_loss=before['area_coverage']-current['area_coverage'] > 1e-6,
                before_matches=before['matches'], after_matches=current['matches']))
    positives = [r for r in rows if r['label'] == 'keep']
    return dict(baseline=str(baseline.resolve()), revised=str(revised.resolve()),
        before_count=old['review_count'], after_count=new['review_count'],
        reduction_fraction=1-new['review_count']/max(old['review_count'], 1),
        reference_counts=new['reference_decisions'],
        baseline_positive_any=sum(r['before_coverage']>1e-6 for r in positives),
        revised_positive_any=sum(r['after_coverage']>1e-6 for r in positives),
        baseline_positive_full=sum(r['before_coverage']>=.999999 for r in positives),
        revised_positive_full=sum(r['after_coverage']>=.999999 for r in positives),
        damaged_positive_ids=[r['reference_id'] for r in positives if r['new_loss']],
        baseline_missed_positive_ids=[r['reference_id'] for r in positives if r['before_coverage']<=1e-6],
        reference_ground_truth_assisted=new['reference_ground_truth_assisted'],
        reference_unchanged=old['reference_unchanged'] and new['reference_unchanged'],
        objects=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--revised', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = compare(args.baseline, args.revised)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    with args.output.with_suffix('.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        rows = [{k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in r.items()}
                for r in report['objects']]
        if rows:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    print(json.dumps({k:v for k,v in report.items() if k != 'objects'}, ensure_ascii=False))
