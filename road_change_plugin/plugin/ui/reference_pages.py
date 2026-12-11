"""Local reference-page presentation, independent of project state and execution."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget, QHBoxLayout, QApplication, QScrollArea
from PySide6.QtGui import QPalette
from .home_icons import icon, icon_label


def apply_page_design(page, symbol):
    page.setObjectName('referencePage')
    page.layout().setContentsMargins(24, 12, 24, 16)
    page.layout().setSpacing(12)
    page.form.setVerticalSpacing(12)
    header = page.layout().itemAt(0).widget()
    header.layout().setSpacing(12)
    heading = header.layout().itemAt(0).widget()
    heading.setProperty('role', 'pageTitle')
    header.layout().insertWidget(0, icon_label(symbol, 20))
    page.back_button.setIcon(icon('back', size=18))
    page.back_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    page.scroll.viewport().setAutoFillBackground(False)
    page.body.setObjectName('referenceBody')
    page.save_button.setMinimumWidth(106)
    palette = QApplication.palette()
    dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
    bg, surface, text, border, tint, blue = (('#202124','#292a2d','#f3f4f6','#42454b','#273c50','#75baff')
        if dark else ('#f5f7ff','#fafbff','#171c26','#dce3f1','#eaf0ff','#1975ff'))
    page.setStyleSheet(f"""
        #referencePage, #referencePage QWidget#referenceBody {{ background: {bg}; color: {text}; }}
        #referencePage QLabel {{ font-size: 9.5pt; color: {text}; background: transparent; }}
        #referencePage QLabel[role="pageTitle"], #referencePage QLabel[role="listHeading"] {{ font-size: 10pt; font-weight: 600; }}
        #referencePage QPushButton, #referencePage QToolButton {{ font-size: 9.5pt; min-height: 30px; padding: 0 12px; border: 1px solid {border}; border-radius: 6px; background: {surface}; color: {text}; }}
        #referencePage QPushButton:hover, #referencePage QToolButton:hover {{ background: {tint}; }}
        #referencePage QToolButton[role="toolbarAction"] {{ border: none; background: transparent; }}
        #referencePage QPushButton[role="primary"] {{ background: {blue}; color: {'#102a43' if dark else 'white'}; border-color: {blue}; }}
        #referencePage QPushButton:disabled {{ background: {tint}; color: #8a94a6; }}
        #referencePage QPushButton[role="wideAction"] {{ background: {tint}; }}
        #referencePage QLineEdit, #referencePage QComboBox {{ font-size: 9.5pt; min-height: 30px; padding: 0 10px; border: 1px solid {border}; border-radius: 6px; background: {surface}; color: {text}; }}
        #referencePage QScrollArea {{ border: none; background: transparent; }}
        #referencePage QTableWidget {{ background: {surface}; border: 1px solid {border}; border-radius: 6px; gridline-color: {border}; color: {text}; font-size: 9.5pt; }}
        #referencePage QHeaderView::section {{ background: {bg}; color: {text}; padding: 5px; border: none; border-bottom: 1px solid {border}; }}
        #referencePage QTableWidget::item {{ padding: 4px 10px; }}
        #referencePage QTableWidget QPushButton {{ min-height: 24px; padding: 0 8px; border-radius: 5px; }}
        #referencePage QScrollArea[role="checkList"] {{ border: 1px solid {border}; border-radius: 6px; background: {surface}; }}
        #referencePage QWidget[role="checkBody"] {{ background: {surface}; }}
        #referencePage QCheckBox {{ font-size: 9.5pt; color: {text}; spacing: 12px; padding: 6px 12px; border-bottom: 1px solid {border}; }}
        #referencePage QCheckBox::indicator {{ width: 16px; height: 16px; }}
        #referencePage QScrollArea[role="infoSurface"], #referencePage QLabel[role="infoSurface"] {{ border: none; border-radius: 6px; background: {tint}; }}
        #referencePage QToolButton[role="accordion"] {{ font-size: 9.5pt; font-weight: 500; border: none; background: transparent; }}
        #referencePage QScrollBar:vertical {{ background: transparent; width: 8px; }}
        #referencePage QScrollBar::handle:vertical {{ background: {border}; border-radius: 4px; min-height: 24px; }}
        #referencePage QScrollBar::add-line:vertical, #referencePage QScrollBar::sub-line:vertical {{ height: 0; }}
    """)


def field_caption(text, symbol):
    value = QWidget()
    row = QHBoxLayout(value)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)
    row.addWidget(icon_label(symbol, 18))
    label = text if isinstance(text, QLabel) else QLabel(text)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    row.addWidget(label, 1)
    value.setMinimumWidth(200)
    return value


def decorate_fold(fold, symbol):
    fold.toggle.setProperty('leadingIcon', symbol)
    fold.toggle.setMinimumHeight(36)
