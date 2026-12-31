import pytest

from hand import DIGITS
from hand_rigger.errors import HandRiggerError
from hand_rigger.scene import builder, tools
from hand_rigger.session import DONE, PLACE, RIG, SETUP, Session


def names(scene, kind):
    return [n.name for n in scene.nodes if n.kind == kind]


def test_setup_follows_the_selection(hand):
    session = hand.session
    session.tick()
    assert not session.view().enabled
    hand.scene.selection = [hand.mesh]
    session.tick()
    assert session.view().enabled and session.mesh_label == "hand_geo"


def test_painting_walks_through_every_landmark(hand):
    session = hand.start()
    assert session.target == "palm" and not session.view().enabled
    seen = []
    while session.target:
        seen.append(session.target)
        hand.paint(session.target)
    assert seen == hand.order
    assert session.view().action == "Continue to rig options"
    assert hand.scene.context == "selectSuperContext"


def test_components_of_other_meshes_are_ignored(hand):
    other = hand.scene.add_mesh("sleeve", [(0, 0, 0)])
    session = hand.start()
    hand.scene.selection = [other + ".f[0]", hand.mesh]
    session.tick()
    assert not session.view().enabled


def test_build_places_joints_inside_the_mesh(hand):
    session = hand.build()
    assert session.step == DONE, session.notice
    assert len(hand.joints()) == 21
    x, y, z = hand.scene.positions("L_hand_index_01_jnt")
    assert (x, z) == pytest.approx(DIGITS["index"][0][::2])
    assert y == pytest.approx(0)  # painted at 0.2, on the skin


def test_guides_moved_by_hand_are_respected(hand):
    session = hand.start(center=False)
    hand.paint_all()
    node = hand.scene.get("L_hand_index_tip_guide")
    node.local[12:15] = [9, 1, 2]
    session.primary()
    session.primary()
    assert hand.scene.positions("L_hand_index_04_jnt") == pytest.approx((9, 1, 2))


def test_undo_steps_back_to_the_lost_landmark(hand):
    session = hand.start()
    hand.paint("palm")
    hand.paint("thumb.base")
    assert session.target == "thumb.tip"
    import maya.cmds as cmds

    cmds.undo()
    session.tick()
    assert session.target == "thumb.base"


def test_clicking_a_dot_replaces_that_guide(hand):
    session = hand.start()
    hand.paint_all()
    session.focus("ring.tip")
    hand.paint("ring.tip")
    assert session.target is None
    assert names(hand.scene, "transform").count("L_hand_ring_tip_guide") == 1


def test_drawing_captures_strokes_by_itself(hand):
    session = hand.start()
    session.set_method(tools.SKETCH)
    hand.paint("palm")
    assert hand.scene.live == hand.mesh
    hand.scene.add_curve([(0, 0, 0), (0.01, 0, 0)])  # a slip of the pen
    session.tick()
    assert session.target == "thumb.curve" and "too short" in session.notice
    for base, tip in DIGITS.values():
        hand.scene.add_curve([tip, base])  # backward on purpose
        assert session.tick()
    assert session.target is None and hand.scene.live is None
    session.primary()
    session.primary()
    assert hand.scene.positions("L_hand_index_01_jnt") == pytest.approx(
        DIGITS["index"][0]
    )
    assert not [n for n in names(hand.scene, "transform") if n.startswith("curve")]


def test_a_stroke_restored_by_undo_is_not_captured_again(hand):
    import maya.cmds as cmds

    session = hand.start()
    session.set_method(tools.SKETCH)
    hand.paint("palm")
    hand.scene.add_curve(DIGITS["thumb"])
    session.tick()
    cmds.undo()
    assert not session.tick()
    assert session.target == "thumb.curve"


def test_unrelated_curves_are_never_touched(hand):
    mine = hand.scene.add_curve([(0, 0, 0), (50, 0, 0)])
    session = hand.start()
    session.set_method(tools.SKETCH)
    hand.paint("palm")
    assert not session.tick()
    assert mine in hand.scene.nodes


def test_clicked_points_become_joints(hand):
    session = hand.start()
    hand.paint("palm")
    session.set_method(tools.POINTS)
    with pytest.raises(HandRiggerError, match="at least two"):
        session.primary()
    clicks = [(1, 0, 1.5), (1.5, 0, 2.2), (2.5, 0, 3)]
    hand.scene.add_curve(clicks, degree=1)
    session.primary()
    assert session.spec.digit("thumb").joints == 3
    assert session.target == "index.curve"


def test_switching_method_keeps_finished_digits(hand):
    session = hand.start()
    for landmark in ("palm", "thumb.base", "thumb.tip", "index.base"):
        hand.paint(landmark)
    session.set_method(tools.SKETCH)
    assert session.target == "index.curve"
    hand.scene.add_curve(DIGITS["index"])
    session.tick()
    assert session.target == "middle.curve"
    assert "index.base" not in session.guides.nodes()


def test_rebuild_replaces_only_our_rig(hand):
    mine = hand.scene.add("my_joint", "joint")
    session = hand.build(mirror=True, ik=True)
    before = len(hand.scene.nodes)
    session.back()
    assert session.view().action == "Rebuild rig"
    session.primary()
    assert len(hand.scene.nodes) == before
    session.back()
    session.spec.mirror = False
    session.primary()
    assert not [n for n in hand.joints() if n.startswith("R_")]
    assert mine in hand.scene.nodes


def test_ik_adds_a_switch_and_handle_per_digit(hand):
    hand.build(ik=True)
    scene = hand.scene
    assert len(names(scene, "ikHandle")) == 5
    assert "indexIK" in scene.get("L_hand_palm_ctl").attrs
    assert scene.positions("L_hand_index_ikh") == pytest.approx(
        scene.positions("L_hand_index_04_jnt")
    )
    assert scene.get("L_hand_index_02_ik").attrs["preferred"] == -10


def test_metacarpals_with_ik(hand):
    session = hand.build(ik=True, metacarpals=True)
    assert session.step == DONE
    assert len(hand.joints()) == 25


def test_controls_can_be_left_out(hand):
    hand.build(controls=False, ik=True)
    assert not [n for n in names(hand.scene, "transform") if n.endswith("_ctl")]


def test_existing_skin_is_extended_not_replaced(hand):
    arm = hand.scene.add("wrist", "joint")
    hand.scene.add("skin", "skinCluster")
    hand.scene.skins["skin"] = {"mesh": hand.mesh, "joints": ["|wrist"]}
    session = hand.build(attach_to="wrist")
    assert "already skinned" in session.notice
    assert len(hand.scene.skins["skin"]["joints"]) == 17  # wrist, palm, 15 bones
    builder.remove_rig("L_hand_rig")
    assert hand.scene.skins["skin"]["joints"] == ["|wrist"]
    assert arm in hand.scene.nodes


def test_name_clash_is_caught_before_anything_changes(hand):
    hand.scene.add("L_hand_palm_jnt", "joint")
    with pytest.raises(HandRiggerError, match="already exists"):
        hand.build()
    assert hand.session.step == RIG
    assert not builder.is_rig("L_hand_rig")


def test_failed_build_is_rolled_back(hand, monkeypatch):
    def explode(*_):
        raise RuntimeError("skin failed")

    monkeypatch.setattr(builder, "bind", explode)
    with pytest.raises(RuntimeError):
        hand.build()
    assert hand.session.step == RIG and not hand.joints()


def test_undoing_the_build_returns_to_options(hand):
    import maya.cmds as cmds

    session = hand.build()
    cmds.undo()
    session.tick()
    assert session.step == RIG and not hand.joints()


def test_settings_are_restored_when_the_panel_closes(hand):
    hand.scene.symmetry = 1
    masks = dict(hand.scene.masks)
    session = hand.start()
    assert hand.scene.masks["polymeshFace"] and not hand.scene.masks["polymeshVertex"]
    assert hand.scene.symmetry == 0 and hand.scene.component_mode
    session.pause()
    assert hand.scene.masks == masks
    assert hand.scene.symmetry == 1 and not hand.scene.component_mode
    assert hand.scene.context == "selectSuperContext"
    assert session.view().action == "Resume painting"


def test_reopening_continues_where_it_stopped(hand):
    hand.start(name="paw")
    hand.paint("palm")
    again = Session()
    again.resume()
    assert again.step == PLACE and again.target == "thumb.base"
    assert again.spec.name == "paw"


def test_new_scene_resets_to_setup(hand):
    session = hand.start()
    hand.scene.nodes = []
    hand.scene.selection = []
    session.tick()
    assert session.step == SETUP and session.guides is None


def test_going_back_to_change_digits_keeps_guides(hand):
    session = hand.start()
    hand.paint_all()
    session.back()
    session.spec.set_digit_names(["thumb", "index", "middle", "ring", "pinky", "extra"])
    session.spec.name = "claw"
    session.primary()
    assert session.target == "extra.base"
    assert hand.scene.find("L_claw_guides")
