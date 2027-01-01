"""An in-memory stand-in for the parts of Maya that Hand Rigger uses.

It keeps real parenting, world matrices, connections and undo, so tests can check
where things end up. It does not evaluate constraints, IK or skinning. If the
``maya-stubs`` package is installed, every flag is checked against it.
"""

import copy
import fnmatch
import importlib.util
import itertools
import pathlib
import re
import sys
import types

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
TRANSFORMS = ("transform", "joint", "ikHandle", "constraint")


def multiply(a, b):
    return [
        sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4))
        for r in range(4)
        for c in range(4)
    ]


def invert(m):
    """Inverse of a rotation and translation matrix, which is all we create."""
    r = [m[0], m[4], m[8], 0, m[1], m[5], m[9], 0, m[2], m[6], m[10], 0]
    t = [-sum(m[12 + k] * r[k * 4 + c] for k in range(3)) for c in range(3)]
    return r + t + [1]


def load_flags():
    """Map each command name to its flags, or None without maya-stubs."""
    spec = importlib.util.find_spec("maya-stubs")
    if not spec:
        return None
    root = pathlib.Path(list(spec.submodule_search_locations)[0])
    text = (root / "cmds" / "__init__.pyi").read_text()
    return {
        m.group(1): set(re.findall(r"(\w+):", m.group(2)))
        for m in re.finditer(r"^def (\w+)\((.*?)\) ->", text, re.S | re.M)
    }


FLAGS = load_flags()


class Node(object):
    ids = itertools.count(1)

    def __init__(self, name, kind, parent=None):
        self.name, self.kind, self.parent = name, kind, parent
        self.uuid = "UUID-{}".format(next(self.ids))
        self.local = list(IDENTITY)
        self.attrs = {}
        self.points = []


class Scene(object):
    def __init__(self):
        self.nodes, self.connections, self.selection = [], {}, []
        self.context, self.component_mode, self.live = "selectSuperContext", False, None
        self.symmetry, self.contexts = 0, set()
        self.undo_stack, self.open_chunk = [], None
        self.skins = {}
        self.plugins = []
        self.recording, self.xray = True, False
        self.masks = {
            "polymeshVertex": True,
            "polymeshEdge": False,
            "polymeshFace": False,
        }

    # Lookup

    def path(self, node):
        return (self.path(node.parent) if node.parent else "") + "|" + node.name

    def find(self, name):
        """All nodes matching a name, partial path, long path or UUID."""
        if name.startswith("UUID-"):
            return [n for n in self.nodes if n.uuid == name]
        if name.startswith("|"):
            return [n for n in self.nodes if self.path(n) == name]
        return [
            n
            for n in self.nodes
            if fnmatch.fnmatchcase(self.path(n).split("|")[-1], name)
            or self.path(n).endswith("|" + name)
        ]

    def get(self, name):
        found = self.find(name.split(".")[0])
        if len(found) != 1:
            raise ValueError("{} objects match name: {}".format(len(found), name))
        return found[0]

    def short(self, node):
        same = [n for n in self.nodes if n.name == node.name]
        return node.name if len(same) == 1 else self.path(node)

    def world(self, node):
        return (
            multiply(node.local, self.world(node.parent)) if node.parent else node.local
        )

    def children(self, node):
        return [n for n in self.nodes if n.parent is node]

    def add(self, name, kind, parent=None):
        base, number = name, 1
        while any(n.name == name and n.parent is parent for n in self.nodes):
            name = "{}{}".format(base, number)
            number += 1
        node = Node(name, kind, parent)
        self.nodes.append(node)
        return node

    def add_mesh(self, name, points):
        node = self.add(name, "transform")
        shape = self.add(name + "Shape", "mesh", node)
        shape.points = [tuple(p) for p in points]
        return self.path(node)

    def add_curve(self, points, degree=3):
        node = self.add("curve1", "transform")
        shape = self.add(node.name + "Shape", "nurbsCurve", node)
        shape.points, shape.attrs["degree"] = [tuple(p) for p in points], degree
        return node

    def positions(self, name):
        return tuple(self.world(self.get(name))[12:15])


class Commands(object):
    """The ``maya.cmds`` module."""

    def __init__(self, scene):
        self.s = scene

    def __getattribute__(self, name):
        function = object.__getattribute__(self, name)
        if name in ("s",) or name.startswith("_") or FLAGS is None:
            return function

        def checked(*args, **kwargs):
            # currentCtx has no flags listed; everything else does.
            unknown = set(kwargs) - FLAGS[name]
            assert not unknown, "{} has no flag {}".format(name, unknown)
            return function(*args, **kwargs)

        return checked

    # Nodes

    def ls(self, *names, **k):
        s = self.s
        if names and isinstance(names[0], (list, tuple)):
            names = names[0]
            if not names:
                raise RuntimeError("fake: ls([]) lists the whole scene in Maya")
        if k.get("selection"):
            items = list(s.selection)
            if k.get("type"):
                items = [
                    i for i in items if "." not in i and s.get(i).kind == k["type"]
                ]
            if k.get("long"):
                return items
            return [i if "." in i else s.short(s.get(i)) for i in items]
        if names and "[" in names[0]:
            return list(names)
        if names and names[0].startswith("*."):
            attribute = names[0][2:]
            nodes = [n for n in s.nodes if attribute in n.attrs]
        elif names:
            nodes = [n for name in names for n in s.find(name)]
        else:
            nodes = list(s.nodes)
        if k.get("type"):
            nodes = [n for n in nodes if n.kind == k["type"]]
        if k.get("uuid"):
            return [n.uuid for n in nodes]
        return [s.path(n) if k.get("long") else s.short(n) for n in nodes]

    def objExists(self, name):
        return bool(self.s.find(name))

    def objectType(self, name, isAType=None):
        kind = self.s.get(name).kind
        if isAType == "transform":
            return kind in TRANSFORMS
        return kind == isAType if isAType else kind

    def createNode(self, kind, name=None, parent=None, skipSelect=False):
        node = self.s.add(name, kind, self.s.get(parent) if parent else None)
        return self.s.short(node)

    def group(self, empty=False, name=None):
        return self.s.short(self.s.add(name, "transform"))

    def spaceLocator(self, name=None):
        node = self.s.add(name, "transform")
        self.s.add(name + "Shape", "locator", node)
        return [self.s.short(node)]

    def circle(self, name=None, normal=None, radius=1, constructionHistory=True):
        assert not constructionHistory
        node = self.s.add(name, "transform")
        self.s.add(name + "Shape", "nurbsCurve", node)
        node.attrs["radius"] = radius
        return [self.s.short(node)]

    def curve(self, degree=3, editPoint=None, point=None):
        return self.s.short(self.s.add_curve(editPoint or point, degree))

    def rename(self, node, name):
        node = self.s.get(node)
        node.name = name
        return self.s.short(node)

    def parent(self, child, parent, relative=False):
        s = self.s
        child, parent = s.get(child), s.get(parent)
        world = s.world(child)
        child.parent = parent
        if not relative:
            child.local = multiply(world, invert(s.world(parent)))
        return [s.short(child)]

    def delete(self, *names):
        s = self.s
        names = names[0] if isinstance(names[0], (list, tuple)) else names
        doomed = [s.get(n) for n in names]
        for node in doomed:
            doomed.extend(s.children(node))
        s.nodes = [n for n in s.nodes if n not in doomed]
        s.connections = {
            d: src
            for d, src in s.connections.items()
            if d[0] not in doomed and src[0] not in doomed
        }

    def listRelatives(self, node, **k):
        s = self.s
        names = node if isinstance(node, (list, tuple)) else [node]
        result = []
        for start in map(s.get, names):
            if k.get("parent"):
                result += [start.parent] if start.parent else []
            elif k.get("allDescendents"):
                stack = s.children(start)
                for item in stack:
                    stack.extend(s.children(item))
                result += stack
            else:
                result += s.children(start)
        if k.get("shapes"):
            result = [n for n in result if n.kind not in TRANSFORMS]
        if k.get("type"):
            result = [n for n in result if n.kind == k["type"]]
        return [s.path(n) for n in result] or None

    def listHistory(self, mesh, pruneDagObjects=False):
        return [s for s, data in self.s.skins.items() if data["mesh"] == mesh] or None

    # Attributes

    def addAttr(self, node, longName=None, defaultValue=None, dataType=None, **k):
        attrs = self.s.get(node).attrs
        assert longName not in attrs, longName + " already exists"
        attrs[longName] = defaultValue

    def attributeQuery(self, name, node=None, exists=False):
        return name in self.s.get(node).attrs

    def _owner(self, plug):
        node, _, attribute = plug.partition(".")
        node = self.s.get(node)
        if attribute not in node.attrs:
            for child in self.s.children(node):
                if attribute in child.attrs:
                    return child, attribute
        return node, attribute

    def allNodeTypes(self):
        return ["decomposeMatrix"]

    def loadPlugin(self, name, quiet=False):
        self.s.plugins.append(name)

    def getAttr(self, plug):
        if plug.endswith(".inverseMatrix"):
            return invert(self.s.get(plug).local)
        node, attribute = self._owner(plug)
        return node.attrs[attribute]

    def setAttr(self, plug, *values, **k):
        node, attribute = self._owner(plug)
        if values:
            node.attrs[attribute] = values[0] if len(values) == 1 else values
        if "lock" in k:
            node.attrs[attribute + ":locked"] = k["lock"]

    def _plug(self, text):
        name, _, attribute = text.partition(".")
        return self.s.get(name), attribute

    def connectAttr(self, source, target, force=False):
        source, target = self._plug(source), self._plug(target)
        assert force or target not in self.s.connections, "already connected"
        assert not target[0].attrs.get(target[1] + ":locked"), "locked"
        self.s.connections[target] = source

    def isConnected(self, source, target):
        return self.s.connections.get(self._plug(target)) == self._plug(source)

    def listConnections(self, plug, source=True, type=None):
        node, attribute = self._plug(plug)
        if type == "skinCluster":
            path = self.s.path(node)
            return [n for n, d in self.s.skins.items() if path in d["joints"]] or None
        found = [
            self.s.short(origin[0])
            for (owner, name), origin in self.s.connections.items()
            if owner is node and name.split("[")[0] == attribute
        ]
        return found or None

    # Transforms and geometry

    def xform(self, node, query=False, worldSpace=False, matrix=None, translation=None):
        s = self.s
        if query:
            if isinstance(node, list):
                return [c for item in node for c in self._vertex(item)]
            if ".cv[" in node or ".vtx[*" in node:
                shape = s.children(s.get(node))[0]
                return [c for p in shape.points for c in p]
            return list(s.world(s.get(node))[12:15])
        node = s.get(node)
        world = list(matrix) if matrix else list(s.world(node))
        if translation:
            world[12:15] = translation
        parent = s.world(node.parent) if node.parent else IDENTITY
        node.local = multiply(world, invert(parent))

    def _vertex(self, component):
        shape = self.s.children(self.s.get(component))[0]
        return shape.points[int(re.search(r"\[(\d+)\]", component).group(1))]

    def polyListComponentConversion(self, components, toVertex=False):
        return [re.sub(r"\.(f|e)\[", ".vtx[", c) for c in components]

    def pointOnCurve(self, curve, turnOnPercentage, parameter, position):
        # The fake treats a curve as the polyline through its points.
        points = self.s.children(self.s.get(curve))[0].points
        at = parameter * (len(points) - 1)
        i = min(int(at), len(points) - 2)
        a, b = points[i], points[i + 1]
        return [x + (y - x) * (at - i) for x, y in zip(a, b)]

    def exactWorldBoundingBox(self, mesh):
        points = self.s.children(self.s.get(mesh))[0].points
        axes = list(zip(*points))
        return [min(a) for a in axes] + [max(a) for a in axes]

    def makeIdentity(self, node, apply=False, rotate=False):
        assert not self.s.children(self.s.get(node)), "freeze before adding children"

    def joint(self, node, edit=False, setPreferredAngles=False):
        self.s.get(node).attrs["preferred"] = self.s.get(node).attrs["rotateZ"]

    # Rigging

    def _constraint(self, targets, node, kind):
        node = self.s.get(node)
        name = "{}_{}".format(node.name, kind)
        made = self.s.add(name, "constraint", node)
        made.attrs["targets"] = [self.s.get(t).name for t in targets]
        for i, target in enumerate(targets):
            made.attrs["{}W{}".format(self.s.get(target).name, i)] = 1
        return [self.s.short(made)]

    def parentConstraint(self, *nodes, **k):
        return self._constraint(nodes[:-1], nodes[-1], "parentConstraint")

    def pointConstraint(self, *nodes, **k):
        return self._constraint(nodes[:-1], nodes[-1], "pointConstraint")

    def poleVectorConstraint(self, *nodes):
        return self._constraint(nodes[:-1], nodes[-1], "poleVectorConstraint")

    def orientConstraint(self, *nodes, **k):
        if k.get("query"):
            targets = self.s.get(nodes[0]).attrs["targets"]
            return ["{}W{}".format(t, i) for i, t in enumerate(targets)]
        return self._constraint(nodes[:-1], nodes[-1], "orientConstraint")

    def ikHandle(self, name, startJoint, endEffector, solver):
        node = self.s.add(name, "ikHandle")
        node.local = list(self.s.world(self.s.get(endEffector)))
        return [name, "effector1"]

    def skinCluster(self, *args, **k):
        skins = self.s.skins
        if k.get("query"):
            return skins[args[0]]["joints"]
        if k.get("edit"):
            joints = skins[args[0]]["joints"]
            if k.get("unbind"):
                del skins[args[0]]
                self.delete(args[0])
            elif "addInfluence" in k:
                joints.append(self.s.path(self.s.get(k["addInfluence"])))
            else:
                joints.remove(k["removeInfluence"])
            return
        joints, mesh = args
        name = "skinCluster{}".format(len(skins) + 1)
        self.s.add(name, "skinCluster")
        skins[name] = {
            "mesh": mesh,
            "joints": [self.s.path(self.s.get(j)) for j in joints],
        }

    def skinPercent(
        self, skin, vertex, query=False, transform=None, transformValue=None, normalize=1
    ):
        s = self.s
        held = s.skins[skin].setdefault("weights", {}).setdefault(vertex, {})
        if query:
            return held.get(s.path(s.get(transform)), 0.0)
        for joint, value in transformValue:
            held[s.path(s.get(joint))] = value

    # Panels

    def getPanel(self, type=None):
        return ["modelPanel4"]

    def modelPanel(self, name, exists=False):
        return True

    def modelEditor(self, panel, edit=False, query=False, jointXray=None):
        if query:
            return self.s.xray
        self.s.xray = jointXray

    # Tools and selection

    def select(self, *names, **k):
        self.s.selection = []

    def hilite(self, *names, **k):
        pass

    def selectMode(self, component=None, object=None):
        self.s.component_mode = bool(component)

    def selectType(self, query=False, **masks):
        if query:
            return self.s.masks[next(iter(masks))]
        self.s.masks.update(masks)

    def symmetricModelling(self, query=False, edit=False, symmetry=None):
        if query:
            return self.s.symmetry
        self.s.symmetry = symmetry

    def makeLive(self, *names, **k):
        self.s.live = names[0] if names else None

    def contextInfo(self, name, exists=False):
        return name in self.s.contexts

    def currentCtx(self):
        return self.s.context

    def setToolTo(self, name):
        assert name == "selectSuperContext" or name in self.s.contexts
        self.s.context = name

    def artSelectCtx(self, name, edit=False, image1=None, radius=None):
        self.s.contexts.add(name)

    curveSketchCtx = curveCVCtx = lambda self, name, degree=None, image1=None: (
        self.s.contexts.add(name)
    )

    # Undo

    def undoInfo(self, query=False, openChunk=False, closeChunk=False, **k):
        s = self.s
        if query:
            if k.get("state"):
                return s.recording
            return s.undo_stack[-1][0] if s.undo_stack else ""
        if "stateWithoutFlush" in k:
            s.recording = k["stateWithoutFlush"]
            return
        if openChunk:
            s.open_chunk = (k["chunkName"], self._snapshot())
        else:
            s.undo_stack.append(s.open_chunk)

    def _snapshot(self):
        s = self.s
        return copy.deepcopy((s.nodes, s.connections, s.skins, s.selection))

    def undo(self):
        s = self.s
        s.nodes, s.connections, s.skins, s.selection = s.undo_stack.pop()[1]


class SlabMesh(object):
    """MFnMesh stand-in: a flat hand 0.4 thick, centered on y = 0."""

    def __init__(self, path):
        pass

    def allIntersections(self, point, direction, space, length, both):
        if abs(direction[1]) < 1e-6:
            return None
        hits = [(y - point[1]) / direction[1] for y in (-0.2, 0.2)]
        return [], hits, [], [], [], []


def install():
    """Put a fresh scene behind ``maya.cmds`` and return it."""
    scene = Scene()
    commands = Commands(scene)
    maya = sys.modules.get("maya") or types.ModuleType("maya")
    if not hasattr(maya, "cmds"):
        maya.cmds = types.ModuleType("maya.cmds")
        maya.__path__ = []
        api = types.ModuleType("maya.api")
        om = types.ModuleType("maya.api.OpenMaya")
        om.MFloatPoint = om.MFloatVector = lambda *xyz: xyz
        om.MSpace = type("MSpace", (), {"kWorld": 4})
        om.MFnMesh = SlabMesh
        selection = types.SimpleNamespace(getDagPath=lambda i: i)
        om.MGlobal = types.SimpleNamespace(
            getSelectionListByName=lambda name: selection
        )
        api.OpenMaya = om
        sys.modules.update(
            {
                "maya": maya,
                "maya.cmds": maya.cmds,
                "maya.api": api,
                "maya.api.OpenMaya": om,
            }
        )
    for name in dir(Commands):
        if not name.startswith("_"):
            setattr(maya.cmds, name, getattr(commands, name))
    return scene
