"""Copy > Image's gate and its entry (design v4 S6, rows 6.3-6.11, as design
v4.1 10.4, 10.11, 10.13 and 10.14 amend them): `pdf_pane_copy {"unit":
"image"}`'s is_visible, against the real pdfpane.py and viewer.py, on
savenet_probe's model of Sublime with the real MuPDF backend and its real
scan, on copies of pictures.pdf in folders whose names have spaces. The
model's own rows are not run here: it is read up to its run section, as
native_probe.py reads it.

The gate (10.11, his decision of 2026-11-10): Image is shown only where the
backend scans pictures and the platform has a clipboard route
(pictures_possible), the pressed page is scanned, and a picture is under
the point with no layer over it -- text in front of it or not. Every press
is a menu event in the pressed view's window, read as the menu reads it:
through the view's place, so a clone's press is mapped by its own rows.

Where a row needs the scan to do what the real one cannot be made to do on
demand -- wait, raise -- it replaces `pictures` on the model's backend for
that row only, and says so; the waiting stand-in answers with the real
scan's records once released.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 copy_image_probe.py [ROW ...]

ROW is 3-11, row 6.ROW; 12 is review 6's C4, the clipboard guard armed in
the harness. Row 6.1 and 6.2 are test_wiring's (the entry, its
place, its signatures; UNITS <-> the submenu). What a click on Image does
is S7 and S8's.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import threading
import traceback

_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "savenet_probe.py")
with open(_MODEL, encoding="utf-8") as _fh:
    _SOURCE = _fh.read().split(
        "# ------------------------------------------------------------------- run\n")[0]
exec(compile(_SOURCE, _MODEL, "exec"))
ROWS.clear()

import PdfPane.core.pictures as pictures        # noqa: E402

PICTURES = os.path.join(REPO, "tests", "fixtures", "pictures.pdf")
N_PAGES = 33
# pictures.pdf's pages (0-based here) and points on them, in points from
# the page's top-left (the records' space), read from its real scan:
UPRIGHT = (0, 228.0, 196.0)         # page 1: one upright image, no text
BLANK = (0, 450.0, 600.0)           # page 1: bare paper beside it
LABEL = 14                          # page 15: a text label on a photo
MRC_SMASK = (23, 300.0, 400.0)      # page 24: a masked full-page foreground
MRC_STRIP = (25, 200.0, 337.0)      # page 26: on the strip stencil
OFF_STRIP = (25, 200.0, 442.0)      # page 26: the photo off the strip


# ------------------------------------------------------------------ helpers

def image_entry(view):
    return P.PdfPaneCopyCommand(view)


def pt_to_layout(viewer, page, x_pt, y_pt):
    """A point of `page` in points, in the Viewer's layout."""
    layout = viewer.layout
    scale = float(layout.page_size(page)[0]) / float(layout.boxes[page].w_pt)
    return (viewer._pad + x_pt * scale,
            layout.offsets()[page] + layout.chrome + y_pt * scale)


def press(viewer, view, page, x_pt, y_pt):
    """The menu's event for a press at that point of the tab's view."""
    x, y = pt_to_layout(viewer, page, x_pt, y_pt)
    return {"x": x + view.left, "y": y - view.y, "button": 2,
            "modifier_keys": {}}


def in_clone(viewer, other, page, x, y):
    """Where the reader presses in `other` for the tab-layout point (x, y)
    on `page`: the same place in the page's image, which ends where the
    next line starts in each view (native_probe.py's)."""
    if page + 1 < viewer.n_pages():
        end_tab = viewer.layout.offsets()[page + 1]
        end_here = other.text_to_layout(page + 1)[1]
    else:
        end_tab = viewer.layout.total_height()
        end_here = other.layout_extent()[1]
    return x + other.left, end_here - (end_tab - y) - other.y


def press_in_clone(viewer, other, page, x_pt, y_pt):
    x, y = pt_to_layout(viewer, page, x_pt, y_pt)
    ex, ey = in_clone(viewer, other, page, x, y)
    return {"x": ex, "y": ey, "button": 2, "modifier_keys": {}}


def shown(view, event):
    return image_entry(view).is_visible(unit="image", event=event)


@contextlib.contextmanager
def scanning(stand_in):
    """The backend's pictures() replaced for one row by `stand_in`."""
    BACKEND.pictures = stand_in
    try:
        yield
    finally:
        del BACKEND.pictures


@contextlib.contextmanager
def route_is(answer):
    """The harness's clipboard route set to `answer` for one row, the
    predicate's cache emptied before and after (design v4.1 10.14)."""
    sublime.ROUTE[0] = answer
    del V._ROUTE[:]
    try:
        yield
    finally:
        sublime.ROUTE[0] = sublime.FakeRoute()
        del V._ROUTE[:]


def scanned_tab(name):
    """A tab of a copy of pictures.pdf, every page scanned and indexed."""
    path = copy_of(name, PICTURES)
    view, viewer = open_tab(path)
    ready = wait_for(lambda: len(viewer.pictures) == N_PAGES
                     and viewer.index_state == "complete", 120)
    if not ready:
        raise RuntimeError("pictures.pdf not scanned: %d pages, index %s"
                           % (len(viewer.pictures), viewer.index_state))
    return path, view, viewer


def cloned_tab(name, source=PICTURES):
    """A loaded tab and its Split View clone, read at a poll, as
    native_probe.py's cloned(): Split View's own events reach the clone."""
    path = copy_of(name, source)
    view, viewer = open_tab(path)
    other = clone(view)
    L.on_activated(other)
    L.on_clone(other)
    WIN.focus_view(view)
    run_for(500)
    return path, view, viewer, other


def submenu(view, event):
    """The Copy submenu as the menu draws it for `event`: each child's
    caption when it is shown, the separators always."""
    with open(os.path.join(REPO, "PdfPane Context.sublime-menu"),
              encoding="utf-8") as fh:
        menu = json.loads(re.sub(r"^\s*//.*$", "", fh.read(), flags=re.M))
    children = next(entry for entry in menu
                    if entry.get("id") == "pdfpane_copy_menu")["children"]
    entry = image_entry(view)
    drawn = []
    for child in children:
        if child["caption"] == "-":
            drawn.append("-")
        elif entry.is_visible(event=event, **child.get("args", {})):
            drawn.append(child["caption"])
    return drawn


# -------------------------------------------------------------------- rows

@row(3)
def _():
    # 6.3 (as 10.11): shown over an image, with or without text in front:
    # page 1's image (no text there) and page 15's photo under its label.
    path, view, viewer = scanned_tab("shown.pdf")
    on_label = next((x, y) for x in range(100, 400, 4)
                    for y in range(142, 342, 4)
                    if viewer.text_near(LABEL, x, y))
    check("row 6.3 the plant: page 15's label is text over the photo",
          viewer.picture_at(LABEL, *on_label) is not None, repr(on_label))
    check("row 6.3 shown over page 1's image, no text there",
          viewer.text_near(*UPRIGHT) is False
          and shown(view, press(viewer, view, *UPRIGHT)))
    check("row 6.3 and over the label in front of page 15's photo",
          shown(view, press(viewer, view, LABEL, *on_label)))
    check("row 6.3 and enabled where shown",
          image_entry(view).is_enabled(
              unit="image", event=press(viewer, view, *UPRIGHT)))
    check("row 6.3 with no event, nothing",
          image_entry(view).is_visible(unit="image") is False)
    # What a click does is S7 and S8's; until then it does nothing, and
    # never takes the text units' road (a word read and copied).
    before, said, lines = (sublime.get_clipboard(), dict(view.status),
                           list(STATUS))
    image_entry(view).run(None, unit="image",
                          event=press(viewer, view, LABEL, *on_label))
    run_for(300)
    check("row 6.3 a click on Image does nothing yet: no text read, nothing "
          "copied, no line said (the status bar and status_message alike)",
          sublime.get_clipboard() == before and view.status == said
          and STATUS == lines,
          repr((sublime.get_clipboard(), view.status, STATUS[len(lines):])))


@row(4)
def _():
    # 6.4 (as 10.11, "over a label" gone): hidden on blank paper, on a page
    # not yet scanned, on a FAILED page -- each against the same point
    # shown where the page is scanned.
    path, view, viewer = scanned_tab("hidden.pdf")
    check("row 6.4 hidden on blank paper beside page 1's image",
          viewer.picture_at(*BLANK) is None
          and not shown(view, press(viewer, view, *BLANK)))
    off = {"x": 3.0, "y": 5.0, "button": 2, "modifier_keys": {}}
    check("row 6.4 hidden off the paper",
          image_entry(view).point_under(off) is None and not shown(view, off))
    viewer.close()

    # Not scanned yet: the scan waits (a stand-in, the real records once
    # released), the page laid out and indexed meanwhile.
    gate = threading.Event()

    def waits(pdf, pages, **kwargs):
        gate.wait(60)
        return REAL.pictures(pdf, pages, **kwargs)
    with scanning(waits):
        view, viewer = open_tab(copy_of("not scanned.pdf", PICTURES))
        wait_for(lambda: viewer.index_state == "complete", 60)
        event = press(viewer, view, *UPRIGHT)
        check("row 6.4 the plant: page 1 laid out, not scanned",
              viewer.layout is not None and 0 not in viewer.pictures,
              repr(viewer.pictures.get(0)))
        check("row 6.4 hidden on a page not scanned", not shown(view, event))
        gate.set()
        check("row 6.4 and shown at that point once it is",
              wait_for(lambda: 0 in viewer.pictures, 60)
              and shown(view, event), repr(viewer.pictures.get(0)))
    viewer.close()

    # FAILED: the scan raises (a stand-in); the page is FAILED.
    def raises(pdf, pages, **kwargs):
        raise R.RendererError("the scan failed (the probe)")
    with scanning(raises):
        view, viewer = open_tab(copy_of("failed.pdf", PICTURES))
        check("row 6.4 the plant: page 1 FAILED",
              wait_for(lambda: isinstance(viewer.pictures.get(0),
                                          pictures.Failed), 60),
              repr(viewer.pictures.get(0)))
        check("row 6.4 hidden over page 1's image on a FAILED page",
              not shown(view, press(viewer, view, *UPRIGHT)))


@row(5)
def _():
    # 6.5: hidden on an MRC page over the photo -- a layer covers it (C19):
    # page 24's masked full-page foreground; page 26's strip stencil, the
    # photo shown off the strip.
    path, view, viewer = scanned_tab("mrc.pdf")
    for label, (page, x, y) in (("page 24's masked foreground", MRC_SMASK),
                                ("page 26's strip stencil", MRC_STRIP)):
        state = viewer.pictures[page]
        check("row 6.5 the plant: %s is a layer over a photo" % label,
              any(layer.covers(x, y) for layer in state.layers)
              and any(p.shows(x, y) for p in state.placements))
        check("row 6.5 hidden over %s" % label,
              not shown(view, press(viewer, view, page, x, y)))
    check("row 6.5 and page 26's photo shown off its strip",
          shown(view, press(viewer, view, *OFF_STRIP)))


@row(6)
def _():
    # 6.6 (10.14: 5.12's menu half): hidden with route() None, on the real
    # predicate with no stub -- the clipboard module's own route(), with
    # this process's display variables cleared, so Linux has none ("no
    # display"); the harness's fake present route around it shows it.
    path, view, viewer = scanned_tab("no route.pdf")
    event = press(viewer, view, *UPRIGHT)
    check("row 6.6 the plant: shown with a route", shown(view, event))
    cleared = {name: os.environ.pop(name) for name in
               ("DISPLAY", "WAYLAND_DISPLAY") if name in os.environ}
    try:
        with route_is(sublime.REAL_ROUTE[0]):
            clipboard = sys.modules["PdfPane.core.clipboard"]
            check("row 6.6 the real route(): none here, and why",
                  V.clipboard_route() is None
                  and clipboard.route_status()[1] == "no display",
                  repr(clipboard.route_status()))
            check("row 6.6 hidden over page 1's image with no route",
                  not shown(view, event))
    finally:
        os.environ.update(cleared)
    check("row 6.6 and shown again with one", shown(view, event))


@row(7)
def _():
    # 6.7: hidden on Poppler, which scans no pictures (supports_pictures
    # False) -- over the same records the MuPDF scan left.
    path, view, viewer = scanned_tab("poppler.pdf")
    event = press(viewer, view, *UPRIGHT)
    real = viewer.backend
    viewer.backend = R.detect_backend("poppler")
    try:
        check("row 6.7 the plant: Poppler, page 1's records still there",
              viewer.backend.supports_pictures is False
              and viewer.picture_at(*UPRIGHT) is not None)
        check("row 6.7 hidden on Poppler", not shown(view, event))
    finally:
        viewer.backend = real
    check("row 6.7 and shown on MuPDF", shown(view, event))


def far_clone(name, taller):
    path, view, viewer, other = cloned_tab(name)
    ready = wait_for(lambda: len(viewer.pictures) == N_PAGES
                     and viewer.index_state == "complete", 120)
    if not ready:
        raise RuntimeError("not scanned")
    other.taller = taller
    return path, view, viewer, other


def as_tab_rows(viewer, other, event):
    """What the press reads when the clone's own layout point is taken as
    the tab's (the revert: the view's window_to_layout without the place):
    (page, x_pt, y_pt) or None."""
    x, y = other.window_to_layout((event["x"], event["y"]))
    return viewer.layout.point_pt(x, y, viewer._pad)


@row(8)
def _():
    # 6.8: in a far clone (the tab on page 1, the clone at page 29, its
    # title lines wrapped on pages above), the clone's point over an image
    # -> shown, while the same window point read by the tab's rows is on
    # text with no picture under it. Revert: the view's window_to_layout
    # without the place.
    taller = {page: 30.0 for page in range(1, 28)}
    path, view, viewer, other = far_clone("far clone.pdf", taller)
    view.y = 0.0
    other.y = other.text_to_layout(28)[1] - 100.0
    found = None
    for y_pt in range(700, 792, 4):
        for x_pt in range(40, 580, 20):
            event = press_in_clone(viewer, other, 28, x_pt, y_pt)
            read = as_tab_rows(viewer, other, event)
            if (read is not None and viewer.text_near(*read)
                    and viewer.picture_at(*read) is None):
                found = (x_pt, y_pt, event, read)
                break
        if found:
            break
    check("row 6.8 the plant: a point on page 29's full-page image whose "
          "window point, read by the tab's rows, is on text with no picture",
          found is not None and viewer.picture_at(28, *found[:2]) is not None,
          repr(found and found[3]))
    if found:
        check("row 6.8 shown in the far clone, by the clone's own rows",
              shown(other, found[2]))
        check("row 6.8 and the clone's press is page 29's",
              image_entry(other).point_under(found[2])[0] == 28)
    check("row 6.8 the tab's own press on page 1's image, the clone far",
          shown(view, press(viewer, view, *UPRIGHT)))


@row(9)
def _():
    # 6.9: a clone whose title line is taller (page 2's wraps, rows
    # `taller`): a press on page 2's image there is shown, read by the
    # clone's own rows; a press on the wrapped title line is off the paper.
    page, x_pt, y_pt = 1, 210.0, 265.0        # page 2's image, its foot
    path, view, viewer, other = far_clone("taller title.pdf", {page: 18.0})
    other.y = other.text_to_layout(page)[1] - 50.0
    event = press_in_clone(viewer, other, page, x_pt, y_pt)
    read = as_tab_rows(viewer, other, event)
    check("row 6.9 the plant: page 2's image is 18 px lower in the clone, "
          "so the press read by the tab's rows is below it, on bare paper",
          abs(event["y"] - (press(viewer, other, page, x_pt, y_pt)["y"]
                            + 18.0)) < 0.01
          and viewer.picture_at(page, x_pt, y_pt) is not None
          and read is not None and viewer.picture_at(*read) is None,
          repr(read))
    check("row 6.9 shown over page 2's image in the clone",
          shown(other, event))
    title = {"x": event["x"], "button": 2, "modifier_keys": {},
             "y": other.text_to_layout(page)[1] + 2.0 - other.y}
    check("row 6.9 a press on the wrapped title line: off the paper, hidden",
          image_entry(other).point_under(title) is None
          and not shown(other, title))


def encrypted_pictures(name):
    """pictures.pdf with a user password, made by the real mutool."""
    path = os.path.join(folder(), name)
    done = subprocess.run(["mutool", "clean", "-E", "aes-128", "-U",
                           PASSWORD, PICTURES, path], capture_output=True)
    if done.returncode != 0 or not os.path.isfile(path):
        raise RuntimeError(done.stderr)
    return path


@row(10)
def _():
    # 6.10: a clone of a locked tab -> hidden: no layout, nothing offered
    # (X-CLONE-LOCKED). The same press once the password opened it: shown.
    path = encrypted_pictures("locked.pdf")
    V._open_pdf(WIN, path, False, None)
    view = WIN.find_open_file(path)
    viewer = V.for_view(view)
    wait_for(lambda: PANELS.shown, 30)
    other = clone(view)
    L.on_activated(other)
    L.on_clone(other)
    run_for(500)
    event = {"x": 320.0, "y": 300.0, "button": 2, "modifier_keys": {}}
    check("row 6.10 the plant: the tab is locked, asking, with no layout",
          viewer.layout is None and PANELS.shown, repr(PANELS.shown))
    check("row 6.10 hidden in the locked tab's clone",
          not shown(other, event))
    check("row 6.10 and in the tab", not shown(view, event))
    PANELS.answer(PASSWORD)

    def opened():
        now = V.for_view(view)
        return (now is not None and now.layout is not None
                and 0 in now.pictures)
    ready = wait_for(opened, 120)
    check("row 6.10 the password opens it, page 1 scanned", ready)
    if ready:
        viewer = V.for_view(view)
        other.y = 0.0
        check("row 6.10 and the same clone's press over page 1's image is "
              "shown", shown(other, press_in_clone(viewer, other, *UPRIGHT)),
              repr(viewer.pictures.get(0)))


@row(11)
def _():
    # 6.11 (10.11, his decision): over the label on page 15's photo the
    # menu shows Copy > Word ... Paragraph and Copy > Image together, the
    # text entries above the separator and Image below it, above Link
    # address. Revert: condition 4 kept -> Image hidden over the label.
    path, view, viewer = scanned_tab("label.pdf")
    on_label = next((x, y) for x in range(100, 400, 4)
                    for y in range(142, 342, 4)
                    if viewer.text_near(LABEL, x, y))
    drawn = submenu(view, press(viewer, view, LABEL, *on_label))
    check("row 6.11 over the label: Word ... Paragraph, then Image below "
          "the separator, above All text on this page (no note, no link "
          "there)", drawn == ["Word", "Line", "Sentence", "Paragraph", "-",
                              "Image", "All text on this page"],
          repr(drawn))
    drawn = submenu(view, press(viewer, view, *UPRIGHT))
    check("row 6.11 and over page 1's image, no text: Image alone",
          drawn == ["-", "Image", "All text on this page"], repr(drawn))


@row(12)
def _():
    # Review 6's C4: the real clipboard tools never run from a probe.
    # sublime.py arms clipboard_guard, so a start naming xclip whose file is
    # not one of the tests' fakes is refused before it runs -- tried with a
    # canary of our own named xclip, never the real tool.
    import clipboard_guard
    renderer = sys.modules["PdfPane.core.renderer"]
    check("guard: armed in the harness", clipboard_guard.guarded(renderer))
    where = folder()
    canary = os.path.join(where, "it ran")
    stand_in = os.path.join(where, "xclip")
    with open(stand_in, "w") as fh:
        fh.write('#!/bin/sh\ntouch "%s"\n' % canary)
    os.chmod(stand_in, 0o755)
    png = os.path.join(where, "image.png")
    with open(png, "wb") as fh:
        fh.write(b"png")
    clipboard = sys.modules["PdfPane.core.clipboard"]
    saved = os.environ.get("PATH")
    os.environ["PATH"] = where
    try:
        clipboard.XclipRoute().write(png, None, None)
        refused = False
    except clipboard_guard.ToolRefused:
        refused = True
    finally:
        os.environ["PATH"] = saved
    check("guard: an xclip that is no fake is refused, and never ran",
          refused and not os.path.exists(canary))


# ------------------------------------------------------------------------ run

wanted = [int(a) for a in sys.argv[1:] if a.isdigit()]
for number in sorted(ROWS):
    if wanted and number not in wanted:
        continue
    fn, runs = ROWS[number]
    reset()
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        check("row 6.%d ran to its end" % number, False, repr(e))
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
