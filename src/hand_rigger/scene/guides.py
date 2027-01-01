"""Guides: ordinary scene nodes that record where the hand's landmarks are.

The scene is the only record. Undo, moving a guide by hand, and saving and
reopening the file therefore all work with nothing to keep in sync.
"""

from maya import cmds

from ..core import vector as v
from ..core.spec import HandSpec

BASE, TIP, CURVE = "base", "tip", "curve"

_KEY = "handRiggerKey"
_SPEC = "handRiggerSpec"
_MESH = "handRiggerMesh"
_ROOTS = "handRiggerRoots"
_SAMPLES = 40
_YELLOW = 17


def key(digit, part):
    return "{}.{}".format(digit, part)


def sample_curve(curve, count=_SAMPLES):
    """World points along a curve; a degree 1 curve gives its exact points."""
    if cmds.getAttr(curve + ".degree") == 1:
        flat = cmds.xform(
            curve + ".cv[*]", query=True, worldSpace=True, translation=True
        )
        points = list(zip(flat[0::3], flat[1::3], flat[2::3]))
    else:
        points = [
            tuple(
                cmds.pointOnCurve(
                    curve,
                    turnOnPercentage=True,
                    parameter=i / (count - 1.0),
                    position=True,
                )
            )
            for i in range(count)
        ]
    # A double click leaves two points in one place.
    return points[:1] + [b for a, b in zip(points, points[1:]) if v.distance(a, b) > 1e-5]


class Guides(object):
    def __init__(self, group):
        self._uuid = cmds.ls(group, uuid=True)[0]

    @classmethod
    def create(cls, spec, mesh):
        group = cmds.group(empty=True, name=spec.prefix + "_guides")
        for attribute in (_SPEC, _ROOTS):
            cmds.addAttr(group, longName=attribute, dataType="string")
        cmds.addAttr(group, longName=_MESH, attributeType="message")
        guides = cls(group)
        guides.save(spec, mesh)
        return guides

    @classmethod
    def in_scene(cls):
        """Every guide set in the scene, in no particular order."""
        nodes = cmds.ls("*." + _SPEC, long=True, objectsOnly=True, recursive=True)
        return [cls(node) for node in nodes or []]

    @property
    def group(self):
        found = cmds.ls(self._uuid, long=True)
        return found[0] if found else None

    # Settings stored with the guides

    def save(self, spec, mesh=None):
        group = self.group
        cmds.setAttr(group + "." + _SPEC, spec.to_json(), type="string")
        if mesh and mesh != self.mesh:
            cmds.connectAttr(mesh + ".message", group + "." + _MESH, force=True)
        if group.split("|")[-1] != spec.prefix + "_guides":
            cmds.rename(group, spec.prefix + "_guides")

    @property
    def spec_text(self):
        """The saved settings exactly as stored, for spotting an undo."""
        return cmds.getAttr(self.group + "." + _SPEC)

    @property
    def spec(self):
        return HandSpec.from_json(self.spec_text)

    @property
    def mesh(self):
        nodes = cmds.listConnections(self.group + "." + _MESH, source=True) or []
        return cmds.ls(nodes[0], long=True)[0] if nodes else None

    @property
    def rig_roots(self):
        """Names of the rigs that were built from these guides."""
        return (cmds.getAttr(self.group + "." + _ROOTS) or "").split()

    @rig_roots.setter
    def rig_roots(self, names):
        cmds.setAttr(self.group + "." + _ROOTS, " ".join(names), type="string")

    def show(self, visible):
        cmds.setAttr(self.group + ".visibility", visible)

    # Landmarks

    def nodes(self):
        """Map each placed landmark key to its node."""
        children = cmds.listRelatives(
            self.group, children=True, type="transform", fullPath=True
        )
        return {
            cmds.getAttr(node + "." + _KEY): node
            for node in children or []
            if cmds.attributeQuery(_KEY, node=node, exists=True)
        }

    def set_point(self, landmark, position, guide_size):
        """Place a locator. Replaces a drawn curve for the same digit."""
        digit = landmark.split(".")[0]
        self.remove(landmark, key(digit, CURVE))
        locator = cmds.spaceLocator(name=self._name(landmark))[0]
        cmds.xform(locator, worldSpace=True, translation=position)
        cmds.setAttr(locator + ".localScale", *([guide_size] * 3))
        return self._adopt(locator, landmark)

    def set_curve(self, digit, points, smooth):
        """Store a digit as a tidy curve. Replaces its painted landmarks."""
        self.remove(key(digit, CURVE), key(digit, BASE), key(digit, TIP))
        if smooth:
            points = v.sample_polyline(
                v.smooth_polyline(points), [i / 5.0 for i in range(6)]
            )
            curve = cmds.curve(degree=3, editPoint=points)
        else:
            curve = cmds.curve(degree=1, point=points)
        curve = cmds.rename(curve, self._name(key(digit, CURVE)))
        return self._adopt(curve, key(digit, CURVE))

    def remove(self, *landmarks):
        nodes = self.nodes()
        doomed = [nodes[name] for name in landmarks if name in nodes]
        if doomed:
            cmds.delete(doomed)

    def points(self):
        """Current positions: ({body part: point}, {digit: points})."""
        nodes = self.nodes()

        def position(landmark):
            return tuple(
                cmds.xform(
                    nodes[landmark], query=True, worldSpace=True, translation=True
                )
            )

        body, digits = {}, {}
        for landmark in nodes:
            digit, _, part = landmark.partition(".")
            if not part:
                body[digit] = position(landmark)
            elif part == CURVE:
                digits[digit] = sample_curve(nodes[landmark])
            elif part == BASE and key(digit, TIP) in nodes:
                digits[digit] = [position(landmark), position(key(digit, TIP))]
        return body, digits

    def _name(self, landmark):
        prefix = self.group.split("|")[-1].replace("_guides", "")
        return "{}_{}_guide".format(prefix, landmark.replace(".", "_"))

    def _adopt(self, node, landmark):
        node = cmds.parent(node, self.group)[0]
        cmds.addAttr(node, longName=_KEY, dataType="string")
        cmds.setAttr(node + "." + _KEY, landmark, type="string")
        cmds.setAttr(node + ".overrideEnabled", True)
        cmds.setAttr(node + ".overrideColor", _YELLOW)
        return node
