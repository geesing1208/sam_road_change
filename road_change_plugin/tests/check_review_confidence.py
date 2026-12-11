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
