"""Docking and the drag-and-drop installer, with a real Qt parent widget."""

import importlib.util
import pathlib
import sys

import pytest

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402

import fake_maya  # noqa: E402
from hand_rigger.ui.qt import QtWidgets  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def maya_ui(hand, monkeypatch):
    """Just enough of Maya's UI commands to open a workspace control."""
    import maya
    import maya.cmds as cmds

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ui = type("UI", (), {"app": app, "control": None, "buttons": [], "calls": []})()

    def check(name, flags):
        if fake_maya.FLAGS:
            assert not set(flags) - fake_maya.FLAGS[name]

    def workspace_control(name, **k):
        check("workspaceControl", k)
        ui.calls.append(k)
        if k.get("exists"):
            return ui.control is not None
        if not k.get("edit"):
            ui.control = QtWidgets.QWidget()
            QtWidgets.QVBoxLayout(ui.control)
            exec(k["uiScript"], {})

    def shelf_button(*names, **k):
        check("shelfButton", k)
        if k.get("query"):
            return "handRigger"
        ui.buttons.append(k)

    def delete_ui(name):
        if name == "handRiggerWorkspaceControl":
            shiboken6.delete(ui.control)
            ui.control = None
        else:
            ui.buttons.pop()

    for name, value in {
        "workspaceControl": workspace_control,
        "shelfButton": shelf_button,
        "deleteUI": delete_ui,
        "tabLayout": lambda *a, **k: "Custom",
        "shelfLayout": lambda *a, **k: ["b"] * len(ui.buttons),
        "objectTypeUI": lambda name: "shelfButton",
    }.items():
        monkeypatch.setattr(cmds, name, value, raising=False)
    pointer = staticmethod(lambda name: shiboken6.getCppPointer(ui.control)[0])
    open_maya_ui = type("OpenMayaUI", (), {})
    open_maya_ui.MQtUtil = type("MQtUtil", (), {"findControl": pointer})
    monkeypatch.setattr(maya, "OpenMayaUI", open_maya_ui, raising=False)
    monkeypatch.setattr(maya, "mel", type("mel", (), {"eval": str}), raising=False)
    saved = {n: m for n, m in sys.modules.items() if n.startswith("hand_rigger")}
    yield ui
    if ui.control:
        shiboken6.delete(ui.control)
    for name in [n for n in sys.modules if n.startswith("hand_rigger")]:
        del sys.modules[name]
    sys.modules.update(saved)


def test_drop_installs_one_button_and_docks_the_panel(maya_ui):
    path = ROOT / "drag_into_maya.py"
    spec = importlib.util.spec_from_file_location("drag_into_maya", path)
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)

    installer.onMayaDroppedPythonFile()
    installer.onMayaDroppedPythonFile()  # updating must not add a second button
    assert len(maya_ui.buttons) == 1
    assert maya_ui.control.layout().count() == 1

    exec(maya_ui.buttons[0]["command"], {})  # already open: brought forward
    assert maya_ui.calls[-1] == {"edit": True, "restore": True}
    assert maya_ui.control.layout().count() == 1
