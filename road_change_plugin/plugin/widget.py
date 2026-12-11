"""Compact processing dock; only UI input selection and presentation live here."""
import copy
import time
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QThreadPool, QTimer, QUrl, QSettings
from PySide6.QtGui import QDesktopServices, QPalette
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QSizePolicy,
    QComboBox, QScrollArea, QLabel, QPushButton, QLineEdit,
    QProgressBar, QSplitter,
    QGridLayout, QLayout, QToolButton, QMenu, QGroupBox, QStackedWidget, QFileDialog, QMessageBox, QInputDialog)
from .ui.forms import PathField, Fold, form_layout
from .ui.presentation import inline, primary_button
from .ui.appearance import dock_style
from .ui.home_icons import icon, icon_label
from .ui.home_design import InfoCard, StatusPill, ProjectMetaRow, HomeActions, ProductionActions, ProcessingActions, HomeSurface, TOKENS, home_style, project_menu_style, AdvancedParameters, ProjectNameLabel
from .ui.data_configuration import DataConfiguration
from .ui.desktop import ResponsiveRow, ActionRow
from .ui.project_pages import ProjectCreation, UpdatePage
from .ui.project_location import ProjectLocationDialog
from .ui.project_browser import ROOT, scan_project, resolve, save_configuration, create_project
from .ui.background import BrowseJob
from .ui.light_validation import parameters as check_parameters, changed_paths, names as check_names
from .ui.evaluation_summary import show_evaluation
from .ui.result_summary import MetricSummary
from .ui.run_log import RunLogPanel, failure_summary
from .ui.task_overview import StageOverview, recorded_stage
from .ui.change_review import ChangeReviewDialog
from .project_state import ProjectState, read_json
from .result_parser import formal_results

def label(text, role=None):
    value = QLabel(text)
    if role:
        value.setProperty("role", role)
    value.setWordWrap(True)
    value.setMinimumWidth(0)
    return value


class RoadChangeWidget(QWidget):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self._appearance_host = None
        self.settings = QSettings('SamRoadChange', 'RoadChangePlugin')
        self.model = dict(areas=[], periods=[], truths=[], issues=[])
        self._project_directory = ''
        self.checked = self.busy = self.browsing = False
        self._started_at = None
        self._run_after_check = None
        self._action = 'all'
        self._path_issues = {}
        self._preflight_active = False
        self._preflight_error = False
        self._preflight_revision = None
        self._job = self._task_log_path = self._current = None
        self._log_lines, self._last_error = [], ''
        self._active_record = 'session'
        self._result_keys, self._jobs = set(), {}
        self._project_revision = 0
        self._return_after_check = self._restoring = self._draft_dirty = False
        self._processing_dirty = False
        self._resume_task = self._created_root = None
        self._project_operation = {}
        self._configuration_status = 'unknown'
        self._log_height = 200
        self._evaluation_path = None
        self.result_timer = QTimer(self)
        self.result_timer.setSingleShot(True)
        self.result_timer.timeout.connect(self._refresh_results)
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.setInterval(200)
        self.open_timer.timeout.connect(self.scan)
        self.setObjectName('roadChangeDock')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages)
        self.main_page = HomeSurface()
        self.main_page.setObjectName('roadChangeHome')
        self.main_page.setMaximumWidth(1100)
        self.main_page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pages.addWidget(self.main_page)
        layout = QVBoxLayout(self.main_page)
        layout.setContentsMargins(TOKENS.inset, 0, TOKENS.inset, 8)
        layout.setSpacing(TOKENS.gap)
        self.more_button = self._tool_button('…', lambda: None)
        self.more_button.setToolTip('更多操作')
        self.more_button.setProperty('role', 'toolbarAction')
        menu = self.project_menu = QMenu(self.more_button)
        menu.setObjectName('homeProjectMenu')
        self.restart_action = menu.addAction('重新运行完整流程', self._restart)
        menu.addSeparator()
        self.new_project_action = menu.addAction('新建项目', self._show_creation)
        self.rescan_action = menu.addAction('刷新项目', self.scan)
        self.runtime_action = menu.addAction('运行环境检查', self._runtime)
        self.project_location_action = menu.addAction('查看项目位置', self._show_project_location)
        self.more_button.setMenu(menu)
        app_mark = icon_label('road', 20, '#1672ed')
        app_mark.setProperty('role', 'appIcon')
        title_row = inline(app_mark, label('道路变化检测', 'title'), self.more_button, stretch_first=False)
        title_row.layout().setStretch(1, 1)
        title_row.setProperty('role', 'homeHeader')
        title_row.setMinimumHeight(52)
        title_row.layout().setContentsMargins(0, 0, 0, 0)
        title_row.layout().setSpacing(16)
        self.title_row = title_row
        self.app_mark, self.app_title = app_mark, title_row.layout().itemAt(1).widget()
        layout.addWidget(title_row)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setObjectName('roadChangeBody')
        form = form_layout(body)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(TOKENS.gap)
        self.scroll.setWidget(body)
        self.workspace = QSplitter(Qt.Orientation.Vertical)
        self.workspace.setChildrenCollapsible(False)
        self.workspace.setHandleWidth(4)
        self.business_pane = QWidget()
        self.business_pane.setMinimumHeight(180)
        business_layout = QVBoxLayout(self.business_pane)
        business_layout.setContentsMargins(0, 0, 0, 0)
        business_layout.setSpacing(0)
        business_layout.addWidget(self.scroll, 1)
        self.workspace.addWidget(self.business_pane)
        layout.addWidget(self.workspace, 1)
        project_form = self._section(form, '项目')
        self.project_group = project_form.parentWidget()
        self.project_group.setProperty('projectContext', True)
        self.project_group.heading.hide()
        self.project_group.layout().setSpacing(0)
        self.project_group.setMinimumHeight(76)
        self._data_section(project_form)
        process_form = self._section(form, '任务处理')
        self.processing_group = process_form.parentWidget()
        self.processing_group.layout().setContentsMargins(0, 20, 0, 18)
        self.processing_group.setMinimumHeight(188)
        self.processing_group.layout().setSpacing(10)
        self.processing_group.header.setSpacing(14)
        self.processing_group.header.insertWidget(0, icon_label('layers', 20))
        self._processing_section(process_form)
        self.results_panel = QWidget()
        self.results_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.results_panel.setProperty('role', 'productionPanel')
        result_form = form_layout(self.results_panel)
        result_form.setContentsMargins(0, 16, 0, 16)
        self.results_panel.setMinimumHeight(70)
        form.addRow(self.results_panel)
        self.result_group = Fold('精度评价（可选）')
        self.result_group.setProperty('role', 'evaluationPanel')
        self.result_group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.result_group.layout().setContentsMargins(0, 8, 0, 8)
        self.result_group.toggle.setProperty('noDivider', True)
        self.result_group.toggle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.result_group.layout().removeWidget(self.result_group.toggle)
        evaluation_header = inline(icon_label('target', 20), self.result_group.toggle, stretch_first=False)
        evaluation_header.layout().setStretch(1, 1)
        evaluation_header.layout().setSpacing(14)
        self.result_group.layout().insertWidget(0, evaluation_header)
        self.result_group.toggle.setToolTip('展开或收起精度指标与评价报告')
        self.result_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        form.addRow(self.result_group)
        self._results_section(result_form)
        self._history_section()
        self.workspace.addWidget(self.log_panel)
        self.workspace.setStretchFactor(0, 3)
        self.workspace.setStretchFactor(1, 1)
        self.log_panel.hide()
        self.advanced.toggle.hide()
        self.advanced.hide()
        self.status = label('', 'secondary')
        form.addRow(self.status)
        self.status.hide()
        self._footer(business_layout)
        self.log_toggle = self._button('', self._show_logs)
        self.log_toggle.setIcon(icon('right'))
        self.log_toggle.setAccessibleName('展开运行日志')
        self.log_toggle.setProperty('role', 'logAction')
        self.log_toggle.setCheckable(True)
        self.log_counts = label('0 错误 · 0 警告', 'logText')
        self.log_counts.hide()
        self.log_bar = inline(icon_label('log', 18), label('运行日志', 'logText'), self.log_counts, self.log_toggle, stretch_first=False)
        self.log_bar.layout().setStretch(1, 1)
        self.log_bar.setProperty('role', 'logBar')
        self.log_bar.layout().setContentsMargins(0, 12, 0, 8)
        self.log_bar.setMinimumHeight(48)
        self.log_bar.layout().setSpacing(12)
        layout.addWidget(self.log_bar)
        self.log_panel.countsChanged.connect(self._update_log_counts)
        self.update_page = UpdatePage(self._back_to_main, self._start_update)
        for page in (self.configuration, self.creation, self.update_page):
            self.pages.addWidget(page)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.controller.preflight_ready.connect(self._preflight_ready)
        self.controller.preflight_committed.connect(self._preflight_committed)
        for signal, slot in (('task_started', self._started), ('task_progress', self._progress),
                             ('task_log', self._log), ('task_failed', self._failed),
                             ('task_finished', self._finished), ('result_ready', self._result)):
            getattr(controller, signal).connect(slot)
        for entry in controller.history:
            self._log(entry)
        self._ui_ready = True
        self._update_controls()
        for control in self.findChildren(QWidget):
            if isinstance(control, (QPushButton, QLineEdit, QComboBox, QToolButton)):
                control.setMinimumHeight(max(control.minimumHeight(), 22 if control.property('role') == 'logAction' else 28))
        self._refresh_appearance()

    def _section(self, parent_form, title, expand=False):
        group = InfoCard(title)
        content = group.form
        if expand:
            group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        parent_form.addRow(group)
        return content

    def _reveal(self, fold):
        visible = fold.isHidden()
        fold.setVisible(visible)
        fold.toggle.setChecked(visible)
        if fold is self.advanced:
            self.advanced_button.setProperty('expanded', visible)
            self.advanced_button.parentWidget()._relayout()
        if visible:
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(fold) if fold.isVisible() else None)

    def _footer(self, layout):
        self.footer = QWidget()
        box = QVBoxLayout(self.footer)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(8)
        self.task_line = label("选择项目目录，开始扫描数据")
        self.failure_details = self._button("技术详情", self.log_panel.show_details)
        self.task_fields = QWidget()
        fields = QGridLayout(self.task_fields)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(5)
        fields.setHorizontalSpacing(8)
        fields.setVerticalSpacing(6)
        for row, (title, value) in enumerate((("当前区域", self.area_text), ("当前期次", self.scope_text),
                                             ("当前阶段", self.stage_text), ("已用时间", self.elapsed_text))):
            fields.addWidget(label(title, "secondary"), row // 2, (row % 2) * 2)
            fields.addWidget(value, row // 2, (row % 2) * 2 + 1)
        fields.setColumnMinimumWidth(0, 80)
        fields.setColumnStretch(1, 1)
        fields.setColumnStretch(3, 1)
        box.addWidget(self.task_fields)
        self.running_status = inline(self.progress, self.progress_text)
        box.addWidget(self.running_status)
        box.addWidget(inline(self.task_line, self.failure_details, self.cancel_button, self.run_button))
        layout.addWidget(self.footer)
        for value in (self.state_text, self.progress_note):
            value.setParent(self.footer)
            value.hide()

    def _render_task_state(self):
        if not hasattr(self, 'footer'):
            return
        self.running_status.setVisible(self.busy)
        self.task_fields.setVisible(self.busy)
        self.failure_details.setVisible(bool(self._last_error) and not self.busy and self.log_panel.isHidden())
        if self.busy:
            text = '正在处理'
        elif self._last_error:
            text = failure_summary(self._last_error)
        elif self.state_text.text() == '已完成' and self._started_at is not None:
            text = '用时 ' + self.elapsed_text.text()
        else:
            text = ''
        self.task_line.setText(text)
        self.footer.setVisible(bool(self.model.get('root')) and (self.busy or bool(self._last_error) or not self.run_button.isHidden()))
        self.stages.refresh(self._current, self._project_operation, busy=self.busy,
                            active_stage=self.stage_text.text(), failed=bool(self._last_error),
                            outdated=self._configuration_status == 'changed' or self._draft_dirty or self._processing_dirty)

    def _refresh_appearance(self):
        if getattr(self, "_styling", False):
            return
        self._styling = True
        try:
            host = self.parentWidget()
            if host is not self._appearance_host:
                if self._appearance_host is not None:
                    self._appearance_host.removeEventFilter(self)
                self._appearance_host = host
                if host is not None:
                    host.installEventFilter(self)
            # Hosts can take full visual ownership through a standard Qt property.
            palette = self.parentWidget().palette() if self.parentWidget() else QApplication.palette()
            self.main_page.setProperty('homeDark', palette.color(QPalette.ColorRole.Base).lightness() < 128)
            self.main_page.update()
            self.project_menu.setStyleSheet("" if self.property("hostStyled") else project_menu_style(palette, self.font()))
            self.setStyleSheet("" if self.property("hostStyled") else
                              dock_style(palette, self.font()) + home_style(palette, self.font()))
        finally:
            self._styling = False

    def eventFilter(self, watched, event):
        if watched is self._appearance_host and event.type() in (
                QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self._refresh_appearance()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'stages'):
            QTimer.singleShot(0, self.stages._relayout)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange, QEvent.Type.FontChange) and hasattr(self, "run_button"):
            self._refresh_appearance()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.ParentChange and hasattr(self, 'run_button'):
            self._refresh_appearance()
        if event.type() == QEvent.Type.DynamicPropertyChange and bytes(event.propertyName()) == b"hostStyled" and hasattr(self, "run_button"):
            self._refresh_appearance()
        return result

    def _tool_button(self, text, callback):
        button = QToolButton()
        button.setText(text)
        button.setAutoRaise(True)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.clicked.connect(callback)
        return button

    def _button(self, text, callback):
        button = QPushButton(text)
        button.setMinimumWidth(0)
        button.clicked.connect(callback)
        return button

    def _data_section(self, form):
        self.new_button = self._button('新建项目', self._show_creation)
        primary_button(self.new_button)
        self.open_button = self._button('打开项目', self._open_project)
        self.project_entry = QWidget()
        entry = QVBoxLayout(self.project_entry)
        entry.setContentsMargins(0, 0, 0, 0)
        entry.addWidget(label('尚未打开项目', 'sectionHeading'))
        entry.addWidget(label('创建新项目，或打开已有道路变化检测项目。', 'secondary'))
        actions = QWidget()
        ActionRow(actions, self.new_button, self.open_button)
        entry.addWidget(actions)
        self.recent_projects = QWidget()
        self.recent_layout = QVBoxLayout(self.recent_projects)
        self.recent_layout.setContentsMargins(0, 8, 0, 0)
        entry.addWidget(self.recent_projects)
        self._refresh_recent_projects()
        form.addRow(self.project_entry)
        self.project_details = QWidget()
        fields = form_layout(self.project_details)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(5)
        self.summary = label('', 'secondary')
        self.project_name = ProjectNameLabel()
        self.project_name.setProperty('role', 'sectionHeading')
        self.project_name.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.project_name.setMaximumWidth(220)
        self.project_name.setMinimumWidth(72)
        self.switch_button = self._button('切换项目', self._open_project)
        self.data_state = StatusPill()
        self.configure_button = self._button('配置数据', self._show_configuration)
        self.configure_button.setIcon(icon('data', '#1672ed'))
        self.configure_button.setProperty('role', 'configureAction')
        self.switch_button.setIcon(icon('switch'))
        project_picker = self._tool_button('', self._open_project)
        project_picker.setIcon(icon('down', size=16))
        project_picker.setProperty('role', 'toolbarAction')
        project_picker.setToolTip('切换项目')
        project_picker.setAccessibleName('切换项目')
        project_picker.setFixedWidth(18)
        project_picker.setStyleSheet('padding: 0; border: none; background: transparent;')
        project_divider = QLabel()
        project_divider.setFixedSize(1, 20)
        project_divider.setProperty('role', 'headerDivider')
        folder_mark = icon_label('folder', 20)
        folder_mark.setFixedWidth(38)
        identity = inline(folder_mark, self.project_name, project_picker, project_divider, stretch_first=False)
        identity.layout().setSpacing(14)
        identity.layout().addStretch(1)
        self.project_picker = project_picker
        self.configure_button.setMinimumWidth(110)
        self.switch_button.setMinimumWidth(110)
        actions = HomeActions(self.configure_button, self.switch_button)
        actions.row.setSpacing(16)
        fields.addRow(ProjectMetaRow(identity, actions))
        self.summary.setParent(self.project_details)
        self.summary.hide()
        fields.addRow(self.data_state)
        form.addRow(self.project_details)
        self.check_note = label('')
        form.addRow(self.check_note)
        self.configuration = DataConfiguration(self._edited, self._back_to_main, self._save_and_check,
                                                package_request=self._request_package)
        self.configuration.run_button = QPushButton('保存并开始处理')
        primary_button(self.configuration.run_button)
        self.configuration.run_button.clicked.connect(self._save_check_and_run)
        actions = self.configuration.layout().itemAt(self.configuration.layout().count()-1).widget()
        actions.layout().removeWidget(self.configuration.discard_button)
        actions.layout().removeWidget(self.configuration.save_button)
        actions.layout().addWidget(HomeActions(self.configuration.discard_button, self.configuration.save_button, self.configuration.run_button))
        self.configuration.save_button.setText('重试保存')
        self.configuration.save_button.clicked.disconnect()
        self.configuration.save_button.clicked.connect(self._autosave_configuration)
        self.configuration.save_button.hide()
        self.configuration.discard_button.setText('放弃未保存修改')
        self.configuration.discard_button.hide()
        self.configuration.discard_button.clicked.connect(self._discard_configuration)
        self.creation = ProjectCreation(self._back_to_main, self._create_project)
        self.check_button = self.configuration.save_button
        self.configuration.cancel_package_button.clicked.connect(self._cancel_package)

    def _show_project_location(self):
        ProjectLocationDialog(self.model.get('root', ''), self.output.text(), self).exec()

    def _show_creation(self):
        if self.busy or self.browsing:
            return
        if not self.creation.project_location.text():
            base = Path(self.model["root"]).parent if self.model.get("root") else ROOT.parent
            self.creation.project_location.edit.setText(str(base))
        self.pages.setCurrentWidget(self.creation)

    def _recent_paths(self):
        paths = self.settings.value('recentProjects', [], type=list)
        return [p for p in paths if isinstance(p, str) and p][:5]

    def _refresh_recent_projects(self):
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            item.widget().deleteLater()
        paths = self._recent_paths()
        self.recent_projects.setVisible(bool(paths))
        if paths:
            self.recent_layout.addWidget(label('最近项目', 'secondary'))
        for path in paths:
            button = self._button(Path(path).name, lambda checked=False, path=path: self._open_recent(path))
            button.setToolTip(path)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.recent_layout.addWidget(button)

    def _open_recent(self, path):
        if self.busy or self.browsing or not self._allow_project_switch():
            return
        if not Path(path).is_dir():
            QMessageBox.warning(self, '项目不可用', '项目目录不存在或暂时无法访问，请使用“打开项目”重新选择。')
            return
        self._load_project(path)

    def _open_project(self):
        if self.busy or self.browsing:
            return
        if not self._allow_project_switch():
            return
        directory = QFileDialog.getExistingDirectory(self, '打开项目', self._project_directory)
        if directory:
            self._load_project(directory)

    def _allow_project_switch(self):
        if self.configuration.has_pending_edit:
            self.configuration.draft_status.setText('请完成或取消当前期次编辑；其他配置已自动保存。')
            self._show_configuration()
            return False
        return self._autosave_configuration()

    def _load_project(self, directory):
        self._run_after_check = None
        if self.busy:
            return
        self._project_directory = str(directory)
        self._directory_changed()
        self._back_to_main()

    def _create_project(self):
        if self.busy or self.browsing:
            return
        if not self._allow_project_switch():
            return
        try:
            root = create_project(self.creation.project_location.text(), self.creation.project_name.text(), dict(areas=[], periods=[], truths=[], area_irmad_references={}))
        except (OSError, ValueError, TypeError) as exc:
            self.creation.show_issues([str(exc)])
            return
        self.creation.show_issues([])
        self._load_project(root)
        self._created_root = str(root)
        self.scan()

    def _show_configuration(self):
        self.pages.setCurrentWidget(self.configuration)

    def _back_to_main(self):
        self.pages.setCurrentWidget(self.main_page)
        if self.configuration.has_pending_edit:
            self.check_note.setText('期次编辑或导入尚未应用；草稿已保留，请返回数据配置应用或取消。')
            self.check_note.show()

    def _continue_task(self):
        if self._resume_task and not self.busy and not self.browsing:
            self._run(self._resume_task.get('action', 'all'), resume=True)

    def _primary(self):
        if self.ui_state in {'unconfigured', 'problem'}:
            self._show_configuration()
            if self.check_note.text():
                self.configuration.locate(self.check_note.text())
        elif self.ui_state == 'resume':
            self._continue_task()
        elif self.ui_state == 'completed':
            self._open_output()
        elif self.ui_state in {'ready', 'failed', 'outdated'}:
            self._save_check_and_run(update_existing=self.ui_state == 'outdated')

    def _restart(self):
        self._save_check_and_run()

    def _preflight_ready(self, payload):
        if not self._preflight_active or self._preflight_revision != self._project_revision:
            self.controller.cancel()
            return
        if payload.get('task_id') != self.controller.runner.task_id or self.controller.runner._cancelled:
            return
        self.stage_text.setText('预检通过')
        self.progress_note.setText('预检通过，现有成果尚未清理')
        pending = self.controller._pending_preflight or {}
        store = pending.get('store')
        update = pending.get('data', {}).get('update_existing') and store and store.can_update()
        if (self._current or self._result_keys) and not update:
            answer = QMessageBox.question(self, '重新运行完整流程',
                '预检已通过。继续将清理现有正式成果、相关人工复核版本以及部分任务和发布历史；处理失败也不能自动撤销。\n请先备份需要保留的成果和复核记录。是否继续？',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.controller.cancel()
                return
        if self._preflight_revision != self._project_revision:
            self.controller.cancel()
            return
        self.controller.continue_preflight(payload['task_id'])

    def _preflight_committed(self, payload):
        if payload.get('task_id') != self.controller.runner.task_id:
            return
        self.checked = True
        self._preflight_active = False
        self.model = scan_project(self.model['root'])
        self.configuration.load(self.model)
        self.configuration.draft_status.setText('已保存；本次预检通过')
        self._refresh_results()

    def _show_update(self):
        if self.update_button.isEnabled():
            self.update_page.load(ProjectState(self.model['root'], self.output.text()))
            self.pages.setCurrentWidget(self.update_page)

    def _start_update(self):
        if self.update_page.selection and not self.busy and not self.browsing:
            scope = self.update_page.scope or {}
            scopes = scope.get('areas', [scope])
            confirmation = (f"区域：{'、'.join(s.get('grid', '') for s in scopes)}\n"
                            f"重新处理 {sum(len(s.get('periods', [])) for s in scopes)} 个道路期次，"
                            f"更新 {sum(len(s.get('changes', [])) for s in scopes)} 个变化对、长时序及可用的精度评价。\n\n"
                            + self.update_page.configuration_note.text() + '\n\n' +
                            self.update_page.review_note(scopes) + '\n\n' +
                            '完整范围已列于当前页面。对应正式成果将被替换，是否开始？')
            if scope.get('temporal_only'):
                confirmation = (f"区域：{scope.get('grid', '')}\n复用已有道路和变化成果，"
                                '重建长时序并完成必要的评价与发布。\n' + self.update_page.configuration_note.text() + '\n是否开始？')
            if QMessageBox.question(self, '确认局部重跑', confirmation,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            selection = dict(self.update_page.selection)
            self._run(selection.pop('action'), selection=selection)

    def _processing_section(self, form):
        self.run_button = self._button('配置数据', self._primary)
        primary_button(self.run_button)
        self.state_text, self.area_text, self.scope_text = label(''), label('—'), label('—')
        self.stage_text, self.elapsed_text = label('—'), label('00:00:00')
        self.processing_hint = label('')
        self.process_badge = StatusPill()
        form.parentWidget().header.addWidget(self.process_badge)
        form.addRow(self.processing_hint)
        self.stages = StageOverview()
        form.addRow(self.stages)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setAccessibleName('总体进度')
        self.progress.setTextVisible(False)
        self.progress_text = label('0%', 'secondary')
        self.progress.valueChanged.connect(self._display_progress)
        self.progress_note = label('', 'secondary')
        self.cancel_button = self._button('取消', self.controller.cancel)
        self.advanced = Fold('高级设置')
        self.advanced.setObjectName('homeAdvancedSettings')
        self.advanced.setMaximumWidth(640)
        self.advanced.form.setVerticalSpacing(12)
        self.output = PathField(directory=True)
        self.output.edit.textChanged.connect(self._invalidate_check)
        self.output.edit.editingFinished.connect(self._validate_parameters)
        self.advanced.form.addRow(label('参数或成果目录改变后，需要重新处理才能更新成果。', 'secondary'))
        self.advanced.form.addRow(ResponsiveRow('成果目录', self.output))
        self.advanced_button = self._button('高级设置', lambda: self._reveal(self.advanced))
        self.advanced_button.setProperty('role', 'quiet')
        self.update_button = self._button('局部重跑', self._show_update)
        self.update_button.setObjectName('homeRerun')
        self.update_button.setMinimumWidth(110)
        self.update_button.setIcon(icon('rerun'))
        self.advanced_button.setObjectName('homeAdvanced')
        self.advanced_button.setIcon(icon('settings'))
        self.advanced_button.setText('高级设置  ›')
        actions = ProcessingActions(self.update_button, self.advanced_button)
        form.addRow(actions)
        form.addRow(self.advanced)
        self.parameters = {}
        parameter_entries = []
        for key, title, value in (('pixel-size', '像元大小（0 自动）', '0.0'), ('absolute', '宽度变化阈值', '2.0'),
                                  ('ratio', '宽度变化比例', '0.2'), ('tolerance', '匹配容差', '3.0')):
            field = QLineEdit(value)
            self.parameters[key] = field
            field.textChanged.connect(self._invalidate_check)
            field.editingFinished.connect(self._validate_parameters)
            parameter_entries.append((title, field))
        self.parameter_grid = AdvancedParameters(parameter_entries)
        self.advanced.form.addRow(self.parameter_grid)

    def _results_section(self, form):
        self.result_summary = label('尚无当前成果', 'secondary')
        self.metric_cards = MetricSummary()
        self.evaluation_note = label('未评价', 'secondary')
        self.configuration_note = label('', 'secondary')
        self.locate_button = self._button('打开成果目录', self._open_output)
        self.review_button = self._button('人工复核变化', self._show_review)
        primary_button(self.review_button)
        self.report_button = self._button('查看评价报告', self._show_evaluation)
        self.automatic_results_button = self._button('查看自动成果', self._show_automatic_results)
        self.evaluate_automatic_button = self._button('评价原始自动成果', self._evaluate_automatic)
        self.automatic_evaluation_button = self._button('查看原始自动成果评价', self._show_automatic_evaluation)
        # Production actions and freshness warnings must remain visible even
        # when optional accuracy evaluation is collapsed.
        self.result_summary.setParent(self.results_panel)
        self.result_summary.hide()
        form.addRow(self.configuration_note)
        chart_mark = icon_label('chart', 20)
        chart_mark.setFixedWidth(38)
        self.review_button.setMinimumWidth(160)
        self.locate_button.setObjectName('homeDirectory')
        self.locate_button.setMinimumWidth(164)
        self.locate_button.setMinimumHeight(38)
        self.result_actions = ProductionActions(chart_mark, self.review_button, self.locate_button)
        self.result_actions.row.setSpacing(12)
        self.locate_button.setIcon(icon('folder'))
        form.addRow(self.result_actions)
        form.addRow(self.automatic_results_button)
        self.entity_export_button = self._button('导出道路实体数据库及案例', self._export_road_entities)
        form.addRow(self.entity_export_button)
        evaluation_form = self.result_group.form
        evaluation_form.addRow(self.metric_cards.status)
        evaluation_form.addRow(self.metric_cards)
        evaluation_form.addRow(self.evaluation_note)
        evaluation_form.addRow(self.report_button)
        evaluation_form.addRow(self.evaluate_automatic_button)
        evaluation_form.addRow(self.automatic_evaluation_button)
        self._reset_results()

    def _export_road_entities(self):
        if self.busy or self.browsing or not self._current:
            return
        identity, accepted = QInputDialog.getText(self, '道路案例',
            '输入区域/道路实体标识，留空自动选择存在期次最多的实体')
        if not accepted:
            return
        grid, road_id = '', ''
        if identity.strip():
            parts = identity.strip().split('/', 1)
            if len(parts) != 2 or not all(p.strip() for p in parts):
                self._show_problems(['请输入区域/道路实体标识，例如 1/RD00002086'])
                return
            grid, road_id = [p.strip() for p in parts]
        output = QFileDialog.getExistingDirectory(self, '选择数据库及案例导出目录')
        if not output:
            return
        self._background(self.controller.export_road_entities,
            (self._current['path'], output, grid, road_id),
            lambda result: QMessageBox.information(self, '导出完成',
                f"道路实体 {result['grid']}/{result['road_id']}\n数据库 {result['database']}\n案例 {result['case']}"))

    def _show_review(self):
        if not self.review_button.isEnabled():
            return
        store = ProjectState(self.model['root'], self.output.text())
        dialog = ChangeReviewDialog(self.controller.review, store, self)
        try:
            QTimer.singleShot(0, dialog.start)
            dialog.exec()
        finally:
            dialog.dispose()
            dialog.deleteLater()
            self._refresh_results()

    def _show_logs(self):
        visible = self.log_panel.isHidden()
        if not visible:
            self._log_height = self.workspace.sizes()[1]
        self.log_panel.setVisible(visible)
        self.log_toggle.setChecked(visible)
        self.log_toggle.setIcon(icon('down' if visible else 'right'))
        self.log_toggle.setAccessibleName('收起运行日志' if visible else '展开运行日志')
        if visible:
            height = max(100, min(self._log_height, self.workspace.height() // 2))
            self.workspace.setSizes([max(180, self.workspace.height() - height), height])
            self.log_panel.focus_issue()
        self._render_task_state()

    def _update_log_counts(self, errors, warnings):
        self.log_counts.setText(f'{errors} 错误 · {warnings} 警告')
        self.log_counts.setVisible(bool(errors or warnings))
        status = 'error' if errors else 'warning' if warnings else 'neutral'
        if self.log_counts.property('status') != status:
            self.log_counts.setProperty('status', status)
            self.log_counts.style().unpolish(self.log_counts)
            self.log_counts.style().polish(self.log_counts)
        self.log_counts.setToolTip('任务状态与日志提示分别显示；展开后优先定位错误或警告，可查看具体影响。' if errors or warnings else '')

    def _history_section(self):
        self.log_panel = RunLogPanel(self._open_logs)
        self.log_panel.setObjectName('homeLogPanel')

    def _show_evaluation(self):
        if self._evaluation_path:
            show_evaluation(self, self._current, self._evaluation_path)

    def _show_automatic_results(self):
        from .ui.automatic_results import AutomaticResultsDialog
        if not self._automatic_areas:
            return
        grids = self._current['data'].get('input_spec', {}).get('grids', {})
        publish = None if self.property('standalonePreview') else self.controller.show_automatic_layer
        dialog = AutomaticResultsDialog(self._automatic_areas, grids, self.controller.runner, publish, self)
        dialog.exec()
        dialog.deleteLater()

    def _evaluate_automatic(self):
        if self.evaluate_automatic_button.isEnabled():
            self._run('evaluate-all-existing', selection={'truths': self._matching_automatic_truths()})

    def _matching_automatic_truths(self):
        return [row for row in self.model['truths']
                if tuple(row[:3]) in self._automatic_pairs and row[3] and Path(row[3]).is_file()]

    def _show_automatic_evaluation(self):
        if self._automatic_evaluation_path:
            show_evaluation(self, self._current, self._automatic_evaluation_path, original_automatic=True)

    def _directory_changed(self):
        self._created_root = None
        self._project_revision += 1
        self.checked = False
        self._path_issues = {}
        self._draft_dirty = False
        self._processing_dirty = False
        self._return_after_check = False
        if not self.busy and hasattr(self, "run_button"):
            self.model = {"areas": [], "periods": [], "truths": [], "issues": []}
            self._resume_task = None
            self._project_operation = {}
            self.state_text.setText("待就绪")
            self.stage_text.setText('—')
            self._reset_results()
            self._set_current(None)
            self._log_lines.clear()
            self._last_error = ""
            self._task_log_path = None
            self.advanced.hide()
            self.advanced.toggle.setChecked(False)
            self.advanced_button.setProperty('expanded', False)
            self.advanced_button.parentWidget()._relayout()
            self.log_panel.hide()
            self.log_toggle.setChecked(False)
            self.log_toggle.setText('')
            self.log_toggle.setIcon(icon('right'))
            self.status.hide()
            self._show_record()
            self.configuration.load(self.model)
            self._refresh_recent_projects()
            self._show_problems([])
            self._update_controls()
            self.open_timer.start()

    def _invalidate_check(self, *, processing=True):
        if self._restoring:
            return
        self._project_revision += 1
        self.checked = False
        self._preflight_error = False
        if processing:
            self._processing_dirty = True
            self.configuration.draft_status.setText('正在保存处理参数；开始处理时执行预检。局部重跑沿用原任务设置。')
        if hasattr(self, "status"):
            self._update_controls()
        if processing:
            self._autosave_configuration()

    def _discard_configuration(self):
        self._run_after_check = None
        if self.busy or self.browsing:
            return
        self._restoring = True
        self._saved_change_summary = ''
        self.configuration.load(self.model)
        self.output.edit.setText(self.model['output'])
        saved = self.model.get('config', {}).get('plugin_processing_parameters', {})
        for key, field in self.parameters.items():
            field.setText(str(saved.get(key, {'pixel-size': '0.0', 'absolute': '2.0', 'ratio': '0.2', 'tolerance': '3.0'}[key])))
        self._restoring = False
        self._draft_dirty = self._processing_dirty = False
        self.configuration.draft_status.setText('已恢复已保存配置，现有成果未改变。')
        self.check_data()

    def _edited(self, *args):
        if self._restoring:
            return
        self._draft_dirty = True
        self._return_after_check = False
        self._invalidate_check(processing=False)
        self._autosave_configuration()

    def _autosave_configuration(self):
        if self._restoring or not self.model.get('root') or not (self._draft_dirty or self._processing_dirty):
            return True
        if self.busy or self.browsing:
            return False
        from .ui.configuration_impact import describe_changes
        impact = describe_changes(self.model, self.configuration.inputs())
        previous = copy.deepcopy(self.model)
        self._apply_corrections()
        try:
            ProjectState(self.model['root'], self.output.text()).remember_configuration(include_files=False)
            saved = save_configuration(self.model, {key: field.text() for key, field in self.parameters.items()})
        except (OSError, ValueError, TypeError) as exc:
            self.model = previous
            self._draft_dirty = True
            self.configuration.draft_status.setText('自动保存失败，修改仍保留在页面：' + str(exc))
            self._show_problems(['自动保存失败：' + str(exc)])
            self.configuration.save_button.show()
            self.configuration.discard_button.show()
            return False
        self._path_issues = changed_paths(previous, self.model, self._path_issues)
        if self._result_keys and (self._processing_dirty or any(previous.get(k) != self.model.get(k) for k in ('areas','periods','truths','area_irmad_references','period_order'))):
            self._configuration_status = 'changed'
            self.configuration_note.setText('数据配置已修改，当前成果尚未更新。局部重跑仍采用上次任务设置。')
        self.model['config'] = saved
        # Saved lists are immutable inputs; keep the active editor and focus intact.
        self.configuration._model['config'] = copy.deepcopy(saved)
        self._draft_dirty = self._processing_dirty = False
        self.configuration.save_button.hide()
        self.configuration.discard_button.hide()
        self.configuration.draft_status.setText('已保存；尚未进行运行前预检。\n' + impact)
        self._validate_parameters()
        self._update_controls()
        return True

    def closeEvent(self, event):
        if self._preflight_active:
            self.controller.cancel()
        if self.configuration.has_pending_edit or not self._autosave_configuration():
            self._show_configuration()
            self.configuration.draft_status.setText('尚有未完成编辑或保存失败的修改，请处理后关闭。')
            event.ignore()
            return
        super().closeEvent(event)

    def _request_package(self, request, callback):
        from threading import Event
        self._package_cancel = Event()
        self._background(self.controller.input_package, (request, self._package_cancel), callback)

    def _cancel_package(self):
        if getattr(self, '_package_cancel', None) is not None:
            self._package_cancel.set()

    def _background(self, function, args, callback):
        self.browsing = True
        job = BrowseJob(function, *args)
        self._job = job
        self._jobs[id(job)] = job
        revision = self._project_revision
        self._update_controls()
        def complete(value=None, error=None):
            self._jobs.pop(id(job), None)
            if self._job is not job:
                return
            self.browsing = False
            self._package_cancel = None
            if revision == self._project_revision:
                if error is None:
                    callback(value)
                else:
                    self._return_after_check = False
                    self._run_after_check = None
                    self._show_problems([error])
            self._update_controls()
        job.signals.completed.connect(lambda value: complete(value=value))
        job.signals.failed.connect(lambda message: complete(error=message))
        QThreadPool.globalInstance().start(job)

    def scan(self):
        if self.busy or self.browsing:
            return
        self.open_timer.stop()
        if self.busy or self.browsing:
            return
        if self._draft_dirty or self._processing_dirty or self.configuration.has_pending_edit:
            self._show_configuration()
            self.configuration.draft_status.setText('草稿已保留。请先保存并检查，或点击放弃修改后再刷新。')
            return
        if not self._project_directory:
            self._show_problems([])
            return
        self._project_revision += 1
        self.checked = False
        self._return_after_check = False
        self.check_note.setText('正在打开项目并检查已有成果…')
        self._background(self._scan_project, (self._project_directory,), self._scanned)

    def _scan_project(self, directory):
        self.controller.prepare_project_paths(directory)
        return scan_project(directory)

    def _scanned(self, model):
        self.open_timer.stop()
        self._restoring = True
        self.model = model
        paths = [model['root']] + [p for p in self._recent_paths() if Path(p) != Path(model['root'])]
        self.settings.setValue('recentProjects', paths[:5])
        self.output.edit.setText(model["output"])
        saved = model.get("config", {}).get("plugin_processing_parameters", {})
        for key, field in self.parameters.items():
            field.setText(str(saved.get(key, {"pixel-size": "0.0", "absolute": "2.0", "ratio": "0.2", "tolerance": "3.0"}[key])))
        self.configuration.load(model)
        self._draft_dirty = False
        self._processing_dirty = False
        self._set_current(model.get("current"))
        log = Path(model['root']) / '_logs/plugin_ui/current.log'
        self._task_log_path = None
        try:
            from .log_memory import tail_lines
            self._log_lines = tail_lines(log)
        except OSError:
            self._log_lines = []
        self._refresh_results()
        self._show_record()
        self._restoring = False
        if self._created_root == model["root"]:
            self._show_configuration()
            self._created_root = None
        self.check_data()

    def _apply_corrections(self):
        self.model.update(self.configuration.inputs(), issues=[], output=self.output.text())
        for key in ('areas', 'periods', 'truths'):
            for row in self.model[key]:
                if row[-1]:
                    row[-1] = '\n'.join(str(resolve(value, Path(self.model.get('root', ROOT))))
                                          for value in row[-1].splitlines() if value.strip())
        self.checked = False

    def _save_check_and_run(self, *, update_existing=False):
        if self.busy or self.browsing or not self.model.get('root') or self.configuration.has_pending_edit:
            return
        if not self._save_and_check():
            return
        try:
            issues = check_names(self.model) + check_parameters({k:f.text() for k,f in self.parameters.items()})
            issues += list(self._path_issues.values())
        except (OSError, ValueError, UnicodeError) as exc:
            issues = [str(exc)]
        if issues:
            self._show_problems(issues)
            return
        self._run('all', selection={'update_existing': True} if update_existing else None)

    def _save_and_check(self, *, return_to_main=True):
        if self.busy or self.browsing or not self.model.get('root') or self.configuration.has_pending_edit:
            return False
        # Persist even a discovered legacy project, without loading any GIS runtime.
        self._draft_dirty = True
        if not self._autosave_configuration():
            return False
        self.model = scan_project(self.model['root'])
        self.configuration.load(self.model)
        self.configuration.draft_status.setText('已保存；开始处理时执行预检')
        issues = self._validate_parameters()
        self._refresh_results()
        if issues:
            self._show_configuration()
            self.configuration.locate(issues[0])
        elif return_to_main and self.model['areas']:
            self._back_to_main()
        return not issues

    def _validate_parameters(self):
        issues = check_parameters({k:f.text() for k,f in self.parameters.items()})
        if not self.output.text().strip():
            issues.append('成果目录不能为空')
        issues = list(self._path_issues.values()) + check_names(self.model) + list(self.model.get('issues', [])) + issues
        self._show_problems(issues)
        return issues

    def _show_problems(self, issues):
        self.check_note.setText(issues[0] if issues else "")
        self.check_note.setVisible(bool(issues))
        self.configuration.show_issues(issues)
        self._update_controls()

    def check_data(self):
        """Open/refresh only: names and referenced paths, no spatial/model preflight."""
        if self.busy or not self.model.get('root'):
            return
        self.checked = False
        self._preflight_error = False
        try:
            self._path_issues = changed_paths(None, self.model)
        except (OSError, ValueError, UnicodeError) as exc:
            self._path_issues = {('read',): str(exc)}
        self._validate_parameters()
        self.configuration.draft_status.setText('已保存；尚未进行运行前预检')

    def _set_current(self, current):
        self._current = current

    def _data(self):
        automatic = self.model.get('config', {}).get('automatic_reference_selections', {})
        references = {a: p for a, p in self.model.get('area_irmad_references', {}).items()
                      if automatic.get(a, {}).get('period') != p}
        return dict(project_root=self.model.get('root', ''),
                    area_irmad_references=references,
                    period_order=self.model.get('period_order', 'name'),
                    areas=self.model['areas'], periods=self.model['periods'], truths=self.model['truths'],
                    output=self.output.text(), profile='fast',
                    evaluate=any(Path(row[-1]).is_file() for row in self.model['truths']),
                    truth_type_field='', resume=False, manifest=self._current['path'] if self._current else '',
                    grid='', period='', before_period='', after_period='', device='auto',
                    **{key: field.text() for key, field in self.parameters.items()})

    def _update_controls(self, *args):
        if not getattr(self, '_ui_ready', False):
            return
        available = not self.busy and not self.browsing
        opened = bool(self.model.get('root'))
        self.project_entry.setVisible(not opened)
        self.project_details.setVisible(opened)
        self.project_group.setTitle('项目' if opened else '')
        for section in (self.processing_group, self.results_panel, self.result_group, self.footer, self.more_button, self.log_bar):
            section.setVisible(opened)
        self.new_button.setEnabled(available)
        self.new_project_action.setEnabled(available)
        self.open_button.setEnabled(available)
        self.switch_button.setEnabled(available)
        self.project_picker.setEnabled(available)
        self.creation.body.setEnabled(available)
        self.creation.save_button.setEnabled(available)
        self.configuration.body.setEnabled(available)
        self.configuration.discard_button.setEnabled(available and opened)
        package_busy = self.browsing and getattr(self, '_package_cancel', None) is not None
        self.configuration.cancel_package_button.setVisible(package_busy)
        self.configuration.back_button.setEnabled(not package_busy)
        self.check_button.setEnabled(available and opened and not self.configuration.has_pending_edit)
        self.configure_button.setEnabled(available and opened)
        self.advanced.setEnabled(available)
        self.output.setEnabled(available)
        self.rescan_action.setEnabled(available and opened)
        self.restart_action.setEnabled(available and opened)
        compatible = bool(self._current) and self._current['data'].get('execution_profile') == 'fast'
        self.update_button.setVisible(bool(self._current))
        self.update_button.setEnabled(available and compatible)
        self.review_button.setEnabled(available and not self._resume_task and
                                      any(p['result_type'] == 'road_change' for p in self._result_payloads))
        self.automatic_results_button.setEnabled(bool(self._automatic_areas))
        self.automatic_results_button.setVisible(bool(self._automatic_areas))
        self.evaluate_automatic_button.setEnabled(
            available and not self._resume_task and bool(self._matching_automatic_truths()))
        self.automatic_evaluation_button.setEnabled(bool(self._automatic_evaluation_path))
        self.automatic_evaluation_button.setVisible(bool(self._automatic_evaluation_path))
        self.update_page.body.setEnabled(available)
        self.update_page.save_button.setEnabled(self.update_button.isEnabled() and bool(self.update_page.scope))
        self.cancel_button.setVisible(self.busy)
        self.cancel_button.setEnabled(self.busy)
        if opened:
            project_name = self.model.get('config', {}).get('project_name') or Path(self.model['root']).name
            self.project_name.setText(project_name)
            self.project_name.setToolTip(project_name + '\n' + self.model['root'])
            self.summary.setText(f"{len(self.model['areas'])} 个区域 · {len(self.model['periods'])} 个期次")
        if not opened:
            state, title, description = 'closed', '', ''
        elif self.busy:
            state, title, description = 'running', '', '道路变化检测正在处理'
        elif self.browsing:
            state, title, description = 'checking', '正在检查', '正在读取项目并检查数据'

        elif self._resume_task:
            local = self._resume_task.get('action', 'all') != 'all'
            state, title = 'resume', '继续重跑' if local else '继续处理'
            description = '上次重跑尚未完成' if local else '上次处理尚未完成'
            if local:
                scope = self._resume_task.get('scope') or {}
                scopes = scope.get('areas', [scope])
                description += '，继续完成上次选定范围\n' + '\n'.join(
                    s.get('grid', '') + ' / ' + '、'.join(s.get('periods', []) + s.get('changes', [])).replace('_to_', ' → ')
                    for s in scopes)
            description += '\n也可选择“局部重跑”重新指定处理范围'
        elif not self.model['areas']:
            state, title, description = 'unconfigured', '配置数据', '项目尚未配置数据'
        elif self.check_note.text():
            state, title, description = 'problem', '修正数据', '请修正提示的配置问题'
        elif self._last_error:
            state, title, description = 'failed', '重试处理', '上次处理未完成'
        elif self._result_keys and self._project_operation.get('status') == 'completed':
            state, title, description = 'completed', '', ''
            if self._configuration_status == 'changed':
                state, title = 'outdated', '更新成果'
        else:
            state, title, description = 'ready', '开始处理', '开始处理时执行预检'
        self.ui_state = state
        self.run_button.setText(title)
        self.run_button.setVisible(opened and not self.busy and state != 'completed')
        self.run_button.setEnabled(available and opened)
        self.processing_hint.setText(description)
        self.processing_hint.setVisible(bool(description))
        self.process_badge.setText({'running': '进行中', 'completed': '已完成', 'resume': '失败，可继续' if self._last_error else '未完成', 'failed': '失败',
            'ready': '可开始', 'checking': '检查中', 'problem': '待修正', 'unconfigured': '待配置', 'outdated': '待更新'}.get(state, ''))
        self.process_badge.setVisible(state != 'completed')
        self.data_state.setText('尚未配置' if not self.model['areas'] else '预检中' if self._preflight_active else '读取中' if self.browsing else '配置有错误' if self.check_note.text() else '预检失败' if self._preflight_error else '预检通过' if self.checked else '已保存 · 尚未预检')
        self.data_state.setVisible(self.browsing or self._preflight_active or not self.checked)
        self.project_name.setToolTip(self.project_name.toolTip() + '\n' + self.summary.text())
        for badge, status in ((self.data_state, 'running' if self.browsing else 'success' if self.checked else 'warning' if self.check_note.text() else 'neutral'),
                              (self.process_badge, 'success' if state == 'completed' else 'error' if state == 'failed' or (state == 'resume' and self._last_error) else 'warning' if state == 'outdated' else 'running' if self.busy else 'neutral')):
            if badge.property('status') != status:
                badge.setProperty('status', status)
                badge.style().unpolish(badge)
                badge.style().polish(badge)
        self.check_note.setVisible(bool(self.check_note.text()))
        if self._result_keys and (self._draft_dirty or self._processing_dirty):
            self.configuration_note.setText('配置已修改，当前成果尚未更新。')
        self.configuration_note.setVisible(bool(self.configuration_note.text()) and
            (self._configuration_status == 'changed' or self._draft_dirty or self._processing_dirty))
        self.locate_button.setToolTip(self.result_summary.text() + '\n' + self.configuration_note.text())
        self.evaluation_note.setVisible(bool(self.evaluation_note.text()))
        self._render_task_state()

    def _run(self, action, resume=False, selection=None):
        if self.configuration.has_pending_edit:
            self._show_configuration()
            self.configuration.draft_status.setText('请先应用或取消期次编辑／导入，再开始运行。')
            return
        if self.busy or self.browsing:
            return
        self._action = action
        self._preflight_active = action == 'all' and not resume
        if self._preflight_active:
            self._preflight_error = False
        self._preflight_revision = self._project_revision
        self.busy = True
        self.state_text.setText('正在启动')
        self.stage_text.setText('准备输入')
        self._last_error = ''
        self.log_panel.set_error('')
        self._back_to_main()
        self._update_controls()
        data = self._data()
        data.update(selection or {})
        data['resume'] = resume
        if action == 'all' and not resume:
            try:
                ProjectState(self.model['root'], self.output.text()).remember_configuration(include_files=False)
                save_configuration(self.model, {key: field.text() for key, field in self.parameters.items()})
            except (OSError, ValueError) as exc:
                self._failed({'message': str(exc), 'detail': '配置保存失败'})
                return
        self.controller.run(action, data)

    def _runtime(self):
        self.status.setText(self.controller.runtime_message())
        self.status.show()
        self.scroll.ensureWidgetVisible(self.status)

    def _started(self, payload):
        self.busy = True
        self._log_lines = [f"[{e.get('level', 'INFO')}] {e.get('message', '')}" for e in self.controller.history]
        self._last_error = ""
        self._show_record()
        self._refresh_results()
        self._started_at = time.monotonic()
        self._active_record = payload["task_id"]
        self._task_log_path = None
        root = self.model.get("root")
        if root:
            folder = Path(root) / "_logs/plugin_ui"
            try:
                folder.mkdir(parents=True, exist_ok=True)
                self._task_log_path = folder / "current.log"
                self._task_log_path.write_text("\n".join(self._log_lines) + ("\n" if self._log_lines else ""), encoding="utf-8")
            except OSError:
                self.status.setText("日志目录不可写，日志仅保留在本次会话")
        self.state_text.setText("运行中")
        self.area_text.setText("—")
        self.scope_text.setText("—")
        self.stage_text.setText("准备输入")
        self.progress.setRange(0, 0)
        self.progress_note.setText("等待后端总体进度")
        self._display_progress()
        self.timer.start()
        self._log({"task_id": self._active_record, "message": "任务开始", "level": "INFO"})
        self._update_controls()

    def _display_progress(self, *args):
        self.progress_text.setText("—" if self.progress.maximum() == 0 else f"{max(0, self.progress.value()) / 10:.0f}%")

    def _tick(self):
        self._display_progress()
        seconds = int(time.monotonic() - self._started_at) if self._started_at is not None else 0
        self.elapsed_text.setText(f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}")

        self._render_task_state()

    def _progress(self, payload):
        event = payload.get("event", {})
        if self._preflight_active:
            self.progress_note.setText(payload.get('message') or payload.get('stage') or '运行前预检')
        if event.get('kind')=='warning' and event.get('status')=='completed_with_warnings':
            self.progress_note.setText(event.get('message','测宽完成，部分道路使用估计宽度'))
            self.log_panel.set_error(event.get('message','')+'\n'+event.get('details',''))
            return
        self.stage_text.setText(payload.get("stage") or "处理中")
        area = event.get("grid") or event.get("area_id")
        if area:
            self.area_text.setText(str(area))
        if event.get("before_period") and event.get("after_period"):
            self.scope_text.setText(f"{event['before_period']} → {event['after_period']}")
        elif event.get("period"):
            self.scope_text.setText(str(event["period"]))
        # Only the explicit aggregate backend progress drives the overall bar.
        # Stage-local fractions must never jump the whole task to 100%.
        if event.get("kind") == "pipeline" and "progress" in event:
            try:
                value = max(0, min(1000, round(float(event["progress"]) * 1000)))
                self.progress.setRange(0, 1000)
                self.progress.setValue(value)
                self.progress_note.setText(f"已处理 {event.get('completed', '—')} / {event.get('total', '—')} 个工作单元")
            except (TypeError, ValueError):
                pass
        elif self._action != "all" and event.get("kind") == "pipeline" and event.get("total"):
            self.progress.setRange(0, 1000)
            self.progress.setValue(round(payload.get("progress", 0) * 1000))
            self.progress_note.setText("当前重跑任务进度")
        if event.get("kind") == "pipeline" and event.get("stage") == "长时序道路汇总":
            self.progress.setRange(0, 0)
            self.progress_note.setText("处理单元已完成，正在汇总正式成果")

        self._render_task_state()

    def _log(self, payload):
        text = f"[{payload.get('level', 'INFO')}] {payload.get('message', '')}"
        self._log_lines.append(text)
        del self._log_lines[:-2000]
        self.log_panel.append(payload)
        if self._task_log_path:
            try:
                with self._task_log_path.open("a", encoding="utf-8") as stream:
                    stream.write(text + "\n")
            except OSError:
                self._task_log_path = None

    def _show_record(self, *args):
        payloads = []
        for line in self._log_lines:
            level, separator, message = line.partition('] ')
            payloads.append({'level': level.lstrip('[') if separator else 'INFO', 'message': message if separator else line})
        self.log_panel.reset(payloads)
        self.log_panel.set_error(self._last_error)
        self.stage_text.setText(recorded_stage(payloads))

    def _failed(self, payload):
        was_preflight = self._preflight_active
        self._preflight_error = was_preflight or bool(payload.get('preflight'))
        self._preflight_active = False
        self.checked = False if was_preflight else self.checked
        self.busy = False
        self.timer.stop()
        self.state_text.setText("失败")
        self._failure_reason = failure_summary(payload.get('message', '任务失败'), payload.get('detail', ''))
        self.status.setText(self._failure_reason)
        self.progress.setRange(0, 1000)
        self._log({**payload, "message": self._failure_reason, "level": "ERROR"})
        self._refresh_results()
        self._last_error = payload["message"] + "\n" + payload.get("detail", "")
        self.log_panel.set_error(self._last_error)
        self._update_controls()
        if self.log_panel.isHidden():
            self._show_logs()

    def _finished(self, payload):
        was_preflight = self._preflight_active
        self._preflight_active = False
        self.checked = False if was_preflight else self.checked
        self.busy = False
        self._tick()
        self.timer.stop()
        finished = payload["status"] == "completed"
        self.state_text.setText("已完成" if finished else "已取消")
        self.progress.setRange(0, 1000)
        if finished:
            self.progress.setValue(1000)
        self.progress_note.setText("成果已生成" if finished else "已停止，已完成成果可供续跑")
        self.status.setText("处理完成，当前成果已生成" if finished else "任务已取消")
        if finished and self._action == 'evaluate-all-existing':
            self.progress_note.setText('原始自动成果评价已生成')
            self.status.setText('原始自动成果评价已完成')
        if finished and payload.get('width_warnings'):
            self.progress_note.setText('测宽完成，部分道路使用估计宽度；请查看日志中的质量详情')
            self.status.setText('处理完成，存在测宽警告')
        self._log({**payload, "message": self.state_text.text()})
        self._refresh_results(latest=True)
        if was_preflight:
            self.progress_note.setText('预检已取消，现有成果保持不变')
        self._update_controls()

    def _reset_results(self):
        self._configuration_status = 'unknown'
        self._result_keys.clear()
        self._result_payloads = []
        self.result_summary.setText('尚无当前成果')
        self.metric_cards.refresh()
        self.evaluation_note.setText('未评价')
        self._evaluation_path = None
        self._automatic_areas = {}
        self._automatic_evaluation_path = None
        self._automatic_pairs = set()
        self.report_button.setEnabled(False)
        self.configuration_note.clear()
        self.locate_button.setEnabled(False)
        self.review_button.setEnabled(False)
        self.entity_export_button.setEnabled(False)

    def _refresh_results(self, latest=False):
        self.result_timer.stop()
        root = self.model.get('root')
        if not root:
            return
        try:
            store = ProjectState(root, self.output.text())
            self._project_operation = store.state()
            self._resume_task = self._project_operation if store.resumable() else None
            self._set_current(store.descriptor())
            self._reset_results()
            self._result_payloads = formal_results(store)
            self._result_keys = {(p['result_type'], p['path']) for p in self._result_payloads}
            manifest = (self._current or {}).get('data', {})
            snapshots = manifest.get('automatic_areas', {})
            for grid, path in snapshots.items():
                if Path(path).is_file():
                    self._automatic_areas[grid] = read_json(path)
            if self._automatic_areas:
                self._automatic_pairs = {(c['grid'], c['before_period'], c['after_period'])
                                         for area in self._automatic_areas.values() for c in area['changes']}
                pointer = (Path(manifest['output_root']) / '原始自动成果' / '精度评价'
                           / 'latest_automatic_evaluation.json')
                if pointer.is_file():
                    evaluation = read_json(pointer)
                    path = evaluation.get('aggregate_metrics') if evaluation.get('automatic_areas') == snapshots else None
                    if path and Path(path).is_file():
                        self._automatic_evaluation_path = Path(path)
            periods, changes = set(), set()
            for product in self._result_payloads:
                meta = product.get('metadata', {})
                if product['result_type'] in {'road_centerline', 'road_surface'}:
                    periods.add((meta.get('grid'), meta.get('period')))
                elif product['result_type'] == 'road_change':
                    changes.add((meta.get('grid'), meta.get('before_period'), meta.get('after_period')))
                elif product['result_type'] == 'road_evaluation':
                    path = Path(product['path'])
                    if path.suffix.lower() == '.json' or self._evaluation_path is None:
                        self._evaluation_path = path
            if self._result_keys:
                self.result_summary.setText(f'{len(periods)} 个期次 · {len(changes)} 个变化对')
            if self._evaluation_path:
                if self._evaluation_path.suffix.lower() == '.json':
                    self.metric_cards.refresh(self._evaluation_path)
                self.evaluation_note.clear()
                self.report_button.setEnabled(True)
            elif not self.model['truths']:
                self.evaluation_note.setText('未配置真值数据，未评价。')
            self.locate_button.setEnabled(bool(self._result_keys))
            self.entity_export_button.setEnabled(bool((self._current or {}).get('data', {}).get('temporal_results')))
            freshness = store.configuration_status()
            self._configuration_status = freshness
            self.configuration_note.setText(
                '数据配置已修改，当前成果尚未更新。局部重跑仍针对上次已处理的数据。' if freshness == 'changed'
                else '旧成果缺少配置版本记录，尚不能确认与当前配置一致。' if freshness == 'unknown' and self._result_keys else '')
            self._last_error = store.state().get('last_error', self._last_error)
            self.log_panel.set_error(self._last_error)
        except (OSError, ValueError, TypeError) as exc:
            self._resume_task = None
            self.result_summary.setText(f'项目状态读取失败：{exc}')
        self._update_controls()

    def _result(self, payload):
        # Completion can report many paths in one batch; read the index once.
        self.result_timer.start(0)

    def _open_output(self):
        if not self.model.get('root'):
            return
        folder = Path(self._project_operation.get('output') or self.output.text())
        if not folder.is_dir():
            self.status.setText('成果目录不存在，请刷新并检查项目')
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText(f'无法打开成果目录：{folder}')
        else:
            return
        self.status.show()

    def _open_logs(self):
        root = self.model.get("root")
        if not root:
            self.status.setText("请先选择并扫描项目")
            return
        folder = Path(root) / "_logs"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self.status.setText(f"无法打开日志目录：{folder}")
        except OSError as exc:
            self.status.setText(str(exc))
