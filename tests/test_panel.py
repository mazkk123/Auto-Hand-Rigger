import pytest

pytest.importorskip("PySide6")

from hand_rigger.ui.panel import Panel  # noqa: E402
from hand_rigger.ui.qt import QtWidgets  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def panel(app, hand):
    panel = Panel(hand.session)
    panel.show()
    yield panel
    panel.close()


def test_whole_flow_by_clicking(panel, hand):
    assert not panel._primary.isEnabled()
    hand.scene.selection = [hand.mesh]
    panel._tick()
    panel._primary.click()
    assert panel._pages.currentIndex() == 1
    while hand.session.target:
        i = hand.order.index(hand.session.target) * 2
        hand.scene.selection = ["{}.f[{}]".format(hand.mesh, i)]
        panel._tick()
        panel._primary.click()
    panel._primary.click()
    panel._count_boxes["index"].setValue(5)
    panel._options["bind"].setChecked(False)
    panel._primary.click()
    assert panel._title.text() == "Rig built", panel._notice.text()
    assert "L_hand_index_05_jnt" in hand.joints() and not hand.scene.skins


def test_errors_stay_visible_until_the_next_action(panel, hand):
    hand.scene.selection = [hand.mesh]
    panel._tick()
    panel._name.setText("")
    panel._name_changed("")
    panel._primary.click()
    panel._tick()
    assert panel._notice.isVisible() and "name" in panel._notice.text()
    panel._name_changed("hand")
    panel._primary.click()
    assert not panel._notice.isVisible()


def test_custom_digits(panel, hand):
    assert not panel._digits.isVisible()
    panel._preset.setCurrentIndex(4)
    panel._preset_changed(4)
    assert panel._digits.isVisible()
    panel._digits_changed("a, b, c, d, e, f")
    assert len(hand.session.spec.digits) == 6


def test_hiding_the_panel_puts_the_tool_down(panel, hand):
    hand.start()
    assert hand.scene.context == "handRiggerPaintCtx"
    panel.hide()
    assert hand.scene.context == "selectSuperContext"
    assert not panel._timer.isActive()


def test_auto_ik_can_be_overridden_and_undone(panel, hand):
    hand.start()
    hand.paint_all()
    panel._tick()
    panel._primary.click()
    assert panel._ik_boxes["index"].isChecked()
    panel._count_boxes["index"].setValue(7)
    assert not panel._ik_boxes["index"].isChecked()  # too long for one pole
    panel._ik_boxes["index"].click()
    assert hand.session.spec.digit("index").ik is True
    panel._undo.click()
    assert not panel._ik_boxes["index"].isChecked()
    panel._undo.click()
    assert panel._count_boxes["index"].value() == 4
