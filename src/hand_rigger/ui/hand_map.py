"""A clickable picture of the hand showing what is placed and what is next."""

import math

from ..core.spec import PALM, RIGHT
from ..scene.guides import BASE, CURVE, TIP, key
from .qt import Qt, QtCore, QtGui, QtWidgets, Signal

ACCENT = "#5fb2d9"
DONE = "#7cc47f"
WAITING = "#8c8c8c"
HAND = "#565656"


class HandMap(QtWidgets.QWidget):
    clicked = Signal(str)

    def __init__(self, parent=None):
        super(HandMap, self).__init__(parent)
        self._state = None
        self._digits = []  # (name, is_thumb)
        self._body = (PALM,)
        self._side = ""
        self._done = frozenset()
        self._target = None
        self._labels = {}
        self._hover = None
        self.setMinimumSize(220, 210)
        self.setMouseTracking(True)
        self.setAccessibleName("Hand guide map")

    def show_state(self, body, digits, side, labels, done, target):
        """``labels`` maps every landmark key to a readable name."""
        state = (body, digits, side, labels, done, target)
        if state != self._state:
            self._state = state
            self._body, self._digits, self._side = body, digits, side
            self._labels, self._done, self._target = labels, done, target
            self.update()

    # Geometry, in a unit square with the origin at the top left

    def _shapes(self):
        """Map each digit to its (knuckle, tip), and each body part to its place."""
        fingers = [name for name, is_thumb in self._digits if not is_thumb]
        shapes = {}
        for name, is_thumb in self._digits:
            if is_thumb:
                shapes[name] = ((0.27, 0.70), (0.08, 0.47))
                continue
            t = fingers.index(name) / (len(fingers) - 1.0) if len(fingers) > 1 else 0.5
            lift = math.sin(math.pi * (0.2 + 0.65 * t))
            base = (0.33 + 0.36 * t, 0.54 - 0.06 * lift)
            shapes[name] = (base, (0.26 + 0.56 * t, 0.32 - 0.24 * lift))
        if self._side == RIGHT:
            shapes = {
                n: tuple((1.0 - x, y) for x, y in points) for n, points in shapes.items()
            }
        body = dict(zip(self._body, ((0.5, 0.86), (0.5, 1.15), (0.5, 1.42))))
        # Shrink the hand to leave room for an arm below it.
        size = {1: 1.0, 2: 0.8, 3: 0.66}[len(self._body)]

        def fit(point):
            return (0.5 + (point[0] - 0.5) * size, point[1] * size)

        return (
            {name: fit(point) for name, point in body.items()},
            {name: (fit(base), fit(tip)) for name, (base, tip) in shapes.items()},
        )

    def _to_widget(self, point):
        extent = min(self.width(), self.height())
        left = (self.width() - extent) / 2.0
        top = (self.height() - extent) / 2.0
        return QtCore.QPointF(left + point[0] * extent, top + point[1] * extent)

    def _dots(self):
        body, shapes = self._shapes()
        dots = {name: self._to_widget(point) for name, point in body.items()}
        for name, (base, tip) in shapes.items():
            dots[key(name, BASE)] = self._to_widget(base)
            dots[key(name, TIP)] = self._to_widget(tip)
        return dots

    def _is_target(self, landmark):
        if self._target is None:
            return False
        digit, _, part = self._target.partition(".")
        return landmark == self._target or (
            part == CURVE and landmark.partition(".")[0] == digit
        )

    def _landmark_at(self, position):
        def gap(item):
            offset = item[1] - position
            return math.hypot(offset.x(), offset.y())

        name, point = min(self._dots().items(), key=gap)
        return name if gap((name, point)) < 16 else None

    # Events

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        extent = min(self.width(), self.height())
        dots = self._dots()

        # Joined strokes in one color read as a single hand silhouette.
        pen = QtGui.QPen(QtGui.QColor(HAND))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setWidthF(extent * min(0.11, 0.42 / max(len(self._digits), 1)))
        painter.setPen(pen)
        painter.setBrush(QtGui.QColor(HAND))
        bases = [dots[key(name, BASE)] for name, _ in self._digits]
        painter.drawPolygon(QtGui.QPolygonF(bases + [dots[PALM]]))
        for a, b in zip(self._body, self._body[1:]):
            painter.drawLine(dots[a], dots[b])
        for name, _ in self._digits:
            painter.drawLine(dots[key(name, BASE)], dots[key(name, TIP)])

        radius = max(5.0, extent * min(0.028, 0.2 / max(len(self._digits), 1)))
        for landmark, point in dots.items():
            if self._is_target(landmark):
                self._draw_ring(painter, point, radius)
            elif landmark in self._done:
                self._draw_check(painter, point, radius)
            else:
                pen = QtGui.QPen(QtGui.QColor(WAITING), 1.5)
                painter.setPen(pen)
                painter.setBrush(QtGui.QColor("#333333"))
                painter.drawEllipse(point, radius * 0.8, radius * 0.8)
            if landmark == self._hover:
                painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.5))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(point, radius + 4, radius + 4)

    @staticmethod
    def _draw_ring(painter, point, radius):
        painter.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 2.5))
        painter.setBrush(QtGui.QColor("#2b2b2b"))
        painter.drawEllipse(point, radius + 1, radius + 1)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QtGui.QColor(ACCENT))
        painter.drawEllipse(point, radius * 0.5, radius * 0.5)

    @staticmethod
    def _draw_check(painter, point, radius):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QtGui.QColor(DONE))
        painter.drawEllipse(point, radius, radius)
        painter.setPen(QtGui.QPen(QtGui.QColor("#1f2f20"), 2))
        painter.drawPolyline(
            QtGui.QPolygonF(
                [
                    point + QtCore.QPointF(-radius * 0.45, 0),
                    point + QtCore.QPointF(-radius * 0.1, radius * 0.4),
                    point + QtCore.QPointF(radius * 0.5, -radius * 0.4),
                ]
            )
        )

    def mouseMoveEvent(self, event):
        hover = self._landmark_at(QtCore.QPointF(event.pos()))
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.PointingHandCursor if hover else Qt.ArrowCursor)
            self.setToolTip("Place " + self._labels[hover] if hover else "")
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def mousePressEvent(self, event):
        landmark = self._landmark_at(QtCore.QPointF(event.pos()))
        if landmark and event.button() == Qt.LeftButton:
            self.clicked.emit(landmark)
