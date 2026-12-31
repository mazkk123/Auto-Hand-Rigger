"""The viewport tools used to place guides.

Everything the tools change (selection mode, symmetry, live surface) is put
back by ``release``, so closing the panel never leaves Maya in an odd state.
"""

import os

from maya import cmds

PAINT, SKETCH, POINTS = "paint", "sketch", "points"

_ICON_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "images")
)
ICONS = {
    PAINT: os.path.join(_ICON_DIR, "brushJoint icon64.png"),
    SKETCH: os.path.join(_ICON_DIR, "pencilJoint icon64.png"),
    POINTS: os.path.join(_ICON_DIR, "curveJoint icon64.png"),
}

_CONTEXTS = {
    PAINT: "handRiggerPaintCtx",
    SKETCH: "handRiggerSketchCtx",
    POINTS: "handRiggerPointsCtx",
}
_SELECT = "selectSuperContext"
_MASKS = ("polymeshVertex", "polymeshEdge", "polymeshFace")


class ViewportTools(object):
    def __init__(self):
        self._known_curves = set()
        self._in_use = False
        self._symmetry = 0
        self._masks = {}

    def activate(self, kind, mesh, mesh_size):
        self._enter()
        if kind == PAINT:
            self._activate_paint(mesh, mesh_size)
        else:
            self._activate_curve(kind, mesh)
        self.ignore_existing_curves()

    def ignore_existing_curves(self):
        """Treat every current curve as seen.

        Curves are never forgotten: when undo brings back a stroke that was
        already used, it must not be picked up as a new one.
        """
        self._known_curves |= self._all_curves()

    def is_active(self, kind):
        return cmds.currentCtx() == _CONTEXTS[kind]

    def finish_curve(self):
        """Leave the curve tool, which completes the curve being clicked."""
        cmds.setToolTo(_SELECT)

    def new_curves(self):
        """Curves drawn since the tool was activated, as long transform names."""
        fresh = list(self._all_curves() - self._known_curves)
        if not fresh:
            return []  # ls([]) would list the whole scene
        shapes = cmds.ls(fresh, long=True)
        return cmds.listRelatives(shapes, parent=True, fullPath=True) or []

    @staticmethod
    def discard(curves):
        cmds.delete(curves)

    def release(self):
        """Return to the Select tool and restore the user's settings."""
        if not self._in_use:
            return
        self._in_use = False
        if cmds.currentCtx() in _CONTEXTS.values():
            cmds.setToolTo(_SELECT)
        cmds.makeLive(none=True)
        cmds.selectType(**self._masks)
        cmds.selectMode(object=True)
        cmds.symmetricModelling(edit=True, symmetry=self._symmetry)

    def _enter(self):
        if self._in_use:
            return
        self._in_use = True
        # With symmetry on, painting one finger would also pick its mirror image
        # and the joint would land halfway between the two hands.
        self._symmetry = cmds.symmetricModelling(query=True, symmetry=True)
        cmds.symmetricModelling(edit=True, symmetry=0)
        self._masks = {
            mask: bool(cmds.selectType(query=True, **{mask: True})) for mask in _MASKS
        }

    def _activate_paint(self, mesh, mesh_size):
        context = _CONTEXTS[PAINT]
        if not cmds.contextInfo(context, exists=True):
            cmds.artSelectCtx(context, image1=ICONS[PAINT])
            cmds.artSelectCtx(context, edit=True, radius=mesh_size * 0.015)
        cmds.makeLive(none=True)
        cmds.selectMode(component=True)
        cmds.selectType(polymeshVertex=False, polymeshEdge=False, polymeshFace=True)
        cmds.select(clear=True)
        cmds.hilite(mesh, replace=True)
        cmds.setToolTo(context)

    def _activate_curve(self, kind, mesh):
        context = _CONTEXTS[kind]
        if not cmds.contextInfo(context, exists=True):
            if kind == SKETCH:
                cmds.curveSketchCtx(context, degree=3, image1=ICONS[kind])
            else:
                # Degree 1 passes through every click, so clicks become joints.
                cmds.curveCVCtx(context, degree=1, image1=ICONS[kind])
        cmds.selectMode(object=True)
        cmds.select(clear=True)
        cmds.makeLive(mesh)  # strokes land on the skin, not the ground plane
        cmds.setToolTo(context)

    @staticmethod
    def _all_curves():
        return set(cmds.ls(type="nurbsCurve", noIntermediate=True, uuid=True) or [])
