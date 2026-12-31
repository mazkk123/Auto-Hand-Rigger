# Auto Hand Rigger

A guided, dockable tool for Maya that turns a hand mesh into a working rig. You
mark where the hand's joints are by painting or drawing on the mesh, choose your
options, and build. The original guides are kept, so you can adjust and rebuild.

![The three steps: setup, place guides, rig](images/panel_steps.png)

Requires Maya 2022 or later (PySide2 and PySide6 are both supported).

## Install

1. Download or clone this repository and put it somewhere permanent.
2. Drag `drag_into_maya.py` into a Maya viewport.

The panel docks on the right and a button is added to the current shelf. To
update, replace the folder and drag the file in again.

## Use

The panel shows one step at a time. The blue button always does the next thing.

1. **Setup.** Select the hand mesh, then check the side and the digits. Pick
   *Custom* to type your own digit names, for example `inner, outer` for a claw.
   List them from the thumb side outward. A name starting with `thumb` gets a
   thumb hinge.
2. **Place guides.** Start with the palm, then do each digit. The hand map shows
   what is done and what is next. Click any dot to place it again.

   | Method | What you do | Good for |
   | --- | --- | --- |
   | Paint | Paint faces at each knuckle and tip | Straight fingers |
   | Draw | Drag one stroke along each digit, in either direction | Bent fingers, speed |
   | Click | Click once per joint | Exact joint positions |

   You can switch method at any point. The yellow guides are normal objects: move
   them, undo them, or save the scene and carry on later.
3. **Rig.** Choose the options and build. One undo removes the whole build.

### Rig options

- **Joints per digit**, 2 to 10, set for each digit.
- **Center joints inside the mesh** moves joints from the skin to the middle of it.
- **Metacarpal joints** add one joint in the palm for each finger.
- **Animation controls** add FK controls. The palm control has `fist`, `spread`
  and a curl slider for each digit.
- **IK switch** adds an IK control and a 0-1 FK/IK blend to each digit with three
  or more joints.
- **Bind the mesh** skins it. If the mesh already has a skin, the new joints are
  added to it with zero weight and your weights are left alone.
- **Mirror** builds the other hand, reflected across world X = 0.
- **Attach to wrist joint** makes the hand follow an existing arm.

Rebuilding replaces the rig, including skin weights painted on it and animation on
its controls.

## Code

| Path | Contents |
| --- | --- |
| `src/hand_rigger/core` | Joint placement and orientation. No Maya or Qt. |
| `src/hand_rigger/scene` | Viewport tools, guides and the rig builder. |
| `src/hand_rigger/session.py` | The workflow: steps, prompts and button states. |
| `src/hand_rigger/ui` | The Qt panel and docking. |

The tests run without Maya, against a small in-memory scene:

    pip install pytest PySide6-Essentials maya-stubs
    pytest tests

They check the logic, and that every Maya command is called with flags that exist.
They do not evaluate constraints, IK or skinning, so check those in Maya.

The videos in `Videos` show version 1, which had a different interface.
