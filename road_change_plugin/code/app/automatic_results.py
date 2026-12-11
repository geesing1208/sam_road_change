"""Immutable automatic road products and descriptive experiment reports."""
import json
from pathlib import Path
from uuid import uuid4

from app.result_publisher import atomic_write_json, copy_dataset, safe_name

CHANGE_TYPES = {'added': '新增', 'removed': '灭失', 'widened': '拓宽', 'narrowed': '变窄'}


def _json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _copy_fields(entry, destination, keys):
    files = {}
    for key in keys:
        if entry.get(key) and (source := Path(entry[key])).is_file():
            files[key] = str(copy_dataset(source, destination / source.name))
    return files


def _read_metric(path):
    import geopandas as gpd
    frame = gpd.read_file(path)
    if frame.empty:
        return frame
    from app.input_packages import analysis_crs_for
    return frame.to_crs(analysis_crs_for(frame.crs, frame))


def _period_record(entry, target):
    import networkx as nx
    import pandas as pd
    files = _copy_fields(entry, target, ('centerlines', 'surfaces', 'width_segments',
                                         'width_quality_summary', 'axis_quality_audit', 'surface_quality_audit'))
    original = Path(entry['centerlines']).parent
    for name in ('final_quality_report.json', 'road_network_report.json'):
        source = original / name
        if source.is_file():
            files[source.stem] = str(copy_dataset(source, target / name))
    lines = _read_metric(files['centerlines'])
    surfaces = _read_metric(files['surfaces'])
    parts = lines.explode(index_parts=False)
    graph = nx.MultiGraph()
    for line in parts.geometry:
        if line and line.geom_type == 'LineString':
            graph.add_edge(tuple(line.coords[0][:2]), tuple(line.coords[-1][:2]))
    widths = _read_metric(files.get('width_segments', files['centerlines']))
    values = pd.to_numeric(widths.get('width_m', pd.Series(dtype=float)), errors='coerce')
    values = values[(values > 0) & (values < float('inf'))]
    distribution = {'sample_count': int(values.size)}
    if len(values):
        distribution.update(mean_m=float(values.mean()), median_m=float(values.median()),
                            p10_m=float(values.quantile(.10)), p90_m=float(values.quantile(.90)))
    return dict(grid=entry['grid'], period=entry['period'], elapsed_seconds=entry.get('elapsed_seconds'),
                centerline_length_m=float(lines.length.sum()) if len(lines) else 0.0,
                road_surface_area_m2=float(surfaces.geometry.union_all().area),
                network=dict(nodes=graph.number_of_nodes(), edges=graph.number_of_edges(),
                             connected_components=nx.number_connected_components(graph),
                             junctions=sum(degree >= 3 for _, degree in graph.degree())),
                width=distribution, files=files)


def _change_record(entry, target, periods, boundary):
    from engine.evaluation_grid import period_evaluation_grid

    auto = entry['automatic']
    files = _copy_fields(auto, target, ('road_changes', 'road_change', 'candidate_funnel', 'network_assembly'))
    # Preserve detector statistics, keeping every archived path self-contained.
    summary = {**_json(auto['summary']), **files, 'layers': {'changes': files['road_changes']},
               'diagnostics': '', 'manual_review_required': False}
    try:
        crs, transform, shape = period_evaluation_grid([p for p in periods if p['period'] == entry['before_period']])
    except FileNotFoundError:
        pass
    else:
        summary.update(gt_assisted_grid_crs=str(crs), gt_assisted_grid_transform=list(transform)[:6],
                       gt_assisted_grid_shape=list(shape))
    summary_path = atomic_write_json(target / 'change_summary.json', summary)
    shapes = _read_metric(files['road_changes'])
    stats = {}
    for kind in CHANGE_TYPES:
        subset = shapes.loc[shapes['change_typ'] == kind]
        stats[kind] = dict(count=len(subset), area_m2=float(subset.geometry.union_all().area))
    return dict(grid=entry['grid'], before_period=entry['before_period'], after_period=entry['after_period'],
                output=str(target), layers=summary['layers'], summary=str(summary_path), validation_area=boundary,
                fast_finalization_state='completed', execution_profile='fast', ground_truth_used=False,
                elapsed_seconds=entry.get('elapsed_seconds'), statistics=stats,
                performance=summary.get('performance', {}),
                candidate_filtering=_json(files['candidate_funnel']) if 'candidate_funnel' in files else {})


def archive_areas(manifest, grids):
    """Archive complete changed areas before any review or evaluation can edit them."""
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
        report = dict(grid=grid, processing_area=boundary, ground_truth_used=False,
                      periods=[_period_record(p, root / '期次' / safe_name(p['period'])) for p in periods],
                      changes=[_change_record(c, root / '变化对' / safe_name(c['before_period']) / safe_name(c['after_period']),
                                              periods, boundary) for c in changes])
        snapshots[grid] = str(atomic_write_json(root / 'automatic_area.json', report))


def publish_analysis(manifest, job_root):
    paths = manifest.get('automatic_areas', {})
    if not paths:
        return
    root = Path(manifest['output_root']) / '原始自动成果' / '批次' / uuid4().hex
    areas = [_json(path) for path in paths.values()]
    tasks = job_root / 'task_report.json'
    if tasks.is_file():
        copy_dataset(tasks, root / tasks.name)
    report = dict(run_id=manifest['run_id'], ground_truth_used=False, areas=areas,
                  elapsed_seconds=manifest.get('elapsed_seconds'), task_report=str(root / tasks.name),
                  result_index=manifest.get('result_index'))
    atomic_write_json(root / 'automatic_analysis.json', report)
    lines = ['# 原始自动成果分析', '', '道路提取和变化检测均未使用真值。以下为成果统计。',
             '', f"任务耗时（秒） {report['elapsed_seconds']}", '']
    for area in areas:
        lines.extend([f"## {area['grid']}", '', '| 期次 | 中心线（m） | 道路面（m²） | 节点 / 路段 / 连通分量 / 路口 | 宽度中位数（m） | 耗时（s） |',
                      '| --- | ---: | ---: | --- | ---: | ---: |'])
        for p in area['periods']:
            net = p['network']
            width = p['width'].get('median_m')
            lines.append(f"| {p['period']} | {p['centerline_length_m']:.2f} | {p['road_surface_area_m2']:.2f} | "
                         f"{net['nodes']} / {net['edges']} / {net['connected_components']} / {net['junctions']} | "
                         f"{f'{width:.2f}' if width is not None else '—'} | {p['elapsed_seconds']} |")
        lines.append('')
        for change in area['changes']:
            lines.extend([f"### {change['before_period']} → {change['after_period']}", '',
                          f"检测耗时（秒） {change['elapsed_seconds']}", ''])
            for kind, label in CHANGE_TYPES.items():
                stat = change['statistics'][kind]
                lines.append(f"- {label} {stat['count']} 个图斑，合计 {stat['area_m2']:.2f} m²")
            filtering = change['candidate_filtering']
            for kind, label in CHANGE_TYPES.items():
                reasons = filtering.get(kind, {}).get('filtered_reason_counts', {})
                if reasons:
                    lines.append(f'- {label}候选筛选　' + '，'.join(f'{k} {v}' for k, v in reasons.items()))
            reasons = filtering.get('assembly_rejection_counts') or {}
            if reasons:
                lines.append('- 候选组装筛除原因及数量　' + '，'.join(f'{k} {v}' for k, v in reasons.items()))
            lines.append('')
    lines.extend(['逐期宽度分布、逐类候选筛选统计和文件路径见同目录的 automatic_analysis.json。', ''])
    path = root / '自动成果分析.md'
    path.write_text('\n'.join(lines), encoding='utf-8')
    manifest['automatic_analysis'] = str(path)
