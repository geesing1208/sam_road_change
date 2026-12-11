"""Read-only comparison of editable inputs; no filesystem mutations."""
from .project_browser import pairs


def describe_changes(before, after):
    lines = []
    for key, title, effect in (
        ('areas', '区域或验证范围', '道路、变化与长时序成果需要更新'),
        ('periods', '影像期次或来源', '道路、变化与长时序成果需要更新'),
        ('area_irmad_references', '参考期', '区域内道路、变化与长时序成果需要更新'),
        ('truths', '真值配置', '精度评价需重新执行；保存不更新指标'),
    ):
        if before.get(key, {} if key == 'area_irmad_references' else []) != after.get(key, {} if key == 'area_irmad_references' else []):
            lines.append(f'{title}已修改：{effect}。')
    old, new = set(pairs(before.get('periods', []), before.get('period_order', 'name'))), set(pairs(after.get('periods', []), after.get('period_order', 'name')))
    def caption(values):
        return '、'.join(f'{g} / {a} → {b}' for g, a, b in sorted(values))
    if new - old:
        lines.append('新增变化对：' + caption(new - old))
    if old - new:
        lines.append('不再参与的变化对：' + caption(old - new))
    removed = {tuple(r[:3]) for r in before.get('truths', [])} - {tuple(r[:3]) for r in after.get('truths', [])}
    if removed:
        lines.append('已移除的真值关联（原文件保留）：' + caption(removed))
    if new - old:
        lines.append('请为新增变化对按需配置真值；顺序以当前期次列表为准。')
    return '\n'.join(lines) or '尚无数据字段变化。'
