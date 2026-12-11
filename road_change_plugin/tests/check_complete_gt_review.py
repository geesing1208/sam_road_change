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
