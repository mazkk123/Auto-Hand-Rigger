"""A throwaway skeleton showing what Build would create.

It never touches the mesh, its skin or an existing rig, and it stays out of the
undo queue so that Ctrl+Z still steps through the user's own changes.
"""

from contextlib import contextmanager

from maya import cmds

from .builder import CURL, THUMB_CURL

GROUP = "handRiggerPreview"
_FK_COLOR, _IK_COLOR = 14, 18  # green, light blue


@contextmanager
def _without_undo():
    recording = cmds.undoInfo(query=True, state=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        yield
    finally:
        cmds.undoInfo(stateWithoutFlush=recording)


class Preview(object):
    def __init__(self):
        self._hinges = []  # (joint, degrees for each unit of curl)
        self._xray = {}

    def show(self, plans, fist):
        with _without_undo():
            self._delete()
            group = cmds.createNode("transform", name=GROUP, skipSelect=True)
            for plan in plans:
                parent = group
                for joint in plan.arm + [plan.palm]:
                    parent = self._joint(joint, parent, plan, _FK_COLOR)
                    if joint is plan.palm:
                        break
                    elbow = parent
                for joint in plan.twists:
                    self._joint(joint, elbow, plan, _FK_COLOR)
                palm = parent
                for digit in plan.digits:
                    parent = palm
                    color = _IK_COLOR if digit.ik else _FK_COLOR
                    for joint in digit.joints:
                        parent = self._joint(joint, parent, plan, color)
                        if joint in digit.finger[:-1]:
                            angle = THUMB_CURL if digit.is_thumb else CURL
                            self._hinges.append((parent, -angle))
            self._show_through_mesh()
        self.pose(fist)

    def pose(self, fist):
        """Curl the preview, to check the joints bend where and how they should."""
        with _without_undo():
            for joint, angle in self._hinges:
                cmds.setAttr(joint + ".rotateZ", angle * fist)

    def clear(self):
        with _without_undo():
            self._delete()
            for panel, value in self._xray.items():
                if cmds.modelPanel(panel, exists=True):
                    cmds.modelEditor(panel, edit=True, jointXray=value)
            self._xray = {}

    def _delete(self):
        self._hinges = []
        if cmds.objExists(GROUP):
            cmds.delete(GROUP)

    def _show_through_mesh(self):
        for panel in cmds.getPanel(type="modelPanel") or []:
            if panel not in self._xray:
                self._xray[panel] = cmds.modelEditor(panel, query=True, jointXray=True)
            cmds.modelEditor(panel, edit=True, jointXray=True)

    @staticmethod
    def _joint(joint, parent, plan, color):
        # Distinct names, so that a stored name can never become ambiguous.
        name = "_".join((GROUP, plan.side, joint.part))
        node = cmds.createNode("joint", name=name, parent=parent, skipSelect=True)
        cmds.xform(node, worldSpace=True, matrix=joint.matrix)
        cmds.makeIdentity(node, apply=True, rotate=True)
        cmds.setAttr(node + ".radius", plan.size * 0.04)
        cmds.setAttr(node + ".overrideEnabled", True)
        cmds.setAttr(node + ".overrideColor", color)
        return node
