from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPixmapItem
from ..theme import BONE, GEL, ION, SMOKE, TEXT


# Bones sit on top of the artwork, so they're always see-through: the PNG
# underneath stays readable at every thickness. The selected bone is a bit
# firmer so it still stands out.
BONE_ALPHA = 150
BONE_SELECTED_ALPHA = 200


def bone_pen(colour: QColor, width: float, selected: bool = False) -> QPen:
    """Pen for drawing a bone: `colour` at the fixed bone transparency.
    A selected bone is drawn a little wider (about a quarter, at least 1)."""
    tinted = QColor(colour)
    tinted.setAlpha(BONE_SELECTED_ALPHA if selected else BONE_ALPHA)
    return QPen(tinted, width + max(1.0, width * 0.25) if selected else width)


class BoneItem(QGraphicsLineItem):
    def __init__(self, bone_id: str, width: float = 4.0, parent=None):
        super().__init__(parent)
        self.bone_id = bone_id
        self.setPen(bone_pen(BONE, width))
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


_TINTED: dict[tuple[str, int, float], QPixmap] = {}


def tinted_pixmap(path: str, tint: QColor, strength: float = 0.85) -> QPixmap:
    """The image at `path` washed with `tint` (transparency kept), made once
    and cached. Used for onion-skin ghosts in place of a per-item
    QGraphicsColorizeEffect, which re-rendered offscreen on every repaint and
    drew unreliably on the OpenGL canvas."""
    key = (path, tint.rgba(), strength)
    pixmap = _TINTED.get(key)
    if pixmap is None:
        image = QImage(path).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        if not image.isNull():
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
            wash = QColor(tint)
            wash.setAlphaF(strength)
            painter.fillRect(image.rect(), wash)
            painter.end()
        pixmap = QPixmap.fromImage(image)
        _TINTED[key] = pixmap
    return pixmap


class ImageLayerItem(QGraphicsPixmapItem):
    def __init__(self, image_id: str, path: str, parent=None, pixmap: QPixmap | None = None):
        super().__init__(pixmap if pixmap is not None else QPixmap(path), parent)
        self.image_id = image_id
        self.setTransformationMode(Qt.SmoothTransformation)
        self.setShapeMode(QGraphicsPixmapItem.BoundingRectShape)
        self._alpha_image: QImage | None = None

    def opaque_at(self, item_pos, min_alpha: int = 16) -> bool:
        """True if the pixel under `item_pos` (item coordinates) is visible.
        Used for hit-testing so a layer's transparent areas let clicks fall
        through to whatever is beneath. The pixel data is read once, lazily."""
        if self._alpha_image is None:
            self._alpha_image = self.pixmap().toImage()
        image = self._alpha_image
        offset = self.offset()
        # Pixmaps may carry a device pixel ratio; image pixels are physical.
        ratio = image.devicePixelRatio() or 1.0
        x = int((item_pos.x() - offset.x()) * ratio)
        y = int((item_pos.y() - offset.y()) * ratio)
        if not (0 <= x < image.width() and 0 <= y < image.height()):
            return False
        return image.pixelColor(x, y).alpha() >= min_alpha
