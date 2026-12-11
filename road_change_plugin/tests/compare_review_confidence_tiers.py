"""Small cached sensitivity comparison, not an independent validation set."""
from pathlib import Path
import sys,json,math
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'code'),str(ROOT/'tests')]
import geopandas as gpd
from shapely import from_wkt
from engine.fast_auto_v2 import qualify_candidates
from engine.review_confidence import select_review
from benchmark_review_reduction import read,write,positive_coverage

OUT=ROOT/'_work/review_confidence_strict_20261103'
OLD=ROOT/'_work/review_confidence_20261103'
RULES=['current','support_half','ncc_095','ncc_090','ncc_080','no_probability_fallback']


def seed_grade(row):
    """Frozen v1 definition for reproducing this comparison after production changes."""
    if row.get('change_typ') not in ('added','removed'):return 1
    if row.get('v2_patch_state')=='strong_change':return 2
    if row.get('v2_publication_level') in ('Confirmed','Probable'):return 1
    source='after' if row.get('change_typ')=='added' else 'before'
    values=[row.get(source+'_probability_ratio'),row.get('before_valid_ratio'),row.get('after_valid_ratio')]
    if all(isinstance(v,(int,float)) and math.isfinite(v) for v in values):
        if values[0]>=1. and min(values[1:])>=.99:return 1
    return 0


def grade(row,rule):
    value=seed_grade(row)
    if value!=1 or row.get('change_typ') not in ('added','removed'):return value
    if row.get('v2_publication_level') in ('Confirmed','Probable'):return value
    if rule=='no_probability_fallback':return 0
    if rule.startswith('ncc_'):
        ncc=row.get('v2_patch_image_core_ncc')
        # Missing image evidence does not itself demote the existing grade.
        if isinstance(ncc,(int,float)) and math.isfinite(ncc):
            return int(ncc<float(rule[4:])/100)
    return value


def run():
    OUT.mkdir(exist_ok=True);reports=[]
    for project in ['othertest','plugtest']:
        manifest=read(ROOT.parent/'project'/project/'_work/current/pipeline_result.json')
        for pair in manifest['change_results']:
            name=pair['before_period']+'_to_'+pair['after_period'];cached=OLD/project/name
            previous=read(cached/'benchmark.json');source=Path(previous['evidence_source'])
            objects=gpd.read_file(cached/'automatic/network_assembly.gpkg',layer='change_objects')
            records=read(source/'records.json')
            for row in records:
                axis=from_wkt(row['axis_wkt']);lo,hi=sorted([row['width_bef'],row['width_aft']]);geom=axis.buffer(hi/2,cap_style='flat')
                row['geometry']=geom.difference(axis.buffer(lo/2,cap_style='flat')) if row['change_typ'] in ('widened','narrowed') else geom
            raw=gpd.GeoDataFrame(records,geometry='geometry',crs=objects.crs);raw['candidate_id']=range(len(raw))
            qualified,_=qualify_candidates(raw,minimum_length=32.,minimum_area=4.)
            seeds=qualified.loc[qualified.publication_state.eq('accepted')].reset_index(drop=True)
            intervals=gpd.read_file(cached/'review/gt_assisted_audit.gpkg',layer='review_candidates')
            public=gpd.read_file(cached/'review/gt_assisted_audit.gpkg',layer='all_review_candidates')
            refs=gpd.read_file(pair['manual_review']['original']).to_crs(public.crs)
            labels=read(pair['manual_review']['record'])['decisions']
            positive=refs.loc[[labels.get(str(i))=='keep' for i in refs.index]]
            before=positive_coverage(positive,public)
            for rule in RULES:
                grades={}
                for row in objects.itertuples():
                    local=seeds.iloc[[int(v) for v in str(row.seed_ids).split(',')]]
                    values=[grade(r,rule) for r in local.to_dict('records')]
                    value=max(values,default=1)
                    if rule=='support_half' and value==1:
                        length=local.length_m.to_numpy(float)
                        if sum(length)>0 and sum(l for l,g in zip(length,values) if g>0)/sum(length)<.5:value=0
                    grades[row.object_id]=value
                frame=intervals.copy()
                frame['review_grade_version']=2
                mapped=frame.object_id.map(grades)
                frame.loc[mapped.notna(),'review_grade']=mapped.loc[mapped.notna()]
                chosen,low,audit=select_review(public,frame)
                after=positive_coverage(positive,chosen)
                report=dict(project=project,pair=name,rule=rule,before_count=len(public),after_count=len(chosen),
                    keep_before=before,keep_after=after,
                    new_zero=[a['reference_id'] for a,b in zip(after,before) if b['area_coverage']>1e-9 and a['area_coverage']<=1e-9],
                    damaged=[dict(id=a['reference_id'],before=b['area_coverage'],after=a['area_coverage']) for a,b in zip(after,before) if a['area_coverage']<b['area_coverage']-1e-6])
                reports.append(report)
            print('Compared',project,name,flush=True)
    write(OUT/'comparison.json',reports)
    totals=[]
    for project in ['othertest','plugtest']:
        for rule in RULES:
            rows=[r for r in reports if r['project']==project and r['rule']==rule]
            cov=[a['area_coverage'] for r in rows for a in r['keep_after']]
            result=dict(project=project,rule=rule,before=sum(r['before_count'] for r in rows),after=sum(r['after_count'] for r in rows),
                full=sum(c>=.99 for c in cov),partial=sum(1e-9<c<.99 for c in cov),zero=sum(c<=1e-9 for c in cov),
                majority_covered=sum(c>=.5 for c in cov),new_zero=sum(len(r['new_zero']) for r in rows),damaged=sum(len(r['damaged']) for r in rows))
            totals.append(result);print(result,flush=True)
    write(OUT/'totals.json',totals)


if __name__=='__main__':run()
