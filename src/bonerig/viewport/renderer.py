from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPixmapItem
from ..theme import BONE, GEL, ION, SMOKE, TEXT


class BoneItem(QGraphicsLineItem):
    def __init__(self, bone_id: str, parent=None):
        super().__init__(parent)
        self.bone_id = bone_id
        self.setPen(QPen(BONE, 4))
        self.setFlag(QGraphicsLineItem.ItemIsSelectable, True)


class TendonItem(QGraphicsLineItem):
    def __init__(self, bone_id: str, parent=None):
        super().__init__(parent)
        self.bone_id = bone_id
        pen = QPen(SMOKE, 1.5)
        pen.setStyle(Qt.DashLine)
        self.setPen(pen)


class PivotItem(QGraphicsEllipseItem):
    def __init__(self, pivot_id: str, radius=7.0, helper=False, parent=None):
        super().__init__(-radius, -radius, radius * 2, radius * 2, parent)
        self.pivot_id = pivot_id
        self.setBrush(QBrush(SMOKE if helper else ION))
        self.setPen(QPen(TEXT, 1 if helper else 2))


class LengthHandleItem(QGraphicsEllipseItem):
    def __init__(self, bone_id: str, radius=6.0, parent=None):
        super().__init__(-radius, -radius, radius * 2, radius * 2, parent)
        self.bone_id = bone_id
        self.setBrush(QBrush(GEL))
        self.setPen(QPen(TEXT, 1))


class ImageLayerItem(QGraphicsPixmapItem):
    def __init__(self, image_id: str, path: str, parent=None):
        super().__init__(QPixmap(path), parent)
        self.image_id = image_id
        self.setTransformationMode(Qt.SmoothTransformation)
        self.setShapeMode(QGraphicsPixmapItem.BoundingRectShape)
