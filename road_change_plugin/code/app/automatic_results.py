"""Immutable snapshots of the original automatic road products."""
import json
from pathlib import Path
from uuid import uuid4

from app.result_publisher import atomic_write_json, copy_dataset, safe_name
from input_catalog import read_path_list


def _copy_fields(entry, destination, keys):
    files = {}
    for key in keys:
        if entry.get(key) and (source := Path(entry[key])).is_file():
            files[key] = str(copy_dataset(source, destination / source.name))
    return files


def _period_record(entry, target, source):
    files = _copy_fields(entry, target, ('centerlines', 'surfaces', 'width_segments'))
    image_list = ''
    if source:
        path = Path(source)
        try:
            images = ([row.path for row in read_path_list(path, require_files=False).entries]
                      if path.suffix.lower() == '.txt' else [path])
        except (OSError, ValueError):
            # A missing source list should degrade the preview, not block publication.
            image_list = path
        else:
            image_list = target / '原始影像.txt'
            image_list.parent.mkdir(parents=True, exist_ok=True)
            image_list.write_text(''.join(f'{image}\n' for image in images), encoding='utf-8')
    return dict(grid=entry['grid'], period=entry['period'], image_list=str(image_list), files=files)


def _change_record(entry, target, periods, boundary):
    from engine.evaluation_grid import period_evaluation_grid

    auto = entry['automatic']
    files = _copy_fields(auto, target, ('road_changes', 'pending_candidates', 'candidate_funnel'))
    source_summary = json.loads(Path(auto['summary']).read_text(encoding='utf-8-sig'))
    layers = {'changes': files['road_changes']}
    if files.get('pending_candidates'):
        layers['review_candidates'] = files['pending_candidates']
    summary = {**source_summary, **files, 'layers': layers, 'manual_review_required': False}
    try:
        crs, transform, shape = period_evaluation_grid([p for p in periods if p['period'] == entry['before_period']])
    except FileNotFoundError:
        pass
    else:
        summary.update(gt_assisted_grid_crs=str(crs), gt_assisted_grid_transform=list(transform)[:6],
                       gt_assisted_grid_shape=list(shape))
    summary_path = atomic_write_json(target / 'change_summary.json', summary)
    return dict(grid=entry['grid'], before_period=entry['before_period'], after_period=entry['after_period'],
                output=str(target), layers=layers, summary=str(summary_path), validation_area=boundary,
                fast_finalization_state='completed', execution_profile='fast', ground_truth_used=False)


def archive_areas(manifest, grids):
    """Copy finalized files before review, without scanning their features."""
    base = Path(manifest['output_root']) / '原始自动成果'
    snapshots = manifest.setdefault('automatic_areas', {})
    for grid in sorted(grids):
        periods = [p for p in manifest['auto_period_results'] if p['grid'] == grid]
        changes = [c for c in manifest['change_results'] if c['grid'] == grid]
        if not changes:
            continue
        root = base / safe_name(grid) / uuid4().hex
        source = changes[0]['validation_area']
        boundary = str(copy_dataset(source, root / 'processing_area.shp')) if source else ''
        sources = manifest.get('input_spec', {}).get('grids', {}).get(grid, {})
        index = dict(grid=grid, processing_area=boundary, ground_truth_used=False,
                     periods=[_period_record(p, root / '期次' / safe_name(p['period']),
                                             sources.get(p['period'], {}).get('path') or p.get('source')) for p in periods],
                     changes=[_change_record(c, root / '变化对' / safe_name(c['before_period']) / safe_name(c['after_period']),
                                             periods, boundary) for c in changes])
        snapshots[grid] = str(atomic_write_json(root / 'automatic_area.json', index))
