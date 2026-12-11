"""Preview and archive regression using small rasters and real vector files."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import geopandas as gpd
import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'code'))
from app.automatic_preview import preview
from app.automatic_results import archive_areas


class AutomaticPreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.boundary = self.vector('extent.shp', [box(0, 0, 48, 48)])
        self.changes = self.vector('road_changes.shp', [box(x, 10, x + 6, 25) for x in (2, 12, 22, 32)],
                                   change_typ=['added', 'removed', 'widened', 'narrowed'])
        self.candidates = self.vector('review_candidates.shp', [box(1, 1, 15, 15)], change_typ=['removed'])
        self.empty = self.vector('empty.shp', [], change_typ=[])
        self.early = self.image('early.tif', 50)
        self.late = self.image('late.tif', 180)

    def vector(self, name, shapes, **fields):
        target = self.root / name
        gpd.GeoDataFrame(fields, geometry=shapes, crs=3857).to_file(target)
        return str(target)

    def image(self, name, value):
        path = self.root / name
        pixels = np.full((3, 48, 48), value, dtype='uint8')
        pixels[:, :10, :10] = 0
        with rasterio.open(path, 'w', driver='GTiff', width=48, height=48, count=3,
                           dtype='uint8', crs=3857, nodata=0, transform=from_origin(0, 48, 1, 1)) as dst:
            dst.write(pixels)
        return str(path)

    @staticmethod
    def array(encoded):
        return np.asarray(Image.open(io.BytesIO(base64.b64decode(encoded))))

    def test_shared_view_preserves_two_backgrounds_and_separate_change_classes(self):
        image_list = self.root / 'early.txt'
        image_list.write_text('early.tif\n', encoding='utf-8')
        request = dict(boundary=self.boundary, images={'early': str(image_list), 'late': self.late},
                       layer=self.changes, classified=True)
        files = {path.name: path.stat().st_mtime_ns for path in self.root.iterdir()}
        result = preview(request)
        self.assertEqual(set(result['overlays']), {'added', 'removed', 'widened', 'narrowed'})
        early, late = map(self.array, (result['images']['early'], result['images']['late']))
        self.assertEqual(early.shape, late.shape)
        self.assertEqual(early[512, 512].tolist(), [50, 50, 50, 255])
        self.assertEqual(late[512, 512].tolist(), [180, 180, 180, 255])
        self.assertEqual(int(early[100, 100, 3]), 0)
        self.assertTrue(all(self.array(layer)[..., 3].max() > 0 for layer in result['overlays'].values()))
        self.assertEqual(files, {path.name: path.stat().st_mtime_ns for path in self.root.iterdir()})

    def test_candidates_render_separately_and_empty_layer_keeps_imagery(self):
        request = dict(boundary=self.boundary, images={'late': self.late}, classified=True)
        self.assertEqual(set(preview(dict(request, layer=self.candidates))['overlays']), {'removed'})
        result = preview(dict(request, layer=self.empty))
        self.assertFalse(result['overlays'])
        self.assertIn('late', result['images'])

    def test_unavailable_original_imagery_still_allows_vector_preview(self):
        result = preview(dict(boundary=self.boundary, images={'early': str(self.root / 'missing.txt')},
                              layer=self.changes, classified=True))
        self.assertTrue(result['warnings']['early'])
        self.assertFalse(self.array(result['images']['early'])[..., 3].any())
        self.assertIn('widened', result['overlays'])

    def test_archive_copies_products_and_inventory_without_loading_vectors(self):
        centerlines = self.vector('centerlines.shp', [LineString([(0, 0), (30, 30)])])
        summary = self.root / 'change_summary.json'
        summary.write_text('{"automatic_result": true}', encoding='utf-8')
        manifest = dict(output_root=str(self.root / 'results'),
                        auto_period_results=[dict(grid='north', period='early', source=self.early,
                                                  centerlines=centerlines, surfaces=self.boundary),
                                             dict(grid='north', period='late', source=self.late,
                                                  centerlines=centerlines, surfaces=self.boundary)],
                        change_results=[dict(grid='north', before_period='early', after_period='late',
                                             validation_area=self.boundary, automatic=dict(
                                                 road_changes=self.changes, pending_candidates=self.candidates,
                                                 summary=str(summary)))])
        with patch('geopandas.read_file', side_effect=AssertionError('archive should copy datasets')):
            archive_areas(manifest, {'north'})
        index = json.loads(Path(manifest['automatic_areas']['north']).read_text(encoding='utf-8'))
        self.assertNotIn('centerline_length_m', index['periods'][0])
        self.assertTrue(Path(index['periods'][0]['image_list']).is_file())
        layers = index['changes'][0]['layers']
        self.assertEqual(Path(layers['review_candidates']).read_bytes(), Path(self.candidates).read_bytes())
        self.assertEqual(Path(layers['changes']).read_bytes(), Path(self.changes).read_bytes())
        self.assertFalse(list(self.root.rglob('automatic_analysis.json')))


if __name__ == '__main__':
    unittest.main()
