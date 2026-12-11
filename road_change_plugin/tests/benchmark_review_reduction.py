"""Replay a saved pair in an isolated directory; reviewed positives are evaluation only.

No inference, no writes to the source project. --prepare-periods regenerates
formal roads from copied intermediate width/road observations. Later runs use
the same --inputs JSON so that detector comparisons have identical inputs.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'code'))
import geopandas as gpd
import numpy as np
from shapely import union_all
from engine.fast_auto_change import detect_final_road_changes
from engine.fast_gt_reconciliation import _auto_axes, _publish_assisted_changes


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, data):
    # In particular, numpy.bool_ must remain a JSON boolean, not "False".
    def encode(value):
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, Path):
            return str(value)
        raise TypeError(f'Unsupported benchmark value: {type(value).__name__}')
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=encode), encoding='utf-8')


def positive_coverage(reference, prediction):
    """Same-type polygon coverage, exact and with a declared 3 m tolerance."""
    prediction = prediction.to_crs(reference.crs)
    merged = {kind: union_all(group.geometry.values) for kind, group in prediction.groupby('change_typ')}
    result = []
    for index, row in reference.iterrows():
        geom = merged.get(row.change_typ)
        peers = prediction.loc[prediction.change_typ == row.change_typ]
        matches = [dict(candidate_id=int(j), reference_area_coverage_3m=float(
                    row.geometry.intersection(other.geometry.buffer(3.)).area / row.geometry.area))
                   for j, other in peers.iterrows() if row.geometry.intersects(other.geometry.buffer(3.))]
        result.append(dict(reference_id=int(index), kind=row.change_typ, area_m2=row.geometry.area, matches=matches,
            area_coverage=(row.geometry.intersection(geom).area / row.geometry.area if geom is not None else 0.),
            area_coverage_3m=(row.geometry.intersection(geom.buffer(3.)).area / row.geometry.area if geom is not None else 0.)))
    return result


def run(args):
    project, output = args.project.resolve(), args.output.resolve()
    if output == project or project in output.parents:
        raise ValueError('Comparison output must be outside the reference project')
    if args.inputs and args.prepare_periods:
        raise ValueError('--inputs and --prepare-periods are mutually exclusive')
    output.mkdir(parents=True, exist_ok=False)
    manifest_path = project / '_work/current/pipeline_result.json'
    manifest = read(manifest_path)
    pair = next(r for r in manifest['change_results'] if r['grid'] == args.grid and
                r['before_period'] == args.before and r['after_period'] == args.after)
    review = pair.get('manual_review') or {}
    record = read(review['record'])
    original = gpd.read_file(review['original'])
    kept = original.loc[[record['decisions'].get(str(i)) == 'keep' for i in range(len(original))]].copy()
    metric = original.estimate_utm_crs() if original.crs.is_geographic else original.crs
    kept = kept.to_crs(metric)
    # Hash review files and payloads before/after. Never instantiate ReviewSession:
    # its recovery/open methods may write draft/publication files.
    watched = {manifest_path, Path(review['record'])}
    watched.update(Path(review['original']).parent.glob('*'))
    if pair.get('review_candidates'):
        watched.update(Path(pair['review_candidates']).parent.glob('review_candidates.*'))
    watched = {p for p in watched if p.is_file()}
    def signatures():
        return {str(p): dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                            mtime_ns=p.stat().st_mtime_ns) for p in watched}
    before_signatures = signatures()
    entries = manifest['auto_period_results'] if args.auto_periods else manifest['period_results']
    contexts = {}
    order = manifest['period_orders'][args.grid]['period_order']
    for side, index in [('previous', order.index(args.before) - 1), ('next', order.index(args.after) + 1)]:
        if 0 <= index < len(order):
            contexts[side] = next(r['result'] for r in entries if r['grid'] == args.grid and r['period'] == order[index])
    if getattr(args,'temporal_inputs',None):
        contexts=read(args.temporal_inputs)
    if args.inputs:
        payloads = read(args.inputs)
    else:
        payloads = []
        for period in [args.before, args.after]:
            entry = next(r for r in entries if r['grid'] == args.grid and r['period'] == period)
            p = read(entry['result'])
            if args.prepare_periods:
                from engine.fast_pipeline import export_fast_products
                products = Path(p['centerlines']).parent
                dest = output / 'periods' / period
                (dest / 'raw_width').mkdir(parents=True)
                shutil.copy2(products / 'regional_products.gpkg', dest / 'regional_products.gpkg')
                shutil.copy2(products / 'raw_width/width_observations.gpkg', dest / 'raw_width/width_observations.gpkg')
                image_dir = Path(p['radiometric_preprocessing']['raw_analysis_source'])
                p.update(export_fast_products(Path(p['width_review']), dest, image_dir=image_dir, width_method='raw_image'))
            payloads.append(p)
    write(output / 'inputs.json', payloads)
    write(output / 'temporal_inputs.json', contexts)
    # Capture interval evidence without changing the production call path.
    import engine.fast_auto_v2 as detector
    original_analyze = detector.analyze_scenes
    def capture(*a, **kw):
        records, audit, width_audit, counts = original_analyze(*a, **kw)
        write(output / 'records.json', [{k: v for k, v in row.items() if k != 'geometry'} for row in records])
        return records, audit, width_audit, counts
    detector.analyze_scenes = capture
    config = read(ROOT / 'resources/production_config.json')['fast2_compensation']
    try:
        result = detect_final_road_changes(*payloads, output / 'automatic', before_period=args.before,
            after_period=args.after, position_tolerance=3., width_change_absolute=2., width_change_ratio=.2,
            min_change_area=4., min_change_length=None, internal_outputs=True, compensation=config, temporal_results=contexts)
    finally:
        detector.analyze_scenes = original_analyze
    published = _publish_assisted_changes(_auto_axes(result, metric), output / 'review',
                                         args.before, args.after, require_review=True)
    predicted = gpd.read_file(published['review_candidates']).to_crs(metric)
    original_metric = original.to_crs(metric)
    rejected = original_metric.loc[[record['decisions'].get(str(i)) == 'reject' for i in range(len(original))]]
    code_paths = [ROOT / 'code/engine' / name for name in (
        'fast_auto_v2.py', 'fast_auto_change.py', 'fast_patch_verification.py',
        'fast_image_structure.py', 'fast_candidate_publication.py', 'auto_change_geometry.py',
        'continuous_road_geometry.py', 'formal_road_products.py', 'canonical_road_surface.py',
        'fast_gt_reconciliation.py', 'fast_multitemporal.py')]
    summary = dict(reference_review_count=len(original), reference_decisions=dict(Counter(record['decisions'].values())),
        reference_review_record=review['record'], input_mode='prepared_periods' if args.prepare_periods else 'fixed_inputs' if args.inputs else 'saved_periods',
        review_count=len(predicted), review_types=predicted.change_typ.value_counts().to_dict(),
        deferred_count=published.get('deferred_review_count', 0),
        formal_count=published['changes_feature_count'], positive_coverage=positive_coverage(kept, predicted),
        explicit_reject_coverage=positive_coverage(rejected, predicted), performance=result['performance'],
        reference_unchanged=before_signatures == signatures(), reference_signatures=before_signatures,
        detector_code_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in code_paths},
        inputs_sha256=hashlib.sha256((output / 'inputs.json').read_bytes()).hexdigest(),
        inference_rerun=False, truth_in_detector=False,
        reference_ground_truth_assisted=bool(pair.get('ground_truth_used')),
        automatic_period_inputs=args.auto_periods, temporal_inputs=contexts)
    write(output / 'benchmark.json', summary)
    write(output / 'review_manifest.json', dict(project_root=str(output), output_root=str(output / 'published'),
        input_spec=manifest['input_spec'], change_results=[dict(published, grid=args.grid,
            before_period=args.before, after_period=args.after)]))
    print(json.dumps({k: summary[k] for k in ['reference_review_count','reference_decisions','review_count','review_types','formal_count','reference_unchanged']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--inputs', type=Path)
    parser.add_argument('--temporal-inputs',type=Path,help='Explicit isolated neighbor products for comparable refreshed-input runs')
    parser.add_argument('--prepare-periods', action='store_true')
    parser.add_argument('--auto-periods', action='store_true', help='Use pre-truth-correction cached roads, including adjacent periods')
    parser.add_argument('--grid', default='珠海')
    parser.add_argument('--before', default='20171101')
    parser.add_argument('--after', default='20250209')
    run(parser.parse_args())
