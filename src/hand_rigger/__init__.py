"""Hand Rigger: a guided, dockable hand rigging tool for Maya 2022+."""

__version__ = "2.0.0"


def launch():
    """Open (or bring forward) the docked Hand Rigger panel."""
    from .ui import dock

    return dock.launch()
