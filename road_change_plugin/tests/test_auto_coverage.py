"""Optional ranges: real GIS reads, synthetic pixels, no model or project outputs."""
import argparse,copy,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'code'))
import numpy as np
import rasterio
import geopandas as gpd
from rasterio.transform import from_origin
from rasterio.enums import ColorInterp
from rasterio.warp import calculate_default_transform,reproject,Resampling
from shapely.geometry import Point
from app.input_packages import materialize,resolve_areas

class AutoCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def raster(self,name,x=0,crs='EPSG:3857',data=None,mask=None,alpha=False):
        path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True)
        data=np.full((3,12,12),100,dtype='uint8') if data is None else data
        with rasterio.open(path,'w',driver='GTiff',height=data.shape[1],width=data.shape[2],count=data.shape[0],
                           dtype=str(data.dtype),crs=crs,transform=from_origin(x,12,1,1),nodata=None if alpha else 0) as ds:
            ds.write(data)
            if alpha:ds.colorinterp=(ColorInterp.red,ColorInterp.green,ColorInterp.blue,ColorInterp.alpha)
            if mask is not None:ds.write_mask(mask)
        return path

    def shape(self,path):
        frame=gpd.read_file(path).to_crs(3857)
        return frame.geometry.union_all()

    def test_union_within_period_intersection_across_periods_keeps_holes(self):
        a=self.raster('a.tif');tile=self.raster('tile.tif',x=12)
        pixels=np.full((3,12,12),100,dtype='uint8');pixels[:,4:8,4:8]=0
        b=self.raster('b.tif',x=6,data=pixels)
        result=materialize(self.root,[dict(name='A',source=str(a)+'\n'+str(tile)),dict(name='B',source=str(b))])
        area=self.shape(result['boundary'])
        self.assertAlmostEqual(area.area,144-16,places=5)
        self.assertTrue(area.contains(Point(17,2)))
        self.assertFalse(area.contains(Point(11,6)))
        self.assertFalse(area.contains(Point(2,2)))
        self.assertEqual(gpd.read_file(result['boundary']).crs.to_epsg(),3857)

    def test_masks_alpha_finite_and_partial_band_nodata(self):
        a=self.raster('base.tif')
        mask=np.full((12,12),255,dtype='uint8');mask[0:2,0:2]=0
        b=self.raster('mask.tif',mask=mask)
        alpha=np.full((4,12,12),100,dtype='uint8');alpha[3]=255;alpha[3,2:4,2:4]=0
        c=self.raster('alpha.tif',data=alpha,alpha=True)
        data=np.full((3,12,12),100,dtype='float32');data[0,4:6,4:6]=np.nan;data[1,6:8,6:8]=0
        d=self.raster('float.tif',data=data)
        rows=[dict(name=str(i),source=str(p)) for i,p in enumerate([a,b,c,d])]
        area=self.shape(materialize(self.root,rows)['boundary'])
        self.assertAlmostEqual(area.area,144-16,places=5)

    def test_unmarked_black_pixels_not_guessed_as_nodata(self):
        path=self.root/'black.tif'
        with rasterio.open(path,'w',driver='GTiff',height=12,width=12,count=3,dtype='uint8',crs=3857,
                           transform=from_origin(0,12,1,1)) as ds:ds.write(np.zeros((3,12,12),dtype='uint8'))
        self.assertAlmostEqual(self.shape(materialize(self.root,[dict(name='A',source=str(path))])['boundary']).area,144,places=5)

    def test_missing_crs_and_empty_intersection_fail(self):
        a=self.raster('a.tif');b=self.raster('b.tif',x=30);missing=self.raster('missing.tif',crs=None)
        with self.assertRaisesRegex(ValueError,'共同有效'):
            resolve_areas(self.root,[['A','']],[['A','1',str(a)],['A','2',str(b)]])
        with self.assertRaisesRegex(ValueError,'坐标'):
            resolve_areas(self.root,[['A','']],[['A','1',str(a)],['A','2',str(missing)]])
        self.assertFalse((self.root/'01_验证区').exists())

    def test_mixed_crs_is_reprojected(self):
        a=self.raster('a.tif',x=100000);b=self.root/'geographic.tif'
        with rasterio.open(a) as src:
            transform,w,h=calculate_default_transform(src.crs,4326,src.width,src.height,*src.bounds)
            profile=src.profile.copy();profile.update(crs=4326,transform=transform,width=w,height=h)
            with rasterio.open(b,'w',**profile) as dst:
                for band in range(1,4):reproject(rasterio.band(src,band),rasterio.band(dst,band),resampling=Resampling.nearest)
        area=self.shape(materialize(self.root,[dict(name='1',source=str(a)),dict(name='2',source=str(b))])['boundary'])
        self.assertGreater(area.area,140);self.assertLessEqual(area.area,144.0001)

    def test_manual_range_authoritative_and_new_period_recomputes(self):
        a=self.raster('a.tif');b=self.raster('b.tif');c=self.raster('c.tif',x=6)
        model=[['A','']];periods=[['A','1',str(a)],['A','2',str(b)]]
        old=copy.deepcopy((model,periods));first=resolve_areas(self.root,model,periods)['areas'][0][1]
        self.assertEqual((model,periods),old)
        second=resolve_areas(self.root,model,periods+[['A','3',str(c)]])['areas'][0][1]
        self.assertNotEqual(first,second);self.assertAlmostEqual(self.shape(second).area,72,places=5)
        with patch('app.input_packages.materialize',side_effect=AssertionError('manual must not regenerate')):
            self.assertEqual(resolve_areas(self.root,[['A',first]],periods)['areas'],[['A',first]])

    def test_pipeline_receives_auto_range_and_preserves_named_period_order(self):
        import user_pipeline
        args=argparse.Namespace(validation_area=[['A','']],period=[],truth=[],output_root=str(self.root/'output'))
        for name in ['scene_10','scene_2']:
            image=self.raster(name+'.tif');listing=image.with_suffix('.txt');listing.write_text(image.name,encoding='utf-8')
            args.period.append(['A',name,str(listing)])
        with patch.dict(os.environ,{'SAMROAD_PROJECT_ROOT':str(self.root)}):
            grids,areas,truth=user_pipeline.validation_batch_inputs(args)
        self.assertEqual(list(grids['A']),['scene_2','scene_10'])
        self.assertTrue(Path(areas['A']).is_file());self.assertEqual(args.validation_area,[['A','']])
        self.assertFalse(truth)

    def test_independent_ranges_and_warm_cache_without_raster_reads(self):
        rasters = [self.raster(f'{name}.tif', x=x)
                   for name, x in [('a0',0),('a1',6),('b0',36),('b1',42)]]
        periods = [[name, str(i), str(raster)] for name, group in [('A',rasters[:2]),('B',rasters[2:])]
                   for i, raster in enumerate(group)]
        areas = [['A',''],['B','']]
        original = dict(resolve_areas(self.root, areas, periods)['areas'])
        with patch('rasterio.open', side_effect=AssertionError('warm coverage must not read pixels')):
            self.assertEqual(dict(resolve_areas(self.root, areas, periods)['areas']), original)
        periods[-1][-1] = str(self.raster('b1-new.tif', x=45))
        updated = dict(resolve_areas(self.root, [['A',original['A']],['B','']], periods)['areas'])
        self.assertEqual(updated['A'], original['A'])
        self.assertNotEqual(updated['B'], original['B'])
        self.assertEqual(self.shape(updated['B']).area, 36)

    def test_missing_tile_between_present_tiles_remains_a_gap(self):
        a = self.raster('left.tif')
        b = self.raster('right.tif', x=24)
        c = self.raster('wide.tif', data=np.full((3,12,36), 100, dtype='uint8'))
        result = materialize(self.root, [dict(name='early', source=f'{a}\n{b}'),
                                         dict(name='late', source=str(c))])
        shape = self.shape(result['boundary'])
        self.assertEqual(shape.area, 288)
        self.assertFalse(shape.covers(Point(18, 6)))

    def test_invalid_linework_topology_repaired_without_enlarging_or_filling_hole(self):
        from shapely.geometry import Polygon,box
        from shapely.errors import GEOSException
        from app.input_packages import _CoverageUnion
        x,y=258570.42266761709,2613231.1940137283
        hole=box(x+1.8,y+.4,x+2.2,y+.8)
        broken=Polygon([(x,y),(x+4,y+4),(x,y+4),(x+4,y),(x,y)],holes=[list(hole.exterior.coords)])
        self.assertFalse(broken.is_valid)
        with self.assertRaises(GEOSException):broken.intersection(broken)
        accumulator=_CoverageUnion();accumulator.add(broken);accumulator.add(broken)
        repaired=accumulator.geometry()
        expected=Polygon([(x,y),(x+4,y),(x+2,y+2)]).union(Polygon([(x,y+4),(x+2,y+2),(x+4,y+4)])).difference(hole)
        self.assertTrue(repaired.is_valid)
        self.assertLess(repaired.symmetric_difference(expected).area,1e-8)
        self.assertFalse(repaired.covers(hole.centroid))
        self.assertLess(repaired.area,repaired.envelope.area)

    def test_generated_complex_mask_reopens_valid_and_matches_pixels(self):
        from rasterio.features import rasterize
        data=np.full((3,32,32),100,dtype='uint8')
        valid=np.random.default_rng(8).random((32,32))>.3
        data[:,~valid]=0
        a=self.raster('complex.tif',data=data,x=258570.42266761709)
        path=materialize(self.root,[dict(name='a',source=str(a)),dict(name='b',source=str(a))])['boundary']
        frame=gpd.read_file(path)
        self.assertTrue(frame.geometry.is_valid.all())
        with rasterio.open(a) as ds:
            restored=rasterize(frame.geometry,out_shape=(32,32),transform=ds.transform)
        np.testing.assert_array_equal(restored.astype(bool),valid)

    def test_explicit_order_reaches_preflight_normalization_and_frozen_manifest(self):
        import user_pipeline as u
        from input_catalog import period_order_manifest
        args=argparse.Namespace(validation_area=[['A','']],period=[],truth=[],output_root=str(self.root/'out'),period_order='input')
        for name in ['scene_10','scene_1','scene_2']:
            image=self.raster(name+'.tif');listing=image.with_suffix('.txt');listing.write_text(str(image),encoding='utf-8')
            args.period.append(['A',name,str(listing)])
        with patch.dict(os.environ,{'SAMROAD_PROJECT_ROOT':str(self.root)}):grids,areas,_=u.validation_batch_inputs(args)
        names=['scene_10','scene_1','scene_2']
        self.assertEqual(list(grids['A']),names)
        report=u.build_preflight_report('validation',grids,areas,{},self.root/'out',include_runtime_checks=False)
        self.assertEqual(report['period_orders']['A']['period_order'],names)
        self.assertEqual(report['period_orders']['A']['change_pairs'],[['scene_10','scene_1'],['scene_1','scene_2']])
        normalized=u.normalize_validation_sources(grids['A'],areas['A'],self.root/'normalized',tile_size=32)
        self.assertEqual(list(normalized),names)
        self.assertEqual(u._manifest_period_plan(dict(period_orders=report['period_orders']))['A'],names)
        self.assertEqual(period_order_manifest(names)['period_order'],['scene_1','scene_2','scene_10'])

if __name__=='__main__':unittest.main()
