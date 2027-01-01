"""Binding the mesh, and adding a hand to a skin that is already there."""

from maya import cmds

from ..core import vector as v
from ..core import weights


def skin_of(mesh):
    """The skinCluster deforming a mesh, or None."""
    history = cmds.listHistory(mesh, pruneDagObjects=True) or []
    # ls([]) would list the whole scene, so only ask when there is history.
    skins = cmds.ls(history, type="skinCluster") if history else []
    return skins[0] if skins else None


def bind(mesh, joints):
    """Give an unskinned mesh automatic weights."""
    cmds.skinCluster(
        joints,
        mesh,
        toSelectedBones=True,
        bindMethod=1,  # closest in hierarchy: fingers do not grab each other
        maximumInfluences=4,
        obeyMaxInfluences=True,
        normalizeWeights=1,
    )


def extend(skin, joints):
    """Add joints to an existing skin without changing any weights."""
    for joint in joints:
        cmds.skinCluster(skin, edit=True, addInfluence=joint, weight=0.0)


def is_influence(skin, joint):
    influences = cmds.skinCluster(skin, query=True, influence=True)
    return cmds.ls(joint, long=True)[0] in cmds.ls(influences, long=True)


def take_over(mesh, skin, donor, builder):
    """Hand the donor joint's weight beyond the new joints over to them.

    Only weight that belonged to the donor moves, so the rest of the character
    keeps its weights exactly. Returns the number of vertices changed.
    """
    plan = builder.plan
    bones = weights.bones_for(plan, builder.joint_name)
    first = plan.joints()[0]
    start, forward = first.position, first.axis(0)
    reach = plan.size * 1.5 + v.polyline_length(
        [j.position for j in plan.arm + [plan.palm]]
    )
    flat = cmds.xform(
        mesh + ".vtx[*]", query=True, worldSpace=True, translation=True
    )
    changed = 0
    for i, point in enumerate(zip(flat[0::3], flat[1::3], flat[2::3])):
        offset = v.sub(point, start)
        if v.length(offset) > reach or v.dot(offset, forward) < 0:
            continue
        vertex = "{}.vtx[{}]".format(mesh, i)
        held = cmds.skinPercent(skin, vertex, query=True, transform=donor)
        if held < 1e-4:
            continue
        values = [(donor, 0.0)]
        values += [(j, held * s) for j, s in weights.split(point, bones).items()]
        cmds.skinPercent(skin, vertex, transformValue=values, normalize=False)
        changed += 1
    return changed


def detach(joints):
    """Remove joints from every skin that uses them, before they are deleted."""
    skins = set()
    for joint in joints:
        skins.update(
            cmds.listConnections(joint + ".worldMatrix", type="skinCluster") or []
        )
    for skin in skins:
        influences = set(
            cmds.ls(cmds.skinCluster(skin, query=True, influence=True), long=True)
        )
        if influences <= joints:
            cmds.skinCluster(skin, edit=True, unbind=True)
        else:
            for joint in influences & joints:
                cmds.skinCluster(skin, edit=True, removeInfluence=joint)
