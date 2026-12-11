import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from PIL import Image
from shapely.geometry import box,MultiPolygon,MultiLineString,GeometryCollection,LineString
from report_figures import (export_figures,raster_background,draw_geometries,fit_bounds,
                            road_window,change_candidates,truth_frame,image_files,source_inputs)


class FigureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.project_dir=self.root/'project';self.project_dir.mkdir()
        self.image=self.raster('image',0,(80,120,160))
        self.truth=self.vector('truth',[box(10,10,30,15)],{'BHBM':[2]})
        self.area=self.vector('area',[box(0,0,100,100)],{})
        self.pred=self.vector('prediction',[MultiPolygon([box(10,10,30,15),box(70,70,90,75)])],{'change_typ':['added']})
        self.row=dict(image=self.image,key=['A','2020','2021'],predicted=self.pred,truth=self.truth,area=self.area,review_policy='reviewed',reviewed=False,review={},manual_review_required=False,truth_field='BHBM',type_map={})
        self.project=dict(root=str(self.project_dir),rows=[self.row],manifest={})
        (self.project_dir/'project_config.json').write_text(json.dumps({'area_periods':{'A':[['2020',self.image],['2021',self.image]]}}),encoding='utf-8')

    def tearDown(self):self.temp.cleanup()

    def raster(self,name,x,color):
        path=self.project_dir/(name+'.tif');data=np.empty((3,100,100),dtype='uint8')
        for i,v in enumerate(color):data[i]=v
        with rasterio.open(path,'w',driver='GTiff',width=100,height=100,count=3,dtype='uint8',crs='EPSG:32650',transform=from_origin(x,100,1,1)) as ds:ds.write(data)
        return str(path)

    def vector(self,name,geometries,attrs):
        path=self.project_dir/(name+'.gpkg');gpd.GeoDataFrame(attrs,geometry=geometries,crs='EPSG:32650').to_file(path,driver='GPKG');return str(path)

    def test_windowed_mosaic_and_missing_imagery(self):
        other=self.raster('other',100,(200,30,40));listing=self.project_dir/'tiles.txt'
        listing.write_text('image.tif\nother.tif\n',encoding='utf-8')
        image,sources,warnings,coverage=raster_background(str(listing),'EPSG:32650',[0,0,200,100],(200,100))
        self.assertEqual(image.getpixel((20,50)),(80,120,160));self.assertEqual(image.getpixel((180,50)),(200,30,40));self.assertEqual(coverage,1);self.assertEqual(len(sources),2)
        image,_,warnings,coverage=raster_background('missing.tif','EPSG:32650',[0,0,100,100],(100,100))
        self.assertEqual(coverage,0);self.assertTrue(warnings);self.assertEqual(image.getpixel((0,0)),(230,230,230))

    def test_polygon_hole_and_multiline_not_connected(self):
        canvas=Image.new('RGB',(100,100),'white')
        polygon=box(10,10,90,90).difference(box(30,30,70,70))
        draw_geometries(canvas,[polygon],[0,0,100,100],'#ff0000',2,100)
        self.assertEqual(canvas.getpixel((50,50)),(255,255,255));self.assertNotEqual(canvas.getpixel((20,20)),(255,255,255))
        canvas=Image.new('RGB',(100,100),'white')
        geometry=GeometryCollection([MultiLineString([[(5,5),(20,5)],[(80,80),(95,80)]]),LineString([(10,30),(20,30)])])
        draw_geometries(canvas,[geometry],[0,0,100,100],'#ff0000',2)
        self.assertEqual(canvas.getpixel((50,50)),(255,255,255));self.assertEqual(canvas.getpixel((10,95)),(255,0,0))

    def test_viewport_clipping_does_not_stroke_artificial_polygon_caps(self):
        image=Image.new('RGB',(100,100),'white');polygon=box(-20,20,60,80)
        draw_geometries(image,[polygon],[0,0,100,100],'#ff0000',2)
        self.assertEqual(image.getpixel((0,50)),(255,255,255)) # Artificial viewport cut stays invisible.
        self.assertEqual(image.getpixel((60,50)),(255,0,0)) # Real road boundary remains.
        draw_geometries(image,[polygon],[0,0,100,100],'#ff0000',2,70)
        self.assertEqual(image.getpixel((0,50)),(255,185,185)) # Fill reaches edge without an opaque cap.

    def test_road_window_inside_rotated_and_disconnected_domain(self):
        from shapely.affinity import rotate
        domain=rotate(box(0,0,500,400),13)
        frame=gpd.GeoDataFrame(geometry=[LineString([(-100,200),(600,200)]),LineString([(250,-100),(250,500)])],crs='EPSG:32650')
        chosen=road_window(frame,domain);self.assertIsNotNone(chosen);self.assertTrue(domain.covers(box(*chosen['bounds'])))
        domain=MultiPolygon([box(0,180,400,230),box(1000,180,1400,230)])
        chosen=road_window(frame,domain);self.assertIsNotNone(chosen);self.assertTrue(domain.covers(box(*chosen['bounds'])))
        self.assertEqual(chosen['domain_coverage'],1.)

    def test_five_groups_layout_colour_fill_metrics_and_read_only(self):
        self.row['predicted']=self.vector('both',[box(15,15,35,22),box(60,60,80,68)],{'change_typ':['added','removed']})
        self.row['truth']=self.vector('both_gt',[box(15,15,35,22),box(60,60,80,68)],{'BHBM':[2,4]})
        lines=self.vector('lines',[LineString([(10,50),(90,50)]),LineString([(50,10),(50,90)])],{})
        surfaces=self.vector('surfaces',[box(10,47,90,53),box(47,10,53,90)],{})
        self.project['manifest']['auto_period_results']=[dict(grid='A',period='2021',centerlines=lines,surfaces=surfaces)]
        before={p:p.read_bytes() for p in self.project_dir.iterdir() if p.is_file()}
        folder,report=export_figures(self.project,self.root/'output',dict(panel_width=480))
        groups={f['group'] for f in report['figures']};self.assertEqual(groups,{'03','04','05','06','08'})
        a=next(f for f in report['figures'] if f['group']=='03');b=next(f for f in report['figures'] if f['group']=='04')
        self.assertEqual(a['panels'][0]['bounds'],b['panels'][0]['bounds'])
        self.assertEqual(a['panels'][0]['period'],b['panels'][0]['period'])
        self.assertEqual(a['source_label'],'自动提取成果')
        with Image.open(a['path']) as image:self.assertEqual(image.size,(968,360))
        with Image.open(b['path']) as image:
            self.assertEqual(image.getpixel((240,180)),(80,120,160))
            self.assertNotEqual(image.getpixel((728,180)),(80,120,160));self.assertNotEqual(image.getpixel((728,180)),(255,211,56))
        added=next(f for f in report['figures'] if f['group']=='05');removed=next(f for f in report['figures'] if f['group']=='06')
        self.assertEqual([p['period'] for p in added['panels']],['2020','2021','2021'])
        self.assertEqual([p['period'] for p in removed['panels']],['2020','2021','2020'])
        self.assertEqual(len(removed['panels']),3)
        with Image.open(removed['path']) as image:
            r,g,b=image.getpixel((1216,180));self.assertGreater(r,g) # Red fill, not green numeric BHBM=4.
        gt=next(f for f in report['figures'] if f['group']=='08' and f['kind']!='metrics')
        self.assertIn('GT',gt['panels'][0]['content']);self.assertEqual(gt['panels'][0]['bounds'],gt['panels'][1]['bounds'])
        with Image.open(gt['path']) as image:self.assertEqual(image.crop((0,0,480,360)).tobytes(),image.crop((488,0,968,360)).tobytes())
        self.assertTrue(all(p.read_bytes()==content for p,content in before.items()))
        self.assertEqual(report['evaluation']['included'],1)
        self.assertTrue((Path(folder)/'08_道路变化检测精度评价'/'08_精度指标.csv').exists())

    def test_no_reliable_removed_not_fabricated_and_false_path_isolated(self):
        self.row['truth']=self.vector('far_truth',[box(200,200,210,210)],{'BHBM':[2]})
        _,report=export_figures(self.project,self.root/'output',dict(panel_width=480))
        self.assertFalse(any(f['group']=='06' for f in report['figures']))
        self.assertTrue(any(e['kind']=='06' and '未找到' in e['reason'] for e in report['errors']))
        self.assertEqual(report['evaluation']['included'],0)
        self.assertTrue(all(r['status']=='未评价' for r in report['evaluation']['rows']))

    def test_selection_counts_and_missing_image_are_explicit(self):
        missing=self.project_dir/'project_config.json';missing.write_text(json.dumps({'area_periods':{'A':[['2020',self.image],['2021','missing.tif']]}}),encoding='utf-8')
        _,report=export_figures(self.project,self.root/'output',dict(panel_width=480))
        self.assertFalse(any(f['group']=='05' for f in report['figures']))
        self.assertTrue(any('覆盖不足' in e['reason'] for e in report['errors']))

    def test_pending_review_and_original_output_blocked(self):
        self.row['manual_review_required']=True
        _,report=export_figures(self.project,self.root/'output',dict(panel_width=480))
        self.assertFalse(any(f['kind']!='metrics' for f in report['figures']))
        self.assertTrue(any('尚未应用' in e['reason'] for e in report['errors']))
        with self.assertRaisesRegex(ValueError,'只读'):export_figures(self.project,self.project_dir/'out',{})

    def test_same_site_across_regions_is_not_repeated(self):
        import copy
        other=copy.deepcopy(self.row);other['key']=['B','2020','2021'];self.project['rows'].append(other)
        config=self.project_dir/'project_config.json'
        config.write_text(json.dumps({'area_periods':{a:[['2020',self.image],['2021',self.image]] for a in ('A','B')}}),encoding='utf-8')
        _,report=export_figures(self.project,self.root/'output',dict(panel_width=480))
        self.assertEqual(sum(f['group']=='05' for f in report['figures']),1)

    def test_five_metrics_use_saved_aggregate_without_recalculation(self):
        from report_metrics import metric_rows,render_metrics
        from core import METRIC_LABELS
        metrics=dict(change_recall=.14,change_precision=2/3,road_centerline_completeness=.8,
                     centerline_mean_offset_px=1.234,change_type_accuracy=.99)
        evaluation=dict(aggregate=dict(metrics=metrics,included=[['A','2020','2021']],excluded=[]),
                        results=[dict(metrics={'change_precision':0},classes=[{'class':'added'}])])
        rows=metric_rows(evaluation)
        self.assertEqual([r['key'] for r in rows],[k for k,_ in METRIC_LABELS])
        self.assertEqual(len(rows),5)
        self.assertEqual([r['value'] for r in rows],[metrics[k] for k,_ in METRIC_LABELS])
        output=self.root/'metric_output';output.mkdir();path=output/'evaluation.json'
        path.write_text(json.dumps(evaluation),encoding='utf-8')
        _,payload=render_metrics(path,output,'复核后成果')
        self.assertEqual(payload['rows'],rows)
        import csv
        with (output/'08_精度指标.csv').open(encoding='utf-8-sig') as file:
            table=list(csv.reader(file))
        self.assertEqual(len(table),6)
        self.assertAlmostEqual(float(table[1][1]),14.);self.assertEqual(table[1][2],'%')
        self.assertAlmostEqual(float(table[4][1]),1.234);self.assertEqual(table[4][2],'px')
        self.assertNotIn('F1',str(table));self.assertNotIn('新增道路',str(table))
        metrics['centerline_mean_offset_px']=None
        self.assertEqual(metric_rows(evaluation)[3]['status'],'未评价')

if __name__=='__main__':unittest.main()
