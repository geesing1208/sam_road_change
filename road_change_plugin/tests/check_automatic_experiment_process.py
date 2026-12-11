"""Real Qt/plugin/backend acceptance, using four small generated GeoTIFFs.

Run with the GUI Python. Requires the bundled runtime, models, and a supported GPU.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
REGIONS = ('north', 'south')
PERIODS = ('early', 'late')
sys.path.insert(0, str(ROOT))


def write_fixtures(directory):
    import geopandas as gpd
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from shapely.geometry import box

    n = 320
    y, x = np.indices((n, n))
    for i, grid in enumerate(REGIONS):
        for j, period in enumerate(PERIODS):
            base = np.random.default_rng(i).integers(-12, 13, (n, n)) + 105
            pixels = np.stack([base - 16, base + 20, base - 23])
            roads = (abs(y - 132) <= 6) | (abs(x - 95) <= 6) | (abs(x - y + 56) <= 8)
            if j:
                roads |= (abs(y - 211) <= 5) & (x >= 95)
            pixels[:, roads] = np.array([[178], [174], [166]])
            pixels = np.clip(pixels + np.random.default_rng(12 + j).integers(-12, 13, pixels.shape) + j * 5,
                             1, 255).astype('uint8')
            if j:
                pixels[:, 230:260, 230:260] = 0
            image = directory / f'{grid}-{period}.tif'
            with rasterio.open(image, 'w', driver='GTiff', width=n, height=n, count=3,
                               nodata=0, dtype='uint8', crs=32650,
                               transform=from_origin(500000 + 500*i + 12*j, 3300000, .5, .5)) as ds:
                ds.write(pixels)
    gpd.GeoDataFrame({'BHBM': [2]}, geometry=[box(500050, 3299893, 500125, 3299900)],
                     crs=32650).to_file(directory / 'truth.shp')


def apply_review(directory):
    sys.path.insert(0, str(ROOT / 'code'))
    from app.change_review import ReviewSession

    session = ReviewSession(directory / '_work/current/pipeline_result.json')
    session.open_pair(next(i for i, pair in enumerate(session.pairs) if pair['grid'] == 'north'))
    assert len(session.frame) > 0
    result = session.save({str(i): 'reject' for i in range(len(session.frame))})
    assert result['temporal_updated'] is False


def backend(args):
    runtime = ROOT / 'runtime' / 'env' / 'samroad_env'
    python = runtime / ('python.exe' if os.name == 'nt' else 'bin/python')
    env = {**os.environ, 'PATH': os.pathsep.join([str(runtime), str(runtime / 'Library/bin'), os.environ['PATH']])}
    subprocess.run([str(python), __file__, *map(str, args)], check=True, env=env)


def verify(directory):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from plugin.project_state import ProjectState, read_json
    from plugin.ui.project_browser import save_configuration, scan_project
    from plugin.ui.automatic_results import AutomaticResultsDialog
    from plugin import create_plugin

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(directory / 'settings'))
    app = QApplication.instance() or QApplication([])
    data = dict(root=str(directory), output=str(directory / 'results'), areas=[[g, ''] for g in REGIONS],
                periods=[[g, p, str(directory / f'{g}-{p}.tif')] for g in REGIONS for p in PERIODS],
                truths=[], area_irmad_references={})
    save_configuration(data, {})
    plugin = create_plugin()
    widget = plugin.create_widget()
    state = ProjectState(directory, data['output'])
    manifest_path = state.current / 'pipeline_result.json'

    def wait(condition):
        deadline = time.monotonic() + 300
        while not condition() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.025)
        assert condition(), widget._last_error or widget.status.text()
        app.processEvents()

    def manifest():
        try:
            return read_json(manifest_path)
        except (OSError, ValueError):
            return {}

    def complete():
        wait(lambda: not widget.busy)
        assert state.state().get('status') == 'completed', widget._last_error
        return manifest()

    try:
        widget._load_project(directory)
        wait(lambda: not widget.browsing and bool(widget.model['areas']))
        assert widget.configuration.boundary.edit.placeholderText() == '自动生成'
        widget._save_check_and_run()
        wait(lambda: bool(manifest().get('period_results')) or not widget.busy)
        assert widget.busy, widget._last_error
        widget.controller.cancel()
        wait(lambda: not widget.busy)
        assert state.resumable()
        ranges = dict(state.state()['parameters']['areas'])
        assert all(Path(path).is_file() for path in ranges.values())
        widget._continue_task()
        first = complete()
        assert first['validation_areas'] == ranges
        assert first['period_count'] == 4 and first['change_count'] == 2
        assert not first['temporal_results'] and not first.get('evaluation_summary')
        assert widget.automatic_results_button.isEnabled() and widget.review_button.isEnabled()
        assert not widget.evaluate_automatic_button.isEnabled()
        assert all(not c.get('ground_truth_used') and c.get('manual_review_required') is False
                   for c in first['change_results'])
        assert any(c['changes_feature_count'] for c in first['change_results'])
        first_archive = Path(first['automatic_areas']['north'])
        assert first_archive.is_file()
        for forbidden in ('automatic_analysis.json', '自动成果分析.md'):
            assert not list((directory / 'results').rglob(forbidden))
        for area in widget._automatic_areas.values():
            assert all(Path(row['image_list']).is_file() for row in area['periods'])
            assert all(Path(row['layers']['review_candidates']).is_file() for row in area['changes'])
        sent = []
        plugin.result_ready.connect(sent.append)
        viewer = AutomaticResultsDialog(widget._automatic_areas, first['input_spec']['grids'],
                                        widget.controller.runner, widget.controller.show_automatic_layer)
        viewer.show()
        try:
            wait(lambda: bool(viewer.result))
            viewer.scope.setCurrentIndex(viewer.scope.count() - 1)
            wait(lambda: bool(viewer.result))
            assert {'early', 'late'} == set(viewer.result['images'])
            assert 'added' in viewer.items
            viewer.background.setCurrentIndex(1)
            viewer.filters['added'][0].setChecked(False)
            assert not viewer.items['added'].isVisible()
            viewer.send_button.click()
            assert sent[-1]['metadata']['product_variant'] == 'automatic'
            assert '原始自动成果' in sent[-1]['path']
            viewer.layer.setCurrentIndex(1)
            wait(lambda: bool(viewer.result))
            assert viewer.layer.currentText() == '待复核变化候选'
            viewer.scope.setCurrentIndex(0)
            viewer.layer.setCurrentIndex(2)
            wait(lambda: bool(viewer.result))
            assert viewer.layer.currentText() == '道路面'
        finally:
            viewer.reject()
        print('Archived imagery, road surfaces and automatic/candidate changes open in the read-only viewer.', flush=True)
        print('Four periods and two changes published after cancellation and resume.', flush=True)

        model = scan_project(directory)
        replacement = directory / 'south-late-replacement.tif'
        shutil.copy2(directory / 'south-late.tif', replacement)
        model['periods'][-1][-1] = str(replacement)
        save_configuration(model, model['config']['plugin_processing_parameters'])
        widget._load_project(directory)
        wait(lambda: not widget.browsing and widget.ui_state == 'outdated')
        widget._primary()
        updated = complete()
        assert updated['validation_areas']['north'] == ranges['north']
        assert updated['validation_areas']['south'] != ranges['south']
        assert updated['automatic_areas']['north'] == first['automatic_areas']['north']
        assert updated['automatic_areas']['south'] != first['automatic_areas']['south']
        assert first_archive.is_file()
        print('One changed region recomputed. Other region kept its range and archived products.', flush=True)

        original = read_json(updated['automatic_areas']['north'])['changes'][0]
        original_path = Path(original['summary'])
        original_layer = Path(original['layers']['changes'])
        summary, geometry = original_path.read_bytes(), original_layer.read_bytes()
        backend(['--review', directory])
        assert next(c for c in manifest()['change_results'] if c['grid'] == 'north')['manual_review']
        assert original_path.read_bytes() == summary and original_layer.read_bytes() == geometry
        print('An optional review changed current products and preserved the original snapshot.', flush=True)

        model = scan_project(directory)
        model['truths'] = [['north', *PERIODS, str(directory / 'truth.shp')]]
        save_configuration(model, model['config']['plugin_processing_parameters'])
        widget._load_project(directory)
        wait(lambda: not widget.browsing and widget.evaluate_automatic_button.isEnabled())
        active = manifest_path.read_bytes()
        widget._evaluate_automatic()
        wait(lambda: not widget.busy)
        assert widget._automatic_evaluation_path, widget._last_error
        assert read_json(widget._automatic_evaluation_path)['evaluated_task_count'] == 1
        assert manifest_path.read_bytes() == active
        assert original_path.read_bytes() == summary
        print('Later truth evaluated the original automatic snapshot without rerunning roads.', flush=True)

        model = scan_project(directory)
        manual = read_json(updated['automatic_areas']['north'])['processing_area']
        model['areas'][0][1] = manual
        save_configuration(model, model['config']['plugin_processing_parameters'])
        widget._load_project(directory)
        wait(lambda: not widget.browsing and widget.ui_state == 'outdated')
        widget._primary()
        mixed = complete()
        assert mixed['validation_areas']['north'] == manual
        assert mixed['validation_areas']['south'] == updated['validation_areas']['south']
        assert mixed['evaluation_summary']['evaluated_task_count'] == 1
        assert all(not c.get('ground_truth_used') for c in mixed['change_results'])
        print('A project with a manual range and truth still runs. Truth was used for evaluation only.', flush=True)

        widget._run('rerun-selection', selection={'selection_areas': [
            {'grid': 'south', 'selected_periods': [], 'selected_pairs': [list(PERIODS)]}]})
        local = complete()
        assert local['automatic_areas']['north'] == mixed['automatic_areas']['north']
        assert local['automatic_areas']['south'] != mixed['automatic_areas']['south']
        pairs = {(c['grid'], c['before_period'], c['after_period']) for c in local['change_results']
                 if Path(c['published']['changes']).is_file()}
        assert pairs == {(g, *PERIODS) for g in REGIONS}
        print('Local pair rerun published the selected change and kept the other region.', flush=True)
    finally:
        plugin.shutdown()


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--fixtures':
        write_fixtures(Path(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == '--review':
        apply_review(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory(prefix='samroad-automatic-') as directory:
            backend(['--fixtures', directory])
            verify(Path(directory))
