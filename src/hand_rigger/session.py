"""The guided workflow, independent of any UI.

A Session knows which step the user is on, which landmark comes next and what
the main button should say. The panel calls ``tick`` a few times a second, draws
whatever ``view`` returns and forwards clicks to the methods here.
"""

from .core import plan as planning
from .core import vector as v
from .core.spec import DigitSpec, HandSpec, mirror_name
from .errors import HandRiggerError
from .scene import builder, mesh as meshes, tools
from .scene.guides import BASE, CURVE, PALM, TIP, Guides, key, sample_curve
from .scene.undo import undo_chunk

SETUP, PLACE, RIG, DONE = range(4)


class View(object):
    """Everything the panel needs to draw one moment of the workflow."""

    def __init__(self, title, text, action, enabled=True):
        self.title = title
        self.text = text
        self.action = action
        self.enabled = enabled

    def __eq__(self, other):
        return isinstance(other, View) and vars(self) == vars(other)


class Session(object):
    def __init__(self, viewport=None, probe=meshes.ThicknessProbe):
        self.viewport = viewport or tools.ViewportTools()
        self._probe = probe
        self._reset()

    def _reset(self):
        self.step = SETUP
        self.spec = HandSpec()
        self.method = tools.PAINT
        self.target = None  # the landmark being placed
        self.guides = None
        self.placed = frozenset()
        self.notice = ""
        self._candidates = []
        self._selected = 0

    # Reading state

    @property
    def mesh(self):
        """The mesh being rigged: the selected one, else the one in use."""
        if self.step == SETUP and len(self._candidates) == 1:
            return self._candidates[0]
        return self.guides.mesh if self.guides else None

    @property
    def mesh_label(self):
        return self.mesh.split("|")[-1] if self.mesh else ""

    @property
    def is_rebuild(self):
        return bool(self.guides and self.guides.rig_roots)

    def digit_done(self, name):
        return key(name, CURVE) in self.placed or (
            key(name, BASE) in self.placed and key(name, TIP) in self.placed
        )

    def landmark_done(self, landmark):
        if landmark in self.placed:
            return True
        digit = landmark.partition(".")[0]
        if landmark == key(digit, CURVE):
            return self.digit_done(digit)
        return key(digit, CURVE) in self.placed

    @property
    def all_placed(self):
        return PALM in self.placed and all(
            self.digit_done(d.name) for d in self.spec.digits
        )

    def label(self, landmark):
        if landmark == PALM:
            return "palm"
        digit, _, part = landmark.partition(".")
        name = self.spec.digit(digit).label
        return name + {BASE: " knuckle", TIP: " tip", CURVE: ""}[part]

    def view(self):
        return (
            self._setup_view,
            self._place_view,
            self._rig_view,
            self._done_view,
        )[self.step]()

    def _setup_view(self):
        title = "Choose the hand"
        if len(self._candidates) > 1:
            return View(title, "Select only one mesh.", "Start placing guides", False)
        if not self.mesh:
            return View(
                title,
                "Select the hand mesh in the viewport.",
                "Start placing guides",
                False,
            )
        return View(
            title,
            "Check the side and digits below, then start.",
            "Start placing guides",
        )

    def _place_view(self):
        if self.target is None:
            return View(
                "All guides placed",
                "Move any yellow guide to fine-tune it, or click a dot below to "
                "place it again.",
                "Continue to rig options",
            )
        name = self.label(self.target)
        kind = self._kind(self.target)
        active = self.viewport.is_active(kind)
        if kind == tools.PAINT:
            title = "Paint the " + name.lower()
            text = {
                PALM: "Paint all the way around the wrist, where the hand starts.",
                BASE: "Paint a ring around the joint where this digit starts.",
                TIP: "Paint the last few faces at the very end of this digit.",
            }[self.target.partition(".")[2] or PALM]
            text += " Hold B and drag to resize the brush."
            if self._selected or active:
                return View(title, text, "Set " + name, bool(self._selected))
            return View(title, text, "Resume painting")
        if kind == tools.SKETCH:
            return View(
                "Draw the {} digit".format(name.lower()),
                "Drag one stroke along it, in either direction. "
                "It is saved when you let go.",
                "Waiting for a stroke" if active else "Resume drawing",
                not active,
            )
        return View(
            "Click along the {} digit".format(name.lower()),
            "Click once for each joint, knuckle to tip. Backspace removes the last "
            "point.",
            "Finish " + name if active else "Resume clicking",
        )

    def _rig_view(self):
        if self.is_rebuild:
            return View(
                "Choose rig options",
                "Rebuilding replaces the current rig, including its skin weights "
                "and any animation on its controls.",
                "Rebuild rig",
            )
        return View(
            "Choose rig options",
            "You can come back and change these after building.",
            "Build rig",
        )

    def _done_view(self):
        text = "One undo removes the rig. Go back to adjust and rebuild it."
        if self.spec.controls:
            text = "Select the palm control for fist, spread and curl sliders. " + text
        return View("Rig built", text, "Rig another hand")

    # Moving through the workflow

    def resume(self):
        """Pick up unfinished guides already in the scene, if there are any."""
        for guides in Guides.in_scene():
            if not guides.rig_roots and guides.mesh:
                self._adopt(guides)
                self.notice = "Continuing with the guides already in this scene."
                self._go_place(None)
                return

    def primary(self):
        """The main button."""
        self.notice = ""
        if self.step == SETUP:
            self._begin()
        elif self.step == PLACE:
            self._confirm_landmark()
        elif self.step == RIG:
            self._build()
        else:
            self.viewport.release()
            self._reset()

    def back(self):
        self.notice = ""
        if self.step == DONE:
            self.guides.show(True)
        self.viewport.release()
        self.step = max(self.step - 1, SETUP)
        if self.step == PLACE:
            self.target = None
        self.tick()

    def pause(self):
        """The panel was hidden or closed."""
        self.viewport.release()

    def save_options(self):
        if self.guides:
            self.guides.save(self.spec)

    def set_method(self, method):
        if method != self.method:
            self.method = method
            if self.step == PLACE and self.target:
                self.focus(self.target)

    def focus(self, landmark):
        """Place, or place again, one landmark."""
        self.target = self._translate(landmark)
        self._activate()

    def tick(self):
        """Catch up with the scene. Returns True when a stroke was captured."""
        if self.guides and not self._guides_alive():
            self.viewport.release()
            self._reset()
            self.notice = "The guides are no longer in the scene, so you are back at Setup."
        if self.step == SETUP:
            self._candidates = meshes.selected_meshes()
        elif self.step == PLACE:
            self._sync_placed()
            if self.target and self._kind(self.target) == tools.PAINT:
                self._selected = len(meshes.selected_components(self.mesh))
            elif self.target and self.method == tools.SKETCH:
                return self._capture_stroke()
        elif self.step == DONE:
            if not any(builder.is_rig(r) for r in self.guides.rig_roots):
                self.step = RIG  # the build was undone, or the rig deleted
        return False

    # Setup

    def _begin(self):
        spec, mesh = self.spec, self.mesh
        if not mesh:
            raise HandRiggerError("Select the hand mesh in the viewport.")
        if not spec.name:
            raise HandRiggerError("Give the rig a name.")
        if not spec.digits:
            raise HandRiggerError("Add at least one digit.")
        if any(d.name.lower() == PALM for d in spec.digits):
            raise HandRiggerError('A digit cannot be called "palm".')
        if sum(d.is_thumb for d in spec.digits) > 1:
            raise HandRiggerError(
                "Only one digit name can start with thumb. Rename the others."
            )
        with undo_chunk("Start hand guides"):
            if self.guides:
                self.guides.save(spec, mesh)
            else:
                same_name = [
                    g for g in Guides.in_scene() if g.spec.prefix == spec.prefix
                ]
                if same_name:
                    self._adopt(same_name[0])
                    self.guides.save(self.spec, mesh)
                    self.notice = "Found existing guides for {}, so using those.".format(
                        spec.prefix
                    )
                else:
                    self.guides = Guides.create(spec, mesh)
            self.guides.show(True)
            self._go_place(None)

    def _adopt(self, guides):
        self.guides = guides
        self.spec = guides.spec

    def _guides_alive(self):
        return bool(self.guides.group and self.guides.mesh)

    # Placing

    def _landmarks(self):
        result = [PALM]
        for digit in self.spec.digits:
            parts = (BASE, TIP) if self.method == tools.PAINT else (CURVE,)
            result += [key(digit.name, part) for part in parts]
        return result

    def _translate(self, landmark):
        """The current method's version of a landmark."""
        if landmark == PALM:
            return PALM
        digit, _, part = landmark.partition(".")
        if self.method != tools.PAINT:
            return key(digit, CURVE)
        return key(digit, BASE if part == CURVE else part)

    def _kind(self, landmark):
        return tools.PAINT if landmark == PALM else self.method

    def _go_place(self, after):
        """Enter the Place step at the next landmark that still needs placing."""
        self.step = PLACE
        self.placed = frozenset(self.guides.nodes())
        order = self._landmarks()
        start = order.index(after) + 1 if after in order else 0
        waiting = [m for m in order[start:] + order[:start] if not self.landmark_done(m)]
        self.target = waiting[0] if waiting else None
        self._activate()

    def _activate(self):
        self._selected = 0
        if self.target is None:
            self.viewport.release()
        else:
            self.viewport.activate(
                self._kind(self.target), self.mesh, meshes.size(self.mesh)
            )

    def _sync_placed(self):
        """Notice guides removed by undo or deleted by hand."""
        placed = frozenset(self.guides.nodes())
        lost = self.placed - placed
        self.placed = placed
        if lost:
            order = self._landmarks()
            lost = [
                m
                for m in map(self._translate, lost)
                if m in order and not self.landmark_done(m)
            ]
            if lost:
                self.target = min(lost, key=order.index)
        elif self.target is None and not self.all_placed:
            missing = [m for m in self._landmarks() if not self.landmark_done(m)]
            self.target = missing[0]

    def _confirm_landmark(self):
        if self.target is None:
            self.viewport.release()
            self.step = RIG
            return
        kind = self._kind(self.target)
        if kind == tools.PAINT:
            components = meshes.selected_components(self.mesh)
            if components:
                self._capture_paint(components)
            else:
                self._activate()
        elif self.viewport.is_active(kind) and kind == tools.POINTS:
            self.viewport.finish_curve()
            if not self._capture_stroke():
                self._activate()
                raise HandRiggerError("Click at least two points along the digit first.")
        else:
            self._activate()

    def _capture_paint(self, components):
        done = self.target
        center = meshes.component_center(components)
        with undo_chunk("Set " + self.label(done)):
            self.guides.set_point(done, center, meshes.size(self.mesh) * 0.03)
            self._go_place(done)

    def _capture_stroke(self):
        curves = self.viewport.new_curves()
        if not curves:
            return False
        done = self.target
        digit = done.partition(".")[0]
        points = sample_curve(curves[-1])
        exact = self.method == tools.POINTS
        too_short = v.polyline_length(points) < meshes.size(self.mesh) * 0.02
        with undo_chunk("Draw " + self.label(done)):
            self.viewport.ignore_existing_curves()
            self.viewport.discard(curves)
            if too_short:
                self.notice = "That stroke was too short, so it was ignored."
                self._activate()
                return True
            self.notice = ""
            if exact:
                self.spec.digits = [
                    DigitSpec(d.name, len(points)) if d.name == digit else d
                    for d in self.spec.digits
                ]
                self.guides.save(self.spec)
            self.guides.set_curve(digit, points, smooth=not exact)
            self._go_place(done)
        return True

    # Building

    def _build(self):
        spec, mesh = self.spec, self.mesh
        palm, digit_points = self.guides.points()
        if palm is None:
            raise HandRiggerError("The palm has no guide yet.")
        reach = max(
            [v.distance(palm, p) for points in digit_points.values() for p in points]
            or [0.0]
        )
        probe = self._probe(mesh, reach * 0.5) if spec.center else None
        plans = [planning.make_plan(spec, palm, digit_points, probe)]
        if spec.mirror and spec.can_mirror:
            plans.append(planning.mirror_plan(plans[0], spec.name))

        wanted = self.guides.rig_roots + [p.root for p in plans]
        old = [r for r in dict.fromkeys(wanted) if builder.is_rig(r)]
        builder.check_names(plans, old)
        anchors, warnings = self._anchors(plans, old)

        with undo_chunk("Build hand rig", rollback=True):
            for root in old:
                builder.remove_rig(root)
            joints, roots = [], []
            for hand, anchor in zip(plans, anchors):
                maker = builder.HandBuilder(hand, spec.controls, spec.ik)
                roots.append(maker.build())
                if anchor:
                    builder.attach(roots[-1], anchor)
                if meshes.contains(mesh, hand.palm.position):
                    joints += maker.bind_joints
                elif spec.bind:
                    warnings.append(
                        "{} is outside the mesh, so it was not bound.".format(hand.prefix)
                    )
            if spec.bind and joints and builder.bind(mesh, joints):
                warnings.append(
                    "The mesh was already skinned. The new joints were added with "
                    "zero weight, ready to paint."
                )
            self.guides.rig_roots = roots
            self.guides.save(spec)
            self.guides.show(False)
        self.notice = " ".join(warnings)
        self.step = DONE

    def _anchors(self, plans, old):
        """The existing joint each hand should follow, or None."""
        target, warnings = self.spec.attach_to, []
        if not target:
            return [None] * len(plans), warnings
        if not builder.exists(target):
            raise HandRiggerError(
                "{} no longer exists. Choose the wrist again.".format(target)
            )
        if builder.inside(target, old):
            raise HandRiggerError("The wrist must be a joint outside this hand rig.")
        anchors = [target]
        if len(plans) > 1:
            mirrored = mirror_name(target.split("|")[-1])
            found = mirrored != target.split("|")[-1] and builder.exists(mirrored)
            anchors.append(mirrored if found else None)
            if not found:
                warnings.append("No matching wrist was found for the mirrored hand.")
        return anchors, warnings

    def attach_to_selection(self):
        """Use the selected joint as the wrist, or clear it if none is selected."""
        self.notice = ""
        self.spec.attach_to = builder.selected_transform(self.mesh) or ""
        if not self.spec.attach_to:
            self.notice = "Select the arm's wrist joint first, then click again."
        self.save_options()
