"""Drag this file into a Maya viewport to install and open Hand Rigger.

It adds a button to the current shelf. Keep this folder where it is afterwards,
because the button runs the tool from here.
"""

import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__)).replace("\\", "/")
_SOURCE = _ROOT + "/src"
_COMMAND = (
    "import sys\n"
    "p = {!r}\n"
    "if p not in sys.path:\n"
    "    sys.path.insert(0, p)\n"
    "import hand_rigger\n"
    "hand_rigger.launch()\n"
).format(_SOURCE)
_TAG = "handRigger"


def onMayaDroppedPythonFile(*_):
    from maya import cmds, mel

    # Forget any earlier version, so dropping the file again also updates it.
    for name in [m for m in sys.modules if m.split(".")[0] == "hand_rigger"]:
        del sys.modules[name]
    if cmds.workspaceControl("handRiggerWorkspaceControl", exists=True):
        cmds.deleteUI("handRiggerWorkspaceControl")

    shelf = cmds.tabLayout(
        mel.eval("$handRiggerTmp = $gShelfTopLevel"), query=True, selectTab=True
    )
    for button in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
        if cmds.objectTypeUI(button) == "shelfButton":
            if cmds.shelfButton(button, query=True, docTag=True) == _TAG:
                cmds.deleteUI(button)
    cmds.shelfButton(
        parent=shelf,
        label="Hand Rigger",
        annotation="Hand Rigger: guided hand rigging",
        docTag=_TAG,
        image1=_ROOT + "/images/brushJoint icon64.png",
        command=_COMMAND,
        sourceType="python",
    )

    if _SOURCE not in sys.path:
        sys.path.insert(0, _SOURCE)
    import hand_rigger

    hand_rigger.launch()
