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


def bind(mesh, joints, most=4):
    """Give an unskinned mesh automatic weights."""
    cmds.skinCluster(
        joints,
        mesh,
        toSelectedBones=True,
        bindMethod=1,  # closest in hierarchy: fingers do not grab each other
        maximumInfluences=most,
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

    def share(point):
        offset = v.sub(point, start)
        if v.length(offset) > reach or v.dot(offset, forward) < 0:
            return None
        return weights.split(point, bones)

    return _hand_over(mesh, skin, donor, share)


def spread_twist(mesh, skin, builder):
    """Spread the elbow joint's weight along its twist joints.

    Automatic weights cannot do this: to them the forearm bone is always nearer
    than joints lying on top of it.
    """
    plan = builder.plan
    start, end = plan.arm[-1].position, plan.palm.position
    along = v.sub(end, start)
    elbow = builder.joint_name(plan.arm[-1])
    joints = [elbow] + [builder.joint_name(j) for j in plan.twists]

    def share(point):
        fraction = v.dot(v.sub(point, start), along) / v.dot(along, along)
        return weights.split_twist(fraction, joints) if fraction > 0 else None

    return _hand_over(mesh, skin, elbow, share)


def _hand_over(mesh, skin, donor, share):
    """Replace the donor's weight on each vertex with ``share(point)`` of it.

    ``share`` returns {joint: part of 1}, or None to leave the vertex alone.
    Returns the number of vertices changed.
    """
    flat = cmds.xform(mesh + ".vtx[*]", query=True, worldSpace=True, translation=True)
    changed = 0
    for i, point in enumerate(zip(flat[0::3], flat[1::3], flat[2::3])):
        parts = share(point)
        if not parts:
            continue
        vertex = "{}.vtx[{}]".format(mesh, i)
        held = cmds.skinPercent(skin, vertex, query=True, transform=donor)
        if held < 1e-4:
            continue
        # The donor may keep a part, so it starts at zero and can be overwritten.
        values = {donor: 0.0}
        values.update((joint, held * part) for joint, part in parts.items())
        cmds.skinPercent(
            skin, vertex, transformValue=list(values.items()), normalize=False
        )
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
