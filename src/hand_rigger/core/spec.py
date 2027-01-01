"""What the user asked for: digits, side and rig options."""

import json
import re

from . import naming

LEFT, RIGHT, CENTER = "L", "R", "C"
MIN_JOINTS, MAX_JOINTS = 2, 10
MAX_DIGITS = 20
MAX_TWISTS = 5
AUTO_IK_JOINTS = range(3, 6)

HAND, FOREARM, ARM = "hand", "forearm", "arm"
PALM, ELBOW, SHOULDER = "palm", "elbow", "shoulder"
ARM_PARTS = {HAND: (), FOREARM: (ELBOW,), ARM: (ELBOW, SHOULDER)}

PRESETS = (
    ("Human (5 digits)", ("thumb", "index", "middle", "ring", "pinky")),
    ("Cartoon (4 digits)", ("thumb", "index", "middle", "pinky")),
    ("Six fingers", ("thumb", "index", "middle", "ring", "pinky", "sixth")),
    ("Claw (3 digits)", ("inner", "middle", "outer")),
)


def clean_name(text):
    """Turn user text into something Maya accepts as part of a node name."""
    name = re.sub(r"\W+", "_", text.strip(), flags=re.ASCII).strip("_")
    return "_" + name if name[:1].isdigit() else name


def parse_digit_names(text):
    """Split 'thumb, index' into names, dropping blanks and repeats."""
    names = []
    for part in text.split(","):
        name = clean_name(part)
        if name and name not in names:
            names.append(name)
    return names[:MAX_DIGITS]


class DigitSpec(object):
    def __init__(self, name, joints=4, ik=None):
        self.name = name
        self.ik = ik  # None lets the tool choose
        self.joints = max(MIN_JOINTS, min(MAX_JOINTS, int(joints)))

    @property
    def is_thumb(self):
        return self.name.lower().startswith("thumb")

    @property
    def uses_ik(self):
        """Whether an IK switch suits this digit, unless the user has said.

        Two joints cannot bend. From six up, one pole vector bends the chain
        unevenly and FK gives better poses.
        """
        if self.joints < 3:
            return False
        return self.joints in AUTO_IK_JOINTS if self.ik is None else self.ik

    @property
    def label(self):
        return self.name.replace("_", " ").strip().capitalize()


class HandSpec(object):
    OPTIONS = {
        "metacarpals": False,
        "center": True,
        "controls": True,
        "ik": True,
        "bind": True,
        "mirror": False,
    }

    def __init__(self, name="hand", side=LEFT, digits=None, attach_to="", arm=HAND,
                 naming_template=naming.DEFAULT, twists=3, **options):
        self.name = name
        self.side = side
        self.digits = digits or [DigitSpec(n) for n in PRESETS[0][1]]
        self.attach_to = attach_to
        self.arm = arm
        self.twists = twists  # along the forearm, when there is one
        self.naming_template = naming_template
        for key, default in self.OPTIONS.items():
            setattr(self, key, bool(options.get(key, default)))

    @property
    def prefix(self):
        return "{}_{}".format(self.side, self.name)

    @property
    def can_mirror(self):
        return self.side != CENTER

    @property
    def body_parts(self):
        """Landmarks that are not digits, in the order they are placed."""
        return (PALM,) + ARM_PARTS[self.arm]

    def digit(self, name):
        return next(d for d in self.digits if d.name == name)

    def set_digit_names(self, names):
        """Change the digits, keeping the joint counts of those that remain."""
        known = {d.name: d for d in self.digits}
        self.digits = [known.get(n) or DigitSpec(n) for n in names]

    def to_json(self):
        data = {key: getattr(self, key) for key in self.OPTIONS}
        data.update(
            name=self.name,
            side=self.side,
            attach_to=self.attach_to,
            arm=self.arm,
            twists=self.twists,
            naming_template=self.naming_template,
            digits=[[d.name, d.joints, d.ik] for d in self.digits],
        )
        return json.dumps(data, sort_keys=True)

    @classmethod
    def from_json(cls, text):
        data = json.loads(text)
        data["digits"] = [DigitSpec(*item) for item in data["digits"]]
        return cls(**data)


def other_side(side):
    return {LEFT: RIGHT, RIGHT: LEFT}.get(side, side)


def mirror_name(name):
    """Swap the side token of a node name: L_wrist, wrist_l, LeftHand."""
    swaps = {"L": "R", "R": "L", "l": "r", "r": "l"}
    swapped = re.sub(
        r"(^|_)([LRlr])(?=_|$)", lambda m: m.group(1) + swaps[m.group(2)], name
    )
    if swapped != name:
        return swapped
    words = {"Left": "Right", "Right": "Left", "left": "right", "right": "left"}
    return re.sub("Left|Right|left|right", lambda m: words[m.group(0)], name)
