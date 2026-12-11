"""Small project creation and update pages. No processing code."""
from pathlib import Path
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QToolButton, QLabel, QScrollArea,
    QPushButton, QLineEdit, QComboBox, QButtonGroup, QCheckBox, QSizePolicy)
from .forms import PathField, Fold, form_layout
from .reference_pages import apply_page_design
from .home_icons import icon, icon_label
from .presentation import inline, primary_button
from .project_browser import natural
from ..project_state import ProjectState


def note(text=''):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    return label


class ProjectPage(QWidget):
    def __init__(self, title, back, action, callback):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        self.back_button = QToolButton()
        self.back_button.setText('返回')
        self.back_button.setProperty('role', 'toolbarAction')
        self.back_button.clicked.connect(back)
        layout.addWidget(inline(note(title), self.back_button))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.body = QWidget()
        self.form = form_layout(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll, 1)
        self.message = note()
        self.message.hide()
        self.form.addRow(self.message)
        self.save_button = QPushButton(action)
        self.save_button.clicked.connect(callback)
        primary_button(self.save_button)
        layout.addWidget(inline(note(), self.save_button))

    def show_issues(self, issues):
        self.message.setText('\n'.join(issues))
        self.message.setVisible(bool(issues))


class ProjectCreation(ProjectPage):
    def __init__(self, back, create):
        super().__init__('新建项目', back, '创建项目', create)
        self.project_name = QLineEdit()
        self.project_location = PathField(directory=True)
        self.form.addRow('项目名称', self.project_name)
        self.form.addRow('保存位置', self.project_location)
        apply_page_design(self, 'folder')
        self.body.setMaximumWidth(640)
        self.project_name.setMaximumWidth(360)
        self.form.setContentsMargins(0, 8, 0, 0)


class UpdatePage(ProjectPage):
    def __init__(self, back, start):
        super().__init__('局部重跑', back, '开始重跑', start)
        self.store = None
        self.selection = None
        self.scope = None
        self.area = QComboBox()
        self.area.setMinimumWidth(0)
        self.area.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.area_label = note('区域')
        self.form.addRow(self.area_label, self.area)
        self.all_changes_button = QPushButton('选择所有区域的全部变化对')
        self.all_changes_button.clicked.connect(self._all_changes_selected)
        self.form.takeRow(self.area)
        self.area_label.hide()
        self.area_row = inline(self.area, self.all_changes_button)
        self.form.addRow(self.area_row)
        self.area.setToolTip('选择需要重新计算的期次或变化对。重跑道路期次时，与该期次相关的变化成果将自动重新计算。')
        self.configuration_note = note()
        self.configuration_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.configuration_fold = Fold('重跑说明')
        self.configuration_fold.form.addRow(self.configuration_note)
        self.options = QWidget()
        self.option_layout = QVBoxLayout(self.options)
        self.option_layout.setContentsMargins(0, 0, 0, 0)
        self.form.addRow(self.options)
        self.impact = note('请选择需要重跑的期次或变化对')
        self.impact.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.impact_scroll = QScrollArea()
        self.impact_scroll.setWidgetResizable(True)
        self.impact_scroll.setMaximumHeight(190)
        self.impact_scroll.setMinimumHeight(48)
        self.impact_scroll.hide()
        self.impact_scroll.setWidget(self.impact)
        self.layout().insertWidget(self.layout().count()-1, self.impact_scroll)
        self.buttons = QButtonGroup(self)
        self.buttons.setExclusive(False)
        self.buttons.buttonToggled.connect(self._selected)
        self.area.currentIndexChanged.connect(self._area_changed)
        self.temporal_button = QPushButton('仅重建长时序')
        self.temporal_button.clicked.connect(self._temporal_selected)
        self.temporal_button.setProperty('role', 'wideAction')
        self.temporal_button.setIcon(icon('layers', size=18))
        self.form.addRow(self.temporal_button)
        self.form.addRow(self.configuration_fold)
        apply_page_design(self, 'rerun')
        self.all_changes_button.setText('全区域全选')
        self.all_changes_button.setToolTip('选择所有区域的全部变化对')
        self.impact_scroll.setProperty('role', 'infoSurface')
        self.impact.setProperty('role', 'infoSurface')
        self.impact.setMargin(10)
        self.save_button.setEnabled(False)

    def _all_changes_selected(self):
        self._selections = {}
        for index in range(self.area.count()):
            grid = self.area.itemText(index)
            names = ProjectState.period_order(self.manifest, grid)
            if len(names) >= 2:
                self._selections[grid] = dict(grid=grid, selected_periods=[],
                    selected_pairs=[list(pair) for pair in zip(names, names[1:])])
        self._area_changed()

    def _temporal_selected(self):
        self.impact_scroll.show()
        self._selections = {}
        self.buttons.blockSignals(True)
        for button in self.buttons.buttons():
            button.setChecked(False)
        self.buttons.blockSignals(False)
        self.selection = dict(action='rerun-temporal', grid=self.area.currentText())
        try:
            self.scope = self.store.local_scope('rerun-temporal', self.selection)
            self.impact.setText('复用已有单期道路和变化成果，仅重建本区域的长时序统计，并完成必要的评价与发布。')
            self.save_button.setEnabled(True)
        except ValueError as exc:
            self.scope = None
            self.impact.setText(str(exc))
            self.save_button.setEnabled(False)

    def load(self, store):
        self.store = store
        self._selections = {}
        output = store.state().get('output') or (store.descriptor() or {}).get('data', {}).get('output_root') or str(store.output)
        status = store.configuration_status()
        self.configuration_note.setText(
            '本次使用上次任务记录的影像路径、范围、参考期及处理参数，不应用当前配置修改。\n'
            + f'输出到上次任务目录：{output}\n'
            + ('配置或输入文件已改变，应用新配置需完整重算。\n' if status == 'changed' else '旧成果缺少输入指纹，无法确认文件内容是否一致。\n' if status == 'unknown' else '')
            + '原路径内容若被覆盖，无法恢复为旧数据；请确认输入文件。')
        self.configuration_note.setVisible(True)
        self.configuration_fold.toggle.setChecked(status == 'changed')
        descriptor = store.descriptor()
        self.manifest = descriptor['data'] if descriptor else {}
        areas = set(self.manifest.get('period_orders', {}))
        areas.update(self.manifest.get('input_spec', {}).get('grids', {}))
        areas.update(str(e.get('grid', '')) for e in self.manifest.get('period_results', []))
        previous = self.area.currentText()
        self.area.blockSignals(True)
        self.area.clear()
        self.area.addItems(sorted(areas - {''}, key=natural))
        if previous in areas:
            self.area.setCurrentText(previous)
        self.area.blockSignals(False)
        self.area.setVisible(self.area.count() > 1)
        self.area_label.hide()
        self.area_row.setVisible(self.area.count() > 1)
        self.all_changes_button.setVisible(self.area.count() > 1)
        self._area_changed()

    def _area_changed(self):
        for button in self.buttons.buttons():
            self.buttons.removeButton(button)
        while self.option_layout.count():
            self.option_layout.takeAt(0).widget().deleteLater()
        self.buttons.blockSignals(True)
        self.selection, self.scope = None, None
        self.save_button.setEnabled(False)
        self.impact.setText('请选择需要重跑的期次或变化对')
        self.selection_groups = {}
        grid = self.area.currentText()
        names = ProjectState.period_order(getattr(self, 'manifest', {}), grid)
        for heading, values in (
            ('重跑道路期次', [(p, dict(action='rerun-period', grid=grid, period=p)) for p in names]),
            ('重跑变化对', [(f'{a} → {b}', dict(action='rerun-change', grid=grid, before_period=a, after_period=b))
                           for a, b in zip(names, names[1:])])):
            group = self.selection_groups[heading] = []
            select, clear = QPushButton('全选'), QPushButton('清空')
            select.clicked.connect(lambda checked=False, g=group: self._set_group(g, True))
            clear.clicked.connect(lambda checked=False, g=group: self._set_group(g, False))
            title = note(heading)
            title.setProperty('role', 'listHeading')
            group_header = inline(icon_label('calendar' if '道路' in heading else 'switch', 18), title, select, clear, stretch_first=False)
            group_header.layout().setStretch(1, 1)
            self.option_layout.addWidget(group_header)
            list_scroll = QScrollArea()
            list_scroll.setWidgetResizable(True)
            list_scroll.setProperty('role', 'checkList')
            list_scroll.setFixedHeight(min(202, max(34, len(values) * 32 + 2)))
            list_body = QWidget()
            list_body.setProperty('role', 'checkBody')
            list_layout = QVBoxLayout(list_body)
            list_layout.setContentsMargins(0, 0, 0, 0)
            list_layout.setSpacing(0)
            list_scroll.setWidget(list_body)
            self.option_layout.addWidget(list_scroll)
            for text, selection in values:
                status = self.result_status(selection)
                button = QCheckBox(text + (' · ' + status if status in {'失败', '成果缺失', '有复核记录'} else ''))
                button.setToolTip(status)
                button.setMinimumHeight(32)
                button.selection = selection
                self.buttons.addButton(button)
                group.append(button)
                saved = self._selections.get(grid, {})
                checked = selection.get('period') in saved.get('selected_periods', []) if selection['action'] == 'rerun-period' else [selection['before_period'], selection['after_period']] in saved.get('selected_pairs', [])
                button.setChecked(checked)
                list_layout.addWidget(button)
        self.buttons.blockSignals(False)
        self._selected()

    def _set_group(self, group, checked):
        self.buttons.blockSignals(True)
        for button in group:button.setChecked(checked)
        self.buttons.blockSignals(False)
        self._selected()

    def _selected(self, *_):
        chosen = [b.selection for b in self.buttons.buttons() if b.isChecked()]
        grid = self.area.currentText()
        self._selections[grid] = dict(grid=grid,
            selected_periods=[r['period'] for r in chosen if r['action'] == 'rerun-period'],
            selected_pairs=[[r['before_period'], r['after_period']] for r in chosen if r['action'] == 'rerun-change'])
        areas = [row for row in self._selections.values() if row['selected_periods'] or row['selected_pairs']]
        self.selection = self.scope = None
        self.save_button.setEnabled(False)
        self.impact_scroll.setVisible(bool(areas))
        if not areas:
            self.impact.setText('请选择需要重跑的期次或变化对')
            return
        self.selection = (dict(action='rerun-selection', **areas[0]) if len(areas) == 1 else
                          dict(action='rerun-selection', selection_areas=areas))
        try:
            self.scope = self.store.local_scope('rerun-selection', self.selection)
            scopes = self.scope.get('areas', [self.scope])
            total = sum(len(s['changes']) for s in scopes)
            lines = [f'已选择 {len(areas)} 个区域，共 {total} 个变化对（切换区域保留勾选）']
            for selected, scope in zip(areas, scopes):
                direct = selected['selected_periods'] + [f'{a} → {b}' for a, b in selected['selected_pairs']]
                lines.append(scope['grid'] + ' / 主动选择：' + '、'.join(direct))
                lines.append('全部受影响变化对：' + '、'.join(p.replace('_to_', ' → ') for p in scope['changes']))
            lines.append(self.review_note(scopes))
            lines.append('连带更新长时序成果及可用精度评价。')
            self.impact.setText('\n'.join(lines))
            self.save_button.setEnabled(True)
        except (OSError, ValueError, KeyError) as exc:
            self.scope = None
            self.impact.setText(str(exc))

    def result_status(self, selection):
        period = selection['action'] == 'rerun-period'
        keys = ('grid', 'period') if period else ('grid', 'before_period', 'after_period')
        entries = self.manifest.get('period_results' if period else 'change_results', [])
        entry = next((row for row in entries if all(str(row.get(k, '')) == selection[k] for k in keys)), {})
        if entry.get('status') in {'failed', 'error'}:
            return '失败'
        product = (entry.get('published') or entry).get('centerlines' if period else 'changes')
        if not product:
            return '未生成'
        path = Path(product)
        if not path.is_absolute():
            path = Path(self.store.manifest()).parent / path
        if not path.is_file():
            return '成果缺失'
        if not period and (entry.get('manual_review') or
                (path.parent / '人工复核' / path.stem / 'current.json').is_file()):
            return '有复核记录'
        return '已有成果'

    def review_note(self, scopes):
        affected = {(s['grid'], p) for s in scopes for p in s.get('changes', [])}
        count = 0
        for entry in self.manifest.get('change_results', []):
            pair = f"{entry.get('before_period')}_to_{entry.get('after_period')}"
            if (entry.get('grid'), pair) not in affected:
                continue
            source = (entry.get('published') or entry).get('changes')
            reviewed = bool(entry.get('manual_review'))
            if source:
                source = Path(source)
                if not source.is_absolute():
                    source = Path(self.store.manifest()).parent / source
                folder = source.parent / '人工复核' / source.stem
                reviewed |= (folder / 'current.json').is_file() or (folder / 'draft.json').is_file()
            count += int(reviewed)
        return f'涉及 {count} 个有复核记录的变化对。历史版本保留；重跑后尝试恢复可匹配判断，其余对象需要重新复核。'
