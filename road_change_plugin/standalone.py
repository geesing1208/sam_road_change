"""Launch with gui_env (or a developer host); inference uses runtime/env."""
import sys
from PySide6.QtCore import QRect, QSize, Qt, QObject, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QWidget, QHBoxLayout, QVBoxLayout, QToolButton, QSizePolicy, QLayout
from plugin import create_plugin
from plugin.ui.home_icons import icon
from plugin.ui.home_design import HomeSurface


def initial_window_geometry(available):
    """Logical pixels: leave room for the native frame and desktop taskbar."""
    size = QSize(min(1000, max(1, available.width() - 32)),
                 min(640, max(1, available.height() - 64)))
    rect = QRect(available.topLeft(), size)
    rect.moveCenter(available.center())
    return rect


class WindowHeader(QObject):
    """Standalone-only window chrome; the GIS host owns embedded window controls."""
    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        for surface in (widget.title_row, widget.app_mark, widget.app_title, widget):
            surface.installEventFilter(self)

    def toggle_maximized(self):
        self.widget.showNormal() if self.widget.isMaximized() else self.widget.showMaximized()

    def eventFilter(self, watched, event):
        if watched is self.widget:
            if event.type() == QEvent.Type.WindowStateChange:
                maximized = self.widget.isMaximized()
                self.widget.window_maximize.setIcon(icon('restore' if maximized else 'maximize', size=16))
                self.widget.window_maximize.setToolTip('还原' if maximized else '最大化')
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            return True
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            handle = self.widget.windowHandle()
            if handle is not None:
                handle.startSystemMove()
            return True
        return super().eventFilter(watched, event)


def configure_preview_window(widget):
    widget.setProperty('standalonePreview', True)
    widget.pages.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
    widget.pages.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    widget.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    widget.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    widget.setWindowIcon(icon('road', '#1672ed', 32))
    # Lift the one existing logo/title into the outer window, above all pages.
    widget.main_page.layout().removeWidget(widget.title_row)
    widget.main_page.layout().setContentsMargins(36, 0, 36, 8)
    header = HomeSurface(widget)
    header.setObjectName('roadChangeHome')
    header.setFixedHeight(52)
    layout = QVBoxLayout(header)
    layout.setContentsMargins(36, 0, 0, 0)
    layout.addWidget(widget.title_row)
    widget.layout().setSpacing(0)
    widget.layout().insertWidget(0, header)
    widget.title_row.setMinimumHeight(0)
    widget.title_row.setMaximumHeight(52)
    widget.title_row.layout().setContentsMargins(0, 0, 0, 0)
    widget.title_row.layout().setSpacing(8)
    widget.app_mark.setFixedSize(18, 18)
    widget.app_mark.setPixmap(icon('road', '#1672ed', 18).pixmap(18, 18))
    widget.app_title.setStyleSheet('font-size: 18px; font-weight: 600;')
    widget.app_title.setWordWrap(False)
    widget.app_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    widget.window_header_surface = header
    controls = QWidget()
    row = QHBoxLayout(controls)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    for name, text in [('minimize', '最小化'), ('maximize', '最大化'), ('close', '关闭')]:
        button = QToolButton()
        button.setIcon(icon(name, size=16))
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.setFixedSize(40, 52)
        button.setStyleSheet('QToolButton { min-height: 0; padding: 0; border: none; border-radius: 0; background: transparent; } QToolButton:hover { background: #e5e9f1; }')
        if name == 'close':
            button.setStyleSheet(button.styleSheet() + 'QToolButton:hover { background: #e81123; }')
        row.addWidget(button)
        setattr(widget, 'window_' + name, button)
    widget.title_row.layout().addWidget(controls)
    widget._window_header = WindowHeader(widget)
    widget.window_minimize.clicked.connect(widget.showMinimized)
    widget.window_maximize.clicked.connect(widget._window_header.toggle_maximized)
    widget.window_close.clicked.connect(widget.close)
    widget._refresh_appearance()
    widget.pages.setMinimumSize(0, 0)
    widget.setMinimumSize(280, 400)
    widget.main_page.setFocus()


def main():
    app = QApplication(sys.argv)
    plugin = create_plugin()
    widget = plugin.create_widget()
    widget.setWindowTitle(plugin.name)
    configure_preview_window(widget)
    widget.setGeometry(initial_window_geometry(widget.screen().availableGeometry()))
    app.aboutToQuit.connect(plugin.shutdown)
    if "--check" in sys.argv:
        app.processEvents()
        plugin.shutdown()
        widget.close()
        print("UI ready: " + sys.executable)
        return 0
    widget.show()
    # Windows refreshes non-client minimum tracking after changing window flags.
    QTimer.singleShot(0, lambda: widget.setGeometry(initial_window_geometry(widget.screen().availableGeometry())))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
