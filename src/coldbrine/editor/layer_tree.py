"""The Layers panel's tree. Images are listed front-to-back (top row = closest
to the viewer) and can be dragged up or down to restack them; every other row
(bones, pivots, groups) is not draggable and nothing can be dropped outside the
Images group.

The tree never moves rows itself: a drop only works out the new front-to-back
order of image ids and emits `images_reordered`; the editor restacks the
project and rebuilds the tree from the model, so the list can't drift from the
real stacking order.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from ..theme import PLASMA

IMAGES_GROUP = ("layer-group", "Images")


def _is_image(item: QTreeWidgetItem | None) -> bool:
    return item is not None and (item.data(0, Qt.UserRole) or (None,))[0] == "image"


def _is_images_group(item: QTreeWidgetItem | None) -> bool:
    return item is not None and item.data(0, Qt.UserRole) == IMAGES_GROUP


class LayerTree(QTreeWidget):
    images_reordered = Signal(list)  # image ids, front (top row) to back

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDropIndicatorShown(False)  # drawn in paintEvent instead — see _slot
        self._line_y: int | None = None

    # -- helpers ------------------------------------------------------------

    def _image_rows(self) -> list[QTreeWidgetItem]:
        for i in range(self.topLevelItemCount()):
            group = self.topLevelItem(i)
            if _is_images_group(group):
                return [group.child(j) for j in range(group.childCount())]
        return []

    def _dragged(self) -> list[QTreeWidgetItem]:
        selected = self.selectedItems()
        return [it for it in self._image_rows() if it in selected] if all(_is_image(it) for it in selected) else []

    def _slot(self, pos) -> tuple[QTreeWidgetItem | None, bool]:
        """(row under `pos`, True if the drop goes above it). Decided here
        rather than by Qt's drop indicator, which calls the middle of a row
        "onto" it and would refuse the drop."""
        item = self.itemAt(pos)
        if _is_image(item):
            return item, pos.y() < self.visualItemRect(item).center().y()
        if _is_images_group(item):
            return item, True
        return None, True

    def _set_line(self, y: int | None) -> None:
        if y != self._line_y:
            self._line_y = y
            self.viewport().update()

    # -- drag and drop --------------------------------------------------------

    def startDrag(self, supported_actions) -> None:
        if self._dragged():
            super().startDrag(supported_actions)

    def dragMoveEvent(self, event) -> None:
        super().dragMoveEvent(event)  # keeps edge auto-scroll working
        target, above = self._slot(event.position().toPoint())
        if target is None or not self._dragged():
            self._set_line(None)
            event.ignore()
            return
        if _is_images_group(target):
            rows = self._image_rows()
            y = self.visualItemRect(rows[0]).top() if rows else None
        else:
            rect = self.visualItemRect(target)
            y = rect.top() if above else rect.bottom()
        self._set_line(y)
        event.setDropAction(Qt.MoveAction)
        event.accept()

    def dragLeaveEvent(self, event) -> None:
        self._set_line(None)
        super().dragLeaveEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._line_y is not None:
            painter = QPainter(self.viewport())
            painter.setPen(QPen(PLASMA, 2))
            painter.drawLine(0, self._line_y, self.viewport().width(), self._line_y)

    def dropEvent(self, event) -> None:
        dragged = self._dragged()
        target, above = self._slot(event.position().toPoint())
        self._set_line(None)
        # Qt must not move the rows itself — the editor rebuilds them from the model.
        event.setDropAction(Qt.IgnoreAction)
        event.accept()
        if not dragged or target is None or target in dragged:
            return
        rows = self._image_rows()
        before = [it.data(0, Qt.UserRole)[1] for it in rows]
        rest = [it for it in rows if it not in dragged]
        at = 0 if _is_images_group(target) else rest.index(target) + (0 if above else 1)
        order = rest[:at] + dragged + rest[at:]
        after = [it.data(0, Qt.UserRole)[1] for it in order]
        if after != before:
            QTimer.singleShot(0, lambda: self.images_reordered.emit(after))
