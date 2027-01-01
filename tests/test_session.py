import math

import pytest

import fake_maya

from hand import DIGITS
from hand_rigger.core import plan as planning
from hand_rigger.core.spec import HandSpec
from hand_rigger.errors import HandRiggerError
from hand_rigger.scene import builder, skin, tools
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
    assert seen == [m for m in hand.order if m not in ("elbow", "shoulder")]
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
    assert len(hand.joints()) == 22  # with the root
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
    assert len(hand.joints()) == 26


def test_controls_can_be_left_out(hand):
    hand.build(controls=False, ik=True)
    assert not [n for n in names(hand.scene, "transform") if n.endswith("_ctl")]


def skinned_arm(hand, weight=0.8):
    """A mesh already skinned to an arm, with the hand weighted to the wrist."""
    scene = hand.scene
    arm = scene.add("L_forearm", "joint")
    wrist = scene.add("L_wrist", "joint", arm)
    scene.add("skin", "skinCluster")
    paths = [scene.path(arm), scene.path(wrist)]
    count = len(hand.landmarks) * 2
    scene.skins["skin"] = {
        "mesh": hand.mesh,
        "joints": list(paths),
        "weights": {
            "{}.vtx[{}]".format(hand.mesh, i): {
                paths[0]: 1 - weight,
                paths[1]: weight,
            }
            for i in range(count)
        },
    }
    return paths


def test_hand_takes_over_the_wrist_weight_only(hand):
    forearm, wrist = skinned_arm(hand)
    session = hand.build(attach_to="L_wrist")
    assert "vertices moved" in session.notice
    weights = hand.scene.skins["skin"]["weights"]

    def at(landmark):
        i = hand.order.index(landmark) * 2
        return weights["{}.vtx[{}]".format(hand.mesh, i)]

    tip = at("index.tip")
    assert tip[wrist] == 0 and tip[forearm] == pytest.approx(0.2)
    assert sum(tip.values()) == pytest.approx(1)
    assert max(tip, key=tip.get).endswith("L_hand_index_03_jnt")
    assert at("elbow") == {forearm: pytest.approx(0.2), wrist: 0.8}


def test_skeleton_goes_under_the_chosen_joint(hand):
    _, wrist = skinned_arm(hand)
    hand.build(attach_to="L_wrist")
    palm = hand.scene.get("L_hand_palm_jnt")
    assert hand.scene.path(palm.parent) == wrist
    assert not hand.scene.find("hand_root_jnt")
    builder.remove_rig("L_hand_rig")
    assert not hand.joints() and hand.scene.find("L_wrist")
    assert len(hand.scene.skins["skin"]["joints"]) == 2


def test_skin_without_a_parent_joint_is_left_as_it_was(hand):
    skinned_arm(hand)
    before = repr(hand.scene.skins["skin"]["weights"])
    session = hand.build()
    assert "zero weight" in session.notice
    assert repr(hand.scene.skins["skin"]["weights"]) == before


def test_both_hands_share_one_root(hand):
    hand.build(mirror=True)
    for palm in ("L_hand_palm_jnt", "R_hand_palm_jnt"):
        assert hand.scene.get(palm).parent.name == "hand_root_jnt"
    builder.remove_rig("L_hand_rig")
    assert hand.scene.find("hand_root_jnt")  # the right hand still needs it
    builder.remove_rig("R_hand_rig")
    assert not hand.scene.find("hand_root_jnt") and not hand.joints()


def test_full_arm_chain_and_ik(hand):
    session = hand.build(arm="arm")
    assert session.step == DONE
    assert hand.scene.path(hand.scene.get("L_hand_palm_jnt")) == (
        "|hand_skeleton|hand_root_jnt|L_hand_shoulder_jnt|L_hand_elbow_jnt"
        "|L_hand_palm_jnt"
    )
    assert "armIK" in hand.scene.get("L_hand_arm_settings").attrs
    assert hand.scene.positions("L_hand_arm_ikh") == pytest.approx((0, 0.2, 0), abs=0.3)
    assert hand.scene.positions("L_hand_palm_ctl") == pytest.approx(
        hand.scene.positions("L_hand_palm_jnt")
    )


@pytest.mark.parametrize("options", [{"arm": "forearm"}, {"arm": "arm", "ik": False}])
def test_arm_without_ik(hand, options):
    hand.build(**options)
    assert not hand.scene.find("L_hand_arm_settings")
    assert hand.scene.get("L_hand_elbow_ctl")


@pytest.mark.parametrize("ik", [True, False])
def test_controls_never_drive_their_own_parents(hand, ik):
    """Sliders that move a node above their own control make a cycle."""
    hand.build(arm="arm", ik=ik, metacarpals=True)
    scene = hand.scene
    drivers = {}
    for (node, _), (source, _) in scene.connections.items():
        if node.name != "L_hand_rig":  # only records which nodes belong to it
            drivers.setdefault(node, set()).add(source)
    for node in scene.nodes:
        if node.parent:
            drivers.setdefault(node, set()).add(node.parent)
        if node.kind == "constraint":
            # The constraint moves the node it sits under.
            drivers[node].discard(node.parent)
            drivers.setdefault(node.parent, set()).add(node)
            drivers[node] |= {scene.get(t) for t in node.attrs["targets"]}
    done, active = set(), set()

    def visit(node):
        assert node not in active, "cycle through " + node.name
        if node in done:
            return
        active.add(node)
        for driver in drivers.get(node, ()):
            visit(driver)
        active.remove(node)
        done.add(node)

    for node in list(drivers):
        visit(node)


@pytest.mark.parametrize("template", ["unreal", "{type}_{side}_{part}"])
def test_whole_rig_follows_the_convention(hand, template):
    session = hand.build(naming_template=template, arm="arm", mirror=True)
    assert session.step == DONE
    joints = [n.name for n in hand.scene.nodes if n.kind == "joint"]
    if template == "unreal":
        assert {"root", "upperarm_l", "lowerarm_l", "hand_l", "index_01_r"} <= set(joints)
    else:
        assert all(n.startswith(("jnt_", "ik_")) for n in joints)


def test_preview_is_live_and_leaves_nothing_behind(hand):
    session = hand.start()
    hand.paint_all()
    before, undos = len(hand.scene.nodes), len(hand.scene.undo_stack)
    session.primary()

    def preview():
        return [n for n in hand.scene.nodes if n.name.startswith("handRiggerPreview_")]

    assert session.step == RIG and len(preview()) == 21 and hand.scene.xray
    session.spec.digit("index").joints = 6
    session.tick()
    assert len(preview()) == 23
    session.set_fist(5)
    assert -45 in [n.attrs.get("rotateZ") for n in preview()]
    assert len(hand.scene.undo_stack) == undos and hand.scene.recording
    session.back()
    assert len(hand.scene.nodes) == before and not hand.scene.xray


def test_preview_explains_guides_that_cannot_work(hand):
    session = hand.start()
    hand.paint_all()
    node = hand.scene.get("L_hand_index_base_guide")
    node.local = list(hand.scene.get("L_hand_index_tip_guide").local)
    session.primary()
    assert "on top of each other" in session.view().text
    assert not session.view().enabled


def test_undo_restores_rig_options(hand):
    session = hand.start()
    hand.paint_all()
    session.primary()
    session.spec.mirror = True
    session.save_options()
    session.undo()
    assert session.spec.mirror is False and session.spec_version == 1
    session.undo()  # the last guide
    assert session.step == PLACE and session.target == "pinky.tip"


def test_name_clash_is_caught_before_anything_changes(hand):
    hand.scene.add("L_hand_palm_jnt", "joint")
    with pytest.raises(HandRiggerError, match="already exists"):
        hand.build()
    assert hand.session.step == RIG
    assert not builder.is_rig("L_hand_rig")


def test_failed_build_is_rolled_back(hand, monkeypatch):
    def explode(*_, **__):
        raise RuntimeError("skin failed")

    monkeypatch.setattr(skin, "bind", explode)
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


def rotation(axis, degrees):
    """A row-major 4x4 rotation about X, Y or Z."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    a, b = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[axis]
    m = list(fake_maya.IDENTITY)
    m[a * 4 + a] = m[b * 4 + b] = c
    m[a * 4 + b], m[b * 4 + a] = s, -s
    return m


def test_twist_joints_hang_from_the_elbow(hand):
    session = hand.build(arm="forearm", center=False)
    assert session.step == DONE and hand.scene.plugins == ["quatNodes"]
    wrist = hand.scene.positions("L_hand_palm_jnt")
    elbow = hand.scene.positions("L_hand_elbow_jnt")
    for i in (1, 2, 3):
        name = "L_hand_elbow_twist_0{}_jnt".format(i)
        node = hand.scene.get(name)
        assert node.parent.name == "L_hand_elbow_jnt"
        x = elbow[0] + (wrist[0] - elbow[0]) * i / 3
        assert hand.scene.positions(name)[0] == pytest.approx(x)
        share = "L_hand_elbow_twist_0{}_share".format(i)
        assert hand.scene.get(share).attrs["input2X"] == pytest.approx(i / 3)


@pytest.mark.parametrize("bend", [0, 40, -70])
def test_twist_reads_roll_but_not_bend(hand, bend):
    """Work the node network out by hand for a wrist that bends and rolls.

    The bend is square to the forearm, so that it holds no roll of its own.
    """
    hand.build(arm="forearm")
    scene = hand.scene
    change = scene.get("L_hand_elbow_twist_change")
    rest_inverse = list(change.attrs["matrixIn[0]"])
    assert scene.connections[(change, "matrixIn[1]")][0].name == "L_hand_palm_jnt"
    rest = scene.get("L_hand_palm_jnt").local
    pose = fake_maya.multiply(
        fake_maya.multiply(rest, rotation("z", bend)), rotation("x", 50)
    )
    m = fake_maya.multiply(rest_inverse, pose)
    w = math.sqrt(max(1 + m[0] + m[5] + m[10], 0)) / 2
    x = (m[6] - m[9]) / (4 * w)
    assert math.degrees(2 * math.atan2(x, w)) == pytest.approx(50)


def test_forearm_weight_is_spread_along_the_twist_joints(hand):
    hand.build(arm="forearm")
    scene = hand.scene
    data = scene.skins["skinCluster1"]
    assert len(data["joints"]) == 20  # elbow, palm, 15 finger bones, 3 twists
    # The fake does not compute weights, so give the forearm some and spread it.
    points = scene.get("hand_geoShape").points
    points[0], points[1] = (-5.0, 0.2, 0.0), (-12.0, 0.2, 0.0)
    elbow = scene.path(scene.get("L_hand_elbow_jnt"))
    vertices = ["{}.vtx[{}]".format(hand.mesh, i) for i in (0, 1)]
    data["weights"] = {vertex: {elbow: 0.6, "other": 0.4} for vertex in vertices}

    class Maker(object):
        pass

    spec = HandSpec(arm="forearm", center=False)
    Maker.plan = planning.make_plan(
        spec, (0, 0, 0), {k: list(p) for k, p in DIGITS.items()}, None, [(-10, 0, 0)]
    )
    Maker.joint_name = staticmethod(lambda j: Maker.plan.name(j.part, "jnt"))
    assert skin.spread_twist(hand.mesh, "skinCluster1", Maker) == 1
    halfway, behind = (data["weights"][vertex] for vertex in vertices)
    assert sum(halfway.values()) == pytest.approx(1)
    assert halfway["other"] == 0.4 and halfway[elbow] == 0
    spread = {k.split("|")[-1]: round(w, 3) for k, w in halfway.items() if w}
    assert spread == {
        "other": 0.4,
        "L_hand_elbow_twist_01_jnt": 0.3,
        "L_hand_elbow_twist_02_jnt": 0.3,
    }
    assert behind == {elbow: 0.6, "other": 0.4}


@pytest.mark.parametrize("options", [{"twists": 0, "arm": "arm"}, {"arm": "hand"}])
def test_twists_are_optional(hand, options):
    hand.build(**options)
    assert not [n for n in hand.scene.nodes if "twist" in n.name.lower()]
    assert not hand.scene.plugins
