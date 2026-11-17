"""What Sublime's layout_extent() answers for a PdfPane view it has laid out.

Fresh-open landings (design 3, step 0): PdfPane moves and records a view
only once it is a reading of the pages -- Sublime has laid the document out
whole (`Layout.settled` takes its extent), the buffer is one line per page,
a clone's rows are the pages'. A probe's view with a constant extent, or
none, models a Sublime that never lays the document out, and every move of
ours in it would then wait for a layout that never comes. So a probe's fake
answers this instead: the Layout's own height, which is the whole document
at the chrome PdfPane already uses (calibrate takes it and changes nothing).
A probe that wants a partial layout says so with its own number.

The Viewer drawing into a view is found among the Viewers made (the harness's
sublime stub has every viewer module report them here as it is imported, any
generation's), then VIEWERS: a fake does not know which Viewer it belongs to,
and the product is not told.
"""
import sys
import weakref

_MADE = []                  # weak references to every Viewer made
_WRAPPED = set()            # id() of each Viewer class wrapped


def _raw(view):
    try:
        import sublime
        if isinstance(view, sublime.Fresh):
            return object.__getattribute__(view, "_target")
    except Exception:
        pass
    return view


def _viewer_modules():
    return [module for name, module in list(sys.modules.items())
            if module is not None and name.endswith("core.viewer")
            and hasattr(module, "Viewer")]


def track_module(module):
    """Note every Viewer `module` makes from now on. The harness's sublime
    stub calls this as each viewer module is imported (any generation's)."""
    cls = module.Viewer
    if id(cls) in _WRAPPED:
        return
    _WRAPPED.add(id(cls))
    real = cls.__init__

    def init(self, *args, **kwargs):
        _MADE.append(weakref.ref(self))
        return real(self, *args, **kwargs)
    cls.__init__ = init


def track():
    """Every viewer module loaded so far, tracked (a module imported before
    the stub's finder was in place)."""
    for module in _viewer_modules():
        track_module(module)


def viewer_of(view):
    """The Viewer whose tab or clone `view` is, or None."""
    track()
    view = _raw(view)
    candidates = [ref() for ref in reversed(_MADE)]
    for module in _viewer_modules():
        candidates += list(module.VIEWERS.values())
    for viewer in candidates:
        if viewer is None or getattr(viewer, "_closed", False):
            continue
        if _raw(viewer.view) is view:
            return viewer
        place = getattr(viewer, "places", {}).get(view.id())
        if place is not None and _raw(place.view) is view:
            return viewer
    return None


def height(view, otherwise=0.0):
    """The laid-out height of `view`'s Viewer's Layout, else `otherwise`."""
    viewer = viewer_of(view)
    if viewer is None or not viewer.layout:
        return otherwise
    return viewer.layout.total_height()


def row_top(view, row, otherwise):
    """A laid-out row's top in `view`: its page's offset in the Layout (a
    clone laid out as the tab is), else `otherwise`."""
    viewer = viewer_of(view)
    if viewer is None or not viewer.layout:
        return otherwise
    offsets = viewer.layout.offsets()
    if not offsets:
        return otherwise
    return offsets[min(row, len(offsets) - 1)]


track()
