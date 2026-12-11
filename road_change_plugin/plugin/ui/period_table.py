"""Whole-row drag requests; the owning draft applies changes after validation."""
from PySide6.QtCore import Qt,Signal,QMimeData
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QTableWidget,QAbstractItemView


class PeriodTable(QTableWidget):
    move_requested=Signal(int,int)

    def __init__(self):
        super().__init__(0,3)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._drag_row=-1

    def startDrag(self, supported):
        self._drag_row=self.currentRow()
        if self._drag_row<0:return
        drag=QDrag(self);mime=QMimeData();mime.setText(self.item(self._drag_row,0).text());drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._drag_row=-1

    def dragEnterEvent(self,event):
        if event.source() is self:event.acceptProposedAction()
        else:event.ignore()

    def dragMoveEvent(self,event):
        if event.source() is self:
            super().dragMoveEvent(event)
            event.acceptProposedAction()
        else:event.ignore()

    def dropEvent(self,event):
        if event.source() is not self or self._drag_row<0:
            event.ignore();return
        position=event.position().toPoint();index=self.indexAt(position)
        target=index.row() if index.isValid() else self.rowCount()
        if index.isValid() and position.y()>self.visualRect(index).center().y():target+=1
        if target>self._drag_row:target-=1
        target=max(0,min(target,self.rowCount()-1))
        self.move_requested.emit(self._drag_row,target)
        event.acceptProposedAction()
