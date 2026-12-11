"""Small local vector icons for the embedded home page only."""
from PySide6.QtCore import QByteArray, Qt, QRectF
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel

PATHS = {
 'back': '<path d="M20 12H4m7-7-7 7 7 7"/>',
 'calendar': '<rect x="4" y="5" width="16" height="16" rx="2"/><path d="M4 10h16M8 3v5M16 3v5"/>',
 'pin': '<path d="M12 22S4 15 4 9a8 8 0 0 1 16 0c0 6-8 13-8 13z"/><circle cx="12" cy="9" r="3"/>',
 'tag': '<path d="m3 12 9-9h9v9l-9 9z"/><circle cx="17" cy="7" r="1"/>',
 'trash': '<path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7"/>',
 'minimize': '<path d="M5 16h14"/>',
 'maximize': '<rect x="5" y="5" width="14" height="14"/>',
 'restore': '<path d="M8 5h11v11M5 8h11v11H5z"/>',
 'close': '<path d="m6 6 12 12M18 6 6 18"/>',
 'right': '<path d="m9 5 7 7-7 7"/>',
 'down': '<path d="m5 9 7 7 7-7"/>',
 'folder': '<path d="M3 6h7l2 3h9v11H3z"/><path d="M3 6V4h7l2 2h8v3"/>',
 'layers': '<path d="m12 3 10 5-10 5L2 8zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
 'data': '<ellipse cx="12" cy="5" rx="7" ry="3"/><path d="M5 5v14c0 4 14 4 14 0V5M5 12c0 4 14 4 14 0"/>',
 'switch': '<path d="M4 8h15l-4-4M20 16H5l4 4M19 8l-4 4M5 16l4-4"/>',
 'rerun': '<path d="M19 8a8 8 0 1 0 1 9M19 3v5h-5"/>',
 'settings': '<path d="m9 3-1 3-3 1-1 3 2 2-2 3 2 3 3-1 2 3 3-1 1-3 3-1 1-3-2-2 1-3-3-2-3 1z"/><circle cx="12" cy="12" r="3"/>',
 'chart': '<rect x="3" y="13" width="4" height="8" rx="1"/><rect x="10" y="4" width="4" height="17" rx="1"/><rect x="17" y="9" width="4" height="12" rx="1"/>',
 'target': '<circle cx="11" cy="13" r="8"/><circle cx="11" cy="13" r="4"/><path d="m11 13 9-9M16 3v5h5"/>',
 'log': '<path d="M6 2h9l4 4v16H6zM14 2v5h5M9 12h7M9 16h5"/>',
 'road': '<path d="M6 21c-2-8 9-10 8-18M15 21c-1-7 8-11 7-18M10 20l1-4m2-3 2-3m2-3 1-4"/>',
}

def icon(name, color='#566174', size=22):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</g></svg>'
    pix=QPixmap(size*2,size*2);pix.fill(Qt.GlobalColor.transparent);pix.setDevicePixelRatio(2)
    painter=QPainter(pix);QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size, size));painter.end()
    return QIcon(pix)

def icon_label(name, size=22, color='#566174'):
    value=QLabel();value.setPixmap(icon(name,color,size).pixmap(size,size));value.setFixedSize(size,size)
    return value
