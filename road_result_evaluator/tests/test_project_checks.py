import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import geopandas as gpd
from shapely.geometry import box,Polygon
from project_checks import scan_truth_paths


class TruthPathChecks(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.area=self.write('area',box(0,0,100,100))

    def tearDown(self):self.temp.cleanup()

    def write(self,name,geometry,crs='EPSG:3857'):
        p=self.root/(name+'.gpkg')
        gpd.GeoDataFrame({'BHBM':[2]},geometry=[geometry],crs=crs).to_file(p,driver='GPKG')
        return str(p)

    def scan(self,truth):
        row=dict(key=['A','2020','2021'],truth=truth,area=self.area)
        return scan_truth_paths(dict(root=str(self.root),rows=[row]))[0]

    def test_inside_and_source_files_unchanged(self):
        path=self.write('truth',box(10,10,20,20));before={p:p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        result=self.scan(path)
        self.assertEqual(result['status'],'ok');self.assertFalse(result['partial'])
        self.assertTrue(all(p.read_bytes()==data for p,data in before.items()))

    def test_partial_cross_boundary_is_allowed(self):
        result=self.scan(self.write('truth',box(90,10,110,20)))
        self.assertEqual(result['status'],'ok');self.assertTrue(result['partial'])

    def test_wrong_region_and_boundary_touch_are_issues(self):
        for index,geometry in enumerate([box(1000,0,1010,10),box(100,10,110,20)]):
            result=self.scan(self.write('truth'+str(index),geometry))
            self.assertEqual(result['status'],'issue');self.assertIn('无有效交集',result['message'])

    def test_bounding_box_overlap_is_not_actual_overlap(self):
        self.area=self.write('hole',Polygon([(0,0),(100,0),(100,100),(0,100)],holes=[[(20,20),(80,20),(80,80),(20,80)]]))
        self.assertEqual(self.scan(self.write('truth',box(30,30,40,40)))['status'],'issue')

    def test_different_crs_reprojected(self):
        geometry=gpd.GeoSeries([box(10,10,20,20)],crs='EPSG:3857').to_crs('EPSG:4326').iloc[0]
        self.assertEqual(self.scan(self.write('truth',geometry,'EPSG:4326'))['status'],'ok')

    def test_missing_and_empty_truth_reported(self):
        self.assertEqual(self.scan(str(self.root/'missing.shp'))['status'],'issue')
        self.assertEqual(self.scan(self.write('empty',Polygon()))['status'],'issue')

    def test_one_bad_pair_does_not_stop_remaining_scan(self):
        good=self.write('truth',box(10,10,20,20))
        rows=[dict(key=[str(i),'2020','2021'],truth=t,area=self.area) for i,t in enumerate(['missing.shp',good])]
        checks=scan_truth_paths(dict(root=str(self.root),rows=rows))
        self.assertEqual([c['status'] for c in checks],['issue','ok'])

if __name__=='__main__':unittest.main()
