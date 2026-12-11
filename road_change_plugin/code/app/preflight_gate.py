"""One process: validate once, await host approval, continue with the same inputs."""
import json
import os
from pathlib import Path
import re
import sys

def input_stamps(grids, areas, truths, listed_rasters):
    paths = set()
    for periods in grids.values():
        for source in periods.values():
            paths.add(Path(source))
            for raster in listed_rasters(source):
                paths.add(Path(raster))
                for suffix in ('.ovr', '.msk', '.aux.xml'):
                    side = Path(str(raster) + suffix)
                    if side.exists(): paths.add(side)
    for path in list(areas.values()) + list(truths.values()):
        for suffix in ('.shp', '.shx', '.dbf', '.prj', '.cpg'):
            side = Path(path).with_suffix(suffix)
            if side.exists(): paths.add(side)
    return {str(p.resolve()): (p.stat().st_size, p.stat().st_mtime_ns) for p in paths}

def await_preflight_approval(args, grids, areas, truths, output, inspect, listed_rasters, emit,
                             *, select=None, stream=None):
    if not isinstance(areas, dict):
        raise ValueError('插件运行前预检仅支持验证区模式')
    before = input_stamps(grids, areas, truths, listed_rasters)
    report = inspect('validation', grids, areas, truths, output, include_runtime_checks=True)
    if report.get('issues'):
        raise ValueError('\n'.join(report['issues']))
    references = args.irmad_reference
    references = json.loads(references) if isinstance(references, str) and references.startswith('{') else {a: references for a in areas}
    selections = {}
    references = {area: references[area] for area, periods in grids.items()
                  if references.get(area) in periods}
    if any(not references.get(a) for a in areas):
        emit('pipeline', stage='自动选择参考期', status='running',
             message='抽样比较各期道路；需要时加载模型，可取消。')
        if select is None:
            from app.reference_selection import recommend
            select = recommend
        chosen = select(dict(project_root=os.environ.get('SAMROAD_PROJECT_ROOT') or str(output.parent),
            areas=list(areas.items()), periods=[[a,p,str(f)] for a,rows in grids.items() for p,f in rows.items()],
            area_irmad_references=references, allow_first_period_reference=True))
        if chosen.get('issues'):
            raise ValueError('\n'.join(chosen['issues']))
        selections = chosen.get('reference_selections', {})
        references = chosen['area_irmad_references']
    for area, periods in grids.items():
        if references.get(area) not in periods:
            raise ValueError(f'{area}：请选择已有期次作为参考期')
    args.irmad_reference = json.dumps(references, ensure_ascii=False)
    if input_stamps(grids, areas, truths, listed_rasters) != before:
        raise ValueError('预检期间输入文件发生变化，请重新开始处理')
    emit('pipeline', stage='preflight-ready', status='ready', area_irmad_references=references,
         resolved_areas=list(areas.items()),
         reference_selections=selections, warnings=report.get('warnings', []),
         message='预检通过，等待开始处理；现有成果尚未清理')
    reply = json.loads((stream or sys.stdin).readline() or '{}')
    if reply.get('action') != 'verify':
        raise ValueError('预检已取消，未进入正式处理')
    if input_stamps(grids, areas, truths, listed_rasters) != before:
        raise ValueError('确认期间输入文件发生变化，请重新开始处理')
    emit('pipeline', stage='preflight-commit', status='ready', message='输入未变化，正在开始处理')
    reply = json.loads((stream or sys.stdin).readline() or '{}')
    if reply.get('action') != 'continue' or not re.fullmatch(r'[\w-]+', reply.get('run_id', '')):
        raise ValueError('未获准开始处理')
    args.run_id = reply['run_id']
    args.plugin_update = reply.get('update') is True
    if args.plugin_update:
        args.resume = True
    emit('pipeline', stage='预检完成', status='complete', message='复用本次预检结果，开始处理')
