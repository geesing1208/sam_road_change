"""Main-page design primitives. No application-wide palette or stylesheet changes."""
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, QSize, QEvent
from PySide6.QtGui import QPalette, QPainter, QColor
from PySide6.QtWidgets import QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout, QSizePolicy, QToolButton


@dataclass(frozen=True)
class HomeTokens:
    """Logical pixels; Qt scales these with the screen. Typography inherits the host."""
    gap: int = 0
    inset: int = 36
    radius: int = 8
    control_radius: int = 8


TOKENS = HomeTokens()


class StatusPill(QLabel):
    def __init__(self, text=''):
        super().__init__(text)
        self.setProperty('role', 'badge')
        self.setWordWrap(True)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)


class InfoCard(QFrame):
    """Normal heading and content layout, without a group-box title interrupting the border."""
    def __init__(self, title):
        super().__init__()
        self.setAccessibleName(title)
        self.setProperty('role', 'infoCard')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 18, 0, 18)
        box.setSpacing(8)
        self.heading = QLabel(title)
        self.heading.setProperty('role', 'cardHeading')
        self.header = QHBoxLayout()
        self.header.setContentsMargins(0, 0, 0, 0)
        self.header.addWidget(self.heading)
        self.header.addStretch(1)
        box.addLayout(self.header)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(8)
        box.addLayout(self.form)

    def setTitle(self, title):
        self.heading.setText(title)
        self.heading.setVisible(bool(title) and not self.property('projectContext'))


class ProjectNameLabel(QLabel):
    """Keep long project names readable through a tooltip without widening the dock."""
    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return QSize(min(72, hint.width()), hint.height())

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(min(220, hint.width()), hint.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class ProjectMetaRow(QWidget):
    """Project counts and actions share a row where space permits."""
    def __init__(self, summary, actions):
        super().__init__()
        self.summary, self.actions = summary, actions
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.narrow = None
        self._arrange(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, '_pending_layout', False):
            self._pending_layout = True
            QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        self._pending_layout = False
        self._arrange(self.width() < max(160, self.summary.sizeHint().width()) + self.actions.sizeHint().width() + 16)

    def _arrange(self, narrow):
        if self.narrow == narrow:
            return
        self.narrow = narrow
        for child in (self.summary, self.actions):
            self.grid.removeWidget(child)
        self.grid.addWidget(self.summary, 0, 0)
        self.grid.addWidget(self.actions, int(narrow), 0 if narrow else 1,
                            Qt.AlignmentFlag.AlignRight)
        self.grid.setColumnStretch(0, 1)


def home_style(palette, font):
    """Only roadChangeHome and its children are themed; siblings/dialogs keep their style."""
    dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
    canvas, surface, subtle, text, secondary, border, blue, on_blue = (
        ('#202124', '#292a2d', '#33353a', '#f3f4f6', '#b5bbc5', '#42454b', '#75baff', '#102a43')
        if dark else ('#f5f7ff', '#f9faff', '#e6edff', '#171c26', '#566175', '#e0e5f1', '#1975ff', '#ffffff'))
    hover = '#3d4148' if dark else '#eef1f5'
    selected = '#273c50' if dark else '#eaf3fc'
    warning, error = ('#f1c675', '#ff9e9e') if dark else ('#8a5b00', '#b42318')
    size = max(9, font.pointSizeF() if font.pointSizeF() > 0 else 10)
    return f'''
        #roadChangeHome QWidget[role="homeHeader"], #roadChangeHome QWidget[role="evaluationPanel"] {{ border-bottom: 1px solid {border}; }}
        #roadChangeHome QLabel[role="appIcon"] {{ background: {selected}; border-radius: 9px; }}
        #roadChangeHome QLabel[role="headerDivider"] {{ background: {border}; }}
        #roadChangeHome QToolButton[role="accordion"] {{ font-size: 15px; font-weight: 600; }}
        #roadChangeHome QWidget[role="productionPanel"] {{ border-bottom: 1px solid {border}; }}
        #roadChangeHome QPushButton[role="configureAction"] {{ background: {selected}; color: {blue}; border-color: transparent; }}
        #roadChangeHome QLabel[role="stageCaption"] {{ font-size: 14px; font-weight: 500; }}
        #roadChangeHome QPushButton#homeRerun, #roadChangeHome QPushButton#homeAdvanced {{ padding: 0 12px; }}
        #roadChangeHome QPushButton#homeDirectory {{ min-height: 36px; }}
        #roadChangeHome QFrame[role="stageLink"] {{ background: {border}; max-height: 1px; }}
        #roadChangeHome QFrame[role="stageLink"][status="success"] {{ background: {blue}; }}

        QWidget#roadChangeDock[standalonePreview="true"] {{ background: {canvas}; }}
        QWidget#roadChangeHome, #roadChangeHome QWidget#roadChangeBody {{ background: transparent; color: {text}; }}
        #roadChangeHome QFrame[role="infoCard"] {{ background: transparent; border: none; border-bottom: 1px solid {border}; border-radius: 0px; }}
        #roadChangeHome QLabel {{ color: {text}; background: transparent; font-size: 13px; }}
        #roadChangeHome QLabel[role="title"] {{ font-size: 18px; font-weight: 600; }}
        #roadChangeHome QLabel[role="cardHeading"] {{ font-size: 16px; font-weight: 600; }}
        #roadChangeHome QLabel[role="sectionHeading"] {{ font-size: 16px; font-weight: 600; }}
        #roadChangeHome QLabel[role="secondary"], #roadChangeHome QLabel[role="metricUnit"],
        #roadChangeHome QLabel[role="logText"] {{ color: {secondary}; font-size: 13px; }}
        #roadChangeHome QLabel[role="logText"] {{ font-size: 14px; }}
        #roadChangeHome QLabel[role="badge"] {{ background: {subtle}; color: {secondary}; border-radius: 5px; padding: 3px 8px; font-size: 12px; }}
        #roadChangeHome QLabel[role="badge"][status="success"] {{ background: {subtle}; color: {text}; }}
        #roadChangeHome QLabel[role="badge"][status="running"] {{ background: {selected}; color: {blue}; }}
        #roadChangeHome QLabel[status="error"] {{ color: {error}; }}
        #roadChangeHome QLabel[status="warning"] {{ color: {warning}; }}
        #roadChangeHome QLabel[status="running"] {{ color: {blue}; }}
        #roadChangeHome QLabel[role="stepNumber"] {{ background: {hover}; color: {secondary}; border: 1px solid {border}; border-radius: 15px; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; font-weight: 600; }}
        #roadChangeHome QLabel[role="stepNumber"][status="running"] {{ background: {blue}; color: {on_blue}; }}
        #roadChangeHome QLabel[role="stepNumber"][status="success"] {{ background: {surface}; border-color: {blue}; color: {blue}; }}
        #roadChangeHome QFrame[role="metricCard"] {{ background: {subtle}; border: 1px solid {border}; border-radius: 6px; }}
        #roadChangeHome QLabel[role="metricValue"] {{ font-size: 22px; font-weight: 600; }}
        #roadChangeHome QLabel[role="metricValue"][metricState="missing"],
        #roadChangeHome QLabel[role="metricValue"][metricState="error"] {{ font-size: 16px; font-weight: 500; color: {secondary}; }}
        #roadChangeHome QLabel[role="metricValue"][metricState="error"] {{ color: {error}; }}
        #roadChangeHome QLabel[role="metricCaption"] {{ color: {secondary}; font-size: 12px; }}
        #roadChangeHome QPushButton, #roadChangeHome QToolButton {{ background: {surface}; border: 1px solid {border}; border-radius: {TOKENS.control_radius}px; min-height: 34px; padding: 0 16px; font-size: 14px; color: {text}; }}
        #roadChangeHome QPushButton:hover, #roadChangeHome QToolButton:hover {{ background: {hover}; }}
        #roadChangeHome QPushButton:pressed, #roadChangeHome QToolButton:pressed {{ background: {selected}; }}
        #roadChangeHome QPushButton:focus, #roadChangeHome QToolButton:focus {{ border-color: {blue}; }}
        #roadChangeHome QPushButton[role="primary"] {{ background: {blue}; color: {on_blue}; border-color: {blue}; font-weight: 600; min-height: 36px; }}
        #roadChangeHome QPushButton[role="primary"]:hover {{ background: {'#93c9ff' if dark else '#005aab'}; }}
        #roadChangeHome QPushButton[role="primary"]:pressed {{ background: {'#b2daff' if dark else '#004e94'}; }}
        #roadChangeHome QPushButton[role="quiet"], #roadChangeHome QToolButton[role="toolbarAction"] {{ background: transparent; border-color: transparent; color: {secondary}; }}
        #roadChangeHome QPushButton[role="quiet"]:hover, #roadChangeHome QToolButton[role="toolbarAction"]:hover {{ background: {hover}; color: {text}; }}
        #roadChangeHome QToolButton[role="toolbarAction"]:focus, #roadChangeHome QPushButton[role="quiet"]:focus {{ border-color: {blue}; }}
        #roadChangeHome QPushButton:disabled, #roadChangeHome QToolButton:disabled {{ background: {subtle}; border-color: {border}; color: {secondary}; }}
        #roadChangeHome QPushButton[role="primary"]:disabled {{ background: {subtle}; border-color: {border}; color: {secondary}; }}
        #roadChangeHome QWidget[role="logBar"] {{ border-top: 1px solid {border}; background: transparent; }}
        #roadChangeHome QPushButton[role="logAction"] {{ background: transparent; border-color: transparent; min-height: 24px; padding: 0 6px; }}
        #roadChangeHome QPushButton[role="logAction"]:focus {{ border-color: {blue}; }}
        #roadChangeHome QWidget#homeLogPanel QPushButton {{ font-size: 13px; min-height: 28px; padding: 0 8px; border-radius: 6px; }}
        #roadChangeHome QWidget#homeLogPanel QComboBox {{ min-height: 28px; border: 1px solid {border}; border-radius: 6px; background: {surface}; }}
        #roadChangeHome QWidget#homeLogPanel QTextEdit {{ font-size: 13px; border: 1px solid {border}; border-radius: 6px; background: {surface}; color: {text}; }}
        #roadChangeHome QWidget#homeAdvancedSettings QLabel {{ font-size: 13px; }}
        #roadChangeHome QWidget#homeAdvancedSettings QLabel[role="secondary"] {{ font-size: 12px; }}
        #roadChangeHome QWidget#homeAdvancedSettings QLineEdit {{ font-size: 13px; min-height: 30px; padding: 0 10px;
            border: 1px solid {border}; border-radius: 6px; background: {surface}; color: {text}; }}
        #roadChangeHome QWidget#homeAdvancedSettings QLineEdit:focus {{ border-color: {blue}; }}
        #roadChangeHome QWidget#homeAdvancedSettings QToolButton {{ min-height: 30px; padding: 0 8px; border-radius: 6px; font-size: 13px; }}
        #roadChangeHome QWidget#homeLogPanel QComboBox {{ font-size: 13px; }}
        #roadChangeHome QWidget#homeLogPanel QComboBox QAbstractItemView {{ font-size: 13px; background: {surface}; color: {text};
            border: 1px solid {border}; selection-background-color: {selected}; selection-color: {text}; padding: 4px; }}
        #roadChangeHome QSplitter::handle:vertical {{ background: transparent; border-top: 1px solid {border}; border-bottom: none; }}
        #roadChangeHome QWidget[role="logBar"] QLabel {{ font-size: 13px; }}
        #roadChangeHome QProgressBar {{ background: {border}; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }}
        #roadChangeHome QProgressBar::chunk {{ background: {blue}; border-radius: 3px; }}
    '''


def project_menu_style(palette, font):
    """A local popup theme, including when its owner is in the outer title bar."""
    dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
    bg, text, border, hover, disabled = (('#292a2d', '#f3f4f6', '#42454b', '#3d4148', '#8d939e')
        if dark else ('#f9faff', '#171c26', '#dce3f1', '#eaf0ff', '#929baa'))
    return f"""
        QMenu#homeProjectMenu {{ background: {bg}; color: {text}; border: 1px solid {border};
            border-radius: 6px; padding: 5px; font-size: 13px; }}
        QMenu#homeProjectMenu::item {{ min-width: 168px; padding: 7px 14px; border-radius: 4px; }}
        QMenu#homeProjectMenu::item:selected {{ background: {hover}; color: {text}; }}
        QMenu#homeProjectMenu::item:disabled {{ color: {disabled}; }}
        QMenu#homeProjectMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}
    """


class AdvancedParameters(QWidget):
    """Two compact parameter columns; stack pairs in narrow plugin docks."""
    def __init__(self, entries):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(10)
        self.rows = []
        self.columns = 0
        for title, field in entries:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(10)
            caption = QLabel(title)
            caption.setWordWrap(True)
            caption.setMinimumWidth(0)
            line.addWidget(caption, 1)
            field.setFixedWidth(106)
            line.addWidget(field)
            self.rows.append(row)
        self._arrange(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, lambda: self._arrange(2 if self.width() >= 550 else 1))

    def _arrange(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        for row in self.rows:
            self.grid.removeWidget(row)
        for i, row in enumerate(self.rows):
            self.grid.addWidget(row, i // columns, i % columns)
        for column in range(2):
            self.grid.setColumnStretch(column, int(column < columns))


class HomeActions(QWidget):
    """Keep wrapped production actions tall enough in nested form layouts."""
    def __init__(self, *widgets):
        super().__init__()
        from .desktop import ActionRow
        self.row = ActionRow(self, *widgets)

    def sizeHint(self):
        sizes = [item.sizeHint() for item in self.row.items]
        return QSize(sum(s.width() for s in sizes) + self.row.spacing() * max(0, len(sizes)-1),
                     max((s.height() for s in sizes), default=0))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, '_pending_layout', False):
            self._pending_layout = True
            QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        self._pending_layout = False
        height = self.row.heightForWidth(self.width())
        if self.minimumHeight() != height:
            self.setMinimumHeight(height)


class ProcessingActions(QWidget):
    """Align rerun with the stage rail while retaining a compact narrow layout."""
    def __init__(self, rerun, advanced):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.addWidget(rerun)
        self.row.addStretch(1)
        self.row.addWidget(advanced)
        self.advanced = advanced
        self.setMaximumWidth(950)
        self.row.setSizeConstraint(self.row.SizeConstraint.SetMinimumSize)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, '_pending_layout', False):
            self._pending_layout = True
            QTimer.singleShot(0, self._relayout)

    def _relayout(self):
        self._pending_layout = False
        self.advanced.setText('高级设置' if self.width() < 500 else '高级设置  ' + ('⌄' if self.advanced.property('expanded') else '›'))
        inset = max(0, (self.width() - 810) // 2) if self.width() >= 860 else (0 if self.width() < 500 else 16)
        if self.row.contentsMargins().left() != inset:
            self.row.setContentsMargins(inset, 0, 0, 0)


class HomeSurface(QWidget):
    """One flat surface; standalone window chrome supplies the outer boundary."""
    def paintEvent(self, event):
        super().paintEvent(event)
        owner = self.parentWidget()
        while owner is not None and owner.objectName() != 'roadChangeDock':
            owner = owner.parentWidget()
        if owner is not None and owner.property('hostStyled'):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = bool(self.property('homeDark'))
        painter.fillRect(self.rect(), QColor('#202124' if dark else '#f5f7ff'))



class ProductionActions(HomeActions):
    """The trailing reference chevron opens the same existing review action."""
    def __init__(self, chart, review, directory):
        super().__init__(chart, review, directory)
        from .home_icons import icon
        self.review = review
        self.trailing = QToolButton(self)
        self.trailing.setProperty('role', 'toolbarAction')
        self.trailing.setIcon(icon('right'))
        self.trailing.setAccessibleName(review.text())
        self.trailing.setToolTip(review.text())
        self.trailing.clicked.connect(review.click)
        self.trailing.setEnabled(review.isEnabled())
        review.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.review and event.type() == QEvent.Type.EnabledChange:
            self.trailing.setEnabled(self.review.isEnabled())
        return super().eventFilter(watched, event)

    def _relayout(self):
        super()._relayout()
        self.trailing.setVisible(self.width() >= self.sizeHint().width() + 50)
        self.trailing.setGeometry(self.width() - 28, 0, 28, self.height())
