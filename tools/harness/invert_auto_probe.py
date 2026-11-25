"""invert: "auto" + invert_style: "simple": a scheme switch light <-> dark
must not keep rasters drawn in the old polarity.

The bug (master d5309ae): Viewer.restyle() called invalidate() only when
the tint moved. _refresh_auto_invert flips self.invert to follow the
scheme, but under "simple" the tint is None on both sides, so the cached
rasters -- mutool draw with or without -I, the inversion baked into the
PNG -- stayed, and only the pages not yet drawn arrived in the new
polarity: a scroll showed both.

Driven through the real Viewer and the real scheme code, with Sublime faked
by scheme_fixture.py: Preferences' color_scheme set as on 4213 (prefs_set:
the hook inside the set), then the clock run (tick), so the switch reaches
restyle() by the shipped route (preferences_changed -> restyle_all / the
settle timer). Each simple arm runs twice: by that route alone, and with
the tab's activation after it (on_activated_async -> restyle). Rasters
enter the cache through the real deliver(), stamped with the polarity they
were drawn in; the real invalidate() runs behind the fixture's spy.

Arms:
  simple dark->light, light->dark   (the bug; each by both routes)
  scheme dark->light, light->dark   (control: the tint moves, as before)
  simple, the reader's own toggle   (control: set_invert invalidates)
  simple, an activation with nothing moved   (control: no redraw)

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 invert_auto_probe.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scheme_fixture import *            # noqa: F401,F403 -- the fake Sublime

PAGES = [0, 1, 2, 3]
PS = sublime.load_settings("PdfPane.sublime-settings")


def mark(invert, tint):
    """A raster's stamp: the polarity it was drawn in."""
    if tint is not None:
        return "data:image/png;base64,TINTED%06x" % tint[1]
    return "data:image/png;base64,%s" % ("INVERTED" if invert else "PLAIN")


def draw_every_page(viewer):
    """Every page drawn in the viewer's polarity now, by the real delivery."""
    viewer.inflight.update(PAGES)
    viewer.deliver(viewer.generation, viewer.width, viewer.invert,
                   viewer.tint, PAGES,
                   {p: mark(viewer.invert, viewer.tint) for p in PAGES}, None)


def start(style, scheme):
    """A tab with invert "auto", followed to `scheme`, every page drawn."""
    PS.set("invert", "auto")
    PS.set("invert_style", style)
    prefs_set("color_scheme", scheme)
    window = FakeWindow()
    tab, viewer = open_tab(window)
    viewer.invalidate = lambda: (PUSHED.append(("invalidate", tab.id())),
                                 V.Viewer.invalidate(viewer))
    tick(3000)
    viewer.restyle(); tick(3000)        # auto has followed the start scheme
    draw_every_page(viewer)
    del PUSHED[:]
    return tab, viewer


def old_polarity_shown(viewer):
    """The pages whose html carries a raster that is not the one a page
    drawn now would carry."""
    want = mark(viewer.invert, viewer.tint)
    return [p for p in PAGES
            if p in viewer.cache and viewer.cache[p] != want
            and viewer.cache[p] in viewer.html(p)]


def to_render(viewer):
    with viewer.cond:
        return [p for p in PAGES if p not in viewer.cache]


def switch_arm(style, begin, end, activate):
    def run():
        tab, viewer = start(style, begin)
        before = viewer.invert
        prefs_set("color_scheme", end)  # the reader switches scheme
        tick(5000)
        if activate:
            viewer.restyle(); tick(1000)  # and activates the tab
        pushed = [p[0] for p in PUSHED]
        check("the invert followed the scheme",
              viewer.invert is not before, "invert %s" % viewer.invert)
        check("no page shows a raster of the old polarity",
              old_polarity_shown(viewer) == [],
              "pages %s; cache %s" % (old_polarity_shown(viewer),
                                      sorted(set(viewer.cache.values()))))
        check("every page is drawn again", to_render(viewer) == PAGES,
              repr(to_render(viewer)))
        check("by one invalidate", pushed.count("invalidate") == 1,
              repr(pushed))
    route = "+ activation" if activate else "Preferences route"
    LABEL_PREFIX[0] = "[%s %s->%s, %s] " % (style, begin.split(".")[0],
                                            end.split(".")[0], route)
    guarded("switch", run)


for activate in (False, True):
    switch_arm("simple", MARIANA, BREAKERS, activate)
    switch_arm("simple", BREAKERS, MARIANA, activate)
switch_arm("scheme", MARIANA, BREAKERS, False)
switch_arm("scheme", BREAKERS, MARIANA, False)


def toggle():
    tab, viewer = start("simple", MARIANA)
    viewer.set_invert(not viewer.invert)
    check("the toggle drops the old polarity",
          old_polarity_shown(viewer) == [] and to_render(viewer) == PAGES,
          repr(sorted(set(viewer.cache.values()))))


LABEL_PREFIX[0] = "[simple, set_invert toggle] "
guarded("toggle", toggle)


def nothing_moved():
    tab, viewer = start("simple", MARIANA)
    drawn = dict(viewer.cache)
    check("an activation with no scheme change says so",
          viewer.restyle() is False)
    tick(1000)
    check("and keeps every raster",
          viewer.cache == drawn and not PUSHED, repr(PUSHED))


LABEL_PREFIX[0] = "[simple, nothing moved] "
guarded("nothing moved", nothing_moved)

LABEL_PREFIX[0] = ""
PS.set("invert", "off")
PS.set("invert_style", "scheme")
print("")
print("%d FAILED" % len(FAIL) if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
