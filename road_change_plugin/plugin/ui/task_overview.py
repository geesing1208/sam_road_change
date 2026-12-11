"""Read-only stage overview from published products and task events."""
from pathlib import Path
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel, QFrame


STAGES = ('道路提取', '测宽与道路面', '变化检测')


def recorded_stage(payloads):
    """Restore only explicit backend stage events, never guess from log text."""
    for payload in reversed(payloads):
        try:
            event = json.loads(payload.get('message', ''))
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict) and event.get('kind') in {'pipeline', 'stage', 'prepare'} and event.get('stage'):
            return str(event['stage'])
    return '—'


def stage_index(stage):
    if any(word in stage for word in ('变化', '长时序', '评价', '汇总')):
        return 2
    if any(word in stage for word in ('测宽', '道路面', '宽度')):
        return 1
    if any(word in stage for word in ('道路提取', '中心线')):
        return 0
    return None


def product_inventory(descriptor):
    manifest = (descriptor or {}).get('data', {})
    base = Path((descriptor or {}).get('path', '.')).parent
    def exists(value):
        if not isinstance(value, str) or not value:
            return False
        path = Path(value)
        return (path if path.is_absolute() else base / path).is_file()
    periods = manifest.get('final_period_results', manifest.get('period_results', []))
    changes = manifest.get('change_results', [])
    def product(entry, key):
        published = entry.get('published') or entry.get('layers') or {}
        return published.get(key, entry.get(key))
    groups = [[[product(e, key) for key in keys] for e in periods]
              for keys in (('centerlines',), ('surfaces', 'width_segments'))]
    groups.append([[product(e, 'changes')] for e in changes])
    counts = [sum(all(exists(path) for path in paths) for paths in group) for group in groups]
    missing = [any(path and not exists(path) for paths in group for path in paths) for group in groups]
    orders = manifest.get('period_orders')
    if orders:
        plans = [(value.get('period_order', []), value.get('change_pairs'))
                 if isinstance(value, dict) else (value, None) for value in orders.values()]
    else:
        plans = [(list(value), None) for value in manifest.get('input_spec', {}).get('grids', {}).values()]
    expected_periods = sum(len(order) for order, _ in plans)
    expected_changes = sum(len(pairs) if pairs is not None else max(0, len(order)-1)
                           for order, pairs in plans)
    totals = [max(len(periods), expected_periods)] * 2 + [max(len(changes), expected_changes)]
    return counts, totals, missing


def stage_states(descriptor, operation, *, busy=False, active_stage='', failed=False, outdated=False, inventory=None):
    manifest = (descriptor or {}).get('data', {})
    counts, totals, missing = product_inventory(descriptor) if inventory is None else inventory
    complete = not failed and operation.get('status') == 'completed' and manifest.get('fast_finalization_state') != 'pending'
    active = stage_index(active_stage)
    result = []
    for i, (done, total) in enumerate(zip(counts, totals)):
        if busy:
            # A completed period does not imply every period finished this stage.
            text = '进行中' if active == i else '等待 / 已有成果' if done else '等待处理'
        elif failed and active == i:
            text = '失败'
        elif missing[i]:
            text = '成果失效'
        elif outdated and done:
            text = '成果待更新'
        elif complete and total and done == total:
            text = '已完成'
        elif done:
            text = f'已有 {done}/{total}'
        elif complete and i == 2 and not total:
            text = '无变化对'
        else:
            text = '未运行'
        result.append(text)
    return result


class StageOverview(QWidget):
    def __init__(self):
        super().__init__()
        self._descriptor = None
        self._inventory = product_inventory(None)
        grid = QGridLayout(self)
        grid.setContentsMargins(16, 8, 16, 8)
        grid.setSpacing(6)
        self.setMaximumWidth(950)
        self.values = []
        self.numbers = []
        self.boxes = []
        self.links = []
        for i, title in enumerate(STAGES):
            box = QWidget()
            self.boxes.append(box)
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 4, 0, 4)
            row.setSpacing(12)
            number = QLabel(str(i + 1))
            number.setProperty('role', 'stepNumber')
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            layout = QVBoxLayout()
            layout.setSpacing(4)
            row.addLayout(layout, 1)
            caption, state = QLabel(title), QLabel('未运行')
            caption.setProperty('role', 'stageCaption')
            for label in (caption, state):
                label.setWordWrap(True)
                label.setMinimumWidth(0)
                layout.addWidget(label)
            state.setProperty('role', 'secondary')
            self.values.append(state)
            self.numbers.append(number)
            grid.addWidget(box, 0, i * 2)
            grid.setColumnStretch(i * 2, 3)
            if i < 2:
                link = QFrame()
                link.setProperty('role', 'stageLink')
                link.setFixedHeight(1)
                grid.addWidget(link, 0, i * 2 + 1)
                grid.setColumnStretch(i * 2 + 1, 1)
                self.links.append(link)

    def refresh(self, descriptor, operation, **kwargs):
        # Refresh file evidence only when the manifest is reloaded, not every timer tick.
        if descriptor is not self._descriptor:
            self._descriptor = descriptor
            self._inventory = product_inventory(descriptor)
        for label, number, text in zip(self.values, self.numbers, stage_states(descriptor, operation, inventory=self._inventory, **kwargs)):
            label.setText(text)
            status = ('success' if text == '已完成' else 'running' if text == '进行中'
                      else 'error' if text == '失败' else 'warning' if text in {'成果失效', '成果待更新'} else 'neutral')
            number.setText('✓' if text == '已完成' else str(self.values.index(label) + 1))
            label.setVisible(self.width() < 500 or text != '已完成')
            number.setAccessibleName(f'{self.values.index(label) + 1}：{text}')
            for item in (label, number):
                if item.property('status') != status:
                    item.setProperty('status', status)
                    item.style().unpolish(item)
                    item.style().polish(item)

        for i, link in enumerate(self.links):
            link.setProperty('status', 'success' if self.values[i].text() == '已完成' and self.values[i+1].text() == '已完成' else 'neutral')
            link.style().unpolish(link)
            link.style().polish(link)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, '_pending_layout', False):
            self._pending_layout = True
            QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        self._pending_layout = False
        owner = self.parentWidget()
        while owner is not None and owner.objectName() != 'roadChangeHome':
            owner = owner.parentWidget()
        available = min(self.width(), owner.width() - 72) if owner else self.width()
        narrow = available < 500
        reference = available >= 860
        left = max(0, (available - 810) // 2) if reference else 16
        right = left
        self.layout().setSpacing(20 if reference else 6)
        if self.layout().contentsMargins().left() != left:
            self.layout().setContentsMargins(left, 8, right, 8)
        for i, box in enumerate(self.boxes):
            width = (170, 190, 170)[i]
            box.setMinimumWidth(width if reference else 0)
            box.setMaximumWidth(width if reference else 16777215)
            self.layout().setColumnStretch(i * 2, 0 if reference else 3)
        for i, link in enumerate(self.links):
            link.setMinimumWidth(100 if reference else 0)
            link.setMaximumWidth(100 if reference else 16777215)
            self.layout().setColumnMinimumWidth(i * 2 + 1, 100 if reference else 0)
            self.layout().setColumnStretch(i * 2 + 1, 0 if reference else 1)
        self.layout().setColumnStretch(5, 0)
        self.setMinimumHeight(62)
        for number, state in zip(self.numbers, self.values):
            number.setVisible(not narrow)
            state.setVisible(narrow or state.text() != '已完成')
        for link in self.links:
            link.setVisible(not narrow)
