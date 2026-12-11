"""Read-only checks for the truth-path correction workflow."""
from pathlib import Path


def scan_truth_paths(project, progress=lambda text: None):
    import geopandas as gpd
    from shapely import make_valid, union_all
    from core import assert_project_snapshot

    assert_project_snapshot(project)
    frames = {}
    domains = {}

    def read(path, label):
        if not path or not Path(path).is_file():
            raise ValueError(label + '文件不存在，请重新选择路径')
        key = str(Path(path).resolve())
        if key not in frames:
            try:
                frame = gpd.read_file(path)
            except Exception as error:
                raise ValueError(label + '文件无法读取：' + str(error)) from error
            if frame.crs is None:
                raise ValueError(label + '缺少坐标系，无法检查位置')
            frame = frame.loc[frame.geometry.notna() & ~frame.geometry.is_empty].copy()
            if frame.empty:
                raise ValueError(label + '没有有效几何')
            frame.geometry = frame.geometry.map(make_valid)
            frames[key] = frame
        return frames[key], key

    checks = []
    for index, row in enumerate(project['rows']):
        progress(f'正在检查真值位置 {index + 1}/{len(project["rows"])}')
        try:
            truth, _ = read(row.get('truth'), '真值')
            area, area_key = read(row.get('area'), '验证区')
            if area_key not in domains:
                domains[area_key] = union_all(area.geometry.to_numpy())
            domain = domains[area_key]
            if domain.is_empty or domain.area <= 0:
                raise ValueError('验证区没有有效面范围')
            geometries = truth.to_crs(area.crs).geometry
            has_overlap = False
            for geometry in geometries:
                overlap = geometry.intersection(domain)
                if (geometry.area > 0 and overlap.area > 0) or (geometry.area == 0 and overlap.length > 0):
                    has_overlap = True
                    break
            if not has_overlap:
                raise ValueError('真值与验证区无有效交集，疑似路径选错，请修改真值路径')
            partial = not all(domain.covers(geometry) for geometry in geometries)
            check = dict(index=index, key=row['key'], status='ok', partial=partial,
                         message='有交集，部分真值位于区外，评价时按验证区裁剪' if partial else '真值位于验证区内')
        except Exception as error:
            check = dict(index=index, key=row['key'], status='issue', message=str(error))
        checks.append(check)
    assert_project_snapshot(project)
    return checks
