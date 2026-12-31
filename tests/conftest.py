import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT.parent / "src")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fake_maya  # noqa: E402

fake_maya.install()

import pytest  # noqa: E402

from hand import Hand  # noqa: E402


@pytest.fixture
def hand():
    return Hand(fake_maya.install())
