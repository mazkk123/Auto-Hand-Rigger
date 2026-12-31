"""Creates, binds and removes rigs."""

from maya import cmds

from ..core import plan as planning
from ..core import vector as v
from ..core.spec import LEFT, RIGHT
from ..errors import HandRiggerError

_MARK = "handRiggerRig"
_UTILITIES = "handRiggerUtilities"
_COLORS = {LEFT: 6, RIGHT: 13}  # blue, red
_IK_COLOR = 18
_CURL = 9.0  # degrees per joint for each unit of curl, so 10 is a full fist
_THUMB_CURL = 4.5
_SPREAD = 1.5  # degrees for each unit of spread


def check_names(plans, replacing):
    """Refuse to build over nodes that are not part of the rig being replaced."""
    going = [cmds.ls(root, long=True)[0] for root in replacing]
    for hand in plans:
        for name in [hand.root] + [j.name + "_jnt" for j in hand.joints()]:
            for node in cmds.ls(name, long=True) or []:
                if not any(node == r or node.startswith(r + "|") for r in going):
                    raise HandRiggerError(
                        "{} already exists. Choose another name in Setup.".format(name)
                    )


def is_rig(node):
    return cmds.objExists(node) and cmds.attributeQuery(_MARK, node=node, exists=True)


def exists(node):
    return len(cmds.ls(node) or []) == 1


def inside(node, roots):
    path = cmds.ls(node, long=True)[0]
    return any(path.startswith(cmds.ls(r, long=True)[0] + "|") for r in roots)


def selected_transform(ignore):
    """Shortest unique name of the selected transform or joint, if any."""
    for node in cmds.ls(selection=True, type="transform") or []:
        if cmds.ls(node, long=True)[0] != ignore:
            return node
    return None


def remove_rig(root):
    """Delete one rig, detaching it cleanly from any skin first."""
    ours = set(
        cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
    )
    skins = set()
    for joint in ours:
        skins.update(
            cmds.listConnections(joint + ".worldMatrix", type="skinCluster") or []
        )
    for skin in skins:
        influences = set(
            cmds.ls(cmds.skinCluster(skin, query=True, influence=True), long=True)
        )
        if influences <= ours:
            cmds.skinCluster(skin, edit=True, unbind=True)
        else:
            for joint in influences & ours:
                cmds.skinCluster(skin, edit=True, removeInfluence=joint)
    utilities = cmds.listConnections(root + "." + _UTILITIES, source=True) or []
    cmds.delete([root] + utilities)


def bind(mesh, joints):
    """Skin the mesh. Returns True if it already had a skin that was extended."""
    history = cmds.listHistory(mesh, pruneDagObjects=True) or []
    # ls([]) would list the whole scene, so only ask when there is history.
    skins = cmds.ls(history, type="skinCluster") if history else []
    if skins:
        # Existing weights are the user's work, so new joints start at zero.
        for joint in joints:
            cmds.skinCluster(skins[0], edit=True, addInfluence=joint, weight=0.0)
        return True
    cmds.skinCluster(
        joints,
        mesh,
        toSelectedBones=True,
        bindMethod=1,  # closest in hierarchy: fingers do not grab each other
        maximumInfluences=4,
        obeyMaxInfluences=True,
        normalizeWeights=1,
    )
    return False


def attach(root, target):
    """Make a finished rig follow an existing joint, such as the arm's wrist."""
    cmds.parentConstraint(target, root, maintainOffset=True)


class HandBuilder(object):
    """Builds one HandPlan. Everything ends up under a single root group."""

    def __init__(self, plan, controls=True, ik=False):
        self.plan = plan
        self.controls = controls
        self.ik = ik and controls
        self.bind_joints = []
        self._root = None
        self._utility_count = 0

    def build(self):
        plan = self.plan
        root = self._group(plan.root)
        cmds.addAttr(root, longName=_MARK, attributeType="bool", defaultValue=True)
        cmds.addAttr(root, longName=_UTILITIES, attributeType="message", multi=True)
        self._root = root
        skeleton = self._group(plan.prefix + "_joints", root)
        palm = self._joint(plan.palm, skeleton)
        chains = []
        for digit in plan.digits:
            chain, parent = [], palm
            for joint in digit.joints:
                parent = self._joint(joint, parent)
                chain.append(parent)
            chains.append(chain)
        # Tips only mark the end of the last bone, so they take no skin weight.
        self.bind_joints = [palm] + [j for chain in chains for j in chain[:-1]]
        if self.controls:
            self._build_controls(root, palm, chains)
        return root

    # Nodes

    def _group(self, name, parent=None, matrix=None):
        options = {"parent": parent} if parent else {}
        node = cmds.createNode("transform", name=name, skipSelect=True, **options)
        if matrix:
            cmds.xform(node, worldSpace=True, matrix=matrix)
        return node

    def _utility(self, kind, name):
        """A math node. These sit outside the root group, so the root lists them."""
        node = cmds.createNode(kind, name=name, skipSelect=True)
        plug = "{}.{}[{}]".format(self._root, _UTILITIES, self._utility_count)
        cmds.connectAttr(node + ".message", plug)
        self._utility_count += 1
        return node

    def _joint(self, joint, parent, suffix="_jnt"):
        node = cmds.createNode(
            "joint", name=joint.name + suffix, parent=parent, skipSelect=True
        )
        cmds.xform(node, worldSpace=True, matrix=joint.matrix)
        # Move the rotation into jointOrient so the joint rests at 0, 0, 0.
        cmds.makeIdentity(node, apply=True, rotate=True)
        cmds.setAttr(node + ".radius", self.plan.size * 0.03)
        if cmds.objectType(parent) == "joint":
            scale, inverse = parent + ".scale", node + ".inverseScale"
            if not cmds.isConnected(scale, inverse):
                cmds.connectAttr(scale, inverse)
        return node

    def _control(self, joint, parent, color, suffix="_ctl"):
        """A circle under two groups. The inner group takes curl and spread."""
        offset = self._group(joint.name + suffix + "_offset", parent, joint.matrix)
        pose = self._group(joint.name + suffix + "_pose", offset)
        control = cmds.circle(
            name=joint.name + suffix,
            normal=(1, 0, 0),
            radius=joint.radius,
            constructionHistory=False,
        )[0]
        control = cmds.parent(control, pose, relative=True)[0]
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

    # Controls

    def _build_controls(self, root, palm_joint, chains):
        plan = self.plan
        color = _COLORS.get(plan.side, 17)
        group = self._group(plan.prefix + "_controls", root)
        palm, _, _ = self._control(plan.palm, group, color)
        cmds.parentConstraint(palm, palm_joint, maintainOffset=False)
        fist = self._slider(palm, "fist", -2, 10)
        spread = self._slider(palm, "spread", -10, 10)
        for digit, chain in zip(plan.digits, chains):
            parent, fk = palm, []
            for joint in digit.joints[:-1]:
                control, pose, offset = self._control(joint, parent, color)
                self._lock(control, "tx", "ty", "tz")
                fk.append((control, pose, offset))
                parent = control
            finger_fk = fk[len(digit.joints) - len(digit.finger) :]
            self._connect_curl(digit, palm, fist, spread, finger_fk)
            if self.ik and len(digit.finger) >= 3:
                self._connect_ik(root, digit, chain, palm, fk)
            else:
                for (control, _, _), joint in zip(fk, chain):
                    cmds.orientConstraint(control, joint, maintainOffset=False)

    def _connect_curl(self, digit, palm, fist, spread, finger_fk):
        name = "{}_{}".format(self.plan.prefix, digit.name)
        curl = self._slider(palm, digit.name + "Curl", -2, 10)
        total = self._utility("plusMinusAverage", name + "_curl_sum")
        cmds.connectAttr(fist, total + ".input1D[0]")
        cmds.connectAttr(curl, total + ".input1D[1]")
        angle = self._utility("multiplyDivide", name + "_curl_angle")
        cmds.connectAttr(total + ".output1D", angle + ".input1X")
        cmds.setAttr(angle + ".input2X", -(_THUMB_CURL if digit.is_thumb else _CURL))
        for _, pose, _ in finger_fk:
            cmds.connectAttr(angle + ".outputX", pose + ".rotateZ")
        if digit.spread:
            # The hinge axis is mirrored between hands, so the sign is too.
            sign = 1.0 if self.plan.side == RIGHT else -1.0
            cmds.connectAttr(spread, angle + ".input1Y")
            cmds.setAttr(angle + ".input2Y", sign * digit.spread * _SPREAD)
            cmds.connectAttr(angle + ".outputY", finger_fk[0][1] + ".rotateY")

    def _connect_ik(self, root, digit, chain, palm, fk):
        """Add an IK copy of the finger and a 0-1 switch on the palm control."""
        plan, finger = self.plan, digit.finger
        name = "{}_{}".format(plan.prefix, digit.name)
        skip = len(digit.joints) - len(finger)

        # The helper chain lives outside the skeleton so exports stay clean.
        first_parent = chain[skip - 1] if skip else palm
        helpers = self._group(name + "_ik_helpers", root)
        cmds.setAttr(helpers + ".visibility", False)
        cmds.parentConstraint(first_parent, helpers, maintainOffset=True)
        ik_chain, parent = [], helpers
        for joint in finger:
            parent = self._joint(joint, parent, "_ik")
            ik_chain.append(parent)

        # A straight finger gives the solver no hint which way to bend.
        for joint in ik_chain[1:-1]:
            cmds.setAttr(joint + ".rotateZ", -10)
            cmds.joint(joint, edit=True, setPreferredAngles=True)
            cmds.setAttr(joint + ".rotateZ", 0)

        control, _, offset = self._control(finger[-1], palm, _IK_COLOR, "_ik_ctl")
        handle = cmds.ikHandle(
            name=name + "_ikh",
            startJoint=ik_chain[0],
            endEffector=ik_chain[-1],
            solver="ikRPsolver",
        )[0]
        pole = cmds.spaceLocator(name=name + "_pole")[0]
        pole = cmds.parent(pole, palm)[0]
        cmds.setAttr(pole + ".visibility", False)
        reach = v.polyline_length([j.position for j in finger])
        cmds.xform(
            pole, worldSpace=True, translation=planning.pole_position(finger, reach)
        )
        handle = cmds.parent(handle, control)[0]
        cmds.setAttr(handle + ".visibility", False)
        cmds.poleVectorConstraint(pole, handle)

        switch = self._slider(palm, digit.name + "IK", 0, 1)
        inverse = self._utility("reverse", name + "_fk_weight")
        cmds.connectAttr(switch, inverse + ".inputX")
        for (fk_control, _, _), joint in zip(fk[:skip], chain):
            cmds.orientConstraint(fk_control, joint, maintainOffset=False)
        for (fk_control, _, _), ik_joint, joint in zip(fk[skip:], ik_chain, chain[skip:]):
            constraint = cmds.orientConstraint(
                fk_control, ik_joint, joint, maintainOffset=False
            )[0]
            cmds.setAttr(constraint + ".interpType", 2)  # shortest path, no flips
            fk_weight, ik_weight = cmds.orientConstraint(
                constraint, query=True, weightAliasList=True
            )
            cmds.connectAttr(inverse + ".outputX", constraint + "." + fk_weight)
            cmds.connectAttr(switch, constraint + "." + ik_weight)
        cmds.connectAttr(switch, offset + ".visibility")
        cmds.connectAttr(inverse + ".outputX", fk[skip][2] + ".visibility")
