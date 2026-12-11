"""Cheap field validation. Never import GIS, inspect raster pixels, or run models."""
import math
from pathlib import Path
from .project_browser import resolve, RASTER_SUFFIXES

def parameters(values):
    issues = []
    for key, value in values.items():
        try:
            number = float(value)
            if not math.isfinite(number) or number < 0: raise ValueError()
        except (ValueError, TypeError):
            issues.append(f'{key}：请输入有限的非负数')
    return issues

def changed_paths(before, after, previous=None):
    """Recheck only added/changed fields; retain unrelated path errors until refreshed."""
    issues = dict(previous or {})
    root = Path(after.get('root') or '.')
    for kind in ('areas', 'periods', 'truths'):
        old = {tuple(row[:-1]): row[-1] for row in (before or {}).get(kind, [])}
        rows = {tuple(row[:-1]): row[-1] for row in after.get(kind, [])}
        for key in list(issues):
            if key[0] == kind and key[1:] not in rows: issues.pop(key)
        for key, source in rows.items():
            if before is not None and old.get(key) == source: continue
            tag = (kind, *key); issues.pop(tag, None)
            if not source and kind in {'areas', 'truths'}: continue
            errors = []
            for value in source.splitlines() or ['']:
                p = resolve(value, root)
                suffixes = RASTER_SUFFIXES | {'.txt'} if kind == 'periods' else {'.shp'}
                if not value or p.suffix.lower() not in suffixes:
                    errors.append('路径为空或格式不支持')
                elif not p.is_file(): errors.append('文件不存在：' + str(p))
                elif kind != 'periods':
                    errors += ['缺少文件：'+str(p.with_suffix(ext)) for ext in ('.shx','.dbf','.prj') if not p.with_suffix(ext).is_file()]
            if errors: issues[tag] = ' / '.join(key) + '：' + ('真值数据 ' if kind == 'truths' else '') + '；'.join(errors)
    return issues

def names(model):
    issues = []
    for kind, width in (('areas',1),('periods',2)):
        seen = set()
        for row in model.get(kind, []):
            key = tuple(row[:width])
            if key in seen: issues.append('名称重复：'+' / '.join(key))
            seen.add(key)
            for value in key:
                if not value.strip() or value in {'.','..'} or any(c in value for c in '/\\\r\n\0'):
                    issues.append('名称格式无效：'+value)
    return issues
