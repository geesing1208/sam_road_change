"""Browse and copy automatically generated clean experiment panels."""
import shutil
from pathlib import Path
from PySide6.QtCore import Qt,QRectF,QUrl
from PySide6.QtGui import QImage,QPixmap,QPainter,QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QAbstractItemView,QFileDialog,QMessageBox,QSplitter,QListWidget,QListWidgetItem,QLineEdit)


class MapPreview(QLabel):
    def __init__(self):
        super().__init__();self.original=QPixmap();self.setMinimumSize(400,300)
        self.setStyleSheet('background:#e7edf1;')
    def set_image(self,path):self.original=QPixmap(path);self.update()
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.original.isNull():return
        scale=min(self.width()/self.original.width(),self.height()/self.original.height())
        w=self.original.width()*scale;h=self.original.height()*scale
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRectF((self.width()-w)/2,(self.height()-h)/2,w,h),self.original,QRectF(self.original.rect()))


class FigureGallery(QDialog):
    def __init__(self,project,folder,report,parent=None):
        super().__init__(parent);self.project=project;self.folder=Path(folder);self.artifacts=report['figures']
        self.setWindowTitle('实验图片 · 选择并复制');self.resize(1240,850)
        layout=QVBoxLayout(self);self.status=QLabel(f'已自动生成 {len(self.artifacts)} 张图片。已按 03、04、05、06、08 整理，可直接复制。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.search=QLineEdit();self.search.setPlaceholderText('搜索：例如 新增、灭失、GT、精度');layout.addWidget(self.search)
        split=QSplitter();self.items=QListWidget();self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.items.setMinimumWidth(300)
        self.preview=MapPreview();split.addWidget(self.items);split.addWidget(self.preview);split.setStretchFactor(1,1);layout.addWidget(split,1)
        self.caption=QLabel();self.caption.setWordWrap(True);layout.addWidget(self.caption)
        bar=QHBoxLayout();copy=QPushButton('复制当前图片');export=QPushButton('导出选中图片');browse=QPushButton('打开全部图片目录');folder_button=QPushButton('打开文件夹')
        for button in (copy,export,browse,folder_button):bar.addWidget(button)
        layout.addLayout(bar)
        copy.clicked.connect(self.copy_image);export.clicked.connect(self.export_selected)
        browse.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder/'浏览全部图片.html'))))
        folder_button.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))))
        self.items.currentRowChanged.connect(self.show_image);self.search.textChanged.connect(self.filter_items)
        for item in self.artifacts:
            entry=QListWidgetItem(' / '.join(item['key'])+' / '+item['scope']['name']+'\n'+item['title']);entry.setToolTip(item['path']);self.items.addItem(entry)
        if self.artifacts:self.items.setCurrentRow(0)
        if report['errors']:self.status.setText(self.status.text()+f' {len(report["errors"])} 项缺少数据，原因见图片目录。')
    def filter_items(self,text):
        tokens=text.casefold().split()
        for i in range(self.items.count()):self.items.item(i).setHidden(not all(t in self.items.item(i).text().casefold() for t in tokens))
    def current(self):
        i=self.items.currentRow();return self.artifacts[i] if 0<=i<len(self.artifacts) else None
    def show_image(self,index):
        item=self.current()
        if item:self.preview.set_image(item['path']);self.caption.setText(item['caption']+('；提示：'+'；'.join(item['warnings'][:2]) if item['warnings'] else ''))
    def copy_image(self):
        item=self.current()
        if not item:return
        image=QImage(item['path'])
        if image.isNull():QMessageBox.warning(self,'无法复制','图片文件不存在或无法读取。');return
        QApplication.clipboard().setImage(image);self.status.setText('已复制原尺寸图片，可粘贴到 Word。')
    def export_selected(self):
        selected=[self.items.row(item) for item in self.items.selectedItems() if not item.isHidden()]
        if not selected:return
        path=QFileDialog.getExistingDirectory(self,'选择图片导出文件夹',str(self.folder))
        if not path:return
        from core import external_output
        try:
            target=external_output(self.project,path)
            for index in selected:
                source=Path(self.artifacts[index]['path']);stem=f'{index+1:05d}_'+source.stem;dest=target/(stem+source.suffix);n=1
                while dest.exists():dest=target/(stem+f'_{n}'+source.suffix);n+=1
                shutil.copy2(source,dest)
            self.status.setText(f'已导出 {len(selected)} 张图片至 {target}')
        except Exception as error:QMessageBox.warning(self,'导出失败',str(error))
