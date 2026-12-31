"""Reading the hand mesh and the user's selection of it."""

from maya import cmds
from maya.api import OpenMaya as om

from ..core import plan
from ..core import vector as v

COMPONENTS = (".vtx[", ".e[", ".f[")


def owning_mesh(node):
    """Long name of the mesh transform a node, shape or component belongs to."""
    name = node.split(".")[0]
    if cmds.objectType(name, isAType="mesh"):
        return cmds.listRelatives(name, parent=True, fullPath=True)[0]
    if not cmds.objectType(name, isAType="transform"):
        return None
    shapes = cmds.listRelatives(
        name, shapes=True, noIntermediate=True, type="mesh", fullPath=True
    )
    return cmds.ls(name, long=True)[0] if shapes else None


def selected_meshes():
    """Unique mesh transforms in the selection."""
    found = []
    for item in cmds.ls(selection=True, long=True) or []:
        mesh = owning_mesh(item)
        if mesh and mesh not in found:
            found.append(mesh)
    return found


def selected_components(mesh):
    """Selected vertices, edges and faces of ``mesh``, ignoring anything else."""
    return [
        item
        for item in cmds.ls(selection=True, long=True) or []
        if any(kind in item for kind in COMPONENTS) and owning_mesh(item) == mesh
    ]


def component_center(components):
    """Average world position of the vertices the components use."""
    vertices = cmds.ls(
        cmds.polyListComponentConversion(components, toVertex=True), flatten=True
    )
    flat = cmds.xform(vertices, query=True, worldSpace=True, translation=True)
    return v.average(zip(flat[0::3], flat[1::3], flat[2::3]))


def size(mesh):
    box = cmds.exactWorldBoundingBox(mesh)
    return v.distance(box[:3], box[3:])


def contains(mesh, point):
    """Whether a point is inside the mesh's bounding box, give or take 5%."""
    box = cmds.exactWorldBoundingBox(mesh)
    margin = size(mesh) * 0.05
    return all(box[i] - margin <= point[i] <= box[i + 3] + margin for i in range(3))


class ThicknessProbe(object):
    """Moves points to the middle of a mesh, measured along one direction.

    Painted faces and drawn strokes sit on the skin; joints belong inside it.
    """

    def __init__(self, mesh, reach):
        path = om.MGlobal.getSelectionListByName(mesh).getDagPath(0)
        self._mesh = om.MFnMesh(path)
        self._length = size(mesh) * 2.0 + reach
        self._reach = reach

    def __call__(self, point, direction):
        hits = self._mesh.allIntersections(
            om.MFloatPoint(*point),
            om.MFloatVector(*direction),
            om.MSpace.kWorld,
            self._length,
            True,  # look both ways along the line
        )
        distances = list(hits[1]) if hits else []
        offset, half = plan.thickness_midpoint(distances, self._reach)
        return v.add(point, v.scale(direction, offset)), half
