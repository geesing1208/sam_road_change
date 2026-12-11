"""Read-only project paths in the same local desktop style as the plugin pages."""
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPushButton, QHBoxLayout


class ProjectLocationDialog(QDialog):
    def __init__(self, project_path, output_path, parent=None):
        super().__init__(parent)
        self.setObjectName('projectLocationDialog')
        self.setWindowTitle('项目位置')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(16)
        fields = QFormLayout()
        fields.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        fields.setVerticalSpacing(8)
        self.project_path = QLineEdit(project_path)
        self.output_path = QLineEdit(output_path)
        for caption, field in [('项目目录', self.project_path), ('成果目录', self.output_path)]:
            field.setReadOnly(True)
            field.setMinimumWidth(0)
            field.setToolTip(field.text())
            field.setAccessibleName(caption)
            fields.addRow(caption, field)
        layout.addLayout(fields)
        layout.addStretch(1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.close_button = QPushButton('关闭')
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
        bg, surface, text, border, blue, on_blue = (('#202124','#292a2d','#f3f4f6','#42454b','#75baff','#102a43')
            if dark else ('#f5f7ff','#fafbff','#171c26','#dce3f1','#1975ff','#ffffff'))
        self.setStyleSheet(f"""
            #projectLocationDialog {{ background: {bg}; color: {text}; }}
            #projectLocationDialog QLabel {{ color: {text}; font-size: 13px; background: transparent; }}
            #projectLocationDialog QLineEdit {{ color: {text}; background: {surface}; font-size: 14px;
                min-height: 34px; padding: 0 10px; border: 1px solid {border}; border-radius: 6px; }}
            #projectLocationDialog QLineEdit:focus {{ border-color: {blue}; }}
            #projectLocationDialog QPushButton {{ font-size: 14px; min-height: 36px; min-width: 88px;
                padding: 0 12px; color: {on_blue}; background: {blue}; border: 1px solid {blue}; border-radius: 6px; }}
            #projectLocationDialog QPushButton:hover {{ background: {'#93c9ff' if dark else '#0f68e4'}; }}
        """)
        available = self.screen().availableGeometry()
        self.resize(min(640, available.width()-32), 244)
