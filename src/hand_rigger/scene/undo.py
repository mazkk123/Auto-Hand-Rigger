from contextlib import contextmanager

from maya import cmds


@contextmanager
def undo_chunk(name, rollback=False):
    """Group everything inside into a single Ctrl+Z.

    With ``rollback``, an error also undoes whatever was done before it.
    """
    cmds.undoInfo(openChunk=True, chunkName=name)
    failed = True
    try:
        yield
        failed = False
    finally:
        cmds.undoInfo(closeChunk=True)
        # An empty chunk is not recorded, so check that the top entry is ours.
        if failed and rollback and next_undo() == name:
            cmds.undo()


def next_undo():
    """Name of the step Ctrl+Z would undo, or an empty string."""
    return cmds.undoInfo(query=True, undoName=True) or ""


def undo():
    if next_undo():
        cmds.undo()
