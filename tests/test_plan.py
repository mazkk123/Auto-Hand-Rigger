import math

import pytest

from hand import DIGITS, PALM
from hand_rigger.core import plan, vector as v
from hand_rigger.core.spec import (
    DigitSpec,
    HandSpec,
    clean_name,
    mirror_name,
    parse_digit_names,
)
from hand_rigger.errors import HandRiggerError


def rotate(p, degrees=70):
    """An arbitrary tilt, to prove that nothing depends on the world axes."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    x, y, z = p
    x, y = c * x - s * y, s * x + c * y
    return (x + 5, c * y - s * z - 3, s * y + c * z + 9)


def make(spec=None, move=lambda p: p, probe=None):
    points = {n: [move(p) for p in pair] for n, pair in DIGITS.items()}
    return plan.make_plan(spec or HandSpec(), move(PALM), points, probe)


def close(a, b):
    return v.distance(a, b) < 1e-6


def curl_direction(joint):
    """Where the end of a bone goes with a small negative Z rotation."""
    return v.scale(joint.axis(1), -1)


def test_joints_run_knuckle_to_tip_with_shortening_bones():
    index = make().digits[1]
    positions = [j.position for j in index.joints]
    assert close(positions[0], DIGITS["index"][0])
    assert close(positions[-1], DIGITS["index"][1])
    bones = [v.distance(a, b) for a, b in zip(positions, positions[1:])]
    assert bones == sorted(bones, reverse=True)


def test_axes_are_right_handed_and_aim_down_the_bone():
    for digit in make().digits:
        for a, b in zip(digit.joints, digit.joints[1:]):
            x, y, z = (a.axis(i) for i in range(3))
            assert close(x, v.normalize(v.sub(b.position, a.position)))
            assert close(v.cross(x, y), z)


def test_fingers_curl_toward_the_palm_wherever_the_hand_is():
    for move in (lambda p: p, rotate):
        down = v.normalize(v.sub(move((0, -1, 0)), move((0, 0, 0))))
        for digit in make(move=move).digits:
            if not digit.is_thumb:
                assert v.dot(curl_direction(digit.joints[0]), down) > 0.99


def test_right_hand_curls_the_same_way():
    points = {n: [(-x, y, z) for x, y, z in pair] for n, pair in DIGITS.items()}
    right = plan.make_plan(HandSpec(side="R"), PALM, points)
    mirrored = plan.mirror_plan(make(), "hand")
    for a, b in zip(right.joints(), mirrored.joints()):
        assert a.name == b.name
        assert max(abs(p - q) for p, q in zip(a.matrix, b.matrix)) < 1e-6
    assert curl_direction(right.digits[1].joints[0])[1] < -0.99


def test_thumb_closes_across_the_palm():
    direction = curl_direction(make().digits[0].joints[0])
    assert direction[1] < 0 and direction[2] < 0  # down, and toward the fingers


def test_metacarpals_are_added_to_fingers_only():
    digits = make(HandSpec(metacarpals=True)).digits
    assert [len(d.joints) for d in digits] == [4, 5, 5, 5, 5]
    assert digits[1].joints[0].name == "L_hand_index_meta"


def test_strokes_drawn_backward_are_turned_around():
    points = {n: list(pair) for n, pair in DIGITS.items()}
    points["index"].reverse()
    index = plan.make_plan(HandSpec(), PALM, points).digits[1]
    assert close(index.joints[0].position, DIGITS["index"][0])


def test_exact_points_are_used_unchanged():
    spec = HandSpec(digits=[DigitSpec("finger", 3)])
    clicked = [(1, 0, 0), (1.5, 0.5, 0), (4, 0, 0)]
    joints = plan.make_plan(spec, PALM, {"finger": clicked}).digits[0].joints
    assert [j.position for j in joints] == clicked


@pytest.mark.parametrize("count", [1, 2, 10])
def test_any_number_of_digits(count):
    names = ["claw{}".format(i) for i in range(count)]
    points = {n: [(2, 0, -i), (4, 0, -i)] for i, n in enumerate(names)}
    spec = HandSpec(digits=[DigitSpec(n, 2) for n in names])
    assert len(plan.make_plan(spec, PALM, points).joints()) == 1 + count * 2


def test_missing_and_collapsed_guides_are_explained():
    with pytest.raises(HandRiggerError, match="Thumb has no guide"):
        plan.make_plan(HandSpec(), PALM, {})
    points = dict(DIGITS, thumb=((1, 0, 1), (1, 0, 1)))
    with pytest.raises(HandRiggerError, match="on top of each other"):
        plan.make_plan(HandSpec(), PALM, points)


@pytest.mark.parametrize(
    "hits, expected",
    [
        ([-1.0, 0.0], (-0.5, 0.5)),  # painted on the skin
        ([-1.0, 3.0], (1.0, 2.0)),  # already inside
        ([-9.0, -8.0, -1.0, 0.0], (-0.5, 0.5)),  # something else further away
        ([-1.0, 0.0, 2.0], (0.0, None)),  # open mesh
        ([-9.0, -8.0], (0.0, None)),  # nothing within reach
        ([], (0.0, None)),
    ],
)
def test_thickness_midpoint(hits, expected):
    assert plan.thickness_midpoint(hits, 3.0) == expected


def test_pole_follows_an_existing_bend():
    joints = make().digits[1].joints
    assert plan.pole_position(joints, 1.0)[1] > 0.99  # straight: back of the hand
    spec = HandSpec(digits=[DigitSpec("f", 3)])
    bent = plan.make_plan(spec, PALM, {"f": [(1, 0, 0), (2, -1, 0), (3, 0, 0)]})
    assert plan.pole_position(bent.digits[0].joints, 1.0)[1] < -1


def test_smoothing_keeps_the_ends():
    noisy = [(i, (-1) ** i * 0.1, 0) for i in range(20)]
    smooth = v.smooth_polyline(noisy)
    assert smooth[0] == noisy[0] and smooth[-1] == noisy[-1]
    assert max(abs(p[1]) for p in smooth[5:-5]) < 0.02


def test_names():
    assert clean_name(" my hand! ") == "my_hand"
    assert clean_name("2nd") == "_2nd"
    assert parse_digit_names("thumb, a b,, thumb") == ["thumb", "a_b"]
    assert mirror_name("L_wrist_jnt") == "R_wrist_jnt"
    assert mirror_name("wrist_l") == "wrist_r"
    assert mirror_name("LeftHand") == "RightHand"
    assert mirror_name("wrist") == "wrist"


def test_spec_round_trip():
    spec = HandSpec("paw", "C", [DigitSpec("a", 3)], "wrist", ik=True, bind=False)
    assert HandSpec.from_json(spec.to_json()).to_json() == spec.to_json()
