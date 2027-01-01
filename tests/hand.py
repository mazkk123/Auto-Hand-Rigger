"""A left hand lying flat, fingers along +X, thumb toward +Z, back facing +Y."""

from hand_rigger.session import Session

PALM = (0.0, 0.0, 0.0)
DIGITS = {
    "thumb": ((1.0, 0.0, 1.5), (2.5, 0.0, 3.0)),
    "index": ((4.0, 0.0, 1.0), (7.5, 0.0, 1.2)),
    "middle": ((4.2, 0.0, 0.3), (8.0, 0.0, 0.3)),
    "ring": ((4.0, 0.0, -0.4), (7.5, 0.0, -0.5)),
    "pinky": ((3.6, 0.0, -1.1), (6.5, 0.0, -1.4)),
}


class Hand(object):
    """Drives a session the way a user would."""

    def __init__(self, scene):
        self.scene = scene
        self.landmarks = {"palm": PALM}
        for name, (base, tip) in DIGITS.items():
            self.landmarks[name + ".base"] = base
            self.landmarks[name + ".tip"] = tip
        self.landmarks["elbow"] = (-10.0, 0.0, 0.0)
        self.landmarks["shoulder"] = (-20.0, 0.0, 0.0)
        self.order = list(self.landmarks)
        # Two vertices per landmark, on the top skin either side of the point.
        points = []
        for x, y, z in self.landmarks.values():
            points += [(x, 0.2, z - 0.1), (x, 0.2, z + 0.1)]
        self.mesh = scene.add_mesh("hand_geo", points + [(-1, -0.2, 0)])
        self.session = Session()

    def start(self, **options):
        for name, value in options.items():
            setattr(self.session.spec, name, value)
        self.scene.selection = [self.mesh]
        self.session.tick()
        self.session.primary()
        return self.session

    def paint(self, landmark):
        i = self.order.index(landmark) * 2
        self.scene.selection = [
            "{}.f[{}]".format(self.mesh, n) for n in (i, i + 1)
        ]
        self.session.tick()
        self.session.primary()

    def paint_all(self):
        while self.session.target:
            self.paint(self.session.target)

    def build(self, **options):
        self.start(**options)
        self.paint_all()
        self.session.primary()
        self.session.primary()
        return self.session

    def joints(self):
        return sorted(n.name for n in self.scene.nodes if n.name.endswith("_jnt"))
