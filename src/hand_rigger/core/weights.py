"""Skin weights for a hand added to a mesh that already has a skin."""

from . import vector as v


class Bone(object):
    """One weighted segment. ``digit`` is None for the palm and arm."""

    def __init__(self, joint, digit, start, end):
        self.joint, self.digit, self.start, self.end = joint, digit, start, end

    def distance(self, point):
        along = v.sub(self.end, self.start)
        t = v.dot(v.sub(point, self.start), along) / max(v.dot(along, along), 1e-12)
        return v.distance(point, v.lerp(self.start, self.end, min(max(t, 0.0), 1.0)))


def bones_for(plan, name_of):
    """The weighted bones of a planned hand, from the arm down."""
    palm = plan.palm.position
    knuckles = v.average(d.finger[0].position for d in plan.digits)
    bones = [Bone(name_of(plan.palm), None, palm, v.lerp(palm, knuckles, 0.8))]
    for a, b in zip(plan.arm, plan.arm[1:] + [plan.palm]):
        bones.append(Bone(name_of(a), None, a.position, b.position))
    for digit in plan.digits:
        for a, b in zip(digit.joints, digit.joints[1:]):
            bones.append(Bone(name_of(a), digit.name, a.position, b.position))
    return bones


def split(point, bones, most=3):
    """Share one unit of weight among bones: {joint: share}.

    Only the nearest digit, the palm and the arm take part, so that fingers lying side by
    side never pull on each other.
    """
    gaps = [(bone.distance(point), i, bone) for i, bone in enumerate(bones)]
    digit = min(gaps)[2].digit
    near = sorted(g for g in gaps if g[2].digit in (digit, None))[:most]
    floor = max(near[0][0], 1e-6)
    shares = {bone.joint: (floor / max(gap, floor)) ** 4 for gap, _, bone in near}
    total = sum(shares.values())
    return {joint: share / total for joint, share in shares.items()}


def split_twist(fraction, joints):
    """Share one unit of forearm weight by position along the bone.

    ``joints`` are the elbow and then its twist joints, evenly spaced from 0 to 1.
    """
    at = min(max(fraction, 0.0), 1.0) * (len(joints) - 1)
    i = min(int(at), len(joints) - 2)
    return {joints[i]: 1.0 - (at - i), joints[i + 1]: at - i}
