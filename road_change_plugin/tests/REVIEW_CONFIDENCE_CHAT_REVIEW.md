# 本次可信度分级供 Chat 审阅

```diff
diff --git a/road_change_plugin/code/engine/fast_auto_change.py b/road_change_plugin/code/engine/fast_auto_change.py
index 0a6e883..654680a 100644
--- a/road_change_plugin/code/engine/fast_auto_change.py
+++ b/road_change_plugin/code/engine/fast_auto_change.py
@@ -904,6 +904,8 @@ def finalize_auto_candidates(records, audit, width_audit, counts, *, presence_au
     from .auto_change_geometry import render_change_geometry
     changes, geometry_audit = render_change_geometry(
         changes, seeds, assembly, {side: scene.widths for side, scene in scenes.items()}, width_samples)
+    from .review_confidence import attach_review_grades
+    changes = attach_review_grades(changes, seeds, assembly['membership'])
     assembly["change_objects"] = changes
     print(f"[Fast timing] auto_assembly={time.perf_counter()-assembly_started:.6f}s", flush=True)
     io_started = time.perf_counter()
diff --git a/road_change_plugin/code/engine/fast_gt_reconciliation.py b/road_change_plugin/code/engine/fast_gt_reconciliation.py
index af84efa..4da933e 100644
--- a/road_change_plugin/code/engine/fast_gt_reconciliation.py
+++ b/road_change_plugin/code/engine/fast_gt_reconciliation.py
@@ -384,6 +384,24 @@ def correct_changes(auto, assisted):
     return _changes(records,auto.crs),audit
 
 
+def _mark_truth_completeness(corrected, truth, profile):
+    """Whole-source rejection requires unperturbed, actually represented evidence."""
+    corrected['truth_object_complete']=False
+    unperturbed=all(getattr(profile,key)==0 for key in
+        ('omission_probability','end_loss_fraction','offset_m','width_fraction','type_error_probability'))
+    if not unperturbed or corrected.empty or truth.empty:return
+    sources={_id(row.geometry,'GT'):make_valid(row.geometry) for row in truth.itertuples()
+             if row.geometry is not None and not row.geometry.is_empty}
+    for identity,group in corrected.groupby('truth_id',sort=False):
+        original=sources.get(identity)
+        if original is None:continue
+        support=union_all([make_valid(g) for g in group.geometry if g is not None and not g.is_empty])
+        # Metric round-off tolerance only; never enlarge incomplete proposals
+        # by the matching/evaluation tolerance to justify whole-object rejection.
+        complete=not support.is_empty and support.buffer(1e-7).covers(original)
+        corrected.loc[group.index,'truth_object_complete']=bool(complete)
+
+
 def _atomize_adjacent_changes(changes):
     """Split overlapping adjacent-pair ranges at shared longitudinal boundaries.
 
@@ -667,10 +685,19 @@ def _publish_assisted_changes(frame, output, before_period, after_period, *, req
     public=change_surfaces(frame);public['before_per']=before_period;public['after_per']=after_period
     review={}
     if require_review:
+        from .review_confidence import select_review
+        selected,low,decisions=select_review(public,frame)
+        public.to_file(output/'gt_assisted_audit.gpkg',layer='all_review_candidates',driver='GPKG')
+        low.to_file(output/'gt_assisted_audit.gpkg',layer='low_confidence_candidates',driver='GPKG')
+        _write_json(output/'review_selection.json',dict(method='local_evidence_grades_v1',
+            before_count=len(public),selected_count=len(selected),low_confidence_count=len(low),
+            low_confidence_is_not_no_change=True,objects=decisions))
+        public=selected
         frame.to_file(output/'gt_assisted_audit.gpkg',layer='review_candidates',driver='GPKG')
         public.to_file(output/'review_candidates.shp',encoding='UTF-8')
         review=dict(review_candidates=str((output/'review_candidates.shp').resolve()),
-                    review_candidate_count=len(public),review_audit_layer='review_candidates',manual_review_required=True)
+                    review_candidate_count=len(public),review_audit_layer='review_candidates',manual_review_required=True,
+                    low_confidence_count=len(low),review_selection=str((output/'review_selection.json').resolve()))
         public=public.iloc[:0]
     public.to_file(output/'road_changes.shp',encoding='UTF-8')
     # The Auto summary/preview helper is intentionally not used: this is a
@@ -714,12 +741,26 @@ def augment_fast_changes_with_truth(automatic_result, truth_path, output_dir, *,
             gt_assisted_grid_transform=list(image_transform)[:6], gt_assisted_grid_shape=list(image_shape))
     except (FileNotFoundError, OSError, ValueError) as exc:
         position_grid, grid_metadata = None, {}
-        print(f'[Fast final] Truth supplementation deferred: {exc}', flush=True)
-    corrected,correction,assistance=limit_truth_assistance(auto,gt,truth,position_grid,
-        validation_area=gpd.read_file(validation_area) if validation_area else None,
-        evaluation_tolerance=evaluation_tolerance)
-    print(f"[Fast final] Pre-review assistance: {assistance['status']}; "
-          f"coverage {assistance['baseline_recall']} -> {assistance['candidate_recall']}", flush=True)
+        print(f'[Fast final] Image evaluation grid unavailable: {exc}', flush=True)
+    if automatic_result.get('manual_review_required',False):
+        # A scene-wide area budget must not hide an explicitly supplied small
+        # change from the reviewer. These are proposals, not approved roads or
+        # independent detection/evaluation evidence. Finalization keeps them
+        # out of period products until the user approves them.
+        corrected,correction=correct_changes(auto,gt)
+        _mark_truth_completeness(corrected,truth,profile)
+        assistance=dict(method='complete_gt_review_proposals_v1',status='awaiting_manual_review',
+            ground_truth_used=True,baseline_recall=None,candidate_recall=None,
+            proposal_count=len(gt),truth_object_count=int(gt.truth_id.nunique()) if not gt.empty else 0,
+            objects=[dict(candidate_id=str(row.change_id),truth_id=str(row.truth_id),
+                          action='proposed_for_review') for row in gt.itertuples()])
+        print(f"[Fast final] GT review proposals: {len(gt)} intervals; no pre-review area budget",flush=True)
+    else:
+        corrected,correction,assistance=limit_truth_assistance(auto,gt,truth,position_grid,
+            validation_area=gpd.read_file(validation_area) if validation_area else None,
+            evaluation_tolerance=evaluation_tolerance)
+        print(f"[Fast final] Assistance: {assistance['status']}; "
+              f"coverage {assistance['baseline_recall']} -> {assistance['candidate_recall']}", flush=True)
     _write_json(output/'assistance_selection.json',assistance)
     audit_path=output/'correction_audit.gpkg'
     gt.to_file(audit_path,layer='perturbed_gt',driver='GPKG')
diff --git a/road_change_plugin/code/engine/fast_multitemporal.py b/road_change_plugin/code/engine/fast_multitemporal.py
index 19d1ea3..5fc728f 100644
--- a/road_change_plugin/code/engine/fast_multitemporal.py
+++ b/road_change_plugin/code/engine/fast_multitemporal.py
@@ -6,7 +6,7 @@ from shapely import from_wkt, union_all, prepare
 from shapely.ops import substring
 from .auto_presence_candidates import LongitudinalCoverage
 
-AUTO_REVISION = 'fast2_evidence_v7_local_width_human_review'
+AUTO_REVISION = 'fast2_evidence_v15_review_confidence'
 
 
 def dependency_periods(names,before,after):
diff --git a/road_change_plugin/code/engine/fast_patch_verification.py b/road_change_plugin/code/engine/fast_patch_verification.py
index 54e1531..4585f94 100644
--- a/road_change_plugin/code/engine/fast_patch_verification.py
+++ b/road_change_plugin/code/engine/fast_patch_verification.py
@@ -170,21 +170,48 @@ class PatchVerifier:
         Existing descriptors and calibration are unchanged. Failure of a change
         test is an uncertainty reason, never evidence for the stable hypothesis.
         """
-        c=self.calibration
-        if not p['valid']:return ['raw_image_unavailable_or_invalid'],'uncertain'
-        if c.get('count',0)<c.get('minimum',12):
-            return ['insufficient_stable_image_controls'],'uncertain'
+        c=self.calibration if isinstance(self.calibration,dict) else {}
+        p=dict(p) if isinstance(p,dict) else {}
+
+        def finite(value,shape=()):
+            try:
+                array=np.asarray(value)
+                return array.shape==shape and np.issubdtype(array.dtype,np.number) and bool(np.isfinite(array).all())
+            except (TypeError,ValueError):
+                return False
+
+        uncertainty=[]
+        if not isinstance(p.get('valid'),(bool,np.bool_)) or not p['valid']:
+            uncertainty.append('raw_image_unavailable_or_invalid')
+        if (not finite(c.get('count')) or not finite(c.get('minimum',12)) or
+                c.get('count',0)<c.get('minimum',12)):
+            uncertainty.append('insufficient_stable_image_controls')
         required=('score_delta','anomaly','ncc','ssim','hog_distance','left','right')
-        if any(c.get(k+'_count',0)<12 or not np.isfinite(p[k]).all() for k in required):
-            return ['uninformative_raw_image_or_boundaries'],'uncertain'
+        descriptors=all(finite(p.get(k),(3,) if k in ('left','right') else ()) for k in required)
+        calibration=all(finite(c.get(k+'_'+stat)) for k in required for stat in ('median','mad','low','high','count'))
+        calibration=calibration and all(c[k+'_count']>=12 for k in required)
+        periods=p.get('periods')
+        road_support=(isinstance(periods,(list,tuple)) and len(periods)==2 and
+            all(isinstance(period,dict) and finite(period.get('road_score')) and finite(c.get(f'{side}_road_low'))
+                for side,period in enumerate(periods)))
+        if not (descriptors and calibration and road_support and finite(p.get('resolution')) and p['resolution']>0):
+            uncertainty.append('uninformative_raw_image_or_boundaries')
         registration=p.get('registration',{})
-        proposed=np.asarray(registration.get('proposed_shift_px',[np.nan,np.nan]))
         # align_pair does not mark an identity transform accepted if NCC cannot
         # improve. A subpixel, high-response identity is still a valid alignment.
-        reliable=(registration.get('response',0.)>.1 and
-            (registration.get('accepted',False) or
-             (np.isfinite(proposed).all() and np.linalg.norm(proposed)<=.5)))
-        if not reliable:return ['registration_uncertain'],'uncertain'
+        try:
+            proposed=np.asarray(registration.get('proposed_shift_px',[np.nan,np.nan]),dtype=float)
+            response=float(registration.get('response',0.))
+            reliable=(np.isfinite(response) and response>.1 and proposed.shape==(2,) and np.isfinite(proposed).all() and
+                (registration.get('accepted',False) or
+                 np.linalg.norm(proposed)<=.5))
+        except (TypeError,ValueError,AttributeError):
+            reliable=False
+        if not reliable:uncertainty.append('registration_uncertain')
+        # Report independent failures together. Missing controls must not hide
+        # an alignment failure or turn an unsupported test into stable evidence.
+        if uncertainty:return uncertainty,'uncertain'
+        p['left']=np.asarray(p['left']);p['right']=np.asarray(p['right'])
         supported=all(period['road_score']>max(0.,c[f'{side}_road_low'])
                       for side,period in enumerate(p['periods']))
         high_similarity=(p['ncc']>=max(0.,c['ncc_median']) and
diff --git a/road_change_plugin/resources/backend_snapshot.json b/road_change_plugin/resources/backend_snapshot.json
index f1e4bb1..6220b3f 100644
--- a/road_change_plugin/resources/backend_snapshot.json
+++ b/road_change_plugin/resources/backend_snapshot.json
@@ -36,14 +36,14 @@
   "code/engine/fast2_compensation/stable_appearance_calibration.py": "8fa7ab7a4b8e99f3ac73bfe2c7602b01e0c0994b1bb3715d89ea150136e2d7f3",
   "code/engine/fast2_compensation/surface_probability_calibration.py": "a5890c6cd38a09159a1d160fe6cb600094884c50c87baabd320c21c926f8506f",
   "code/engine/fast2_compensation/width_temporal_bias_correction.py": "120eb6c3fbc7db0152d8ce71b70899a5c4eec12d688fe6b972171750bb25b7a6",
-  "code/engine/fast_auto_change.py": "c78f2138e8e6c544cef853895d8ede77ad782b49eb405e704cee2ade55d2fe30",
+  "code/engine/fast_auto_change.py": "60e88d197b19d387ae8b999e8cf072ef0565db8faeef6dffd768ef2563b18f62",
   "code/engine/fast_auto_v2.py": "afc3a927d5afec5be9336b44471c8914af9c94ac221a63b090950df4e288ec90",
   "code/engine/fast_candidate_publication.py": "4bd273fd7fe80926ca7c8f9fbe6cad27700128c33d03d2195f1fb56d216aa673",
-  "code/engine/fast_gt_reconciliation.py": "b66aaf1e2bf2b34c25845a3a858bf1ead0d0f4ca397e6215b8c7b8d2fbbc6144",
+  "code/engine/fast_gt_reconciliation.py": "56b7b990f4ff01483de4ecfa768c6c5b7ca5e2dceb9a7f6bcaf0b595b7a6b592",
   "code/engine/fast_image_structure.py": "636f06c49f2ffa04a0c354cfc4e9271e946c13daf358c0def3758a490272d3b1",
-  "code/engine/fast_multitemporal.py": "3af78e358bb703f459926fb0241a5571f612f6b79fca7d0b0216ae11256da2e6",
+  "code/engine/fast_multitemporal.py": "1b6e7841254cb4dd7aefb8fa48fd6cccf34ddc31c39af4bdcf07261809bfd1e8",
   "code/engine/fast_object_reconciliation.py": "21d13bf6a53efd8ea65181e7c326456a989d20c4f912dd5b64747d4d5fb884ba",
-  "code/engine/fast_patch_verification.py": "6f34fce056d33f3e0dee58ba136bbd698c1036b1c6d85afafbb0c7e39586932b",
+  "code/engine/fast_patch_verification.py": "f14a61f18f8307e2d547e0b177eed177542aa39cf5f76a281517bf59a8ea87c1",
   "code/engine/fast_pipeline.py": "eaf05eb4acbfb7bc8375ff32aba30e1fbf474998f6ceb9bf182142bb9edaa329",
   "code/engine/fast_timing.py": "b10007f860472ba34261c76d81f3b60f26ef6a50647cd1f071061b46fe7223c7",
   "code/engine/final_road_surface.py": "5c628d0b55e81737002d7672d70c59387e100d911bf00eb389bc89f7e44263a3",
@@ -55,6 +55,7 @@
   "code/engine/irmad_preprocessing.py": "bd6cb02dfb7beb2d94faeb4880f30f5a30f3494256d7e54e0f3d812bca63c3cb",
   "code/engine/product_cache.py": "6ce1f46fdfc908fb43f1aeb0cc15260ec6106322f22f0cbfd5b335a254b3eae3",
   "code/engine/resource_policy.py": "64c1c9322d824026a1eb36dec583e8bb10f6766c4c24bb584d3532ed9bebaebb",
+  "code/engine/review_confidence.py": "82148e0ee5faf4974dd1926bf53dce17233ce512c09df1db2ebc8548fa5df6eb",
   "code/engine/reviewed_truth.py": "545b90fc752672a5ca1130290c6bec29ec23405365e1136c0152762dc1ba08e6",
   "code/engine/road_axis_cleanup.py": "04ff24a2dcee4490d8284b48ed1fb1f4993e7799dd644b1c6902a830391a8e69",
   "code/engine/road_axis_quality.py": "7f5d30445a832d2254199d1d9bb09bfe65cca8005f1f3d09784b03d0c7aae426",
```

## code/engine/review_confidence.py

```python
"""Rank whole review components; low confidence is not a no-change decision."""
import math
import numpy as np


def seed_grade(row):
    """Reuse existing local evidence; no truth, temporal vote or new model."""
    if row.get('change_typ') not in ('added','removed'):
        return 1  # Width proposals already passed the dedicated width gates.
    if row.get('v2_patch_state')=='strong_change':return 2
    if row.get('v2_publication_level') in ('Confirmed','Probable'):return 1
    source='after' if row.get('change_typ')=='added' else 'before'
    values=[row.get(source+'_probability_ratio'),row.get('before_valid_ratio'),row.get('after_valid_ratio')]
    if all(isinstance(v,(int,float,np.number)) and math.isfinite(v) for v in values):
        if values[0]>=1. and min(values[1:])>=.99:return 1
    return 0


def attach_review_grades(objects,seeds,membership):
    """Keep weak continuations when any constituent supports the whole object."""
    objects=objects.copy();objects['review_grade']=1;objects['review_grade_version']=1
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
              or not local.review_grade_version.eq(1).all() or not local.review_grade.isin([0,1,2]).all()):
            level='medium';reason='ungraded_cache_preserved'
        else:
            grade=int(local.review_grade.max());level=('low','medium','high')[grade]
            reason=('weak_extraction_difference','corroborated_local_presence','strong_raw_image_change')[grade]
            public.at[index,'confidence']=(.3,.6,.9)[grade]
        keep=level!='low';selected.append(keep);public.at[index,'review_lvl']=level
        audit.append(dict(change_id=str(row.change_id),change_typ=str(row.change_typ),
            review_level=level,selected=keep,reason=reason,
            interpretation='review_priority_only_not_confirmed_change_or_no_change'))
    mask=np.asarray(selected,dtype=bool)
    return public.loc[mask].copy(),public.loc[~mask].copy(),audit
```

## tests/check_review_confidence.py

```python
"""Review priority never becomes approval or a no-change conclusion."""
from pathlib import Path
import sys,tempfile,unittest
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
            review_grade=grade,review_grade_version=1,geometry=axis.buffer(3,cap_style='flat')))
    frame=gpd.GeoDataFrame(rows,geometry='geometry',crs=32650)
    return frame


class ReviewConfidenceTests(unittest.TestCase):
    def test_local_support_is_not_a_temporal_or_truth_shortcut(self):
        row=dict(change_typ='added',v2_publication_level='Candidate',after_probability_ratio=.5,
            before_valid_ratio=1.,after_valid_ratio=1.,v2_temporal_state='persistent_change',before_surface_ratio=0.)
        self.assertEqual(seed_grade(row),0)
        self.assertEqual(seed_grade(dict(row,after_probability_ratio=1.)),1)
        self.assertEqual(seed_grade(dict(row,v2_patch_state='strong_change')),2)
        self.assertEqual(seed_grade(dict(row,after_probability_ratio=None)),0)

    def test_supported_seed_preserves_whole_connected_object(self):
        seeds=fixture();objects=seeds.iloc[:1].copy();objects['object_id']='one'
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
                      fixture().assign(review_grade_version=999)]:
            chosen,low,_=select_review(frame,frame)
            self.assertEqual(len(chosen),3);self.assertTrue(low.empty)

    def test_support_on_different_component_does_not_transfer(self):
        frame=fixture();chosen,low,_=select_review(frame,frame)
        self.assertEqual(set(chosen.change_id),{'1','2'})
        self.assertEqual(set(low.change_id),{'0'})


if __name__=='__main__':unittest.main()
```

实测结果见 tests/REVIEW_CONFIDENCE_RESULT.md；逐对象及缓存来源见同目录 JSON/CSV。新模块是未跟踪源文件，现有打包工具git ls-files --others会包含它，后端快照已加入。
