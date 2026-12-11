"""Standalone desktop application; no imports from the road-change plugin."""
from pathlib import Path
import argparse
import json
import os
import sys
import traceback

from core import VERSION, METRIC_LABELS, METHOD_NOTES, load_project, run_evaluation, copy_results, display, external_output, read_json, write_json
from project_checks import scan_truth_paths

def cli(args):
    project=load_project(args.project)
    if args.first:
        for i,row in enumerate(project['rows']):row['enabled']=i<args.first
    folder,report=run_evaluation(project,args.output,print)
    print(folder)
    return 0 if report['aggregate']['included'] else 2

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--project');parser.add_argument('--output');parser.add_argument('--evaluate',action='store_true');parser.add_argument('--first',type=int)
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--figures',action='store_true',help='Generate all clean experiment figures')
    args=parser.parse_args()
    if args.figures:
        if not args.project or not args.output:parser.error('--figures requires --project and --output')
        from report_figures import export_figures
        folder,report=export_figures(load_project(args.project),args.output,{},print)
        print(folder)
        return 0 if report['figures'] else 2
    if args.evaluate:
        if not args.project or not args.output:parser.error('--evaluate requires --project and --output')
        return cli(args)
    from PySide6.QtCore import Qt,QThread,Signal,QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
        QPushButton,QFileDialog,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
        QMessageBox,QPlainTextEdit,QSplitter,QDialog,QFormLayout,QDialogButtonBox,QComboBox,QCheckBox,QGroupBox)
    from figure_dialogs import FigureGallery

    class Worker(QThread):
        progress=Signal(str);done=Signal(object);failed=Signal(str)
        def __init__(self,action,project,output,options=None):
            super().__init__();self.action,self.project,self.output=action,project,output;self.options=options
        def run(self):
            try:
                if self.action=='scan':value=scan_truth_paths(self.project,self.progress.emit)
                elif self.action=='figures':
                    from report_figures import export_figures
                    value=export_figures(self.project,self.output,self.options,self.progress.emit)
                elif self.action=='evaluate':value=run_evaluation(self.project,self.output,self.progress.emit)
                else:value=copy_results(self.project,self.output,progress=self.progress.emit)
                self.done.emit(value)
            except Exception as error:self.failed.emit(str(error)+'\n'+traceback.format_exc())

    class PairDialog(QDialog):
        def __init__(self,row,parent):
            super().__init__(parent);self.setWindowTitle('修改真值路径 · '+' / '.join(row['key']));self.resize(840,220)
            layout=QVBoxLayout(self);form=QFormLayout();self.fields={}
            layout.addWidget(QLabel('选择这个变化对的正确真值。原项目和已复核道路保持不变。'))
            self.advanced=QWidget();advanced_form=QFormLayout(self.advanced)
            for key,label in [('truth','真值文件'),('predicted','最终变化成果'),('area','验证区'),('image','参考影像')]:
                box=QWidget();line=QHBoxLayout(box);line.setContentsMargins(0,0,0,0);edit=QLineEdit(row[key]);edit.setToolTip(row[key]);button=QPushButton('选择…')
                line.addWidget(edit,1);line.addWidget(button);self.fields[key]=edit
                button.clicked.connect(lambda checked=False,k=key:self.choose(k));(form if key=='truth' else advanced_form).addRow(label,box)
            self.field=QLineEdit(row['truth_field']);advanced_form.addRow('真值类型字段',self.field)
            self.mapping=QLineEdit(json.dumps(row.get('type_map') or {},ensure_ascii=False));advanced_form.addRow('类型映射（JSON）',self.mapping)
            hint=QLabel('BHBM 默认识别 2=新增、3=宽度变化、4=灭失；其他编码可填 {"added":"编码", "removed":"编码", "width_changed":"编码"}。');hint.setWordWrap(True)
            self.policy=QComboBox();self.policy.addItems(['沿用已保存复核口径','使用原始真值，不排除复核否定对象']);self.policy.setCurrentIndex(0 if row['review_policy']=='reviewed' else 1)
            advanced_form.addRow('评价口径',self.policy);advanced_form.addRow(hint);layout.addLayout(form)
            toggle=QCheckBox('高级设置（通常无需修改）');layout.addWidget(toggle);layout.addWidget(self.advanced);self.advanced.hide();toggle.toggled.connect(self.advanced.setVisible)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(self.validate);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        def choose(self,key):
            filters='影像 (*.tif *.tiff *.img *.vrt *.jp2)' if key=='image' else '矢量 (*.shp *.gpkg *.geojson)'
            path,_=QFileDialog.getOpenFileName(self,'选择文件',self.fields[key].text(),filters)
            if path:self.fields[key].setText(path)
        def validate(self):
            try:
                value=json.loads(self.mapping.text() or '{}')
                if not isinstance(value,dict) or any(k not in ('added','removed','width_changed','widened','narrowed') for k in value):raise ValueError('映射键应为 added / removed / width_changed / widened / narrowed')
                self.result_values={key:edit.text().strip() for key,edit in self.fields.items()}
                self.result_values.update(truth_field=self.field.text().strip(),type_map=value,review_policy='reviewed' if self.policy.currentIndex()==0 else 'original')
                self.accept()
            except Exception as error:QMessageBox.warning(self,'配置有误',str(error))

    class Window(QMainWindow):
        def __init__(self):
            super().__init__();self.project=None;self.worker=None;self.last_folder='';self.last_report=None;self.checks=None;self.action='';self.busy=False
            self.setWindowTitle('道路成果精度评价与报告工具 '+VERSION);self.resize(1120,660)
            central=QWidget();self.setCentralWidget(central);layout=QVBoxLayout(central);layout.setSpacing(10)
            title=QLabel('道路成果精度评价与报告');title.setStyleSheet('font-size:22px;font-weight:600;color:#173f60;');layout.addWidget(title)
            subtitle=QLabel('打开旧项目 → 自动检查真值路径 → 修正异常 → 查看总体精度');subtitle.setStyleSheet('color:#617385');layout.addWidget(subtitle)
            top=QHBoxLayout();self.open=QPushButton('打开项目文件夹');self.root_label=QLineEdit();self.root_label.setReadOnly(True);top.addWidget(self.open);top.addWidget(self.root_label,1);layout.addLayout(top)
            self.scan_status=QLabel('打开项目后自动检查真值是否与对应验证区相交。');self.scan_status.setWordWrap(True);layout.addWidget(self.scan_status)
            tools=QHBoxLayout();self.edit=QPushButton('修改选中真值路径');self.rescan=QPushButton('重新检查');self.show_all=QCheckBox('显示全部变化对');tools.addWidget(self.edit);tools.addWidget(self.rescan);tools.addWidget(self.show_all);tools.addStretch();layout.addLayout(tools)
            self.advanced_toggle=QCheckBox('高级设置');self.advanced=QWidget();advanced_layout=QVBoxLayout(self.advanced);advanced_layout.setContentsMargins(0,0,0,0)
            dest=QHBoxLayout();dest.addWidget(QLabel('输出文件夹'));self.output=QLineEdit(args.output or '');self.browse=QPushButton('选择…');dest.addWidget(self.output,1);dest.addWidget(self.browse);advanced_layout.addLayout(dest)
            tools=QHBoxLayout();self.select_all=QPushButton('全选');self.select_none=QPushButton('清空选择');self.save=QPushButton('保存评价配置');self.load=QPushButton('载入评价配置')
            for button in (self.select_all,self.select_none,self.save,self.load):tools.addWidget(button)
            tools.addStretch();advanced_layout.addLayout(tools)
            self.table=QTableWidget(0,6);self.table.setHorizontalHeaderLabels(['评价','验证区','变化对','复核记录','真值文件','路径检查'])
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);self.table.horizontalHeader().setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
            self.table.setMinimumHeight(150);self.table.setMaximumHeight(270);layout.addWidget(self.table)
            self.table.setColumnHidden(0,True);self.table.setColumnHidden(3,True)
            bar=QHBoxLayout();self.evaluate=QPushButton('计算总体精度');self.evaluate.setStyleSheet('QPushButton {background:#176a9d;color:white;font-weight:600;padding:10px 24px;} QPushButton:disabled {background:#dce3e8;color:#76828c;}');self.copy=QPushButton('复制成果与报告材料');self.open_output=QPushButton('打开输出目录')
            self.figures=QPushButton('一键生成五组成果图');bar.addWidget(self.evaluate);bar.addWidget(self.figures);bar.addWidget(self.copy);bar.addStretch();bar.addWidget(self.open_output);layout.addLayout(bar)
            self.summary=QLabel('尚未评价。默认汇总项目全部变化对，结果自动保存。');self.summary.setWordWrap(True);layout.addWidget(self.summary)
            self.headline=METRIC_LABELS
            self.results=QTableWidget(0,len(self.headline));self.results.setHorizontalHeaderLabels([label for _,label in self.headline]);self.results.verticalHeader().hide()
            self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.results.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.results.setMaximumHeight(100);layout.addWidget(self.results)
            layout.addWidget(self.advanced_toggle);layout.addWidget(self.advanced);self.advanced.hide()
            self.details_toggle=QCheckBox('查看运行详情');layout.addWidget(self.details_toggle)
            self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumHeight(130);layout.addWidget(self.log);self.log.hide();self.details_toggle.toggled.connect(self.log.setVisible)
            layout.addStretch(1)
            self.controls=[self.open,self.browse,self.select_all,self.select_none,self.edit,self.save,self.load,self.evaluate,self.copy,self.figures,self.table,self.output,self.rescan,self.show_all]
            self.open.clicked.connect(self.open_project);self.browse.clicked.connect(self.select_output);self.select_all.clicked.connect(lambda:self.mark(True));self.select_none.clicked.connect(lambda:self.mark(False))
            self.edit.clicked.connect(self.configure_pair);self.table.cellDoubleClicked.connect(lambda *_:self.configure_pair());self.save.clicked.connect(self.save_config);self.load.clicked.connect(self.load_config)
            self.rescan.clicked.connect(self.start_scan);self.show_all.toggled.connect(self.filter_rows);self.advanced_toggle.toggled.connect(self.toggle_advanced)
            self.evaluate.clicked.connect(lambda:self.start('evaluate'));self.copy.clicked.connect(lambda:self.start('copy'));self.open_output.clicked.connect(self.show_folder)
            self.figures.clicked.connect(self.configure_figures)
            self.table.itemChanged.connect(lambda item:self.selection_changed() if item.column()==0 else None)
            self.setStyleSheet(self.styleSheet()+'QTableWidget {gridline-color:#dce5eb;} QPushButton {min-height:26px;} QLineEdit {min-height:25px;}')
            self.update_actions()
            self.filter_rows()
            if args.project:self.open_project(args.project)
        def open_project(self,path=None):
            if not isinstance(path,str):path=QFileDialog.getExistingDirectory(self,'选择含 project_config.json 的项目目录')
            if not path:return
            try:
                self.project=load_project(path);self.root_label.setText(self.project['root'])
                self.output.setText(args.output or str(Path(path).parent/(Path(path).name+'_独立评价')))
                self.checks=None;self.last_folder='';self.refresh();self.results.setRowCount(0);self.last_report=None
                self.summary.setText(f'已读取 {len(self.project["rows"])} 个变化对，正在检查真值路径。');self.start_scan()
            except Exception as error:QMessageBox.warning(self,'无法打开项目',str(error))
        def refresh(self):
            self.table.blockSignals(True)
            rows=self.project['rows'];self.table.setRowCount(len(rows))
            for i,row in enumerate(rows):
                checkbox=QTableWidgetItem();checkbox.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsUserCheckable|Qt.ItemFlag.ItemIsSelectable);checkbox.setCheckState(Qt.CheckState.Checked if row.get('enabled',True) else Qt.CheckState.Unchecked);self.table.setItem(i,0,checkbox)
                check=self.checks[i] if self.checks is not None else None
                values=[row['key'][0],row['key'][1]+' → '+row['key'][2],'已应用' if row['reviewed'] else '无已应用记录',Path(row['truth']).name,check['message'] if check else '正在检查…']
                for j,value in enumerate(values,1):
                    item=QTableWidgetItem(value);item.setToolTip(row['truth'] if j==4 else value);self.table.setItem(i,j,item)
            self.table.blockSignals(False);self.filter_rows()
        def toggle_advanced(self,on):
            self.advanced.setVisible(on);self.table.setColumnHidden(0,not on);self.table.setColumnHidden(3,not on)
        def filter_rows(self):
            for i in range(self.table.rowCount()):
                self.table.setRowHidden(i,not self.show_all.isChecked() and (self.checks is None or self.checks[i]['status']=='ok'))
            visible=[i for i in range(self.table.rowCount()) if not self.table.isRowHidden(i)]
            self.table.setVisible(bool(visible));self.edit.setVisible(bool(visible))
            if visible and (self.table.currentRow() not in visible):self.table.selectRow(visible[0])
        def selection_changed(self):
            self.mark_changed();self.update_actions()
        def update_actions(self):
            enabled=bool(self.project) and not self.busy
            issues=bool(self.checks is None) or any(c['status']!='ok' and self.table.item(c['index'],0).checkState()==Qt.CheckState.Checked for c in self.checks or [])
            selected=any(self.table.item(i,0).checkState()==Qt.CheckState.Checked for i in range(self.table.rowCount()))
            self.evaluate.setEnabled(enabled and not issues and selected);self.copy.setEnabled(enabled and selected)
            self.figures.setEnabled(enabled)
        def configure_figures(self):
            if not self.project:return
            self.sync();self.figure_options={'keys':[row['key'] for row in self.project['rows']]}
            self.start('figures')
        def start_scan(self):
            if not self.project:return
            self.sync();self.checks=None;self.mark_changed();self.refresh();self.scan_status.setText('正在检查所有变化对的真值位置…');self.start('scan')
        def mark_changed(self):
            if self.last_report is not None:
                self.results.setRowCount(0);self.last_report=None;self.last_folder=''
                self.summary.setText('评价数据或选择范围已改变，请重新评价。上一次导出的文件仍保留。')
        def sync(self):
            if not self.project:raise ValueError('请先打开项目。')
            for i,row in enumerate(self.project['rows']):row['enabled']=self.table.item(i,0).checkState()==Qt.CheckState.Checked
        def mark(self,on):
            for i in range(self.table.rowCount()):self.table.item(i,0).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        def configure_pair(self):
            if not self.project or self.table.currentRow()<0:return
            self.sync();row=self.project['rows'][self.table.currentRow()];dialog=PairDialog(row,self)
            if dialog.exec():row.update(dialog.result_values);self.start_scan()
        def select_output(self):
            path=QFileDialog.getExistingDirectory(self,'选择原项目以外的输出目录',self.output.text())
            if path:self.output.setText(path)
        def save_config(self):
            try:
                self.sync();folder=external_output(self.project,self.output.text());path=folder/'评价任务.json'
                write_json(path,dict(version=VERSION,project_root=self.project['root'],rows=self.project['rows']));self.log.appendPlainText('配置已保存：'+str(path))
            except Exception as error:QMessageBox.warning(self,'保存失败',str(error))
        def load_config(self):
            path,_=QFileDialog.getOpenFileName(self,'选择本工具保存的评价配置',self.output.text(),'JSON (*.json)')
            if not path:return
            try:
                config=read_json(path)
                if not self.project:
                    self.project=load_project(config['project_root']);self.root_label.setText(self.project['root'])
                    self.output.setText(str(Path(self.project['root']).parent/(Path(self.project['root']).name+'_独立评价')))
                if not self.project:return
                if Path(config['project_root']).resolve()!=Path(self.project['root']).resolve():raise ValueError('配置属于其他项目，请先打开对应项目。')
                saved={tuple(r['key']):r for r in config['rows']}
                for row in self.project['rows']:
                    if tuple(row['key']) in saved:
                        other=saved[tuple(row['key'])]
                        for key in ('enabled','predicted','truth','area','image','truth_field','type_map','review_policy'):row[key]=other[key]
                self.checks=None;self.refresh();self.mark_changed();self.log.appendPlainText('已载入独立评价配置。');self.start_scan()
            except Exception as error:QMessageBox.warning(self,'载入失败',str(error))
        def start(self,action):
            try:
                import copy
                self.sync()
                if action!='scan':
                    external_output(self.project,self.output.text())
                    if action!='figures' and not any(r['enabled'] for r in self.project['rows']):raise ValueError('请至少选择一个变化对。')
                if action=='evaluate' and (self.checks is None or any(c['status']!='ok' and self.project['rows'][c['index']]['enabled'] for c in self.checks)):
                    raise ValueError('请先修正提示的真值路径，再计算总体精度。')
                self.log.clear();self.action=action
                self.busy=True
                for widget in self.controls:widget.setEnabled(False)
                self.worker=Worker(action,copy.deepcopy(self.project),self.output.text(),getattr(self,'figure_options',None));self.worker.progress.connect(self.progress);self.worker.done.connect(self.completed);self.worker.failed.connect(self.failed);self.worker.finished.connect(self.unblock);self.worker.start()
            except Exception as error:QMessageBox.warning(self,'无法开始',str(error))
        def unblock(self):
            self.busy=False
            for widget in self.controls:widget.setEnabled(True)
            self.update_actions()
        def progress(self,message):
            self.log.appendPlainText(message)
            if self.action=='scan':self.scan_status.setText(message)
            else:self.summary.setText(message)
        def completed(self,value):
            if self.action=='scan':
                self.checks=value;self.refresh();issues=[c for c in value if c['status']!='ok']
                self.scan_status.setText(f'检查完成：{len(value)-len(issues)} 对位置正常，{len(issues)} 对需要检查路径。'+('下方列出异常，请选中后修改真值路径。' if issues else '可以计算总体精度。'))
                self.scan_status.setStyleSheet('color:#a14613;font-weight:600;' if issues else 'color:#236442;font-weight:600;')
                self.summary.setText('只修改本工具使用的真值路径，不改原项目或已复核道路。');return
            folder,result=value;self.last_folder=folder
            if self.action=='figures':
                self.summary.setText(f'已生成 {len(result["figures"])} 张报告图片，{len(result["errors"])} 项未生成。可在预览窗口搜索、复制，03、04、05、06、08 已按要求整理。')
                self.gallery=FigureGallery(self.project,folder,result,self);self.gallery.show();return
            if self.action=='copy':self.summary.setText(f'已复制并校验 {result} 个文件。点击“打开输出目录”查看。');return
            self.last_report=result;self.render_report(result)
            self.log.appendPlainText('评价文件和 Excel：'+folder)
        def render_report(self,result):
            # Always read the exact serialized report used by Excel export.
            result=read_json(Path(self.last_folder)/'evaluation.json')
            total=result['aggregate'];self.results.setRowCount(1)
            for j,(key,_) in enumerate(self.headline):self.results.setItem(0,j,QTableWidgetItem(display(total['metrics'].get(key),key)))
            warnings=sum(bool(r.get('review_truth',{}).get('warning')) for r in result['results'])
            suffix=f' {warnings} 对无法确认真值否定记录，已保留全部真值。' if warnings else ''
            self.summary.setText(f'总体评价完成：纳入 {len(total["included"])} 对，排除 {len(total["excluded"])} 对。'+suffix+('存在排除或未评价指标，可展开运行详情查看原因。' if total['excluded'] or any(total['metrics'].get(k) is None for k,_ in self.headline) else '结果已保存，可打开输出目录。'))
            for row in result['results']:
                label=' / '.join(row['key']);self.log.appendPlainText(label+'：'+('已评价；' if row['status']=='completed' else '排除；')+row['reason'])
        def failed(self,message):
            self.log.appendPlainText(message);self.results.setRowCount(0);self.last_report=None
            self.summary.setText('任务未完成：'+message.split('\n')[0])
            if self.action=='scan':self.scan_status.setText('检查未完成，请重新打开项目或重新检查。')
            QMessageBox.warning(self,'任务未完成',message.split('\n')[0])
        def show_folder(self):
            path=self.last_folder or self.output.text()
            if path and Path(path).is_dir():QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        def closeEvent(self,event):
            if self.worker and self.worker.isRunning():
                QMessageBox.information(self,'正在处理','请等待当前评价、配图或复制完成后再关闭。');event.ignore()
            else:event.accept()

    application=QApplication(sys.argv);window=Window()
    if args.check:
        application.processEvents();print('UI ready');return 0
    window.show();return application.exec()

if __name__=='__main__':
    if getattr(sys,'frozen',False) and sys.stdout is None:
        # Windowed builds still need a writable print target for metric timings.
        import io
        sys.stdout=io.StringIO();sys.stderr=io.StringIO()
    raise SystemExit(main())
