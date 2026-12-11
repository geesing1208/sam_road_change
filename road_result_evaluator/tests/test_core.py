import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box,MultiPolygon
import core

class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project=self.root/'project';self.project.mkdir()
        raster=self.project/'image.tif'
        with rasterio.open(raster,'w',driver='GTiff',width=240,height=100,count=1,dtype='uint8',crs='EPSG:32650',transform=from_origin(0,50,.5,.5)) as ds:ds.write(np.ones((1,100,240),dtype='uint8'))
        def vector(name,geom,attrs):
            path=self.project/(name+'.gpkg');gpd.GeoDataFrame(attrs,geometry=geom,crs='EPSG:32650').to_file(path,driver='GPKG');return str(path)
        self.row=dict(key=['区域一','2020','2021'],enabled=True,predicted=vector('prediction',[box(10,20,60,25)],{'change_typ':['added']}),truth=vector('truth',[box(10,20,60,25)],{'BHBM':[2]}),area=vector('area',[box(0,0,120,50)],{}),image=str(raster),truth_field='BHBM',type_map={},reviewed=False,review={},review_policy='original',audit='',audit_layer='changes',ground_truth_used=False,manual_review_required=False,products={})
    def tearDown(self):self.temp.cleanup()
    def test_exact_match_and_metre_conversion(self):
        r=core.evaluate_pair(self.row);self.assertEqual(r['status'],'completed');m=r['metrics']
        self.assertEqual(m['change_recall'],1);self.assertEqual(m['change_precision'],1)
        self.assertEqual(m['road_centerline_completeness'],1);self.assertEqual(m['centerline_mean_offset_px'],0)
        self.assertEqual(r['metres_per_pixel'],.5);self.assertEqual(core.aggregate([r])['metrics']['change_type_accuracy'],1)
    def test_disjoint_excluded_and_outputs_read_only(self):
        bad=copy.deepcopy(self.row);path=self.project/'outside.gpkg'
        gpd.GeoDataFrame({'BHBM':[2]},geometry=[box(1000,20,1050,25)],crs='EPSG:32650').to_file(path,driver='GPKG')
        bad['truth']=str(path);bad['key']=['区域二','2020','2021']
        before={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.project.iterdir() if p.is_file()}
        output,report=core.run_evaluation(dict(root=str(self.project),rows=[self.row,bad]),self.root/'output')
        self.assertEqual(len(report['aggregate']['included']),1);self.assertEqual(len(report['aggregate']['excluded']),1)
        self.assertIn('无有效交集',report['results'][1]['reason']);self.assertEqual(report['aggregate']['metrics']['change_precision'],1)
        from openpyxl import load_workbook
        book=load_workbook(Path(output)/'精度评价.xlsx');self.assertEqual(book['总体精度']['D2'].value,1)
        self.assertEqual(book['总体精度'].max_row,2);self.assertEqual(book['总体精度'].max_column,8)
        self.assertNotIn('逐变化对',book.sheetnames);self.assertNotIn('总体与各区',book.sheetnames)
        self.assertTrue(all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in before.items()))
    def test_original_project_write_forbidden(self):
        with self.assertRaisesRegex(ValueError,'只读'):core.external_output(dict(root=str(self.project)),self.project/'out')
    def test_all_predictions_rejected_remains_in_evaluation(self):
        # A corrected truth path must count missed roads when review kept none.
        # Place the real coverage away from (0, 0), where the metrics helper's
        # empty-frame sentinel used to create a spurious coverage failure.
        row=copy.deepcopy(self.row)
        for name in ('truth','area'):
            frame=gpd.read_file(row[name]);frame.geometry=frame.geometry.translate(1000,2000)
            path=self.project/(name+'_shifted.gpkg');frame.to_file(path,driver='GPKG');row[name]=str(path)
        raster=self.project/'shifted.tif'
        with rasterio.open(raster,'w',driver='GTiff',width=240,height=100,count=1,dtype='uint8',crs='EPSG:32650',transform=from_origin(1000,2050,.5,.5)) as ds:
            ds.write(np.ones((1,100,240),dtype='uint8'))
        row['image']=str(raster);empty=self.project/'empty.shp'
        gpd.GeoDataFrame({'change_typ':[]},geometry=[],crs='EPSG:32650').to_file(empty)
        row.update(predicted=str(empty),key=['全剔除区域','2020','2021'])
        result=core.evaluate_pair(row)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['metrics']['change_recall'],0)
        self.assertEqual(result['metrics']['road_centerline_completeness'],0)
        self.assertIsNone(result['metrics']['centerline_mean_offset_px'])
        overall=core.aggregate([core.evaluate_pair(self.row),result])
        self.assertEqual(len(overall['included']),2)
        self.assertAlmostEqual(overall['metrics']['change_recall'],.5)
        self.assertAlmostEqual(overall['metrics']['road_centerline_completeness'],.5)
    def test_review_required_rejected(self):
        row={**self.row,'manual_review_required':True}
        with self.assertRaisesRegex(ValueError,'尚未应用'):core.evaluate_pair(row)
    def test_far_multipart(self):
        row=copy.deepcopy(self.row)
        geometry=MultiPolygon([box(10,20,20,25),box(100,20,110,25)])
        for name,attrs in [('predicted',{'change_typ':['added']}),('truth',{'BHBM':[2]})]:
            path=self.project/(name+'_multi.gpkg');gpd.GeoDataFrame(attrs,geometry=[geometry],crs='EPSG:32650').to_file(path,driver='GPKG');row[name]=str(path)
        r=core.evaluate_pair(row);self.assertEqual(r['metrics']['road_centerline_completeness'],1)
    def test_latest_config_truth_wins(self):
        job=self.project/'_work/current';job.mkdir(parents=True)
        manifest=dict(project_root=str(self.project),input_spec={'truths':{'区域一\x002020\x002021':{'path':'old.shp'}}},change_results=[dict(grid='区域一',before_period='2020',after_period='2021',truth='old.shp',road_changes=self.row['predicted'])])
        core.write_json(job/'pipeline_result.json',manifest)
        core.write_json(self.project/'project_config.json',{'area_truths':[['区域一','2020','2021',self.row['truth']]]})
        imported=core.load_project(self.project);self.assertEqual(imported['rows'][0]['truth'],self.row['truth'])
    def test_copy_components_and_hash(self):
        path=self.project/'public.shp';gpd.GeoDataFrame({'change_typ':['added']},geometry=[box(1,1,2,2)],crs='EPSG:32650').to_file(path)
        row={**self.row,'predicted':str(path)}
        output,count=core.copy_results(dict(root=str(self.project),rows=[row],manifest={}),self.root/'copies')
        records=core.read_json(Path(output)/'复制清单.json')['files'];self.assertGreaterEqual(count,4)
        for r in records:self.assertEqual(core.fingerprint(Path(output)/r['destination'])['sha256'],r['source']['sha256'])

    def test_rerun_after_import_cannot_evaluate_or_copy_old_snapshot(self):
        job=self.project/'_work/current';job.mkdir(parents=True)
        manifest=dict(project_root=str(self.project),change_results=[dict(grid='A',before_period='2020',after_period='2021',road_changes=self.row['predicted'])])
        path=job/'pipeline_result.json';core.write_json(path,manifest)
        loaded=core.load_project(self.project)
        manifest['change_results'][0]['manual_review_required']=True
        core.write_json(path,manifest)
        for action in (core.run_evaluation,core.copy_results):
            with self.assertRaisesRegex(ValueError,'重新打开项目'):
                action(loaded,self.root/'stale_output')
        self.assertFalse((self.root/'stale_output').exists())
        core.assert_project_snapshot(core.load_project(self.project))

    def test_source_changes_during_evaluation_do_not_publish_report(self):
        job=self.project/'_work/current';job.mkdir(parents=True)
        path=job/'pipeline_result.json';core.write_json(path,{'change_results':[dict(grid='A',before_period='2020',after_period='2021',road_changes=self.row['predicted'])]})
        loaded=core.load_project(self.project);loaded['rows']=[self.row]
        def changed(_):core.write_json(path,{'change_results':[]})
        with self.assertRaisesRegex(ValueError,'重新打开项目'):
            core.run_evaluation(loaded,self.root/'changed',changed)
        self.assertFalse(list((self.root/'changed').rglob('evaluation.json')))

    def reviewed_row(self):
        row=copy.deepcopy(self.row);record=self.project/'review.json'
        core.write_json(record,{'decisions':{'0':'keep'},'truth_filter':None})
        row.update(reviewed=True,review_policy='reviewed',review={'record':str(record),'original':row['predicted']})
        return row

    def test_applied_review_snapshot_is_not_rebuilt_from_mutable_audit(self):
        row=self.reviewed_row()
        # Explicit None is the applied no-exclusions decision, not missing data.
        row['review']['truth_filter']={'version':2,'objects':[{'truth_id':'wrong'}]}
        result=core.evaluate_pair(row)
        self.assertEqual(result['metrics']['change_recall'],1)
        self.assertEqual(result['review_truth']['filter_source'],'applied_review_record')

    def test_old_review_cannot_be_combined_with_different_published_geometry(self):
        row=self.reviewed_row();different=self.project/'new.gpkg'
        gpd.GeoDataFrame({'change_typ':['added']},geometry=[box(70,20,100,25)],crs='EPSG:32650').to_file(different,driver='GPKG')
        row['predicted']=str(different)
        with self.assertRaisesRegex(ValueError,'不能混用不同轮次'):
            core.evaluate_pair(row)

    def test_missing_review_records_retain_all_truth(self):
        row=self.reviewed_row();Path(row['review']['record']).unlink()
        row['review']['truth_filter']={'version':2,'objects':[]}
        result=core.evaluate_pair(row)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['review_truth']['excluded_feature_count'],0)
        self.assertIn('全部按未被否定',result['reason'])

    def rejected_truth_row(self):
        from identities import geometry_id
        row=self.reviewed_row()
        extra=box(80,20,100,25)
        original=self.project/'review_original.gpkg'
        gpd.GeoDataFrame({'change_typ':['added','added']},geometry=[box(10,20,60,25),extra],crs='EPSG:32650').to_file(original,driver='GPKG')
        truth=self.project/'two_truths.gpkg'
        gpd.GeoDataFrame({'BHBM':[2,2]},geometry=[box(10,20,60,25),extra],crs='EPSG:32650').to_file(truth,driver='GPKG')
        row['truth']=str(truth);row['review']['original']=str(original)
        record={'decisions':{'0':'keep','1':'reject'},'truth_filter':{'version':2,'crs':'EPSG:32650','objects':[
            {'truth_id':geometry_id(extra,'GT'),'types':['added'],'review_ids':['1'],'scope':'whole'}]}}
        core.write_json(row['review']['record'],record)
        return row,record

    def test_confirmed_rejection_and_changed_truth_identity(self):
        row,record=self.rejected_truth_row()
        valid=core.evaluate_pair(row)
        self.assertEqual(valid['review_truth']['excluded_feature_count'],1)
        self.assertEqual(valid['metrics']['change_recall'],1)
        new=self.project/'corrected_truth.gpkg'
        gpd.GeoDataFrame({'BHBM':[2,2]},geometry=[box(10,20,60,25),box(85,30,105,35)],crs='EPSG:32650').to_file(new,driver='GPKG')
        row['truth']=str(new)
        result=core.evaluate_pair(row)
        self.assertEqual(result['review_truth']['excluded_feature_count'],0)
        self.assertLess(result['metrics']['change_recall'],1)

    def test_unconfirmed_filters_retain_truth_and_report_warning(self):
        row,record=self.rejected_truth_row()
        variants=[]
        missing=copy.deepcopy(record);missing.pop('truth_filter');variants.append(missing)
        for field,value in [('review_ids',['0']),('review_ids',['missing']),('scope','unknown')]:
            bad=copy.deepcopy(record);bad['truth_filter']['objects'][0][field]=value;variants.append(bad)
        bad=copy.deepcopy(record);bad['truth_filter']['crs']='invalid';variants.append(bad)
        bad=copy.deepcopy(record);bad['truth_filter']['objects'][0].update(scope='partial',excluded_geometry_wkt='broken');variants.append(bad)
        bad=copy.deepcopy(record);bad['truth_filter']['objects'].append({'truth_id':'incomplete'});variants.append(bad)
        for bad in variants:
            with self.subTest(record=bad):
                core.write_json(row['review']['record'],bad)
                result=core.evaluate_pair(row)
                self.assertEqual(result['counts']['effective_truth'],2)
                self.assertEqual(result['review_truth']['excluded_feature_count'],0)
                self.assertIn('全部按未被否定',result['reason'])
                self.assertLess(result['metrics']['change_recall'],1)

    def test_corrupt_record_cannot_use_manifest_exclusions(self):
        row,record=self.rejected_truth_row()
        row['review']['truth_filter']=record['truth_filter']
        Path(row['review']['record']).write_text('{broken',encoding='utf8')
        output,report=core.run_evaluation(dict(root=str(self.project),rows=[row]),self.root/'corrupt_output')
        result=report['results'][0]
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['counts']['effective_truth'],2)
        self.assertIn('全部按未被否定',result['reason'])
        from openpyxl import load_workbook
        sheet=load_workbook(Path(output)/'精度评价.xlsx')['指标说明']
        self.assertTrue(any('全部按未被否定' in str(row[0]) for row in sheet.values))

    def test_valid_partial_rejection_only_removes_confirmed_geometry(self):
        row,record=self.rejected_truth_row()
        record['truth_filter']['objects'][0].update(scope='partial',excluded_geometry_wkt=box(80,20,90,25).wkt)
        core.write_json(row['review']['record'],record)
        result=core.evaluate_pair(row)
        self.assertEqual(result['review_truth']['partially_excluded_feature_count'],1)
        self.assertEqual(result['review_truth']['excluded_feature_count'],0)
        self.assertEqual(result['counts']['effective_truth'],2)

    def test_existing_but_wrong_region_raster_is_rejected(self):
        # Same CRS/resolution, valid file, wrong spatial extent: the main plugin
        # can produce two unavailable pixel metrics while its area metrics work.
        row=copy.deepcopy(self.row);path=self.project/'wrong_region.tif'
        with rasterio.open(path,'w',driver='GTiff',width=240,height=100,count=1,dtype='uint8',crs='EPSG:32650',transform=from_origin(1000,2050,.5,.5)) as ds:
            ds.write(np.ones((1,100,240),dtype='uint8'))
        row['image']=str(path)
        with self.assertRaisesRegex(ValueError,'未覆盖'):
            core.evaluate_pair(row)
        row['image']=self.row['image']
        restored=core.evaluate_pair(row)
        self.assertEqual(restored['metrics']['road_centerline_completeness'],1)
        self.assertEqual(restored['metrics']['centerline_mean_offset_px'],0)

if __name__=='__main__':unittest.main()
