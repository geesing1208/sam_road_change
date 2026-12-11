# Stricter confidence selection: Chat review

The selected rule removes source-period probability-only support. High = existing strong_change; medium = existing Confirmed/Probable (and width/reference protections); other graded presence proposals are low. Missing both source grading inputs remains medium, and old/invalid grade metadata remains reviewable. Whole components remain intact. confidence is never rewritten. Grade version 2; Auto cache v16.

Fixed-cache production replay: othertest 84 -> 33 (60.7%), 14 full / 0 partial / 4 zero; lost IDs 0,2,39,41. plugtest GT-assisted 606 -> 195 (67.8%), 3 full / 27 partial / 0 zero. Pair1 ID8 coverage .836568 -> .772430; pair3 ID4 .645176 -> .642892; other coverage unchanged. Full means >=99%, partial >0 and <99%. This is local tuning, not held-out validation or fresh extraction. GT-assisted coverage is not Auto recall.

64 tests rerun successfully: confidence11, GT8, manual review19, Qt UI26 (including empty queue). Both project audits checked for unique IDs, exact selected/low partition, JSON correspondence, unchanged geometry and original confidence (including existing GT nulls). Snapshot153 matches. Chat review approved; final package built and verified. See REVIEW_CONFIDENCE_RELEASE.json.

The sensitivity comparison is `_work/review_confidence_strict_20261103/totals.json`; selected production outputs are under its `production` child. Previous reports are historical v1 results, not this final selection.

## Complete new module

```python
"""Rank whole review components; low confidence is not a no-change decision."""
import numpy as np


def seed_grade(row):
    """Reuse existing local evidence; no truth, temporal vote or new model."""
    if row.get('change_typ') not in ('added','removed'):
        return 1  # Width proposals already passed the dedicated width gates.
    if row.get('v2_patch_state')=='strong_change':return 2
    if row.get('v2_publication_level') in ('Confirmed','Probable'):return 1
    # A road confidently extracted in one period alone does not corroborate change.
    # Legacy records without either grading input remain reviewable.
    if not any(isinstance(row.get(k),str) and row[k].strip()
               for k in ('v2_patch_state','v2_publication_level')):return 1
    return 0


def attach_review_grades(objects,seeds,membership):
    """Keep weak continuations when any constituent supports the whole object."""
    objects=objects.copy();objects['review_grade']=1;objects['review_grade_version']=2
    for object_id,group in membership.groupby('object_id') if len(membership) else []:
        local=seeds.iloc[group.seed_id.to_numpy(int)]
        objects.loc[objects.object_id.eq(object_id),'review_grade']=max(
            (seed_grade(row) for row in local.to_dict('records')),default=1)
    return objects


def select_review(public,intervals):
    """Only unapproved Auto presence components with explicit low grade exit."""
    public=public.copy();public['review_lvl']='medium';selected=[];audit=[]
    for index,row in public.iterrows():
        grade=1;reason='existing_width_gate'
        local=intervals.loc[intervals.change_typ.eq(row.change_typ)]
        if 'change_src' in local:local=local.loc[local.change_src.eq(row.get('change_src','AUTO'))]
        local=local.loc[local.geometry.intersects(row.geometry)]
        if not local.empty:
            local=local.loc[local.geometry.intersection(row.geometry).area>1e-8]
        linked=('truth_id' in local and local.truth_id.fillna('').astype(str).str.strip().ne('').any())
        if row.get('change_src','AUTO')!='AUTO' or linked:
            level='reference';reason='explicit_reference_preserved'
        elif row.change_typ not in ('added','removed'):
            level='medium'
        elif (local.empty or 'review_grade' not in local or 'review_grade_version' not in local
              or not local.review_grade_version.eq(2).all() or not local.review_grade.isin([0,1,2]).all()):
            level='medium';reason='ungraded_cache_preserved'
        else:
            grade=int(local.review_grade.max());level=('low','medium','high')[grade]
            reason=('weak_extraction_difference','existing_probable_or_confirmed_change','strong_raw_image_change')[grade]
        keep=level!='low';selected.append(keep);public.at[index,'review_lvl']=level
        audit.append(dict(change_id=str(row.change_id),change_typ=str(row.change_typ),
            review_level=level,selected=keep,reason=reason,
            interpretation='review_priority_only_not_confirmed_change_or_no_change'))
    mask=np.asarray(selected,dtype=bool)
    return public.loc[mask].copy(),public.loc[~mask].copy(),audit

```

## Complete grading tests

```python
"""Review priority never becomes approval or a no-change conclusion."""
from pathlib import Path
import sys,tempfile,unittest,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'code'))
import geopandas as gpd,pandas as pd
from shapely.geometry import LineString
from engine.review_confidence import seed_grade,attach_review_grades,select_review
from engine.fast_gt_reconciliation import _publish_assisted_changes


def fixture():
    rows=[]
    for i,grade in enumerate([0,1,2]):
        axis=LineString([(500000,3300000+i*50),(500100,3300000+i*50)])
        rows.append(dict(change_id=str(i),change_typ='added',change_src='AUTO',truth_id='',
            axis_wkt=axis.wkt,width_bef=0.,width_aft=6.,confidence=.3,
            review_grade=grade,review_grade_version=2,geometry=axis.buffer(3,cap_style='flat')))
    frame=gpd.GeoDataFrame(rows,geometry='geometry',crs=32650)
    return frame


class ReviewConfidenceTests(unittest.TestCase):
    def test_local_support_is_not_a_temporal_or_truth_shortcut(self):
        row=dict(change_typ='added',v2_publication_level='Candidate',after_probability_ratio=.5,
            before_valid_ratio=1.,after_valid_ratio=1.,v2_temporal_state='persistent_change',before_surface_ratio=0.)
        self.assertEqual(seed_grade(row),0)
        self.assertEqual(seed_grade(dict(row,after_probability_ratio=1.)),0)
        self.assertEqual(seed_grade(dict(row,v2_publication_level='Probable')),1)
        self.assertEqual(seed_grade(dict(row,v2_patch_state='strong_change')),2)
        self.assertEqual(seed_grade(dict(row,after_probability_ratio=None)),0)

    def test_supported_seed_preserves_whole_connected_object(self):
        seeds=fixture();objects=seeds.iloc[:1].copy();objects['object_id']='one'
        seeds['v2_publication_level']='Candidate'
        seeds.loc[1,'v2_publication_level']='Probable'
        membership=pd.DataFrame(dict(object_id=['one','one'],seed_id=[0,1]))
        result=attach_review_grades(objects,seeds,membership)
        self.assertEqual(result.review_grade.iloc[0],1)
        self.assertTrue(result.geometry.equals(objects.geometry))

    def test_low_only_exits_pending_queue_with_complete_audit(self):
        frame=fixture()
        with tempfile.TemporaryDirectory() as temp:
            result=_publish_assisted_changes(frame,Path(temp),'a','b',require_review=True)
            self.assertEqual(result['review_candidate_count'],2)
            self.assertEqual(result['low_confidence_count'],1)
            self.assertTrue(gpd.read_file(result['road_changes']).empty)
            low=gpd.read_file(result['event_geometry_audit'],layer='low_confidence_candidates')
            self.assertEqual(len(low),1);self.assertTrue(low.geometry.iloc[0].equals(frame.geometry.iloc[0]))
            self.assertEqual(len(gpd.read_file(result['event_geometry_audit'],layer='all_review_candidates')),3)

    def test_confirmed_publication_is_never_filtered(self):
        frame=fixture()
        with tempfile.TemporaryDirectory() as temp:
            result=_publish_assisted_changes(frame,Path(temp),'a','b',require_review=False)
            self.assertEqual(len(gpd.read_file(result['road_changes'])),3)
            self.assertNotIn('low_confidence_count',result)

    def test_reference_and_width_proposals_preserve_semantics(self):
        frame=fixture();frame['review_grade']=0
        frame.loc[0,'change_src']='GT_ASSISTED';frame.loc[0,'truth_id']='explicit'
        frame.loc[1,'truth_id']='linked'
        frame.loc[2,'change_typ']='widened'
        chosen,low,audit=select_review(frame,frame)
        self.assertEqual(len(chosen),3);self.assertTrue(low.empty)

    def test_ungraded_or_malformed_cache_is_not_silently_removed(self):
        for frame in [fixture().drop(columns='review_grade'),fixture().assign(review_grade=None),
                      fixture().assign(review_grade_version=1),
                      fixture().assign(review_grade_version=999)]:
            chosen,low,_=select_review(frame,frame)
            self.assertEqual(len(chosen),3);self.assertTrue(low.empty)

    def test_support_on_different_component_does_not_transfer(self):
        frame=fixture();chosen,low,_=select_review(frame,frame)
        self.assertEqual(set(chosen.change_id),{'1','2'})
        self.assertEqual(set(low.change_id),{'0'})

    def test_missing_seed_evidence_preserves_review(self):
        self.assertEqual(seed_grade({'change_typ':'added'}),1)
        self.assertEqual(seed_grade(dict(change_typ='removed',v2_patch_state=float('nan'),v2_publication_level=None)),1)

    def test_empty_and_unknown_evidence_states_follow_strict_policy(self):
        # Empty inputs are ungraded legacy evidence. Nonempty unknown states
        # provide no recognized change support, so remain low unless a known
        # supporting state is also present. This is priority, not no-change.
        for patch,publication,expected in [('', '', 1),('  ',None,1),
                ('unknown','',0),('', 'unknown',0),('unknown','unknown',0),
                ('unknown','Probable',1),('strong_change','unknown',2),
                ('uncertain','Candidate',0)]:
            with self.subTest(patch=patch,publication=publication):
                self.assertEqual(seed_grade(dict(change_typ='added',v2_patch_state=patch,
                    v2_publication_level=publication)),expected)

    def test_grades_never_replace_original_confidence(self):
        frame=fixture();frame['confidence']=[.17,.42,.87]
        chosen,low,_=select_review(frame,frame)
        combined=pd.concat([chosen,low]).sort_index()
        self.assertEqual(combined.confidence.tolist(),frame.confidence.tolist())

    def test_empty_queue_and_audit_ids_round_trip(self):
        for frame in [fixture().assign(review_grade=0),fixture().iloc[:0]]:
            with tempfile.TemporaryDirectory() as temp:
                result=_publish_assisted_changes(frame,Path(temp),'a','b',require_review=True)
                self.assertEqual(result['review_candidate_count'],0)
                self.assertTrue(gpd.read_file(result['review_candidates']).empty)
                all_rows=gpd.read_file(result['event_geometry_audit'],layer='all_review_candidates')
                low=gpd.read_file(result['event_geometry_audit'],layer='low_confidence_candidates')
                decisions=json.loads(Path(result['review_selection']).read_text(encoding='utf-8'))['objects']
                self.assertEqual(set(low.change_id.astype(str)),set(all_rows.change_id.astype(str)))
                self.assertEqual(set(low.change_id.astype(str)),{r['change_id'] for r in decisions})
                self.assertTrue(all(not r['selected'] for r in decisions))


if __name__=='__main__':unittest.main()

```
