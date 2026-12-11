"""Window chrome and responsive action row for the review tools."""
from PySide6.QtCore import Qt, QEvent, QTimer, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QPalette
from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout, QGridLayout, QToolButton, QComboBox
from .home_icons import icon


class ReviewTitleBar(QWidget):
    def __init__(self, window, title, minimize=True):
        super().__init__(window)
        self.window = window
        window.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        window.setWindowFlag(Qt.WindowType.WindowSystemMenuHint, True)
        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        window.setWindowIcon(icon('road', '#1975ff', 24))
        self.setObjectName('reviewHeader')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(52)
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 0, 0, 0)
        row.setSpacing(10)
        mark = QLabel()
        mark.setPixmap(icon('road', '#1975ff', 18).pixmap(18, 18))
        mark.setFixedSize(18, 18)
        label = QLabel(title)
        label.setObjectName('heading')
        row.addWidget(mark)
        row.addWidget(label)
        row.addStretch(1)
        controls = QWidget()
        buttons = QHBoxLayout(controls)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(0)
        for name, caption in [('minimize', '最小化'), ('maximize', '最大化'), ('close', '关闭')]:
            if name == 'minimize' and not minimize:
                continue
            button = QToolButton()
            button.setIcon(icon(name, size=16))
            button.setFixedSize(40, 52)
            button.setToolTip(caption)
            button.setAccessibleName(caption)
            button.setStyleSheet('QToolButton { border: none; border-radius: 0; padding: 0; background: transparent; } QToolButton:hover { background: #e5e9f1; }')
            if name == 'close':
                button.setStyleSheet(button.styleSheet() + 'QToolButton:hover { background: #e81123; }')
            button.clicked.connect({'minimize': window.showMinimized, 'maximize': self.toggle_maximized, 'close': window.close}[name])
            setattr(self, name, button)
            buttons.addWidget(button)
        row.addWidget(controls)
        for surface in (self, mark, label, window):
            surface.installEventFilter(self)

    def toggle_maximized(self):
        self.window.showNormal() if self.window.isMaximized() else self.window.showMaximized()

    def eventFilter(self, watched, event):
        if watched is self.window:
            if event.type() == QEvent.Type.WindowStateChange:
                maximized = self.window.isMaximized()
                self.maximize.setIcon(icon('restore' if maximized else 'maximize', size=16))
                self.maximize.setToolTip('还原' if maximized else '最大化')
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            return True
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            handle = self.window.windowHandle()
            if handle:
                handle.startSystemMove()
            return True
        return super().eventFilter(watched, event)


class ReviewActionBar(QWidget):
    def __init__(self, decisions, navigation):
        super().__init__()
        self.decisions, self.navigation = decisions, navigation
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self._narrow = None
        self._arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._arrange)

    def _arrange(self):
        narrow = self.width() < self.decisions.sizeHint().width() + self.navigation.sizeHint().width() + 16
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self.grid.removeWidget(self.decisions)
        self.grid.removeWidget(self.navigation)
        self.grid.addWidget(self.decisions, 0, 0, Qt.AlignmentFlag.AlignLeft)
        self.grid.addWidget(self.navigation, 1 if narrow else 0, 0 if narrow else 1,
                            Qt.AlignmentFlag.AlignLeft if narrow else Qt.AlignmentFlag.AlignRight)


class ReviewFeedback(QLabel):
    """Reserve a message row only while there is actionable feedback."""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class ReviewComboBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = self.palette().color(QPalette.ColorRole.Base).lightness() < 128
        painter.setPen(QPen(QColor('#b5bdca' if dark else '#596579'), 1.5))
        x = 12 if self.layoutDirection() == Qt.LayoutDirection.RightToLeft else self.width() - 13
        y = self.height() / 2
        painter.drawLine(QPointF(x - 4, y - 2), QPointF(x, y + 2))
        painter.drawLine(QPointF(x, y + 2), QPointF(x + 4, y - 2))
