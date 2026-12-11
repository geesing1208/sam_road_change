"""Read-only preview of archived products. The host owns its GIS layers."""
import base64
import json
from pathlib import Path

from PySide6.QtCore import QProcess
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout)

from .change_review import ImageView


CHANGE_TYPES = {'added': ('新增', '#2fe181'), 'removed': ('灭失', '#ff5757'),
                'widened': ('拓宽', '#ffbd39'), 'narrowed': ('变窄', '#72b6ff'),
                'other': ('其他', '#ddb2ff')}
PERIOD_LAYERS = {'centerlines': ('道路中心线', 'road_centerline'),
                 'surfaces': ('道路面', 'road_surface'), 'width_segments': ('测宽成果', 'road_width')}
PAIR_LAYERS = {'changes': ('正式自动变化成果', 'road_change'),
               'review_candidates': ('待复核变化候选', 'road_change')}


class AutomaticResultsDialog(QDialog):
    def __init__(self, areas, grids, runner, publish_layer, parent=None):
        super().__init__(parent)
        self.setWindowTitle('查看自动成果')
        self.resize(760, 620)
        self.areas, self.grids, self.runner, self.publish_layer = areas, grids, runner, publish_layer
        self.process, self.result, self.items = None, {}, {}
        self.view = ImageView()
        self.area, self.scope, self.layer, self.background = (QComboBox() for _ in range(4))
        form = QFormLayout()
        for text, field in (('区域', self.area), ('期次 / 变化对', self.scope),
                            ('成果图层', self.layer), ('底图', self.background)):
            form.addRow(text, field)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        self.legend = QHBoxLayout()
        self.filters = {}
        for key, (text, color) in CHANGE_TYPES.items():
            mark = QLabel('●')
            mark.setStyleSheet(f'color: {color};')
            control = QCheckBox(text)
            control.setChecked(True)
            control.toggled.connect(self._apply_filters)
            self.legend.addWidget(mark)
            self.legend.addWidget(control)
            self.filters[key] = (control, mark)
        self.legend.addStretch()
        layout.addLayout(self.legend)
        layout.addWidget(self.view, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.send_button = QPushButton('发送图层到主程序')
        self.send_button.setVisible(publish_layer is not None)
        self.send_button.clicked.connect(self._send_layer)
        actions.addWidget(self.send_button)
        actions.addStretch()
        fit = QPushButton('适合窗口')
        fit.clicked.connect(self.view.fit)
        actions.addWidget(fit)
        close = QPushButton('关闭')
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.area.addItems(list(areas))
        self.area.currentIndexChanged.connect(self._select_area)
        self.scope.currentIndexChanged.connect(self._select_scope)
        self.layer.currentIndexChanged.connect(self._request)
        self.background.currentIndexChanged.connect(self._show_background)
        self.finished.connect(self._stop)
        self._select_area()

    def _select_area(self, *_):
        area = self.areas[self.area.currentText()]
        self.scope.blockSignals(True)
        self.scope.clear()
        for period in area['periods']:
            self.scope.addItem(str(period['period']), period)
        for pair in area['changes']:
            self.scope.addItem(f"{pair['before_period']} → {pair['after_period']}", pair)
        self.scope.blockSignals(False)
        self._select_scope()

    def _select_scope(self, *_):
        entry = self.scope.currentData()
        if not entry:
            return
        pair = 'before_period' in entry
        self.layer.blockSignals(True)
        self.layer.clear()
        if not pair:
            self.layer.addItem('原始影像', None)
        for key, (label, _) in (PAIR_LAYERS if pair else PERIOD_LAYERS).items():
            self.layer.addItem(label, key)
        if pair:
            self.layer.addItem('原始影像', None)
        self.layer.blockSignals(False)
        self.background.blockSignals(True)
        self.background.clear()
        if pair:
            self.background.addItem(f"前期影像 · {entry['before_period']}", entry['before_period'])
            self.background.addItem(f"后期影像 · {entry['after_period']}", entry['after_period'])
        else:
            self.background.addItem(str(entry['period']), entry['period'])
        self.background.setEnabled(pair)
        self.background.blockSignals(False)
        self._request()

    def _selection(self):
        entry = self.scope.currentData()
        key = self.layer.currentData()
        return entry, key, (entry.get('layers') or entry.get('files', {})).get(key)

    def _stop(self, *_):
        process, self.process = self.process, None
        if process and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()

    def _request(self, *_):
        self._stop()
        self.result, self.items = {}, {}
        self.view.clear_image()
        entry, key, path = self._selection()
        grid = self.area.currentText()
        area = self.areas[grid]
        self.send_button.setEnabled(bool(path and Path(path).is_file()))
        for control, mark in self.filters.values():
            control.hide()
            mark.hide()
        if key and (not path or not Path(path).is_file()):
            self.status.setText('该归档没有可读取的' + self.layer.currentText() + '图层。')
            if key != 'review_candidates':
                return
            path = None
        if not self.runner.python_path().is_file():
            self.status.setText('缺少数据读取环境，仍可将已归档的矢量图层发送到主程序。')
            return
        frozen = self.grids.get(grid, {})
        images = {}
        for index in range(self.background.count()):
            period = self.background.itemData(index)
            record = next((row for row in area['periods'] if row['period'] == period), {})
            images[period] = record.get('image_list') or frozen.get(period, {}).get('path')
        request = dict(images=images, boundary=area.get('processing_area'), layer=path,
                       classified=key in PAIR_LAYERS)
        self.status.setText('正在读取影像和成果图层…')
        process = QProcess(self)
        self.process = process
        process.setProcessEnvironment(self.runner.environment())
        process.started.connect(lambda: self._write(process, request))
        process.finished.connect(lambda code, *_: self._ready(process, code))
        process.errorOccurred.connect(lambda error: self._process_error(process, error))
        process.start(str(self.runner.python_path()), ['-u', '-m', 'app.automatic_preview'])

    def _write(self, process, request):
        if self.process is process:
            process.write(json.dumps(request, ensure_ascii=False).encode('utf-8'))
            process.closeWriteChannel()

    def _process_error(self, process, error):
        if self.process is process and error == QProcess.ProcessError.FailedToStart:
            self.process = None
            self.status.setText('无法启动成果预览：' + process.errorString())
            process.deleteLater()

    @staticmethod
    def _pixmap(encoded):
        image = QImage.fromData(base64.b64decode(encoded), 'PNG')
        if image.isNull():
            raise ValueError('预览图像解码失败')
        return QPixmap.fromImage(image)

    def _ready(self, process, code):
        process.deleteLater()
        if self.process is not process:
            return
        self.process = None
        if code:
            self.status.setText(bytes(process.readAllStandardError()).decode('utf-8', 'replace').strip()
                                or '成果预览读取失败')
            return
        try:
            self.result = json.loads(bytes(process.readAllStandardOutput()))
            scene = self.view.scene()
            self.base = scene.addPixmap(QPixmap())
            self.items = {kind: scene.addPixmap(self._pixmap(encoded))
                          for kind, encoded in self.result['overlays'].items()}
            for kind, (control, mark) in self.filters.items():
                control.setVisible(kind in self.items or (kind != 'other' and self.layer.currentData() in PAIR_LAYERS))
                mark.setVisible(not control.isHidden())
            self._apply_filters()
            self._show_background()
            self.view.setSceneRect(self.base.boundingRect())
            self.view.fit()
        except (KeyError, ValueError, TypeError) as exc:
            self.status.setText('成果预览读取失败：' + str(exc))

    def _show_background(self, *_):
        if not self.result:
            return
        period = self.background.currentData()
        self.base.setPixmap(self._pixmap(self.result['images'][period]))
        warnings = self.result['warnings'][period]
        _, key, path = self._selection()
        if key and not self.items:
            warnings = [*warnings, '该版本没有候选图层' if key == 'review_candidates' and (not path or not Path(path).is_file())
                        else f'当前范围内没有{self.layer.currentText()}']
        self.status.setText(' · '.join(warnings))

    def _apply_filters(self, *_):
        for kind, item in self.items.items():
            item.setVisible(kind == 'all' or self.filters[kind][0].isChecked())

    def _send_layer(self):
        entry, key, path = self._selection()
        if not self.publish_layer or not path or not Path(path).is_file():
            return
        label, kind = (PAIR_LAYERS | PERIOD_LAYERS)[key]
        meta = {name: entry[name] for name in ('grid', 'period', 'before_period', 'after_period') if name in entry}
        meta.update(product_variant='automatic', layer_role=key)
        if key in PAIR_LAYERS:
            meta.update(classification_field='change_typ')
        self.publish_layer(dict(result_type=kind, path=str(Path(path).resolve()),
                                name=f"{self.area.currentText()} / {self.scope.currentText()} / {label}",
                                metadata=meta))
        self.status.setText('已向主程序发送图层路径。')
