"""Puts the panel in a Maya workspace control so it docks like any other panel."""

import os

from maya import OpenMayaUI, cmds

from .panel import Panel
from .qt import QtWidgets, isValid, wrapInstance

CONTROL = "handRiggerWorkspaceControl"
_SOURCE = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))

# Maya saves this with the workspace and runs it on startup, before anything
# else has had the chance to put the tool on the path.
_UI_SCRIPT = (
    "import sys; p = {!r}; p in sys.path or sys.path.insert(0, p); "
    "from hand_rigger.ui import dock; dock.restore()"
).format(_SOURCE.replace("\\", "/"))

_panel = None


def launch():
    """Open the panel, or bring it forward if it is already open."""
    if cmds.workspaceControl(CONTROL, exists=True):
        if _panel is not None and isValid(_panel):
            cmds.workspaceControl(CONTROL, edit=True, restore=True)
            return _panel
        cmds.deleteUI(CONTROL)
    cmds.workspaceControl(
        CONTROL,
        label="Hand Rigger",
        dockToMainWindow=("right", True),
        initialWidth=340,
        minimumWidth=300,
        retain=False,
        loadImmediately=True,
        uiScript=_UI_SCRIPT,
    )
    return _panel


def restore():
    """Fill the workspace control. Called by Maya through the UI script."""
    global _panel
    pointer = OpenMayaUI.MQtUtil.findControl(CONTROL)
    parent = wrapInstance(int(pointer), QtWidgets.QWidget)
    _panel = Panel(parent=parent)
    parent.layout().addWidget(_panel)
    return _panel
