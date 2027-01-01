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
   List them from the thumb side outward, up to 20. A name starting with `thumb` gets a
   thumb hinge. *Include* adds a forearm or a full arm, and *Naming* sets how
   every node is named.
2. **Place guides.** Start with the palm, then do each digit. The hand map shows
   what is done and what is next. Click any dot to place it again.

   | Method | What you do | Good for |
   | --- | --- | --- |
   | Paint | Paint faces at each knuckle and tip | Straight fingers |
   | Draw | Drag one stroke along each digit, in either direction | Bent fingers, speed |
   | Click | Click once per joint | Exact joint positions |

   You can switch method at any point. The yellow guides are normal objects: move
   them, undo them, or save the scene and carry on later.
3. **Rig.** A preview skeleton appears in the viewport and follows every change.
   Drag the slider to curl it. Nothing is rigged until you click **Build rig**.

**Undo** in the panel is the same as Ctrl+Z. It steps back through guides and
options, and removes a whole build in one go.

### Rig options

- **Joints per digit**, 2 to 10, set for each digit.
- **IK switches** blend a digit from FK to IK. The tool picks them for digits with
  3 to 5 joints; tick or untick any digit to override it. Two joints cannot use
  IK. A full arm also gets one, on the settings control at the shoulder.
- **Forearm twist joints**, 0 to 5, appear when you include a forearm or arm. They
  spread the wrist's roll along the forearm so the skin does not pinch.
- **Center joints inside the mesh** moves joints from the skin to the middle of it.
- **Metacarpal joints** add one joint in the palm for each finger.
- **Animation controls** add FK controls. The palm control has wrist bend, side
  and twist, `fist`, `spread`, and a curl slider for each digit.
- **Bind the mesh** skins it automatically. See below for meshes that already
  have a skin.
- **Mirror** builds the other hand, reflected across world X = 0.
- **Parent joint** puts the skeleton under a joint you select.

Rebuilding replaces the rig, including skin weights painted on it and animation on
its controls.

### Hierarchy

    hand_root_jnt              shared by the left and right hand
      L_hand_shoulder_jnt      full arm only
        L_hand_elbow_jnt       forearm or full arm
          L_hand_elbow_twist_01_jnt ... 03
          L_hand_palm_jnt      the wrist
            L_hand_index_01_jnt ... L_hand_index_04_jnt

If you choose a parent joint, the skeleton goes under it and no root is made, so
the character keeps a single root. Each build checks that every joint has the
planned name and parent, and undoes itself if one does not.

### Naming

Choose a preset, or *Custom* to write a template such as
`{side}_{rig}_{part}_{type}`. `{side}`, `{part}` and `{type}` are required. The
preset for Unreal follows the mannequin's names: `root`, `hand_l`, `index_01_l`.

### Meshes that already have a skin

Your skin is kept. With a parent joint that already influences the mesh, such as
the wrist, the weight it has beyond the wrist is shared out to the new joints and
no other joint's weight changes. Otherwise the new joints get zero weight, ready
to paint.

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
