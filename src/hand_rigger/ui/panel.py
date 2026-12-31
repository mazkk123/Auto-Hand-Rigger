"""The Hand Rigger panel. It draws the session and never touches the scene."""

import traceback
from contextlib import contextmanager

from ..core.spec import (
    CENTER,
    LEFT,
    MAX_JOINTS,
    MIN_JOINTS,
    PRESETS,
    RIGHT,
    clean_name,
    parse_digit_names,
)
from ..errors import HandRiggerError
from ..scene import tools
from ..scene.guides import BASE, PALM, TIP, key
from ..session import PLACE, RIG, SETUP, Session
from .hand_map import HandMap
from .qt import Qt, QtCore, QtGui, QtWidgets, Signal

TICK_MS = 200

STYLE = """
QLabel#title { font-size: 16px; font-weight: bold; }
QLabel#notice { background: #4a4330; color: #f0d999; padding: 8px; border-radius: 3px; }
QLabel#notice[error="true"] { background: #553333; color: #ffc9c4; }
QLabel#hint, QLabel#step { color: #a6a6a6; }
QLabel#step[current="true"] { color: #5fb2d9; font-weight: bold; }
QPushButton#primary {
    background: #4d9cc4; color: #10212b; font-weight: bold;
    padding: 9px; border: none; border-radius: 3px;
}
QPushButton#primary:hover { background: #65b3da; }
QPushButton#primary:disabled { background: #3f4a50; color: #909a9f; }
QPushButton#segment { padding: 6px; border: 1px solid #2f2f2f; background: #505050; }
QPushButton#segment:checked { background: #35596b; color: #ffffff; }
QPushButton:focus { border: 1px solid #a8dcf5; }
"""

METHODS = (
    (tools.PAINT, "Paint", "Paint faces at each knuckle and tip"),
    (tools.SKETCH, "Draw", "Drag one stroke along each digit"),
    (tools.POINTS, "Click", "Click the exact position of every joint"),
)
SIDES = ((LEFT, "Left"), (RIGHT, "Right"), (CENTER, "Center"))
OPTIONS = (
    ("center", "Center joints inside the mesh", "Turn off to use the guides exactly"),
    ("metacarpals", "Add metacarpal joints", "One extra joint in the palm per finger"),
    ("controls", "Add animation controls", "FK controls with fist, spread and curl"),
    ("ik", "Add an IK switch to each digit", "For digits with three or more joints"),
    ("bind", "Bind the mesh", "An existing skin is extended, not replaced"),
    ("mirror", "Mirror to the other hand", "Reflects across world X = 0"),
)


def _label(name="", text="", wrap=True):
    label = QtWidgets.QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _set_property(widget, name, value):
    """Change a property that the stylesheet depends on."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class Segments(QtWidgets.QWidget):
    """A row of buttons of which exactly one is on."""

    changed = Signal(str)

    def __init__(self, items, icons=None, parent=None):
        super(Segments, self).__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        self._group = QtWidgets.QButtonGroup(self)
        self._buttons = {}
        for item in items:
            button = QtWidgets.QPushButton(item[1])
            button.setObjectName("segment")
            button.setCheckable(True)
            if len(item) > 2:
                button.setToolTip(item[2])
            if icons:
                button.setIcon(QtGui.QIcon(icons[item[0]]))
            button.clicked.connect(lambda _=False, v=item[0]: self.changed.emit(v))
            self._group.addButton(button)
            self._buttons[item[0]] = button
            layout.addWidget(button)

    def select(self, value):
        self._buttons[value].setChecked(True)


class Panel(QtWidgets.QWidget):
    def __init__(self, session=None, parent=None):
        super(Panel, self).__init__(parent)
        self.session = session or Session()
        self._error = ""
        self._loading = False
        self.setObjectName("handRiggerPanel")
        self.setStyleSheet(STYLE)
        self._build()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        with self._reporting():
            self.session.resume()
        self._load()

    # Construction

    def _build(self):
        steps = QtWidgets.QHBoxLayout()
        self._steps = []
        for text in ("1  Setup", "2  Place guides", "3  Rig"):
            label = _label("step", text, wrap=False)
            label.setAlignment(Qt.AlignCenter)
            self._steps.append(label)
            steps.addWidget(label)

        self._title = _label("title")
        self._text = _label()
        self._notice = _label("notice")
        self._pages = QtWidgets.QStackedWidget()
        for page in (
            self._setup_page(),
            self._place_page(),
            self._rig_page(),
            QtWidgets.QWidget(),
        ):
            self._pages.addWidget(page)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self._pages)

        self._back = QtWidgets.QPushButton("Back")
        self._back.setFlat(True)
        self._back.clicked.connect(lambda: self._run(self.session.back))
        self._primary = QtWidgets.QPushButton()
        self._primary.setObjectName("primary")
        self._primary.clicked.connect(lambda: self._run(self.session.primary))
        footer = QtWidgets.QHBoxLayout()
        footer.addWidget(self._back)
        footer.addWidget(self._primary, 1)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)
        layout.addLayout(steps)
        layout.addWidget(self._title)
        layout.addWidget(self._text)
        layout.addWidget(self._notice)
        layout.addWidget(scroll, 1)
        layout.addLayout(footer)

    def _setup_page(self):
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self._mesh = _label(wrap=False)
        self._side = Segments(SIDES)
        self._side.changed.connect(self._side_changed)
        self._preset = QtWidgets.QComboBox()
        self._preset.addItems([name for name, _ in PRESETS] + ["Custom"])
        self._preset.activated.connect(self._preset_changed)
        self._digits = QtWidgets.QLineEdit()
        self._digits.setToolTip(
            "Digit names separated by commas, starting at the thumb side"
        )
        self._digits.textEdited.connect(self._digits_changed)
        self._digits_hint = _label(
            "hint", "Separate names with commas, starting at the thumb side."
        )
        self._name = QtWidgets.QLineEdit()
        self._name.textEdited.connect(self._name_changed)
        form.addRow("Mesh", self._mesh)
        form.addRow("Side", self._side)
        form.addRow("Digits", self._preset)
        form.addRow("", self._digits)
        form.addRow("", self._digits_hint)
        form.addRow("Name", self._name)
        return page

    def _place_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self._method = Segments(METHODS, tools.ICONS)
        self._method.changed.connect(
            lambda value: self._run(lambda: self.session.set_method(value))
        )
        self._map = HandMap()
        self._map.clicked.connect(
            lambda name: self._run(lambda: self.session.focus(name))
        )
        self._progress = _label("hint")
        self._progress.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._method)
        layout.addWidget(self._map, 1)
        layout.addWidget(self._progress)
        return page

    def _rig_page(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(_label("hint", "Joints per digit, including the tip"))
        self._counts = QtWidgets.QGridLayout()
        self._count_boxes = {}
        layout.addLayout(self._counts)
        self._options = {}
        for name, text, tip in OPTIONS:
            box = QtWidgets.QCheckBox(text)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, n=name: self._option_changed(n, on))
            self._options[name] = box
            layout.addWidget(box)
        row = QtWidgets.QHBoxLayout()
        self._wrist = _label()
        pick = QtWidgets.QPushButton("Use selected")
        pick.setToolTip("Make the hand follow an existing arm joint (optional)")
        pick.clicked.connect(lambda: self._run(self.session.attach_to_selection))
        row.addWidget(self._wrist, 1)
        row.addWidget(pick)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    # Changes made by the user

    def _side_changed(self, side):
        self.session.spec.side = side
        self._refresh()

    def _name_changed(self, text):
        self.session.spec.name = clean_name(text)
        self._refresh()

    def _preset_changed(self, index):
        if index < len(PRESETS):
            self.session.spec.set_digit_names(PRESETS[index][1])
        self._digits.setText(", ".join(d.name for d in self.session.spec.digits))
        self._refresh()

    def _digits_changed(self, text):
        self.session.spec.set_digit_names(parse_digit_names(text))
        self._refresh()

    def _option_changed(self, name, on):
        if not self._loading:
            setattr(self.session.spec, name, on)
            self._run(self.session.save_options)

    def _count_changed(self, name, count):
        self.session.spec.digit(name).joints = count
        self._run(self.session.save_options)

    # Running and drawing

    @contextmanager
    def _reporting(self):
        """Show errors in the panel, where the user is already looking."""
        self._error = ""
        try:
            yield
        except HandRiggerError as error:
            self._error = str(error)
        except Exception as error:  # a bug or a Maya failure: keep the details
            traceback.print_exc()
            self._error = "{}\nThe Script Editor has the details.".format(error)

    def _run(self, action):
        step = self.session.step
        with self._reporting():
            action()
        if self.session.step != step:
            self._load()
        else:
            self._refresh()

    def _tick(self):
        # A held button means a stroke is still being drawn.
        if QtWidgets.QApplication.mouseButtons() != Qt.NoButton:
            return
        step, error = self.session.step, self._error
        with self._reporting():
            self.session.tick()
        # Keep the last error up until the user does something about it.
        self._error = self._error or error
        if self.session.step != step:
            self._load()
        else:
            self._refresh()

    def _load(self):
        """Fill in the inputs. Only on a step change, so typing is never lost."""
        spec = self.session.spec
        self._loading = True
        names = tuple(d.name for d in spec.digits)
        presets = [digits for _, digits in PRESETS]
        self._preset.setCurrentIndex(
            presets.index(names) if names in presets else len(presets)
        )
        self._digits.setText(", ".join(names))
        self._name.setText(spec.name)
        for name, box in self._options.items():
            box.setChecked(getattr(spec, name))
        for widget in self._count_boxes.values():
            self._counts.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self._count_boxes = {}
        for i, digit in enumerate(spec.digits):
            box = QtWidgets.QSpinBox()
            box.setRange(MIN_JOINTS, MAX_JOINTS)
            box.setPrefix(digit.label + "  ")
            box.setValue(digit.joints)
            box.valueChanged.connect(
                lambda count, name=digit.name: self._count_changed(name, count)
            )
            self._counts.addWidget(box, i // 2, i % 2)
            self._count_boxes[digit.name] = box
        self._loading = False
        self._refresh()

    def _refresh(self):
        session, spec = self.session, self.session.spec
        view = session.view()
        self._title.setText(view.title)
        self._text.setText(view.text)
        self._primary.setText(view.action)
        self._primary.setEnabled(view.enabled)
        self._back.setVisible(session.step != SETUP)
        self._notice.setText(self._error or session.notice)
        self._notice.setVisible(bool(self._notice.text()))
        _set_property(self._notice, "error", bool(self._error))
        for i, label in enumerate(self._steps):
            _set_property(label, "current", i == min(session.step, RIG))
        self._pages.setCurrentIndex(session.step)

        if session.step == SETUP:
            self._mesh.setText(session.mesh_label or "None selected")
            self._side.select(spec.side)
            custom = self._preset.currentIndex() == len(PRESETS)
            self._digits.setVisible(custom)
            self._digits_hint.setVisible(custom)
        elif session.step == PLACE:
            self._refresh_map()
        elif session.step == RIG:
            self._options["ik"].setEnabled(spec.controls)
            self._options["mirror"].setEnabled(spec.can_mirror)
            wrist = spec.attach_to.split("|")[-1] or "none"
            self._wrist.setText("Attach to wrist joint: " + wrist)

    def _refresh_map(self):
        session = self.session
        digits = [(d.name, d.is_thumb) for d in session.spec.digits]
        landmarks = [PALM] + [key(n, part) for n, _ in digits for part in (BASE, TIP)]
        labels = {m: session.label(m) for m in landmarks}
        done = frozenset(m for m in landmarks if session.landmark_done(m))
        self._method.select(session.method)
        self._map.show_state(digits, session.spec.side, labels, done, session.target)
        finished = sum(session.digit_done(n) for n, _ in digits)
        self._progress.setText(
            "{} of {} digits placed. Ctrl+Z undoes the last one.".format(
                finished, len(digits)
            )
        )

    # Docking: do nothing while hidden behind another tab

    def showEvent(self, event):
        self._timer.start()
        super(Panel, self).showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        with self._reporting():
            self.session.pause()
        super(Panel, self).hideEvent(event)
