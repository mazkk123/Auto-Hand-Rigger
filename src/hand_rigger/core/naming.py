"""Node naming conventions.

Every name in a rig comes from one template, so a build cannot mix styles.
Tokens: {side}, {rig} (the rig's name), {part} (index_01) and {type} (jnt, ctl).
"""

import re

from ..errors import HandRiggerError

DEFAULT = "{side}_{rig}_{part}_{type}"
SUFFIX_SIDE = "{rig}_{part}_{side}_{type}"
UNREAL = "unreal"

CONVENTIONS = (
    (DEFAULT, "L_hand_index_01_jnt"),
    (SUFFIX_SIDE, "hand_index_01_L_jnt"),
    (UNREAL, "index_01_l  (Unreal)"),
)

_TOKENS = {"side", "rig", "part", "type"}
_UNREAL_PARTS = {"palm": "hand", "elbow": "lowerarm", "shoulder": "upperarm"}


def check_template(template):
    """Raise if a convention could not give every node a valid, distinct name."""
    if template == UNREAL:
        return
    tokens = re.findall(r"{(\w*)}", template)
    if set(tokens) - _TOKENS or not {"side", "part", "type"} <= set(tokens):
        raise HandRiggerError(
            "A naming template needs {side}, {part} and {type}, and may use {rig}."
        )
    if not re.match(r"^\w*$", re.sub(r"{\w+}", "", template), re.ASCII):
        raise HandRiggerError(
            "A naming template can only add letters, numbers and underscores."
        )


def make_name(template, side, rig, part, kind):
    """One node name. Without a part, the name stands for the whole rig."""
    if template == UNREAL:
        side = side.lower()
        part = _UNREAL_PARTS.get(part, part).replace("_meta", "_metacarpal")
        part = part.replace("elbow_twist", "lowerarm_twist")
        pieces = [part or rig, "" if kind == "jnt" else kind, side]
        text = "_".join(pieces)
    else:
        if "{rig}" not in template and not part:
            part = rig
        text = template.format(side=side, rig=rig, part=part, type=kind)
    # Empty tokens leave doubled underscores behind.
    return re.sub("_+", "_", text).strip("_")
