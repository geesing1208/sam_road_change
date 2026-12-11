"""Summarize completed, comparable development runs; never infer missing runs."""
from pathlib import Path
import json,argparse,csv
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'_work/review_reduction_20261102/round2'


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def coverage_bins(rows):
    values=[r['area_coverage'] for r in rows]
    return dict(total=len(values),zero=sum(v<=1e-9 for v in values),tiny=sum(1e-9<v<.1 for v in values),
        partial=sum(.1<=v<.5 for v in values),majority=sum(.5<=v<.99 for v in values),at_least_99pct=sum(v>=.99 for v in values))


def compare(name,before_path,after_path):
    before,after=read(before_path),read(after_path)
    if before['inputs_sha256']!=after['inputs_sha256'] or before['temporal_inputs']!=after['temporal_inputs']:
        raise ValueError('Noncomparable inputs: '+name)
    old={r['reference_id']:r for r in before['positive_coverage']}
    objects=[dict(reference_id=r['reference_id'],kind=r['kind'],before=old[r['reference_id']]['area_coverage'],
        after=r['area_coverage'],after_3m=r['area_coverage_3m'],matches=r['matches']) for r in after['positive_coverage']]
    return dict(pair=name,before_count=before['review_count'],after_count=after['review_count'],
        reduction=1-after['review_count']/max(1,before['review_count']),before_coverage=coverage_bins(before['positive_coverage']),
        after_coverage=coverage_bins(after['positive_coverage']),objects=objects,
        positive_geometry_losses=[r for r in objects if r['after']<r['before']-1e-6],
        explicit_reject_before=before['explicit_reject_coverage'],explicit_reject_after=after['explicit_reject_coverage'],
        reference_unchanged=before['reference_unchanged'] and after['reference_unchanged'],
        before_evidence=str(before_path.relative_to(ROOT)),after_evidence=str(after_path.relative_to(ROOT)),
        input_json_sha256=before['inputs_sha256'],temporal_inputs_identical=True,
        executed_after_module_hashes=after.get('executed_module_snapshots',{}))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--revision',choices=['v11','v12'],default='v11');args=parser.parse_args();revision=args.revision
    result=dict(status='withdrawn_experiment',implementation=revision,current_worktree_implementation='baseline_detector_plus_uncertainty_safety_and_complete_gt_review',final_package_created=False,
        independent_validation=False,scope='Both supplied projects have been inspected; these are development comparisons, not independent generalization estimates.',
        baseline='Plugtest: original HEAD detector on identical freshly exported period products. Othertest: the fully recorded v9 safety run on identical fixed products. Historical cached runs are separate.',pairs=[])
    a=BASE/(revision+'_othertest')/'benchmark.json';b=BASE.parent/'safety_verified/othertest/20171101_to_20250209/benchmark.json'
    if a.is_file() and b.is_file():result['othertest']=compare('othertest',b,a)
    completed={a.parent.name:a for a in (BASE/(revision+'_refreshed')).glob('*/benchmark.json')}
    if revision=='v12' and (BASE/'v12_boundary_pair/benchmark.json').is_file():
        completed['20230416_to_20240106']=BASE/'v12_boundary_pair/benchmark.json'
    for name,a in sorted(completed.items()):
        b=BASE/'baseline_refreshed'/name/'benchmark.json'
        if b.is_file():result['pairs'].append(compare(name,b,a))
    result['completed_plugtest_pairs']=len(result['pairs']);result['planned_plugtest_pairs']=6
    result['source_trace']=str((BASE/'refreshed_width_diagnosis.json').relative_to(ROOT))
    result['experiments']={}
    for name in ['ridges_20221020_20230222','pavement_20221020_20230222','local_image_events_20230416_20240106','local_roads_othertest','clip_othertest','sift_debug_othertest']:
        directory=BASE/name
        file=directory/'summary.json'
        if not file.is_file():file=directory/'metadata.json'
        if file.is_file():result['experiments'][name]=read(file)
    target=ROOT/'tests'/('REVIEW_REDUCTION_ROUND2_RESULTS.json' if revision=='v11' else 'REVIEW_REDUCTION_ROUND2_V12_ABLATION_RESULTS.json')
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    entries=([result['othertest']] if 'othertest' in result else [])+result['pairs']
    with target.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['pair','label','reference_id','kind','before_coverage','after_coverage','after_coverage_3m','loss']
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for pair in entries:
            for row in pair['objects']:
                writer.writerow(dict(pair=pair['pair'],label='keep',reference_id=row['reference_id'],kind=row['kind'],
                    before_coverage=row['before'],after_coverage=row['after'],after_coverage_3m=row['after_3m'],loss=row['after']<row['before']-1e-6))
            previous={r['reference_id']:r for r in pair['explicit_reject_before']}
            for row in pair['explicit_reject_after']:
                old=previous[row['reference_id']]['area_coverage']
                writer.writerow(dict(pair=pair['pair'],label='reject',reference_id=row['reference_id'],kind=row['kind'],
                    before_coverage=old,after_coverage=row['area_coverage'],after_coverage_3m=row['area_coverage_3m'],loss=row['area_coverage']<old-1e-6))
    print('COMPLETED',result['completed_plugtest_pairs'],'/ 6',[(p['pair'],p['before_count'],p['after_count'],p['after_coverage']) for p in result['pairs']])


if __name__=='__main__':main()
