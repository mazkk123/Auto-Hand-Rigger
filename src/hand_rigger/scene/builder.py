"""Creates, checks and removes rigs.

A build makes two things:

* the skeleton: root joint > shoulder > elbow > palm > digits. The root joint is
  shared by every hand with the same rig name. If the user picks an existing
  joint, the skeleton goes under that instead, so there is only ever one root;
* one rig group per hand, holding controls and helpers, which drives it.
"""

from maya import cmds

from ..core import plan as planning
from ..core import vector as v
from ..core.naming import make_name
from ..core.spec import LEFT, RIGHT
from ..errors import HandRiggerError
from . import skin as skinning

_MARK = "handRiggerRig"
_SKELETON = "handRiggerSkeleton"
_TOP = "handRiggerTopJoint"
_UTILITIES = "handRiggerUtilities"
_TWIST_NODES = {
    "decomposeMatrix": "matrixNodes",
    "quatNormalize": "quatNodes",
    "quatToEuler": "quatNodes",
}
_COLORS = {LEFT: 6, RIGHT: 13}  # blue, red
_IK_COLOR = 18
CURL = 9.0  # degrees per joint for each unit of curl, so 10 is a full fist
THUMB_CURL = 4.5
_SPREAD = 1.5  # degrees for each unit of spread


def _long(node):
    return cmds.ls(node, long=True)[0]


def _has(node, attribute):
    return exists(node) and cmds.attributeQuery(attribute, node=node, exists=True)


def exists(node):
    return len(cmds.ls(node) or []) == 1


def is_rig(node):
    return _has(node, _MARK)


def _top_joint(root):
    found = cmds.listConnections(root + "." + _TOP, source=True) or []
    return _long(found[0]) if found else None


def _owned(roots):
    """Long paths of the top nodes that belong to these rigs."""
    return [p for r in roots if is_rig(r) for p in (_long(r), _top_joint(r)) if p]


def inside(node, roots):
    """Whether a node is part of one of these rigs."""
    path = _long(node)
    return any(path == r or path.startswith(r + "|") for r in _owned(roots))


def selected_joint():
    """Shortest unique name of the first selected joint, if any."""
    joints = cmds.ls(selection=True, type="joint") or []
    return joints[0] if joints else None


def check_names(plans, anchors, replacing):
    """Refuse to build over nodes that are not part of the rig being replaced."""
    for hand, anchor in zip(plans, anchors):
        names = [hand.name(j.part, "jnt") for j in hand.joints()]
        if len(set(names)) != len(names):
            raise HandRiggerError("Two joints would get the same name. Rename a digit.")
        for name in [hand.root] + names:
            for node in cmds.ls(name, long=True) or []:
                if not inside(node, replacing):
                    raise HandRiggerError(
                        "{} already exists. Choose another name in Setup.".format(name)
                    )
        if anchor:
            continue  # it brings its own root joint
        group, root = _skeleton_names(hand)
        for name in (group, root):
            if cmds.objExists(name) and not _has(group, _SKELETON):
                raise HandRiggerError(
                    "{} already exists and is not part of a hand rig. Pick it as the "
                    "parent joint, or choose another name in Setup.".format(name)
                )


def _skeleton_names(plan):
    """The shared group and root joint. They have no side: both hands use them."""
    return (
        make_name(plan.template, "", plan.rig, "", "skeleton"),
        make_name(plan.template, "", plan.rig, "root", "jnt"),
    )


def shared_root(plan):
    """The rig's own root joint, created the first time it is needed."""
    group, root = _skeleton_names(plan)
    if not cmds.objExists(group):
        cmds.createNode("transform", name=group, skipSelect=True)
        cmds.addAttr(group, longName=_SKELETON, attributeType="bool", defaultValue=True)
    if not cmds.objExists(root):
        cmds.createNode("joint", name=root, parent=group, skipSelect=True)
        cmds.setAttr(root + ".radius", plan.size * 0.05)
    return root


def prepare(plans):
    """Load the plug-ins that twist joints need. They ship with Maya."""
    if not any(plan.twists for plan in plans):
        return
    for plugin in sorted(set(_TWIST_NODES.values())):
        needed = [n for n, p in _TWIST_NODES.items() if p == plugin]
        if set(needed) <= set(cmds.allNodeTypes()):
            continue  # part of Maya itself in some versions
        try:
            cmds.loadPlugin(plugin, quiet=True)
        except RuntimeError:
            raise HandRiggerError(
                "Twist joints need Maya's {} plug-in, which could not be loaded. "
                "Set the twist joints to 0 to build without it.".format(plugin)
            )


def remove_rig(root):
    """Delete one rig, detaching it cleanly from any skin first."""
    top = _top_joint(root)
    doomed = [root]
    if top:
        below = cmds.listRelatives(
            top, allDescendents=True, type="joint", fullPath=True
        )
        skinning.detach(set([top] + (below or [])))
        doomed.append(top)
    parent = cmds.listRelatives(top, parent=True, fullPath=True) if top else None
    cmds.delete(
        doomed + (cmds.listConnections(root + "." + _UTILITIES, source=True) or [])
    )
    # The last hand to go takes the shared root with it.
    if parent and not cmds.listRelatives(parent[0], children=True):
        group = cmds.listRelatives(parent[0], parent=True, fullPath=True)
        if group and _has(group[0], _SKELETON):
            cmds.delete(group[0])


class HandBuilder(object):
    """Builds one HandPlan below ``parent``, an existing joint."""

    def __init__(self, plan, parent, controls=True):
        self.plan = plan
        self.controls = controls
        self.bind_joints = []
        self.twist_joints = []
        self._parent = parent
        self._root = None
        self._utility_count = 0

    def build(self):
        plan = self.plan
        self._root = root = self._group("", "rig")
        cmds.addAttr(root, longName=_MARK, attributeType="bool", defaultValue=True)
        cmds.addAttr(root, longName=_TOP, attributeType="message")
        cmds.addAttr(root, longName=_UTILITIES, attributeType="message", multi=True)

        arm, parent = [], self._parent
        for joint in plan.arm:
            parent = self._joint(joint, parent)
            arm.append(parent)
        palm = self._joint(plan.palm, parent)
        cmds.connectAttr((arm + [palm])[0] + ".message", root + "." + _TOP)
        self.twist_joints = [self._joint(j, arm[-1]) for j in plan.twists]
        if self.twist_joints:
            self._connect_twists(palm)
        chains = []
        for digit in plan.digits:
            chain, parent = [], palm
            for joint in digit.joints:
                parent = self._joint(joint, parent)
                chain.append(parent)
            chains.append(chain)
        # Tips only mark the end of the last bone, so they take no skin weight.
        self.bind_joints = arm + [palm] + [j for chain in chains for j in chain[:-1]]
        if self.controls:
            # Controls move with whatever the skeleton hangs from.
            cmds.parentConstraint(self._parent, root, maintainOffset=True)
            self._build_controls(arm, palm, chains)
        self._check_hierarchy()
        return root

    def joint_name(self, joint):
        return self.plan.name(joint.part, "jnt")

    def _check_hierarchy(self):
        """Make sure Maya built exactly the joint tree that was planned."""
        plan, expected = self.plan, {}
        above = self._parent
        for joint in plan.arm + [plan.palm]:
            expected[self.joint_name(joint)] = above
            above = self.joint_name(joint)
        for joint in plan.twists:
            expected[self.joint_name(joint)] = self.joint_name(plan.arm[-1])
        for digit in plan.digits:
            parent = above
            for joint in digit.joints:
                expected[self.joint_name(joint)] = parent
                parent = self.joint_name(joint)
        for child, parent in expected.items():
            actual = cmds.listRelatives(child, parent=True, fullPath=True)
            if not actual or actual[0] != _long(parent):
                raise HandRiggerError(
                    "{} did not end up under {}.".format(child, parent)
                )

    # Nodes

    def _create(self, kind, part, suffix, parent=None):
        """Every node is made here, so that none can end up off convention."""
        name = self.plan.name(part, suffix)
        options = {"parent": parent} if parent else {}
        node = cmds.createNode(kind, name=name, skipSelect=True, **options)
        return self._named(node, name)

    @staticmethod
    def _named(node, name):
        # Maya quietly adds a number when a name is taken.
        if node.split("|")[-1] != name:
            raise HandRiggerError(
                "{} already exists. Choose another name in Setup.".format(name)
            )
        return node

    def _group(self, part, suffix, parent=None, matrix=None):
        node = self._create("transform", part, suffix, parent)
        if matrix:
            cmds.xform(node, worldSpace=True, matrix=matrix)
        return node

    def _utility(self, kind, part, suffix):
        """A math node. These sit outside the root group, so the root lists them."""
        node = self._create(kind, part, suffix)
        plug = "{}.{}[{}]".format(self._root, _UTILITIES, self._utility_count)
        cmds.connectAttr(node + ".message", plug)
        self._utility_count += 1
        return node

    def _joint(self, joint, parent, suffix="jnt"):
        node = self._create("joint", joint.part, suffix, parent)
        cmds.xform(node, worldSpace=True, matrix=joint.matrix)
        # Move the rotation into jointOrient so the joint rests at 0, 0, 0.
        cmds.makeIdentity(node, apply=True, rotate=True)
        cmds.setAttr(node + ".radius", self.plan.size * 0.03)
        if cmds.objectType(parent) == "joint":
            scale, inverse = parent + ".scale", node + ".inverseScale"
            if not cmds.isConnected(scale, inverse):
                cmds.connectAttr(scale, inverse)
        return node

    def _control(self, part, joint, parent, color, suffix="ctl", size=1.0):
        """A circle under two groups. The inner group takes curl and spread."""
        offset = self._group(part, suffix + "_offset", parent, joint.matrix)
        pose = self._group(part, suffix + "_pose", offset)
        name = self.plan.name(part, suffix)
        control = cmds.circle(
            name=name,
            normal=(1, 0, 0),
            radius=joint.radius * size,
            constructionHistory=False,
        )[0]
        control = self._named(cmds.parent(control, pose, relative=True)[0], name)
        cmds.setAttr(control + ".overrideEnabled", True)
        cmds.setAttr(control + ".overrideColor", color)
        self._lock(control, "sx", "sy", "sz", "v")
        return control, pose, offset

    @staticmethod
    def _lock(node, *attributes):
        for attribute in attributes:
            cmds.setAttr(
                "{}.{}".format(node, attribute),
                lock=True,
                keyable=False,
                channelBox=False,
            )

    @staticmethod
    def _slider(node, name, low, high):
        cmds.addAttr(
            node,
            longName=name,
            attributeType="double",
            minValue=low,
            maxValue=high,
            defaultValue=0.0,
            keyable=True,
        )
        return "{}.{}".format(node, name)

    def _connect_twists(self, palm):
        """Turn the twist joints by a growing share of the palm's roll.

        They read the palm joint rather than a control, so FK, IK and hand-keyed
        joints all work. Only the roll about the forearm is used, which leaves
        bending the wrist without any effect on them.
        """
        change = self._utility("multMatrix", "elbow_twist", "change")
        rest = cmds.getAttr(palm + ".inverseMatrix")
        cmds.setAttr(change + ".matrixIn[0]", *rest, type="matrix")
        cmds.connectAttr(palm + ".matrix", change + ".matrixIn[1]")
        turn = self._utility("decomposeMatrix", "elbow_twist", "turn")
        cmds.connectAttr(change + ".matrixSum", turn + ".inputMatrix")
        # Keeping only X and W of a quaternion leaves its rotation about X.
        roll = self._utility("quatNormalize", "elbow_twist", "roll")
        angle = self._utility("quatToEuler", "elbow_twist", "angle")
        for axis in "XW":
            cmds.connectAttr(turn + ".outputQuat" + axis, roll + ".inputQuat" + axis)
            cmds.connectAttr(roll + ".outputQuat" + axis, angle + ".inputQuat" + axis)
        count = len(self.twist_joints)
        for i, (joint, node) in enumerate(zip(self.plan.twists, self.twist_joints), 1):
            share = self._utility("multiplyDivide", joint.part, "share")
            cmds.connectAttr(angle + ".outputRotateX", share + ".input1X")
            cmds.setAttr(share + ".input2X", i / float(count))
            cmds.connectAttr(share + ".outputX", node + ".rotateX")

    # Controls

    def _build_controls(self, arm, palm_joint, chains):
        plan = self.plan
        color = _COLORS.get(plan.side, 17)
        group = self._group("", "controls", self._root)
        above = self._build_arm(arm, palm_joint, group, color)
        palm, _, _ = self._control("palm", plan.palm, above, color)
        # Sliders on a control must drive nodes below it: driving a parent would
        # make a cycle. So the wrist pose sits between the palm and the digits.
        wrist = self._group("palm", "wrist_pose", palm)
        self._connect_wrist(palm, wrist)
        cmds.parentConstraint(wrist, palm_joint, maintainOffset=False)

        fist = self._slider(palm, "fist", -2, 10)
        spread = self._slider(palm, "spread", -10, 10)
        for digit, chain in zip(plan.digits, chains):
            parent, fk = wrist, []
            for joint in digit.joints[:-1]:
                control, pose, offset = self._control(joint.part, joint, parent, color)
                self._lock(control, "tx", "ty", "tz")
                fk.append((control, pose, offset))
                parent = control
            skip = len(digit.joints) - len(digit.finger)
            self._connect_curl(digit, palm, fist, spread, fk[skip:])
            for (control, _, _), joint in zip(fk[:skip], chain):
                cmds.orientConstraint(control, joint, maintainOffset=False)
            if digit.ik:
                above = fk[skip - 1][0] if skip else wrist
                switch = self._slider(palm, digit.name + "IK", 0, 1)
                self._connect_ik(
                    digit.name, digit.finger, chain[skip:], fk[skip:], above, wrist, switch
                )
            else:
                for (control, _, _), joint in zip(fk[skip:], chain[skip:]):
                    cmds.orientConstraint(control, joint, maintainOffset=False)

    def _build_arm(self, arm, palm_joint, group, color):
        """Arm controls. Returns the node that the palm control belongs under."""
        plan = self.plan
        if not arm:
            return group
        parent, fk = group, []
        for joint in plan.arm:
            fk.append(self._control(joint.part, joint, parent, color))
            parent = fk[-1][0]
            self._lock(parent, "tx", "ty", "tz")
        if not plan.arm_ik:
            for (control, _, _), joint in zip(fk, arm):
                cmds.orientConstraint(control, joint, maintainOffset=False)
            return fk[-1][0]

        # The switch has a control of its own, above everything it affects.
        settings, _, _ = self._control(
            "arm", plan.arm[0], group, _IK_COLOR, "settings", size=1.5
        )
        self._lock(settings, "tx", "ty", "tz", "rx", "ry", "rz")
        switch = self._slider(settings, "armIK", 0, 1)
        target, inverse = self._connect_ik(
            "arm", plan.arm + [plan.palm], arm + [palm_joint], fk, group, group, switch
        )
        # The palm stays on the end of the arm and turns with the elbow in FK or
        # with the IK control in IK.
        carried = self._group("palm", "follow", self._root, plan.palm.matrix)
        cmds.parentConstraint(arm[-1], carried, maintainOffset=True)
        space = self._group("palm", "space", group, plan.palm.matrix)
        cmds.pointConstraint(carried, space, maintainOffset=False)
        self._blend(carried, target, space, inverse, switch)
        return space

    def _connect_wrist(self, palm, wrist):
        side = self._side_sign()
        angle = self._utility("multiplyDivide", "palm", "wrist_angle")
        # Positive bend closes toward the palm; positive side leans to the thumb.
        for name, plug, axis, factor in (
            ("wristBend", "Z", "Z", -1.0),
            ("wristSide", "Y", "Y", side),
            ("wristTwist", "X", "X", -side),
        ):
            slider = self._slider(palm, name, -90, 90)
            cmds.connectAttr(slider, "{}.input1{}".format(angle, plug))
            cmds.setAttr("{}.input2{}".format(angle, plug), factor)
            cmds.connectAttr(
                "{}.output{}".format(angle, plug), "{}.rotate{}".format(wrist, axis)
            )

    def _side_sign(self):
        # The hinge axis is mirrored between hands, so sideways turns are too.
        return 1.0 if self.plan.side == RIGHT else -1.0

    def _connect_curl(self, digit, palm, fist, spread, finger_fk):
        curl = self._slider(palm, digit.name + "Curl", -2, 10)
        total = self._utility("plusMinusAverage", digit.name, "curl_sum")
        cmds.connectAttr(fist, total + ".input1D[0]")
        cmds.connectAttr(curl, total + ".input1D[1]")
        angle = self._utility("multiplyDivide", digit.name, "curl_angle")
        cmds.connectAttr(total + ".output1D", angle + ".input1X")
        cmds.setAttr(angle + ".input2X", -(THUMB_CURL if digit.is_thumb else CURL))
        for _, pose, _ in finger_fk:
            cmds.connectAttr(angle + ".outputX", pose + ".rotateZ")
        if digit.spread:
            cmds.connectAttr(spread, angle + ".input1Y")
            cmds.setAttr(angle + ".input2Y", self._side_sign() * digit.spread * _SPREAD)
            cmds.connectAttr(angle + ".outputY", finger_fk[0][1] + ".rotateY")

    def _connect_ik(self, part, joints, chain, fk, above, space, switch):
        """Add an IK copy of a chain and blend to it with ``switch``.

        ``above`` carries the start of the chain and ``space`` carries the IK
        control. Returns the IK control and the plug holding the FK weight.
        """
        # The helper chain lives outside the skeleton so exports stay clean.
        helpers = self._group(part, "ik_helpers", self._root)
        cmds.setAttr(helpers + ".visibility", False)
        cmds.parentConstraint(above, helpers, maintainOffset=True)
        ik_chain, parent = [], helpers
        for joint in joints:
            parent = self._joint(joint, parent, "ik")
            ik_chain.append(parent)

        # A straight chain gives the solver no hint which way to bend.
        for joint in ik_chain[1:-1]:
            cmds.setAttr(joint + ".rotateZ", -10)
            cmds.joint(joint, edit=True, setPreferredAngles=True)
            cmds.setAttr(joint + ".rotateZ", 0)

        control, _, offset = self._control(
            part, joints[-1], space, _IK_COLOR, "ik_ctl", size=1.2
        )
        name = self.plan.name(part, "ikh")
        handle = cmds.ikHandle(
            name=name,
            startJoint=ik_chain[0],
            endEffector=ik_chain[-1],
            solver="ikRPsolver",
        )[0]
        self._named(handle, name)
        handle = cmds.parent(handle, control)[0]
        cmds.setAttr(handle + ".visibility", False)

        reach = v.polyline_length([j.position for j in joints])
        matrix = v.matrix(
            ((1, 0, 0), (0, 1, 0), (0, 0, 1)), planning.pole_position(joints, reach)
        )
        pole = self._group(part, "pole", space, matrix)
        cmds.poleVectorConstraint(pole, handle)

        reverse = self._utility("reverse", part, "fk_weight")
        cmds.connectAttr(switch, reverse + ".inputX")
        inverse = reverse + ".outputX"
        for (fk_control, _, _), ik_joint, joint in zip(fk, ik_chain, chain):
            self._blend(fk_control, ik_joint, joint, inverse, switch)
        cmds.connectAttr(switch, offset + ".visibility")
        cmds.connectAttr(inverse, fk[0][2] + ".visibility")
        return control, inverse

    @staticmethod
    def _blend(fk, ik, driven, fk_weight, ik_weight):
        """Orient ``driven`` to FK or IK according to two weight plugs."""
        constraint = cmds.orientConstraint(fk, ik, driven, maintainOffset=False)[0]
        cmds.setAttr(constraint + ".interpType", 2)  # shortest path, no flips
        aliases = cmds.orientConstraint(constraint, query=True, weightAliasList=True)
        for weight, alias in zip((fk_weight, ik_weight), aliases):
            cmds.connectAttr(weight, constraint + "." + alias)
