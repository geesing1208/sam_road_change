"""Repeat assembly/review selection on captured Fast2 evidence, no new detection.

Used only for reviewing publication changes. The source must be a complete
benchmark_review_reduction run with matching detector code and fixed inputs.
"""
import argparse
import hashlib
from pathlib import Path
from types import SimpleNamespace

from benchmark_review_reduction import ROOT, read, write, run
import geopandas as gpd
from shapely import from_wkt, union_all
import engine.fast_auto_v2 as detector


def replay(source, project, output, grid, before, after, auto_periods=False):
    metadata = read(source/'benchmark.json')
    hashes = {Path(k).as_posix(): v for k, v in metadata['detector_code_sha256'].items()}
    for name in ('fast_auto_v2.py', 'fast_patch_verification.py', 'fast_image_structure.py',
                 'fast_candidate_publication.py'):
        key = 'code/engine/' + name
        assert hashlib.sha256((ROOT/key).read_bytes()).hexdigest() == hashes[key], key
    records = read(source/'records.json')
    for row in records:
        axis = from_wkt(row['axis_wkt'])
        low, high = sorted((row['width_bef'], row['width_aft']))
        geometry = axis.buffer(high/2, cap_style='flat')
        if row['change_typ'] in ('widened', 'narrowed'):
            geometry = geometry.difference(axis.buffer(low/2, cap_style='flat'))
        row['geometry'] = geometry
    original = detector.analyze_scenes
    # Fast2 qualifying does not use legacy station audits or width samples.
    detector.analyze_scenes = lambda *a, **kw: (records, [], [], dict(metadata['performance'], v2_enabled=1))
    try:
        run(SimpleNamespace(project=project, output=output, inputs=source/'inputs.json',
            prepare_periods=False, auto_periods=auto_periods, grid=grid, before=before, after=after))
    finally:
        detector.analyze_scenes = original
    result = read(output/'benchmark.json')
    assert read(source/'temporal_inputs.json') == result['temporal_inputs']
    old = gpd.read_file(source/'automatic/network_assembly.gpkg', layer='change_objects')
    new = gpd.read_file(output/'automatic/network_assembly.gpkg', layer='change_objects').to_crs(old.crs)
    assert len(old) == len(new)
    assert set(old.change_typ) == set(new.change_typ)
    for kind, group in old.groupby('change_typ'):
        assert union_all(group.geometry).equals(union_all(new.loc[new.change_typ.eq(kind)].geometry)), kind
    result.update(evidence_replay=True, evidence_source=str(source.resolve()),
        evidence_sha256=hashlib.sha256((source/'records.json').read_bytes()).hexdigest(),
        assembled_geometry_unchanged=True,
        performance_note='Detection evidence/counts inherited; only assembly and review selection were executed.')
    write(output/'benchmark.json', result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--grid', required=True)
    parser.add_argument('--before', required=True)
    parser.add_argument('--after', required=True)
    parser.add_argument('--auto-periods', action='store_true')
    args = parser.parse_args()
    replay(**vars(args))
