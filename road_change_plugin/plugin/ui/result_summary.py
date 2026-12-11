"""Five evaluation metrics; report context stays in the read-only dialog."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QFrame, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy
from .evaluation_summary import report_metrics
from .home_design import StatusPill


class MetricSummary(QWidget):
    def __init__(self):
        super().__init__()
        self.status = StatusPill('未评价')
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        self.values, self.units = {}, {}
        self.cards, self.captions = [], []
        self.columns = None
        metrics = (
            ('recall', '变化图斑查全率'),
            ('precision', '变化图斑准确率'),
            ('completeness', '变化道路提取完整度'),
            ('offset', '中心线平均偏移距离'),
            ('type_accuracy', '变化类型正确率'),
        )
        for i, (key, title) in enumerate(metrics):
            card = QFrame()
            card.setProperty('role', 'metricCard')
            box = QVBoxLayout(card)
            box.setContentsMargins(10, 8, 10, 8)
            box.setSpacing(4)
            value, unit, caption = QLabel('未评价'), QLabel(''), QLabel(title)
            value.setProperty('role', 'metricValue')
            value.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            unit.setProperty('role', 'metricUnit')
            unit.hide()
            caption.setProperty('role', 'metricCaption')
            caption.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            for item in (value, caption):
                item.setWordWrap(True)
                item.setMinimumWidth(0)
            number = QHBoxLayout()
            number.setSpacing(2)
            number.addWidget(value, 0, Qt.AlignmentFlag.AlignBaseline)
            number.addWidget(unit, 0, Qt.AlignmentFlag.AlignBaseline)
            number.addStretch(1)
            box.addLayout(number)
            box.addWidget(caption, 1)
            self.values[key] = value
            self.units[key] = unit
            self.cards.append(card)
            self.captions.append(caption)
        self._arrange(3)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(self._columns_for_width(self.width()))

    def _columns_for_width(self, width):
        # Two caption lines are deliberate; narrow docks retain legible values.
        item_width = max(115, int(self.fontMetrics().height() * 6.5))
        if width >= item_width * 5 + self.grid.horizontalSpacing() * 4:
            return 5
        if width >= item_width * 3 + self.grid.horizontalSpacing() * 2:
            return 3
        minimum = max(card.minimumSizeHint().width() for card in self.cards)
        return 2 if width >= minimum * 2 + self.grid.horizontalSpacing() else 1

    def heightForWidth(self, width):
        # Report the new row count before resizeEvent so surrounding actions
        # receive enough space in the same layout pass.
        columns = self._columns_for_width(width)
        card_width = max(1, (width - self.grid.horizontalSpacing() * (columns - 1)) // columns)
        height = max(card.layout().totalHeightForWidth(card_width) for card in self.cards)
        rows = (len(self.cards) + columns - 1) // columns
        return height * rows + (rows - 1) * self.grid.verticalSpacing() + 4

    def _arrange(self, columns):
        if self.columns == columns:
            return
        self.columns = columns
        for card in self.cards:
            self.grid.removeWidget(card)
        for column in range(5):
            self.grid.setColumnStretch(column, int(column < columns))
        for row in range(5):
            self.grid.setRowStretch(row, 0)
        for i, card in enumerate(self.cards):
            self.grid.addWidget(card, i // columns, i % columns)
        self.updateGeometry()

    def refresh(self, path=None):
        try:
            data = report_metrics(path) if path else {}
        except (ValueError, TypeError, AttributeError):
            data = {}
        report = data.get('report', {})
        rows = report.get('metrics', []) if isinstance(report, dict) else []
        overall = next((r for r in rows if isinstance(r, dict) and r.get('class') == 'all'), {}) if isinstance(rows, list) else {}
        unreadable = bool(path) and not overall
        fields = dict(recall=('change_recall',), precision=('change_precision',),
                      completeness=('road_centerline_completeness',),
                      offset=('centerline_avg_offset_m', 'centerline_mean_offset_px'),
                      type_accuracy=('change_type_accuracy',))
        states = []
        for key, label in self.values.items():
            value = data.get(key, '—')
            invalid = unreadable or (value == '—' and any(overall.get(field) is not None for field in fields[key]))
            state = 'error' if invalid else 'missing' if value == '—' else 'evaluated'
            states.append(state)
            number, unit = ('异常' if invalid else '未评价', '') if value == '—' else (value[:-1], '%') if value.endswith('%') else value.split(' ', 1)
            label.setText(number)
            label.setToolTip('评价报告无法读取或指标无效，请查看原始报告。' if invalid else data.get('centerline_note', '') if key in ('offset', 'completeness')
                             else data.get('position_note', '') if key in ('recall', 'precision') else '')
            label.setProperty('metricState', state)
            label.style().unpolish(label)
            label.style().polish(label)
            self.units[key].setText(unit)
            self.units[key].setVisible(bool(unit))
            label.setAccessibleName(value if value != '—' else number)
        self.status.setText('评价异常' if 'error' in states else '已评价 · 部分指标缺失' if 'evaluated' in states and 'missing' in states
                            else '已评价' if 'evaluated' in states else '未评价')
        self.status.setProperty('status', 'error' if 'error' in states else 'neutral')
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
