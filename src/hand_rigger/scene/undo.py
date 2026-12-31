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
        if failed and rollback and cmds.undoInfo(query=True, undoName=True) == name:
            cmds.undo()
