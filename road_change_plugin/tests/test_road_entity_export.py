import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
import geopandas as gpd
from shapely.geometry import LineString
from app.road_entity_export import build_database, export_case


class EntityExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        line = LineString([(0, 0), (10, 0)])
        products = {
            'life_shp': [dict(road_id='RD1', present_n=2, event_n=0, geometry=line)],
            'observations_shp': [dict(road_id='RD1', period=p, status='present',
                                      width_m=4., geometry=line) for p in ['10', '2']],
            'events_shp': [], 'event_parts_shp': [],
        }
        self.result = dict(grid='A')
        for key, rows in products.items():
            path = self.root / f'{key}.shp'
            frame = (gpd.GeoDataFrame(rows, crs=32650) if rows else
                     gpd.GeoDataFrame(dict(road_id=[], event_id=[], from_per=[], to_per=[]), geometry=[], crs=32650))
            frame.to_file(path)
            self.result[key] = str(path)
        self.database = self.root / 'entities.sqlite'

    def test_case_and_saved_order(self):
        build_database([self.result], self.database, period_orders={'A': ['2', '10']})
        case = export_case(self.database, self.root / 'case', 'A', 'RD1')
        self.assertEqual([r['period'] for r in case['observations']], ['2', '10'])
        self.assertEqual(case['associations'][0]['from_period'], '2')
        self.assertEqual(case['associations'][0]['relation'], 'continued')
        self.assertIsNone(case['observations'][0]['match_sc'])
        self.assertEqual(case['events'], [])
        self.assertEqual(json.loads((self.root / 'case/case.json').read_text(encoding='utf-8'))['current_status'], 'present')

    def test_grid_is_part_of_identity(self):
        build_database([self.result, {**self.result, 'grid': 'B'}], self.database)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM entities').fetchone()[0], 2)
        case = export_case(self.database, self.root / 'case', 'B', 'RD1')
        self.assertEqual(len(case['observations']), 2)

    def test_failed_rebuild_preserves_database(self):
        build_database([self.result], self.database)
        before = self.database.read_bytes()
        with self.assertRaises(sqlite3.IntegrityError):
            build_database([self.result, self.result], self.database)
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(list(self.root.glob('tmp*.sqlite')), [])

    def test_missing_entity_fails_before_case_creation(self):
        build_database([self.result], self.database)
        with self.assertRaises(ValueError):
            export_case(self.database, self.root / 'missing', 'A', 'unknown')
        self.assertFalse((self.root / 'missing').exists())

    def test_temporal_entry_point_and_publication(self):
        from temporal_road_analysis import build_temporal_grid
        from app.result_publisher import ResultPublisher
        result = build_temporal_grid('A', [dict(period=p, centerlines=self.result['life_shp'])
                                          for p in ['2', '10']], [], self.root / 'temporal')
        self.assertTrue(Path(result['entity_database']).is_file())
        publisher = ResultPublisher(self.root / 'results', project_root=self.root)
        published = publisher.publish_temporal('A', result)
        self.assertTrue(Path(published['entity_database']).is_file())
        case = export_case(published['entity_database'], self.root / 'published_case')
        self.assertEqual(len(case['observations']), 2)


if __name__ == '__main__':
    unittest.main()
