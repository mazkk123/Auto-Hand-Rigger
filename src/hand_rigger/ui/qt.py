"""One import for both Qt bindings: PySide6 (Maya 2025+) and PySide2 (2022-2024)."""

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import isValid, wrapInstance
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import isValid, wrapInstance

Signal = QtCore.Signal
Qt = QtCore.Qt

__all__ = ["Qt", "QtCore", "QtGui", "QtWidgets", "Signal", "isValid", "wrapInstance"]
