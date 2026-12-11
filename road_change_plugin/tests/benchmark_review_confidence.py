"""Replay confidence grading on fixed Auto objects and actual GT review workflow.

No image/model re-extraction. Preserve recorded geometry, qualify saved local
observations to reconstruct assembly membership, and run production GT/publication.
Never write original projects or read human decisions until publication is done.
"""
from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'code'),str(ROOT/'tests')]
import geopandas as gpd,pandas as pd
from shapely import from_wkt
from benchmark_review_reduction import read,write,positive_coverage
from engine.fast_auto_v2 import qualify_candidates
from engine.review_confidence import attach_review_grades
from engine.fast_gt_reconciliation import _auto_axes,augment_fast_changes_with_truth,_publish_assisted_changes

BASE=ROOT/'_work/review_reduction_20261102'
OUT=ROOT/'_work/review_confidence_strict_20261103/production'


def run():
    OUT.mkdir(parents=True,exist_ok=True);reports=[]
    for project in ['othertest','plugtest']:
        manifest=read(ROOT.parent/'project'/project/'_work/current/pipeline_result.json')
        for pair in manifest['change_results']:
            name=pair['before_period']+'_to_'+pair['after_period'];out=OUT/project/name;out.mkdir(parents=True,exist_ok=True)
            if (out/'benchmark.json').exists():reports.append(read(out/'benchmark.json'));continue
            source=(BASE/'safety_verified/othertest'/name if project=='othertest' else BASE/'round2/baseline_refreshed'/name)
            objects=gpd.read_file(source/'automatic/network_assembly.gpkg',layer='change_objects')
            axes=gpd.read_file(source/'automatic/network_assembly.gpkg',layer='object_axes')
            records=read(source/'records.json')
            for row in records:
                axis=from_wkt(row['axis_wkt']);lo,hi=sorted([row['width_bef'],row['width_aft']]);geom=axis.buffer(hi/2,cap_style='flat')
                row['geometry']=geom.difference(axis.buffer(lo/2,cap_style='flat')) if row['change_typ'] in ('widened','narrowed') else geom
            raw=gpd.GeoDataFrame(records,geometry='geometry',crs=objects.crs);raw['candidate_id']=range(len(raw))
            qualified,_=qualify_candidates(raw,minimum_length=32.,minimum_area=4.)
            seeds=qualified.loc[qualified.publication_state.eq('accepted')].reset_index(drop=True)
            memberships=[]
            for row in objects.itertuples():
                ids=[int(v) for v in str(row.seed_ids).split(',')]
                assert len(ids)==row.seed_count and max(ids)<len(seeds)
                assert seeds.iloc[ids].change_typ.eq(row.change_typ).all()
                memberships.extend(dict(object_id=row.object_id,seed_id=i) for i in ids)
            graded=attach_review_grades(objects,seeds,pd.DataFrame(memberships))
            assert graded.geometry.equals(objects.geometry)
            auto_dir=out/'automatic';auto_dir.mkdir(exist_ok=True)
            graded.to_file(auto_dir/'network_assembly.gpkg',layer='change_objects',driver='GPKG')
            axes.to_file(auto_dir/'network_assembly.gpkg',layer='object_axes',driver='GPKG')
            automatic=dict(output=str(auto_dir),road_changes=str(auto_dir/'road_changes.shp'),manual_review_required=True)
            inputs=read(source/'inputs.json')
            if project=='plugtest':
                result=augment_fast_changes_with_truth(automatic,pair['truth_path'],out/'assisted',
                    before_result=inputs[0],after_result=inputs[1],before_period=pair['before_period'],after_period=pair['after_period'],
                    truth_type_field=pair.get('truth_type_field','BHBM'),validation_area=manifest['validation_areas'][pair['grid']],defer_finalization=True)
                frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
                baseline=gpd.read_file(BASE/'round3/gt_complete_guarded'/name/'review/review_candidates.shp')
            else:
                frame=_auto_axes(automatic,objects.crs)
                baseline=gpd.read_file(source/'review/review_candidates.shp')
            published=_publish_assisted_changes(frame,out/'review',pair['before_period'],pair['after_period'],require_review=True)
            selected=gpd.read_file(published['review_candidates']);all_objects=gpd.read_file(published['event_geometry_audit'],layer='all_review_candidates')
            assert len(all_objects)==len(baseline)
            assert all_objects.geometry.union_all().equals(baseline.to_crs(all_objects.crs).geometry.union_all())
            refs=gpd.read_file(pair['manual_review']['original']).to_crs(selected.crs);labels=read(pair['manual_review']['record'])['decisions']
            positive=refs.loc[[labels.get(str(i))=='keep' for i in refs.index]];negative=refs.loc[[labels.get(str(i))=='reject' for i in refs.index]]
            before=positive_coverage(positive,baseline);after=positive_coverage(positive,selected)
            report=dict(project=project,pair=name,workflow='GT-assisted' if project=='plugtest' else 'Auto',
                before_count=len(baseline),after_count=len(selected),low_confidence_count=published['low_confidence_count'],
                keep_before=before,keep_after=after,reject_after=positive_coverage(negative,selected),
                newly_missed_keep=[a['reference_id'] for a,b in zip(after,before) if b['area_coverage']>1e-9 and a['area_coverage']<=1e-9],
                damaged_keep=[dict(reference_id=a['reference_id'],before=b['area_coverage'],after=a['area_coverage']) for a,b in zip(after,before) if a['area_coverage']<b['area_coverage']-1e-6],
                evidence_source=str(source),records_sha256=hashlib.sha256((source/'records.json').read_bytes()).hexdigest(),
                geometry_before_selection_identical=True,inference_rerun=False,formal_count=len(gpd.read_file(published['road_changes'])),
                selection_audit=published['review_selection'],module_sha256={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in
                    ['code/engine/review_confidence.py','code/engine/fast_gt_reconciliation.py','code/engine/fast_auto_change.py']})
            write(out/'benchmark.json',report);reports.append(report);write(OUT/'summary.json',reports)
            print('CONFIDENCE',project,name,len(baseline),'->',len(selected),'missed',report['newly_missed_keep'],'damaged',report['damaged_keep'],flush=True)
    write(OUT/'summary.json',reports)


if __name__=='__main__':run()
