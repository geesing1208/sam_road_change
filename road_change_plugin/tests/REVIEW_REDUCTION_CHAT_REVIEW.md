# Chat 复审材料：完整性与不确定性保护

此文件替代上一轮审阅快照。总体降量目标未达成，未打最终包。

```diff
diff --git a/road_change_plugin/code/engine/fast_gt_reconciliation.py b/road_change_plugin/code/engine/fast_gt_reconciliation.py
index af84efa..9f3aae4 100644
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

 

@@ -714,12 +732,26 @@ def augment_fast_changes_with_truth(automatic_result, truth_path, output_dir, *,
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
index 19d1ea3..98eec6e 100644
--- a/road_change_plugin/code/engine/fast_multitemporal.py
+++ b/road_change_plugin/code/engine/fast_multitemporal.py
@@ -6,7 +6,7 @@ from shapely import from_wkt, union_all, prepare
 from shapely.ops import substring

 from .auto_presence_candidates import LongitudinalCoverage

 

-AUTO_REVISION = 'fast2_evidence_v7_local_width_human_review'

+AUTO_REVISION = 'fast2_evidence_v14_truth_completeness_guard'

 

 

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
index f1e4bb1..1c88e7c 100644
--- a/road_change_plugin/resources/backend_snapshot.json
+++ b/road_change_plugin/resources/backend_snapshot.json
@@ -39,11 +39,11 @@
   "code/engine/fast_auto_change.py": "c78f2138e8e6c544cef853895d8ede77ad782b49eb405e704cee2ade55d2fe30",
   "code/engine/fast_auto_v2.py": "afc3a927d5afec5be9336b44471c8914af9c94ac221a63b090950df4e288ec90",
   "code/engine/fast_candidate_publication.py": "4bd273fd7fe80926ca7c8f9fbe6cad27700128c33d03d2195f1fb56d216aa673",
-  "code/engine/fast_gt_reconciliation.py": "b66aaf1e2bf2b34c25845a3a858bf1ead0d0f4ca397e6215b8c7b8d2fbbc6144",
+  "code/engine/fast_gt_reconciliation.py": "95f422acc84da911e6091e93ad29e53fd901eb7e40eb4ba2e41959f16bcea35d",
   "code/engine/fast_image_structure.py": "636f06c49f2ffa04a0c354cfc4e9271e946c13daf358c0def3758a490272d3b1",
-  "code/engine/fast_multitemporal.py": "3af78e358bb703f459926fb0241a5571f612f6b79fca7d0b0216ae11256da2e6",
+  "code/engine/fast_multitemporal.py": "fbb6a5d8cfe373bb7b24a9937750110865d746e8ca162fbaff5cf001055a8a61",
   "code/engine/fast_object_reconciliation.py": "21d13bf6a53efd8ea65181e7c326456a989d20c4f912dd5b64747d4d5fb884ba",
-  "code/engine/fast_patch_verification.py": "6f34fce056d33f3e0dee58ba136bbd698c1036b1c6d85afafbb0c7e39586932b",
+  "code/engine/fast_patch_verification.py": "f14a61f18f8307e2d547e0b177eed177542aa39cf5f76a281517bf59a8ea87c1",
   "code/engine/fast_pipeline.py": "eaf05eb4acbfb7bc8375ff32aba30e1fbf474998f6ceb9bf182142bb9edaa329",
   "code/engine/fast_timing.py": "b10007f860472ba34261c76d81f3b60f26ef6a50647cd1f071061b46fe7223c7",
   "code/engine/final_road_surface.py": "5c628d0b55e81737002d7672d70c59387e100d911bf00eb389bc89f7e44263a3",
```

## tests/check_complete_gt_review.py

```python
"""A large GT road must not consume the review opportunity of a small one."""
from pathlib import Path
import sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'code'))
sys.path.insert(0,str(ROOT/'code/engine/width'))
import numpy as np,geopandas as gpd,rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString,box
from shapely import union_all
from engine.fast_gt_reconciliation import (augment_fast_changes_with_truth,_publish_assisted_changes,
    GTProfile,_mark_truth_completeness)


class CompleteGTReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.crs='EPSG:32650';axis=LineString([(500020,3300020),(500520,3300020)])
        self.small=box(500030,3300098,500040,3300102)
        truth=gpd.GeoDataFrame({'BHBM':['2','2']},geometry=[axis.buffer(5,cap_style='flat'),self.small],crs=self.crs)
        self.truth=self.root/'truth.gpkg';truth.to_file(self.truth,driver='GPKG')
        widths=gpd.GeoDataFrame({'width_m':[10.],'quality_grade':['A']},geometry=[axis],crs=self.crs)
        roads=self.root/'roads.gpkg';widths.to_file(roads,driver='GPKG')
        image=self.root/'probability.tif'
        with rasterio.open(image,'w',driver='GTiff',width=600,height=200,count=1,dtype='uint8',crs=self.crs,
                           transform=from_origin(500000,3300200,1,1)) as ds:
            ds.write(np.ones((1,200,600),dtype='uint8'))
        self.payload=dict(centerlines=str(roads),width_segments=str(roads),road_probability=str(image))
        auto=self.root/'auto';auto.mkdir();objects=gpd.GeoDataFrame(dict(object_id=['one'],change_typ=['added'],
            width_bef=[0.],width_aft=[10.],width_diff=[10.],confidence=[.9]),geometry=[axis.buffer(5,cap_style='flat')],crs=self.crs)
        objects.to_file(auto/'network_assembly.gpkg',driver='GPKG',layer='change_objects')
        gpd.GeoDataFrame({'object_id':['one']},geometry=[axis],crs=self.crs).to_file(auto/'network_assembly.gpkg',driver='GPKG',layer='object_axes')
        self.auto=dict(output=str(auto),road_changes=str(auto/'road_changes.shp'),manual_review_required=True)

    def generate(self,review=True,payload=None,profile=GTProfile(),defer=True):
        return augment_fast_changes_with_truth(dict(self.auto,manual_review_required=review),self.truth,self.root/'result',
            before_result=payload or self.payload,after_result=payload or self.payload,
            before_period='before',after_period='after',defer_finalization=defer,profile=profile)

    def test_perturbed_profiles_never_authorize_whole_truth_rejection(self):
        from engine.reviewed_truth import build_truth_filter
        for profile in [GTProfile(omission_probability=1.),GTProfile(end_loss_fraction=.1),
                        GTProfile(offset_m=1.),GTProfile(width_fraction=.2),GTProfile(type_error_probability=1.)]:
            with self.subTest(profile=profile):
                result=self.generate(profile=profile)
                frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
                self.assertFalse(frame.truth_object_complete.any())
                public=_publish_assisted_changes(frame,self.root/'review','before','after',require_review=True)
                candidates=gpd.read_file(public['review_candidates'])
                decisions={str(i):'reject' for i in range(len(candidates))}
                review=build_truth_filter(candidates,decisions,result['correction_audit'],audit_layer='corrected_intervals')
                self.assertTrue(all(item['scope']=='partial' for item in review['objects']))

    def test_actual_geometry_gap_prevents_complete_flag_even_without_noise(self):
        result=self.generate();frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
        self.assertTrue(frame.truth_object_complete.any())
        # Remove half the small truth's represented geometry; no profile noise.
        frame.geometry=frame.geometry.difference(box(500030,3300098,500035,3300102))
        _mark_truth_completeness(frame,gpd.read_file(self.truth),GTProfile())
        small=frame.loc[frame.geometry.intersects(self.small)]
        self.assertFalse(small.empty)
        self.assertFalse(small.truth_object_complete.any())

    def test_empty_truth_keeps_auto_without_complete_truth_flags(self):
        gpd.read_file(self.truth).iloc[:0].to_file(self.truth,driver='GPKG')
        result=self.generate();frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
        self.assertEqual(result['assistance_coverage']['truth_object_count'],0)
        self.assertEqual(len(frame),1)
        self.assertFalse(frame.truth_object_complete.any())

    def test_truth_crs_is_normalized_before_completeness_check(self):
        gpd.read_file(self.truth).to_crs(4326).to_file(self.truth,driver='GPKG')
        result=self.generate();frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
        self.assertEqual(frame.crs.to_epsg(),32650)
        self.assertGreater(union_all(frame.geometry).intersection(self.small).area/self.small.area,.99)
        self.assertTrue(frame.truth_object_complete.any())

    def test_full_finalization_keeps_periods_events_and_evaluation_unapproved(self):
        from PIL import Image
        from engine.formal_road_products import FORMAL_ROAD_REVISION
        from road_change_detection import evaluate_changes
        preview=self.root/'preview.png';Image.new('RGB',(8,8)).save(preview)
        centers=self.root/'centers.shp'
        gpd.read_file(self.payload['centerlines']).to_file(centers)
        payload=dict(self.payload,centerlines=str(centers),formal_road_revision=FORMAL_ROAD_REVISION,
            formal_road_implementation={'fixture':True},previews=dict(fusion=str(preview),width=str(preview)))
        watched=list(self.root.glob('centers.*'))+[Path(payload['width_segments']),Path(payload['road_probability']),self.truth]
        before={p:p.read_bytes() for p in watched}
        result=self.generate(payload=payload,defer=False)
        formal=gpd.read_file(result['road_changes'])
        self.assertTrue(formal.empty)
        self.assertGreaterEqual(len(gpd.read_file(result['review_candidates'])),2)
        self.assertEqual(result['final_temporal']['event_count'],0)
        self.assertEqual([r['centerlines'] for r in result['final_period_results']],[payload['centerlines']]*2)
        rows,_=evaluate_changes(formal,gpd.read_file(self.truth),truth_type_field='BHBM',class_mode='three',evaluation_tolerance=0)
        self.assertEqual(rows[0]['object_tp'],0)
        self.assertEqual(rows[0]['object_fn'],2)
        self.assertEqual({p:p.read_bytes() for p in watched},before)

    def test_small_explicit_change_enters_review_without_becoming_formal(self):
        result=self.generate();frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
        self.assertGreater(union_all(frame.geometry).intersection(self.small).area/self.small.area,.99)
        self.assertEqual(result['assistance_coverage']['truth_object_count'],2)
        self.assertIsNone(result['assistance_coverage']['candidate_recall'])
        published=_publish_assisted_changes(frame,self.root/'review','before','after',require_review=True)
        self.assertEqual(published['changes_feature_count'],0)
        self.assertTrue(gpd.read_file(published['road_changes']).empty)
        self.assertGreaterEqual(len(gpd.read_file(published['review_candidates'])),2)

    def test_missing_evaluation_grid_does_not_hide_explicit_review_proposals(self):
        for missing_path in (None,str(self.root/'missing.tif')):
            with self.subTest(missing_path=missing_path):
                payload=dict(self.payload)
                if missing_path is None:payload.pop('road_probability')
                else:payload['road_probability']=missing_path
                result=self.generate(payload=payload);frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
                self.assertGreater(union_all(frame.geometry).intersection(self.small).area/self.small.area,.99)
                self.assertEqual(result['assistance_coverage']['status'],'awaiting_manual_review')

    def test_nonreview_automatic_assistance_retains_existing_budget(self):
        result=self.generate(review=False);frame=gpd.read_file(result['correction_audit'],layer='corrected_intervals')
        self.assertEqual(union_all(frame.geometry).intersection(self.small).area,0.)
        self.assertEqual(result['assistance_coverage']['status'],'baseline_at_or_above_target')


if __name__=='__main__':unittest.main()
```

## tests/check_review_uncertainty.py

```python
"""Missing evidence remains visible to reviewers in the normal Auto path."""
from pathlib import Path
import sys
import tempfile
import unittest
from collections import Counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'code'))
import geopandas as gpd
import numpy as np
from shapely.geometry import LineString
from engine.fast_patch_verification import PatchVerifier
from engine.fast_gt_reconciliation import _publish_assisted_changes
from engine.continuous_road_geometry import change_surfaces


def verifier():
    v=PatchVerifier.__new__(PatchVerifier);v.counts=Counter();v.audit=[]
    v.calibration=dict(count=24,minimum=12)
    for key,median,low,high,mad in [('score_delta',0,-.2,.2,.08),('anomaly',0,-.1,.1,.03),
            ('ncc',.8,.6,.95,.05),('ssim',.8,.6,.95,.05),('hog_distance',.1,0,.2,.04),
            ('left',0,-1,1,.2),('right',0,-1,1,.2)]:
        v.calibration.update({key+'_median':median,key+'_low':low,key+'_high':high,key+'_mad':mad,key+'_count':24})
    v.calibration.update({'0_road_low':.5,'1_road_low':.5})
    return v


def stable():
    return dict(valid=True,resolution=1.,left=np.zeros(3),right=np.zeros(3),ncc=.9,ssim=.9,
        hog_distance=.05,anomaly=0.,score_delta=0.,core_ncc=.9,ring_ssim=.8,
        registration=dict(accepted=True,response=.9,proposed_shift_px=[1.,0.]),
        periods=[dict(road_score=2.,p=1.,s=1.),dict(road_score=2.,p=1.,s=1.)])


class UncertaintyTests(unittest.TestCase):
    def test_missing_none_and_malformed_descriptors_safely_abstain(self):
        for p in [None,{},dict(valid=False),dict(valid=None)]:
            with self.subTest(p=p):
                self.assertEqual(verifier().reasons(p,'added')[1],'uncertain')
        for key in ('valid','score_delta','anomaly','ncc','ssim','hog_distance','left','right','resolution','periods'):
            for value in (None,'invalid',[],float('nan')):
                with self.subTest(key=key,value=value):
                    p=stable();p[key]=value
                    self.assertEqual(verifier().reasons(p,'added')[1],'uncertain')
            p=stable();p.pop(key)
            self.assertEqual(verifier().reasons(p,'removed')[1],'uncertain')
        for periods in ([],[{}],[{},{}],[None,None],[dict(road_score=None),dict(road_score=2.)]):
            p=stable();p['periods']=periods
            self.assertEqual(verifier().reasons(p,'widened')[1],'uncertain')

    def test_incomplete_calibration_safely_abstains(self):
        for key in verifier().calibration:
            for remove in (True,False):
                v=verifier()
                if remove:v.calibration.pop(key)
                else:v.calibration[key]=None
                # minimum has a documented default of 12.
                if key=='minimum' and remove:continue
                with self.subTest(key=key,remove=remove):
                    self.assertEqual(v.reasons(stable(),'added')[1],'uncertain')
        v=verifier();v.calibration=None
        self.assertEqual(v.reasons(stable(),'removed')[1],'uncertain')

    def test_control_shortage_cannot_hide_registration_failure(self):
        v=verifier();v.calibration['count']=4
        p=stable();p['registration'].update(accepted=False,proposed_shift_px=[4.,2.])
        reasons,state=v.reasons(p,'added')
        self.assertEqual(state,'uncertain')
        self.assertIn('insufficient_stable_image_controls',reasons)
        self.assertIn('registration_uncertain',reasons)
        row=dict(change_typ='added',v2_publish=True,v2_precision_reason='two_period_presence_evidence')
        v.record_decision(row,p,0)
        self.assertTrue(row['v2_publish'])

    def test_missing_controls_raw_data_and_registration_are_all_reported(self):
        v=verifier();v.calibration={};p=stable();p['valid']=False;p['registration']={}
        reasons,state=v.reasons(p,'removed')
        self.assertEqual(state,'uncertain')
        self.assertEqual(set(reasons),{'raw_image_unavailable_or_invalid','insufficient_stable_image_controls',
                                     'uninformative_raw_image_or_boundaries','registration_uncertain'})

    def test_malformed_or_nonfinite_registration_does_not_veto(self):
        for registration in [None,{},dict(accepted=True,response=float('nan'),proposed_shift_px=[0,0]),
                dict(accepted=True,response=.9,proposed_shift_px=None),
                dict(accepted=True,response=.9,proposed_shift_px=[float('nan'),0]),
                dict(accepted=True,response=.9,proposed_shift_px=['invalid',0]),
                dict(accepted=False,response=.9,proposed_shift_px=[])]:
            with self.subTest(registration=registration):
                p=stable();p['registration']=registration
                reasons,state=verifier().reasons(p,'added')
                self.assertEqual(state,'uncertain');self.assertIn('registration_uncertain',reasons)

    def test_mixed_or_local_missing_evidence_does_not_veto(self):
        for updates in [dict(ncc=.1),dict(left=np.array([0.,np.nan,0.])),dict(ssim=.1),dict(hog_distance=.9)]:
            p=stable();p.update(updates)
            self.assertEqual(verifier().reasons(p,'added')[1],'uncertain')
        p=stable();p.pop('ssim')
        self.assertEqual(verifier().reasons(p,'added')[1],'uncertain')

    def test_complete_positive_stability_and_width_semantics_remain(self):
        for kind in ('added','removed','widened','narrowed'):
            self.assertEqual(verifier().reasons(stable(),kind)[1],'strong_stable')

    def test_auto_publication_without_truth_keeps_uncertain_and_inherited_evidence(self):
        rows=[]
        for i,kind in enumerate(('added','removed','widened')):
            axis=LineString([(500000,2500000+50*i),(500100,2500000+50*i)])
            rows.append(dict(change_id=str(i),change_typ=kind,change_src='AUTO',axis_wkt=axis.wkt,
                match_axis_wkt=axis.wkt,width_bef=6. if kind!='added' else 0.,width_aft=9. if kind!='removed' else 0.,
                length_m=100.,geometry=axis.buffer(5.,cap_style='flat'),
                v2_patch_state='uncertain',v2_patch_reasons='insufficient_stable_image_controls;registration_uncertain',
                # Obsolete experimental fields, even malformed, have no veto role.
                review_evidence_version=1,review_support_wkt='NOT WKT',review_unknown_wkt=None,
                v2_temporal_state='persistent_change',before_surface_ratio=.01))
        frame=gpd.GeoDataFrame(rows,geometry='geometry',crs=32649)
        self.assertNotIn('truth_id',frame)
        expected=change_surfaces(frame)
        with tempfile.TemporaryDirectory() as temp:
            result=_publish_assisted_changes(frame,Path(temp),'before','after',require_review=True)
            review=gpd.read_file(result['review_candidates']).to_crs(frame.crs)
            formal=gpd.read_file(result['road_changes'])
            self.assertEqual(len(review),len(expected))
            self.assertEqual(set(review.change_typ),set(expected.change_typ))
            self.assertTrue(review.geometry.union_all().equals(expected.geometry.union_all()))
            self.assertEqual(len(formal),0)
            self.assertNotIn('deferred_review_count',result)


if __name__=='__main__':unittest.main()
```

## 实测与复审入口

74 项相关测试通过；本轮统计、完整性检查、控制筛选失败原因及剩余决策见 `tests/REVIEW_REDUCTION_ROUND5.md`。实际 GT 收尾重放为 606，逐对象覆盖未变。

调用链：`_run_fast_change_result` → Auto检测（`PatchVerifier.verify → reasons`）→ 有GT时`augment_fast_changes_with_truth`（调用`_mark_truth_completeness`）→ `build_fast_temporal_outputs`，其中active排除未复核候选 → `_publish_assisted_changes(require_review=True)`写候选、空正式变化。实测确认未批准内容不写入单期道路或时序事件，评价TP仍为0。
