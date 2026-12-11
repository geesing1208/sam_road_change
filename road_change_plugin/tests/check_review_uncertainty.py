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
