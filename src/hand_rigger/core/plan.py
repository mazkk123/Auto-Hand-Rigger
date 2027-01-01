"""Turn guide positions into an exact list of joints to create.

Working out the whole rig before touching the scene means bad input is caught
while an existing rig is still intact.

Joint axes, on both sides: X runs down the bone, Y points out of the back of
the hand and Z is the hinge, so a negative Z rotation always curls the finger.
"""

import math

from . import vector as v
from .naming import make_name
from .spec import ELBOW, PALM, RIGHT, SHOULDER, other_side
from ..errors import HandRiggerError

SEGMENT, METACARPAL, TIP, TWIST = "segment", "metacarpal", "tip", "twist"

PHALANX_RATIO = 0.75  # each finger bone is about 3/4 the length of the last
METACARPAL_POSITION = 0.3  # fraction of the way from palm to knuckle
THUMB_ROLL = 45.0  # degrees the thumb hinge is turned from the finger hinges


class JointPlan(object):
    def __init__(self, part, role, matrix, radius):
        self.part = part
        self.role = role
        self.matrix = matrix
        self.radius = radius

    @property
    def position(self):
        return tuple(self.matrix[12:15])

    def axis(self, index):
        return tuple(self.matrix[index * 4 : index * 4 + 3])


class DigitPlan(object):
    def __init__(self, name, is_thumb, joints, spread, ik=False):
        self.name = name
        self.ik = ik
        self.is_thumb = is_thumb
        self.joints = joints
        self.spread = spread

    @property
    def finger(self):
        """The joints from the knuckle down, without any metacarpal."""
        return [j for j in self.joints if j.role != METACARPAL]


class HandPlan(object):
    def __init__(self, template, side, rig, palm, digits, size, arm=(), arm_ik=False, twists=()):
        self.template = template
        self.side = side
        self.rig = rig
        self.arm_ik = arm_ik
        # Side joints of the elbow, evenly spaced. The last is at the wrist and
        # takes all of its roll but none of its bend.
        self.twists = list(twists)
        self.arm = list(arm)  # shoulder then elbow, as far as they were asked for
        self.palm = palm
        self.digits = digits
        self.size = size

    def name(self, part, kind):
        return make_name(self.template, self.side, self.rig, part, kind)

    @property
    def label(self):
        return "{}_{}".format(self.side, self.rig)

    @property
    def root(self):
        return self.name("", "rig")

    def joints(self):
        return self.arm + [self.palm] + [
            j for d in self.digits for j in d.joints
        ] + self.twists


def joint_fractions(count):
    """Where joints sit along a finger, with bones shortening toward the tip."""
    bones = [PHALANX_RATIO ** i for i in range(count - 1)]
    return [sum(bones[:i]) / sum(bones) for i in range(count)]


def thickness_midpoint(hits, tolerance):
    """Middle of the solid span nearest to zero, and half its thickness.

    ``hits`` are signed distances at which a line crosses a mesh. Crossings pair
    up as entry and exit. Returns (0, None) when no span is trustworthy.
    """
    crossings = []
    for hit in sorted(hits):
        if not crossings or hit - crossings[-1] > 1e-4 * tolerance:
            crossings.append(hit)
    if not crossings or len(crossings) % 2:
        return 0.0, None
    spans = zip(crossings[::2], crossings[1::2])
    start, end = min(spans, key=lambda s: max(s[0], -s[1], 0.0))
    if max(start, -end, 0.0) > tolerance:
        return 0.0, None
    return (start + end) / 2.0, (end - start) / 2.0


def orient_from_palm(points, palm):
    """Order a stroke knuckle to tip, whichever way it was drawn."""
    points = list(points)
    if v.distance(points[0], palm) > v.distance(points[-1], palm):
        points.reverse()
    return points


def back_of_hand(palm, digits, bases, side):
    """Direction out of the back of the hand.

    It comes from the palm and knuckles alone, so the hand can be anywhere in
    the scene at any angle. Digits must run from the thumb side outward.
    """
    names = [d.name for d in digits if not d.is_thumb]
    if len(names) < 2:
        names = [d.name for d in digits]
    spokes = [v.normalize(v.sub(bases[n], palm)) for n in names]
    total = (0.0, 0.0, 0.0)
    for a, b in zip(spokes, spokes[1:]):
        total = v.add(total, v.cross(a, b))
    if v.length(total) < 1e-3:
        return (0.0, 1.0, 0.0)
    return v.normalize(v.scale(total, -1.0 if side == RIGHT else 1.0))


def _thumb_up(up, bases, digits):
    """Roll the thumb hinge so that the thumb closes across the palm."""
    thumb = next(d.name for d in digits if d.is_thumb)
    others = [bases[d.name] for d in digits if not d.is_thumb]
    if not others:
        return up
    outward = v.normalize(v.reject(v.sub(bases[thumb], v.average(others)), up), up)
    return v.normalize(v.add(up, v.scale(outward, math.tan(math.radians(THUMB_ROLL)))))


def _spread_weights(digits):
    """1 on the thumb side to -1 on the far side; the thumb is left out."""
    names = [d.name for d in digits if not d.is_thumb]
    middle = (len(names) - 1) / 2.0
    weights = {n: (middle - i) / middle if middle else 0.0 for i, n in enumerate(names)}
    return {d.name: weights.get(d.name, 0.0) for d in digits}


def _plan_arm(arm_points, palm, hand_aim, up, side, radius):
    """Shoulder and elbow joints. Negative Z bends the elbow, as in a finger."""
    names = (SHOULDER, ELBOW)[-len(arm_points) :]
    points = list(arm_points) + [palm]
    # With the palm down an elbow points away from the thumb, not upward.
    thumbward = v.cross(hand_aim, up)
    back = v.scale(thumbward, 1.0 if side == RIGHT else -1.0)
    if len(points) == 3:
        chord = v.normalize(v.sub(points[2], points[0]))
        bend = v.reject(v.sub(points[1], points[0]), chord)
        if v.length(bend) > 0.02 * v.distance(points[0], points[2]):
            back = v.normalize(bend)
    return [
        JointPlan(name, SEGMENT, v.matrix(v.basis(v.sub(b, a), back), a), radius)
        for name, a, b in zip(names, points, points[1:])
    ]


def _plan_twists(elbow, palm, count):
    return [
        JointPlan(
            "{}_twist_{:02d}".format(elbow.part, i),
            TWIST,
            elbow.matrix[:12]
            + tuple(v.lerp(elbow.position, palm.position, i / float(count)))
            + (1.0,),
            elbow.radius,
        )
        for i in range(1, count + 1)
    ]


def make_plan(spec, palm, digit_points, probe=None, arm_points=()):
    """Plan one hand.

    ``digit_points`` maps digit names to two or more points. A digit with
    exactly as many points as joints uses them unchanged. ``probe(point,
    direction)`` returns the point moved to the middle of the mesh and the local
    half thickness (or None). ``arm_points`` run from the shoulder down.
    """
    chains = {}
    for digit in spec.digits:
        points = digit_points.get(digit.name)
        if not points or len(points) < 2:
            raise HandRiggerError("{} has no guide yet.".format(digit.label))
        if v.polyline_length(points) < 1e-4 * v.distance(points[0], palm):
            raise HandRiggerError(
                "The {} guides are on top of each other.".format(digit.label)
            )
        points = orient_from_palm(points, palm)
        if len(points) != digit.joints:
            points = v.sample_polyline(points, joint_fractions(digit.joints))
        chains[digit.name] = points

    size = max(v.distance(palm, chain[-1]) for chain in chains.values())
    bases = {name: chain[0] for name, chain in chains.items()}
    for digit in spec.digits:
        if v.distance(bases[digit.name], palm) < 1e-3 * size:
            raise HandRiggerError(
                "The {} knuckle is on top of the palm guide.".format(digit.label)
            )
    up = back_of_hand(palm, spec.digits, bases, spec.side)
    ups = {
        d.name: _thumb_up(up, bases, spec.digits) if d.is_thumb else up
        for d in spec.digits
    }

    def centered(point, direction):
        moved, half = probe(point, direction) if probe and spec.center else (point, None)
        return moved, half * 1.4 if half else size * 0.07

    palm, palm_radius = centered(palm, up)
    aim = v.sub(v.average(bases.values()), palm)
    palm_joint = JointPlan(
        PALM,
        SEGMENT,
        v.matrix(v.basis(aim, up), palm),
        max(palm_radius, size * 0.2),
    )

    weights = _spread_weights(spec.digits)
    digits = []
    for digit in spec.digits:
        placed = [centered(p, ups[digit.name]) for p in chains[digit.name]]
        roles = [SEGMENT] * (len(placed) - 1) + [TIP]
        if spec.metacarpals and not digit.is_thumb:
            start = v.lerp(palm, placed[0][0], METACARPAL_POSITION)
            placed.insert(0, (start, placed[0][1]))
            roles.insert(0, METACARPAL)
        positions = [p for p, _ in placed]
        joints = []
        number = 0
        for i, role in enumerate(roles):
            # The tip has no bone after it, so it copies the previous direction.
            j = min(i, len(positions) - 2)
            axes = v.basis(v.sub(positions[j + 1], positions[j]), ups[digit.name])
            if role == METACARPAL:
                label = "meta"
            else:
                number += 1
                label = "{:02d}".format(number)
            joints.append(
                JointPlan(
                    "{}_{}".format(digit.name, label),
                    role,
                    v.matrix(axes, positions[i]),
                    placed[i][1],
                )
            )
        digits.append(
            DigitPlan(
                digit.name,
                digit.is_thumb,
                joints,
                weights[digit.name],
                spec.controls and spec.ik and digit.uses_ik,
            )
        )
    arm = []
    if arm_points:
        arm_points = list(arm_points)
        # A line through the shoulder would cross the torso, so only the elbow
        # is centered. The shoulder stays at the middle of the painted ring.
        arm_points[-1] = centered(arm_points[-1], up)[0]
        for a, b in zip(arm_points, arm_points[1:] + [palm]):
            if v.distance(a, b) < 0.05 * size:
                raise HandRiggerError("The arm guides are too close together.")
        hand_aim = palm_joint.axis(0)
        arm = _plan_arm(arm_points, palm, hand_aim, up, spec.side, size * 0.35)
    return HandPlan(
        spec.naming_template,
        spec.side,
        spec.name,
        palm_joint,
        digits,
        size,
        arm,
        spec.controls and spec.ik and len(arm) == 2,
        _plan_twists(arm[-1], palm_joint, spec.twists) if arm else (),
    )


def mirror_plan(plan):
    """The same hand reflected across the world YZ plane."""

    def flip(joint):
        x, y, _ = (joint.axis(i) for i in range(3))
        x, y = (-x[0], x[1], x[2]), (-y[0], y[1], y[2])
        px, py, pz = joint.position
        return JointPlan(
            joint.part,
            joint.role,
            v.matrix((x, y, v.cross(x, y)), (-px, py, pz)),
            joint.radius,
        )

    digits = [
        DigitPlan(d.name, d.is_thumb, [flip(j) for j in d.joints], d.spread, d.ik)
        for d in plan.digits
    ]
    return HandPlan(
        plan.template,
        other_side(plan.side),
        plan.rig,
        flip(plan.palm),
        digits,
        plan.size,
        [flip(j) for j in plan.arm],
        plan.arm_ik,
        [flip(j) for j in plan.twists],
    )


def pole_position(joints, size):
    """Where the IK pole goes: on the side the finger already bends toward."""
    start, end = joints[0].position, joints[-1].position
    middle = joints[len(joints) // 2]
    chord = v.normalize(v.sub(end, start))
    bend = v.reject(v.sub(middle.position, start), chord)
    if v.length(bend) < 0.02 * v.distance(start, end):
        bend = v.reject(middle.axis(1), chord)
    return v.add(middle.position, v.scale(v.normalize(bend), size))
