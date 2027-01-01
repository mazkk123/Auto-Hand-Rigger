"""The guided workflow, independent of any UI.

A Session knows which step the user is on, which landmark comes next and what
the main button should say. The panel calls ``tick`` a few times a second, draws
whatever ``view`` returns and forwards clicks to the methods here.
"""

from .core import plan as planning
from .core import vector as v
from .core import naming
from .core.spec import (
    ELBOW,
    MAX_JOINTS,
    PALM,
    SHOULDER,
    HandSpec,
    mirror_name,
)
from .errors import HandRiggerError
from .scene import builder, mesh as meshes, skin, tools
from .scene.guides import BASE, CURVE, TIP, Guides, key, sample_curve
from .scene.preview import Preview
from .scene.undo import next_undo, undo, undo_chunk

SETUP, PLACE, RIG, DONE = range(4)

_RESERVED = (PALM, ELBOW, SHOULDER, "arm", "root")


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
        self._preview = Preview()
        self._reset()

    def _reset(self):
        self.step = SETUP
        self.spec = HandSpec()
        self.method = tools.PAINT
        self.target = None  # the landmark being placed
        self.guides = None
        self.placed = frozenset()
        self.notice = ""
        self.spec_version = 0  # goes up when undo changes the settings
        self.fist = 0.0  # how far the preview is curled, 0 to 10
        self.problem = ""  # why the rig cannot be built as things stand
        self._candidates = []
        self._selected = 0
        self._saved_spec = None
        self._previewed = None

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
        return all(self.landmark_done(m) for m in self._landmarks())

    def label(self, landmark):
        if landmark in self.spec.body_parts:
            return landmark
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
                ELBOW: "Paint a ring all the way around the elbow.",
                SHOULDER: "Paint a ring around the top of the arm, at the shoulder.",
                BASE: "Paint a ring around the joint where this digit starts.",
                TIP: "Paint the last few faces at the very end of this digit.",
            }[self.target.partition(".")[2] or self.target]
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
        if self.problem:
            return View("Choose rig options", self.problem, "Build rig", False)
        if self.is_rebuild:
            return View(
                "Choose rig options",
                "The preview skeleton shows the new rig. Rebuilding replaces the "
                "current one, including its skin weights and any animation on its "
                "controls.",
                "Rebuild rig",
            )
        return View(
            "Choose rig options",
            "The skeleton in the viewport is a live preview. Nothing is rigged "
            "until you build.",
            "Build rig",
        )

    def _done_view(self):
        text = "One undo removes the rig. Go back to adjust and rebuild it."
        if self.spec.controls:
            text = "Select the palm control for wrist, fist, spread and curl sliders. " + text
        return View("Rig built", text, "Rig another hand")

    # Moving through the workflow

    def resume(self):
        """Pick up unfinished guides already in the scene, if there are any."""
        self._preview.clear()  # one may have been saved with the scene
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
        self._clear_preview()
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
        self._clear_preview()

    def save_options(self):
        if self.guides:
            with undo_chunk("Change rig options"):
                self._save()

    @property
    def undo_name(self):
        return next_undo()

    def undo(self):
        """The same as Ctrl+Z in the viewport."""
        self.notice = ""
        undo()
        self.tick()

    def set_fist(self, amount):
        self.fist = amount
        self._preview.pose(amount)

    def _save(self, mesh=None):
        self.guides.save(self.spec, mesh)
        self._saved_spec = self.guides.spec_text

    def _sync_spec(self):
        """Follow undo and redo of settings, which are stored on the guides."""
        text = self.guides.spec_text
        if text != self._saved_spec:
            self._saved_spec = text
            self.spec = self.guides.spec
            self.spec_version += 1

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
            self._clear_preview()
            self._reset()
            self.notice = "The guides are no longer in the scene, so you are back at Setup."
        if self.step != SETUP:
            self._sync_spec()
        if self.step == SETUP:
            self._candidates = meshes.selected_meshes()
        elif self.step == PLACE:
            self._sync_placed()
            if self.target and self._kind(self.target) == tools.PAINT:
                self._selected = len(meshes.selected_components(self.mesh))
            elif self.target and self.method == tools.SKETCH:
                return self._capture_stroke()
        elif self.step == RIG:
            self._sync_placed()
            if self.target:
                self._clear_preview()
                self._go_place(None)
            else:
                self._update_preview()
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
        for digit in spec.digits:
            if digit.name.lower() in _RESERVED:
                raise HandRiggerError(
                    'A digit cannot be called "{}".'.format(digit.name)
                )
        naming.check_template(spec.naming_template)
        if sum(d.is_thumb for d in spec.digits) > 1:
            raise HandRiggerError(
                "Only one digit name can start with thumb. Rename the others."
            )
        with undo_chunk("Start hand guides"):
            if self.guides:
                self._save(mesh)
            else:
                same_name = [
                    g for g in Guides.in_scene() if g.spec.prefix == spec.prefix
                ]
                if same_name:
                    self._adopt(same_name[0])
                    self._save(mesh)
                    self.notice = "Found existing guides for {}, so using those.".format(
                        spec.prefix
                    )
                else:
                    self.guides = Guides.create(spec, mesh)
                    self._saved_spec = self.guides.spec_text
            self.guides.show(True)
            self._go_place(None)

    def _adopt(self, guides):
        self.guides = guides
        self.spec = guides.spec
        self._saved_spec = guides.spec_text

    def _guides_alive(self):
        return bool(self.guides.group and self.guides.mesh)

    # Placing

    def _landmarks(self):
        result = list(self.spec.body_parts)
        for digit in self.spec.digits:
            parts = (BASE, TIP) if self.method == tools.PAINT else (CURVE,)
            result += [key(digit.name, part) for part in parts]
        return result

    def _translate(self, landmark):
        """The current method's version of a landmark."""
        if "." not in landmark:
            return landmark
        digit, _, part = landmark.partition(".")
        if self.method != tools.PAINT:
            return key(digit, CURVE)
        return key(digit, BASE if part == CURVE else part)

    def _kind(self, landmark):
        return self.method if "." in landmark else tools.PAINT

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
            self._update_preview()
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
                self.spec.digit(digit).joints = min(len(points), MAX_JOINTS)
                self._save()
            self.guides.set_curve(digit, points, smooth=not exact)
            self._go_place(done)
        return True

    # Building

    def _plans(self, body, digit_points):
        """Plan the rig, and the mirrored hand if there is one."""
        spec = self.spec
        for part in spec.body_parts:
            if part not in body:
                raise HandRiggerError("The {} has no guide yet.".format(part))
        palm = body[PALM]
        reach = max(
            [v.distance(palm, p) for points in digit_points.values() for p in points]
            or [0.0]
        )
        probe = self._probe(self.mesh, reach * 0.5) if spec.center else None
        arm = [body[part] for part in reversed(spec.body_parts[1:])]
        plans = [planning.make_plan(spec, palm, digit_points, probe, arm)]
        if spec.mirror and spec.can_mirror:
            plans.append(planning.mirror_plan(plans[0]))
        return plans

    def _update_preview(self):
        """Redraw the preview skeleton if a guide or a setting has changed."""
        body, digit_points = self.guides.points()
        inputs = (self.spec.to_json(), body, digit_points)
        if inputs == self._previewed:
            return
        self._previewed = inputs
        self.problem = ""
        try:
            self._preview.show(self._plans(body, digit_points), self.fist)
        except HandRiggerError as error:
            self._preview.clear()
            self.problem = str(error)

    def _clear_preview(self):
        self._preview.clear()
        self._previewed = None
        self.problem = ""
        self.fist = 0.0

    def _build(self):
        spec, mesh = self.spec, self.mesh
        plans = self._plans(*self.guides.points())
        old = [r for r in self._old_roots(plans) if builder.is_rig(r)]
        anchors, warnings = self._anchors(plans, old)
        builder.check_names(plans, anchors, old)
        builder.prepare(plans)

        with undo_chunk("Build hand rig", rollback=True):
            for root in old:
                builder.remove_rig(root)
            makers = []
            for hand, anchor in zip(plans, anchors):
                parent = anchor or builder.shared_root(hand)
                makers.append(builder.HandBuilder(hand, parent, spec.controls))
                makers[-1].build()
            if spec.bind:
                warnings += self._skin(mesh, makers, anchors)
            self.guides.rig_roots = [hand.root for hand in plans]
            self._save()
            self.guides.show(False)
        self._clear_preview()
        self.notice = " ".join(warnings)
        self.step = DONE

    def _old_roots(self, plans):
        names = self.guides.rig_roots + [p.root for p in plans]
        return list(dict.fromkeys(names))

    def _skin(self, mesh, makers, anchors):
        """Bind every hand the mesh covers. Returns messages for the user."""
        messages, covered = [], []
        for maker, anchor in zip(makers, anchors):
            if meshes.contains(mesh, maker.plan.palm.position):
                covered.append((maker, anchor))
            else:
                messages.append(
                    "{} is outside the mesh, so it was not bound.".format(
                        maker.plan.label
                    )
                )
        if not covered:
            return messages
        joints = [j for maker, _ in covered for j in maker.bind_joints]
        twists = [j for maker, _ in covered for j in maker.twist_joints]
        existing = skin.skin_of(mesh)
        if existing:
            skin.extend(existing, joints + twists)
            messages += self._share_weights(mesh, existing, covered)
        else:
            # Spreading the forearm can add one influence, so leave room for it.
            skin.bind(mesh, joints, most=3 if twists else 4)
            skin.extend(skin.skin_of(mesh), twists)
        for maker, _ in covered:
            if maker.twist_joints:
                skin.spread_twist(mesh, skin.skin_of(mesh), maker)
        return messages

    @staticmethod
    def _share_weights(mesh, existing, covered):
        """Give new joints on a skinned mesh the weight of their parent joint."""
        messages = []
        for maker, anchor in covered:
            if anchor and skin.is_influence(existing, anchor):
                count = skin.take_over(mesh, existing, anchor, maker)
                messages.append(
                    "{} vertices moved from {} to {}.".format(
                        count, anchor.split("|")[-1], maker.plan.label
                    )
                )
            else:
                messages.append(
                    "The mesh already had a skin, so the {} joints were added with "
                    "zero weight, ready to paint.".format(maker.plan.label)
                )
        return messages

    def _anchors(self, plans, old):
        """The existing joint each hand goes under, or None for the rig's own root."""
        target, warnings = self.spec.attach_to, []
        if not target:
            return [None] * len(plans), warnings
        if not builder.exists(target):
            raise HandRiggerError(
                "{} no longer exists. Choose the parent joint again.".format(target)
            )
        if builder.inside(target, old):
            raise HandRiggerError("The parent must be a joint outside this hand rig.")
        anchors = [target]
        if len(plans) > 1:
            name = target.split("|")[-1]
            mirrored = mirror_name(name)
            if mirrored == name:
                anchors.append(target)  # a center joint carries both hands
            elif builder.exists(mirrored):
                anchors.append(mirrored)
            else:
                anchors.append(None)
                warnings.append(
                    "{} was not found, so the mirrored hand has its own root.".format(
                        mirrored
                    )
                )
        return anchors, warnings

    def attach_to_selection(self):
        """Put the hand under the selected joint, or clear it if none is selected."""
        self.notice = ""
        joint = builder.selected_joint()
        if joint and builder.inside(joint, self.guides.rig_roots):
            raise HandRiggerError("The parent must be a joint outside this hand rig.")
        self.spec.attach_to = joint or ""
        if not joint:
            self.notice = "No joint is selected, so the rig will have its own root."
        self.save_options()
