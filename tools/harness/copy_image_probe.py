"""Copy > Image's gate, entry and job (design v4 S6 and S8; rows 6.3-6.11,
as design v4.1 10.4, 10.11, 10.13 and 10.14 amend them): `pdf_pane_copy {"unit":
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
the harness; 801-818 are S8's rows 8.1-8.18 (the copy job), and 519, 521,
523 its rows 5.19 (run()'s half), 5.21 and 5.23 (design v4.1 10.15 v3);
901-940 review 9's races (9.01-9.40), and 1001-1099 review 10's rows
(10.1-10.99): the held line across a plugin reload, the self-check's line. Row 6.1 and 6.2 are test_wiring's (the entry, its
place, its signatures; UNITS <-> the submenu). What a click on Image does
is S7 and S8's.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import traceback

_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "savenet_probe.py")
with open(_MODEL, encoding="utf-8") as _fh:
    _SOURCE = _fh.read().split(
        "# ------------------------------------------------------------------- run\n")[0]
exec(compile(_SOURCE, _MODEL, "exec"))
ROWS.clear()

# A closed view answers as the real one does (measured, sublime-phantom-facts
# "A closed view object": its buffer_id is 0): its buffer has no views, so
# no code may find a closed tab's clone through it (review 9's C2).
_open_buffer = View.buffer


def _buffer_of(self):
    if self.valid:
        return _open_buffer(self)

    class _NoBuffer:
        def views(self):
            return []

        def id(self):
            return 0
    return _NoBuffer()


View.buffer = _buffer_of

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
    return (viewer.paper_left() + x_pt * scale,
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
    # What a click does is S8's job: rows 801-818, 519, 521, 523.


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
    return viewer.layout.point_pt(x, y, viewer.paper_left())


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


# ------------------------------------------------------------ S8: the job
#
# The copy job (design v4 S8; v4.1 2.4, 10.3, 10.12, 10.15 v3): a press of
# Image, run as the menu runs it, through the real viewer, its real paint
# (copy_picture on the real MuPDF backend) and the harness's clipboard stub
# (sublime.FakeRoute, which records every write and answers as the row
# says) -- or, for 5.21, the real Linux route on the tests' fake xclip. A
# paint that must be slow is a stand-in on the model's backend that waits on
# a real process run through the job's own KillableRunner (so a supersede
# or a close kills it as it kills mutool), then paints for real.

def clipboard_module():
    return sys.modules["PdfPane.core.clipboard"]


def result(kind, **fields):
    C = clipboard_module()
    return C.Result(getattr(C.Result, kind), **fields)


def stub(kind="WRITTEN", **fields):
    """The clipboard stub, answering every write with one Result."""
    return sublime.FakeRoute(lambda *_args: result(kind, **fields))


def sync_line(view):
    return view.status.get("pdfpane_sync")


def click(view, event):
    image_entry(view).run(None, unit="image", event=event)


def copy_threads():
    return [t for t in threading.enumerate() if t.name == "PdfPane copy"]


def settled_copy(view, seconds=30):
    """Until no copy thread runs and the queued lines are said."""
    done = wait_for(lambda: not copy_threads(), seconds)
    run_for(200)
    return done


class Slow:
    """The paint, slowed for the press it is asked for first: it waits on a
    real `sleep` through the job's own runner, then paints for real. Later
    calls paint at once. `stopped` is how long the wait lasted when the
    runner killed it, or None."""

    def __init__(self, seconds=5.0, first_only=True):
        self.seconds, self.first_only = seconds, first_only
        self.calls = 0
        self.stopped = None
        self.started = threading.Event()

    def __call__(self, pdf, page, placement, password=None, runner=None,
                 **kwargs):
        self.calls += 1
        if self.calls == 1 or not self.first_only:
            began = time.monotonic()
            self.started.set()
            try:
                runner.run(["sleep", "%g" % self.seconds],
                           timeout=self.seconds + 30)
            except R.PrintCancelled:
                self.stopped = time.monotonic() - began
                raise
        return REAL.copy_picture(pdf, page, placement, password=password,
                                 runner=runner, **kwargs)


@contextlib.contextmanager
def painting(stand_in):
    BACKEND.copy_picture = stand_in
    try:
        yield stand_in
    finally:
        del BACKEND.copy_picture


def png_size(data):
    return struct.unpack(">II", data[16:24])


def pam_size(data):
    head = data.split(b"ENDHDR\n", 1)[0].decode("ascii").split("\n")
    fields = dict(line.split(" ", 1) for line in head[1:] if " " in line)
    return int(fields["WIDTH"]), int(fields["HEIGHT"])


def copy_folders():
    return [name for name in os.listdir(R.scratch_folder())
            if name.startswith(R.COPY_PREFIX)]


@row(801)
def _():
    # 8.1 (B1; 10.3: the copy is one of master's one-shot readers): the
    # file swapped by another program during the paint -> master's
    # one-shot line, the clipboard stub never called, the paint's folder
    # gone. Revert: a write before the check.
    path, view, viewer = scanned_tab("swapped.pdf")

    def swaps(pdf, page, placement, **kwargs):
        copied = REAL.copy_picture(pdf, page, placement, **kwargs)
        replaced(path)                      # another program's bytes
        return copied
    route = stub()
    with route_is(route), painting(swaps):
        click(view, press(viewer, view, *UPRIGHT))
        settled_copy(view)
    check("row 8.1 a file swapped during the copy: master's one-shot line",
          sync_line(view) == V.declined.oneshot_line(path, "copied"),
          repr(sync_line(view)))
    check("row 8.1 and the clipboard stub never called, no folder left",
          route.writes == [] and copy_folders() == [],
          repr((len(route.writes), copy_folders())))


@row(802)
def _():
    # 8.2 (B2): two presses -> the first job killed (its paint's process
    # stopped at once), one write. Revert: no kill at the supersede.
    path, view, viewer = scanned_tab("two presses.pdf")
    slow, route = Slow(), stub()
    with route_is(route), painting(slow):
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        click(view, press(viewer, view, LABEL, 150.0, 300.0))
        settled_copy(view, 30)
    check("row 8.2 the first job's paint killed at the second press",
          slow.stopped is not None and slow.stopped < 2.0, repr(slow.stopped))
    check("row 8.2 one write, the second press's",
          len(route.writes) == 1 and sync_line(view)
          == "PdfPane: copied the image (64 x 48 px)",
          repr((len(route.writes), sync_line(view))))


def fake_tools():
    """The tests' fake xclip and wl-copy, first on the PATH (the clipboard
    guard refuses anything else), each run's processes logged."""
    bin_ = os.path.join(folder(), "fake tools")
    os.mkdir(bin_)
    with open(os.path.join(REPO, "tests", "fake_clipboard_tool.py")) as fh:
        source = fh.read()
    for name in ("xclip", "wl-copy"):
        tool = os.path.join(bin_, name)
        with open(tool, "w") as fh:
            fh.write("#!%s -SE\n%s" % (sys.executable, source))
        os.chmod(tool, 0o755)
    log = os.path.join(bin_, "log")
    return bin_, log


@contextlib.contextmanager
def fake_path(bin_, log, **env):
    saved = dict(os.environ)
    os.environ.update(PATH=bin_ + os.pathsep + saved.get("PATH", ""),
                      FAKE_LOG=log, FAKE_MODE="ok", FAKE_SERVE="20", **env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def logged(log, role=None):
    try:
        with open(log) as fh:
            found = [json.loads(line) for line in fh]
    except FileNotFoundError:
        return []
    return [r for r in found if role is None or r["role"] == role]


def proc_state(pid):
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return fh.read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return "gone"


def kill_logged(bin_, log):
    """Every process the fakes started, killed by its pid once it is shown
    to be one of theirs."""
    for record in logged(log):
        pid = record["pid"]
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                ours = bin_.encode() in fh.read()
        except OSError:
            ours = False
        if ours and proc_state(pid) not in ("gone", "Z"):
            os.kill(pid, 9)


@row(803)
def _():
    # 8.3 (V9): our clipboard slot held -> "the clipboard is busy -- try
    # again"; let go, the same press copies -- the real Linux route on the
    # fake xclip.
    path, view, viewer = scanned_tab("busy.pdf")
    bin_, log = fake_tools()
    C = clipboard_module()
    try:
        with fake_path(bin_, log), route_is(C.XclipRoute()):
            C._LOCK.acquire()
            try:
                click(view, press(viewer, view, *UPRIGHT))
                settled_copy(view)
            finally:
                C._LOCK.release()
            busy = sync_line(view)
            click(view, press(viewer, view, *UPRIGHT))
            settled_copy(view)
        check("row 8.3 our slot held: the busy line, no tool run",
              busy == "PdfPane: the clipboard is busy -- try again"
              and len(logged(log, "launcher")) == 1, repr(busy))
        check("row 8.3 let go: copied, through the fake xclip",
              sync_line(view) == "PdfPane: copied the image (64 x 48 px)",
              repr(sync_line(view)))
    finally:
        kill_logged(bin_, log)


@row(804)
def _():
    # 8.4: a press in the tab, then one in its clone -> one write, the
    # clone's (page 13's 16 px cell in the tab, page 1's photo in the clone).
    path, view, viewer, other = cloned_tab("tab then clone.pdf")
    wait_for(lambda: len(viewer.pictures) == N_PAGES, 120)
    slow, route = Slow(), stub()
    with route_is(route), painting(slow):
        click(view, press(viewer, view, PAGE_FORMATS, 120.0, 182.0))
        slow.started.wait(10)
        other.y = 0.0
        click(other, press_in_clone(viewer, other, *UPRIGHT))
        settled_copy(view, 30)
    check("row 8.4 one write, the clone's (64 x 48, not the tab's 16 x 16)",
          [png_size(w[0]) for w in route.writes] == [(64, 48)],
          repr([png_size(w[0]) for w in route.writes]))


PAGE_FORMATS = 12                   # page 13: the pixel formats' cells


@row(805)
def _():
    # 8.5 (C22): a press in document A, then one in document B -> one
    # write, B's. Revert: a per-Viewer slot -> two writes.
    _pa, a, va = scanned_tab("document a.pdf")
    _pb, b, vb = scanned_tab("document b.pdf")
    slow, route = Slow(seconds=3.0), stub()
    with route_is(route), painting(slow):
        click(a, press(va, a, PAGE_FORMATS, 120.0, 182.0))
        slow.started.wait(10)
        click(b, press(vb, b, *UPRIGHT))
        settled_copy(b, 30)
        run_for(4000)                       # A's wait, were it not killed
        settled_copy(a, 30)
    check("row 8.5 one write, B's",
          [png_size(w[0]) for w in route.writes] == [(64, 48)],
          repr([png_size(w[0]) for w in route.writes]))


@row(806)
def _():
    # 8.6 and 8.13 (v4 3.7, U2): Nein on closing the marked tab with a clone
    # open, mid-copy -> the job killed, no write, and the clone's (the
    # heir's) pdfpane_sync key empty. Reverts: no kill in close(); the line
    # erased only on the closing view.
    path, view, viewer, other = cloned_tab("nein.pdf")
    wait_for(lambda: len(viewer.pictures) == N_PAGES, 120)
    mark(viewer)
    slow, route = Slow(), stub()
    with route_is(route), painting(slow):
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        held = sync_line(other)
        close(view, "nein")
        settled_copy(other, 30)
    check("row 8.6 the plant: the clone showed the held line",
          held == V.COPYING_LINE, repr(held))
    check("row 8.6 Nein mid-copy: the job killed at the close, no write",
          slow.stopped is not None and slow.stopped < 2.0
          and route.writes == [], repr((slow.stopped, len(route.writes))))
    check("row 8.13 and the heir's pdfpane_sync key is empty",
          not sync_line(other), repr(sync_line(other)))


@row(807)
def _():
    # 8.7 and 8.14 (U2): a plugin reload mid-copy -> killed, no write, the
    # K-8 line said. Reverts: no kill in close(); killed silently.
    path, view, viewer = scanned_tab("reload mid.pdf")
    slow, route = Slow(), stub()
    with route_is(route), painting(slow):
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        said = len(STATUS)
        reloaded(807, "vouched", "314")
        wait_for(lambda: not copy_threads(), 30)
        run_for(300)
    check("row 8.7 a plugin reload mid-copy: killed, no write",
          slow.stopped is not None and slow.stopped < 2.0
          and route.writes == [], repr((slow.stopped, len(route.writes))))
    check("row 8.14 and the K-8 line said",
          V.sublime.LATE in STATUS[said:], repr(STATUS[said:]))


@row(808)
def _():
    # 8.8: a plugin reload after the write -> the result line is said, not
    # K-8: the job's last line is queued with it as its late line (a str,
    # an effect made), which _copy_ui's late call says in K-8's place if
    # this generation stops before it runs; a job that ended before its
    # write queues True (K-8: nothing changed). Revert: True after the
    # write.
    path, view, viewer = scanned_tab("reload after.pdf")
    queued = []
    real = V.Viewer._copy_ui

    def recording(self, callback, late=None):
        if getattr(callback, "__qualname__", "").endswith("_copy_ends."
                                                          "<locals>.say"):
            queued.append(late)
        return real(self, callback, late)
    V.Viewer._copy_ui = recording
    try:
        with route_is(stub()):
            click(view, press(viewer, view, *UPRIGHT))
            settled_copy(view)

        def changed(*_args, **_kwargs):
            raise R.PictureChanged("image 0 moved")
        with route_is(stub()), painting(changed):
            click(view, press(viewer, view, *UPRIGHT))
            settled_copy(view)
    finally:
        V.Viewer._copy_ui = real
    check("row 8.8 after the write, the line's own text is its late line; "
          "before it, K-8", queued == ["PdfPane: copied the image (64 x 48 "
                                      "px)", True], repr(queued))


@row(809)
def _():
    # 8.9 and 8.10 (v4 4.5, v4.1 2.4, U10): each line of the job's from its
    # trigger. The scaled line's size is the output's own (the PAM's
    # header); a Win32 error goes to the console only. Revert: a size
    # computed in Python.
    path, view, viewer = scanned_tab("lines.pdf")
    event = press(viewer, view, *UPRIGHT)

    def line_of(route, stand_in=None, at=None):
        before = len(STATUS)
        with route_is(route), painting(stand_in or REAL.copy_picture):
            click(view, at or event)
            settled_copy(view)
        return sync_line(view), STATUS[before:]

    slow = Slow(seconds=1.0)
    with route_is(stub()), painting(slow):
        click(view, event)
        slow.started.wait(10)
        held = sync_line(view)
        settled_copy(view)
    check("row 8.9 the press: the held line", held == V.COPYING_LINE,
          repr(held))
    text_before = sublime.get_clipboard()
    route = stub()
    check("row 8.9 done", line_of(route)[0]
          == "PdfPane: copied the image (64 x 48 px)")
    check("row 8.9 and nothing on the text clipboard (the image road only)",
          sublime.get_clipboard() == text_before)

    def scaled(pdf, page, placement, **kwargs):
        return REAL.copy_picture(pdf, page, placement, max_pixels=1000,
                                 **kwargs)
    route = stub()
    got = line_of(route, scaled)[0]
    w, h = pam_size(route.writes[0][1]) if route.writes else (0, 0)
    check("row 8.9 scaled: the grid painted, as the PAM's own header says",
          got == "PdfPane: copied the image (%d x %d px, scaled down from "
          "64 x 48)" % (w, h) and (w, h) == (36, 27), repr((got, w, h)))
    blank = press(viewer, view, *BLANK)
    _line, said = line_of(stub(), at=blank)
    check("row 8.9 gone at the click: status_message's no image there",
          V.NO_IMAGE_LINE in said, repr(said))

    def changed(*_args, **_kwargs):
        raise R.PictureChanged("image 0 moved")

    def broken(*_args, **_kwargs):
        raise R.RendererError("too many separations")
    for label, route, stand_in, wanted in (
            ("record changed", stub(), changed, V.PICTURE_CHANGED_LINE),
            ("renderer failure", stub(), broken,
             "PdfPane: could not copy the image (too many separations)"),
            ("clipboard changed meanwhile", stub("CHANGED"), None,
             "PdfPane: the clipboard changed while copying -- nothing was "
             "copied"),
            ("our slot held", stub("OURS_BUSY"), None,
             "PdfPane: the clipboard is busy -- try again"),
            ("another program holds it", stub("HELD", holder="notepad.exe"),
             None, "PdfPane: notepad.exe has the clipboard open -- try again"),
            ("one with no name", stub("HELD"), None,
             "PdfPane: another program has the clipboard open -- try again"),
            ("partial", stub("PNG_ONLY", detail="SetClipboardData(CF_DIB): "
                             "WinError 5"), None,
             "PdfPane: copied the image as PNG only -- see the console"),
            ("a tool's reason", stub("FAILED", reason="xclip: Error: Can't "
                                     "open display: :0"), None,
             "PdfPane: could not put the image on the clipboard -- xclip: "
             "Error: Can't open display: :0")):
        got = line_of(route, stand_in)[0]
        check("row 8.9 %s" % label, got == wanted, repr(got))
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        got = line_of(stub("FAILED", detail="SetClipboardData(PNG): "
                           "WinError 1418"))[0]
    check("row 8.10 a Win32 failure: see the console, the error in the "
          "console only", got == "PdfPane: could not put the image on the "
          "clipboard -- see the console" and "WinError 1418"
          in printed.getvalue() and "WinError" not in got,
          repr((got, printed.getvalue())))

    def raises(*_args):
        raise OSError()
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        got = line_of(sublime.FakeRoute(raises))[0]
    # Triage 089: the write's exception with no message is named by its
    # class (clipboard.error_text). Revert: _copy_write's '%s: %s' back.
    check("row 8.10 (089) a write that raises with no message: its class "
          "on the console, no dangling ': '",
          "PdfPane: Copy \u25b8 Image: OSError\n" in printed.getvalue()
          and "OSError: " not in printed.getvalue(),
          repr((got, printed.getvalue())))


@row(811)
def _():
    # 8.11 (U1, 2.2): a highlight, ctrl+s through the save net, then Copy >
    # Image on the page scanned before the save -> copied, no "changed"
    # line. Revert: no re-stamp at the claim.
    path, view, viewer = scanned_tab("our save.pdf")
    before = viewer.pictures[0].version
    mark(viewer)
    ctrl_s(view)
    run_for(500)
    check("row 8.11 the plant: our own save moved the version",
          viewer.version != before and not viewer.pending,
          repr((before, viewer.version)))
    route = stub()
    with route_is(route):
        click(view, press(viewer, view, *UPRIGHT))
        settled_copy(view)
    check("row 8.11 copied after our own save, no changed line",
          sync_line(view) == "PdfPane: copied the image (64 x 48 px)"
          and len(route.writes) == 1, repr(sync_line(view)))


@row(812)
def _():
    # 8.12 (U2): a press in A, then one in B: A's views no longer show
    # "copying the image...". Revert: a silent cancel.
    _pa, a, va = scanned_tab("held a.pdf")
    _pb, b, vb = scanned_tab("held b.pdf")
    slow, route = Slow(), stub()
    with route_is(route), painting(slow):
        click(a, press(va, a, *UPRIGHT))
        slow.started.wait(10)
        held = sync_line(a)
        click(b, press(vb, b, *UPRIGHT))
        settled_copy(b, 30)
    check("row 8.12 A's held line, then B's press: A's line is down",
          held == V.COPYING_LINE and not sync_line(a),
          repr((held, sync_line(a))))


@row(816)
def _():
    # 8.16: the line at the click, by the page's state then: not scanned ->
    # "the document changed since the menu opened"; FAILED -> its reason;
    # scanned with nothing there -> no image there. Revert: "try again in a
    # moment" for the page not scanned.
    path, view, viewer = scanned_tab("states.pdf")
    event = press(viewer, view, *UPRIGHT)
    kept = viewer._scan.states.pop(0)
    route = stub()
    with route_is(route):
        click(view, event)
    check("row 8.16 not scanned (since the menu opened): changed since",
          sync_line(view) == V.GONE_SINCE_MENU_LINE, repr(sync_line(view)))
    viewer._scan.states[0] = V.pictures.Failed("the scan failed (the probe)")
    with route_is(route):
        click(view, event)
    check("row 8.16 FAILED: its reason",
          sync_line(view) == viewer._scan_failed_line(
              0, "the scan failed (the probe)"), repr(sync_line(view)))
    viewer._scan.states[0] = kept
    before = len(STATUS)
    with route_is(route):
        click(view, press(viewer, view, *BLANK))
    check("row 8.16 scanned, nothing there: no image there",
          STATUS[before:] == [V.NO_IMAGE_LINE] and route.writes == [],
          repr(STATUS[before:]))


@row(817)
def _():
    # 8.17 (10.3, 10.12): the declined state -- master's dialog, its text
    # ending "Then copy again". Cancel: nothing read or copied. Reload: the
    # tab reloads, nothing copied, no line of Copy > Image's own. The
    # clipboard stub is never called. Revert: a line of our own at the
    # dialog or the reload's end.
    path, view, viewer = scanned_tab("declined.pdf")
    event = press(viewer, view, *UPRIGHT)
    world_on()
    try:
        viewer.view.settings().set("pdf_pane_reload_on_change", False)
        replaced(path, PICTURES)
        tick(viewer)
        check("row 8.17 the plant: the declined state",
              viewer.disk[0] == V.declined.CHANGED, repr(viewer.disk))
        route = stub()
        with route_is(route):
            del ASKED[:]
            ANSWERS[:] = [False]
            gen = viewer.doc_gen
            click(view, event)
            settled_copy(view)
            asked = [text for kind, text, about in ASKED]
            check("row 8.17 master's dialog, ending Then copy again",
                  len(asked) == 1 and asked[0].endswith("Then copy again."),
                  repr(asked))
            check("row 8.17 Cancel: nothing read or copied, no line of ours",
                  viewer.doc_gen == gen and route.writes == []
                  and "cop" not in (sync_line(view) or ""),
                  repr(sync_line(view)))
            ANSWERS[:] = [True]
            line_before = sync_line(view)
            click(view, event)
            reloaded_now = wait_for(lambda: V.for_view(view) is not None
                                    and V.for_view(view).doc_gen != gen, 30)
            settled_copy(view)
            now = V.for_view(view)
            check("row 8.17 Reload: the tab reloads, nothing copied, no line "
                  "of Copy > Image's own", reloaded_now and route.writes == []
                  and "cop" not in (sync_line(view) or ""),
                  repr((sync_line(view), line_before,
                        now and now.disk)))
    finally:
        world_off()


@row(818)
def _():
    # 8.18 (Z8): a page scanned, then a `cp -p` of the same bytes over the
    # file (a new inode, the same date and size) -> copied. A real change
    # between scan and copy -> master's one-shot line (row 8.1). Revert:
    # the four-field same_file check.
    path, view, viewer = scanned_tab("cp -p.pdf")
    twin = path + ".twin"
    shutil.copy2(path, twin)
    os.replace(twin, path)                  # a new inode, the same stamp
    route = stub()
    with route_is(route):
        click(view, press(viewer, view, *UPRIGHT))
        settled_copy(view)
    check("row 8.18 after a cp -p of the same bytes: copied",
          sync_line(view) == "PdfPane: copied the image (64 x 48 px)",
          repr(sync_line(view)))


class MacLike(sublime.FakeRoute):
    """A route whose baseline is a run (READ_AT_PRESS False, as macOS's):
    it records the thread that read it."""

    READ_AT_PRESS = False

    def __init__(self, baseline=7, answer=None):
        sublime.FakeRoute.__init__(self, answer)
        self.baseline, self.threads = baseline, []

    def sequence(self):
        self.threads.append(threading.current_thread().name)
        value = self.baseline
        return value() if callable(value) else value


@row(519)
def _():
    # 5.19, its run() half (10.15 v3, R7): the macOS baseline is read as the
    # job's first step, on its worker -- the UI thread never runs osascript;
    # a baseline that could not be read is the job's line, the run's own
    # reason; and a superseded job is cancelled even when its baseline
    # failed (review 5's F5 note). Revert: the baseline read in run().
    path, view, viewer = scanned_tab("baseline.pdf")
    event = press(viewer, view, *UPRIGHT)
    route = MacLike(answer=lambda *_a: result("WRITTEN"))
    with route_is(route):
        click(view, event)
        settled_copy(view)
    check("row 5.19 the baseline read once, on the copy's worker, not the "
          "UI thread", route.threads == ["PdfPane copy"]
          and route.writes and route.writes[0][2] == 7, repr(route.threads))
    failed = result("FAILED", reason="could not start osascript "
                    "(FileNotFoundError: [Errno 2] No such file)")
    route = MacLike(baseline=failed)
    with route_is(route):
        click(view, event)
        settled_copy(view)
    check("row 5.19 a baseline not read: its own reason said, no write",
          sync_line(view) == failed.line and route.writes == [],
          repr(sync_line(view)))
    gate = threading.Event()

    def late_failure():
        gate.wait(10)
        return failed
    first = MacLike(baseline=late_failure)
    with route_is(first):
        click(view, event)
        wait_for(lambda: first.threads, 10)
    with route_is(stub()):
        click(view, event)                  # supersedes it
        gate.set()
        settled_copy(view)
    check("row 5.19 superseded, its baseline failed: cancelled, its reason "
          "never said", sync_line(view)
          == "PdfPane: copied the image (64 x 48 px)", repr(sync_line(view)))


@row(521)
def _():
    # 5.21 (10.15 v3, W3): a slow fake xclip (0.3 s before its fork), a
    # press, then a newer press 0.1 s into the first run: the older run is
    # never stopped -- rc 0, its server alive -- and the older job says
    # nothing; the newer says copied. The newer job's paint is held until
    # the older run has returned, so its write never meets our slot still
    # held (10.15's class 3: then it would be told busy). Revert: the run
    # routed through what the newer press kills.
    path, view, viewer = scanned_tab("slow tool.pdf")
    bin_, log = fake_tools()
    C = clipboard_module()
    older_done = threading.Event()
    real_write = C.XclipRoute.write

    def write(self, *args, **kwargs):
        try:
            return real_write(self, *args, **kwargs)
        finally:
            older_done.set()

    def held(pdf, page, placement, **kwargs):
        older_done.wait(15)
        return REAL.copy_picture(pdf, page, placement, **kwargs)
    try:
        with fake_path(bin_, log, FAKE_DELAY="0.3"), \
                route_is(C.XclipRoute()):
            C.XclipRoute.write = write
            try:
                click(view, press(viewer, view, *UPRIGHT))
                wait_for(lambda: logged(log, "launcher"), 10)
                time.sleep(0.1)
                lines = len(STATUS)
                with painting(held):
                    click(view, press(viewer, view, *UPRIGHT))
                    settled_copy(view, 30)
            finally:
                C.XclipRoute.write = real_write
        servers = logged(log, "server")
        check("row 5.21 both runs ended with a server; the older's alive "
              "until the newer's came", len(servers) == 2
              and proc_state(servers[0]["pid"]) not in ("gone", "Z"),
              repr([(r["pid"], proc_state(r["pid"])) for r in servers]))
        check("row 5.21 the older says nothing; the newer says copied",
              sync_line(view) == "PdfPane: copied the image (64 x 48 px)"
              and STATUS[lines:] == [], repr((sync_line(view),
                                              STATUS[lines:])))
    finally:
        kill_logged(bin_, log)


@row(523)
def _():
    # 5.23 (10.15 v3, R1): a plugin reload arriving during a write that then
    # returns WRITTEN -> no line at all; one arriving before the write
    # started -> K-8 (row 8.14). Revert: K-8 said after the write.
    path, view, viewer = scanned_tab("reload in write.pdf")
    entered, leave = threading.Event(), threading.Event()

    def slow_write(*_args):
        entered.set()
        leave.wait(10)
        return result("WRITTEN")
    route = sublime.FakeRoute(slow_write)
    with route_is(route):
        click(view, press(viewer, view, *UPRIGHT))
        check("row 5.23 the plant: the write began",
              wait_for(entered.is_set, 30))
        said = len(STATUS)
        reloaded(523, "vouched", "314")
        leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(300)
    check("row 5.23 a reload during the write, which then wrote: no line "
          "at all", len(route.writes) == 1 and STATUS[said:] == [],
          repr(STATUS[said:]))


# ------------------------------------------- S8: the job's races (review 9)
#
# The reviewer's races, rows of ours (review 9's C1, C2, T2, T3, T5 and
# 8.8's real reload): a press in another document, a close and a plugin
# reload at each step of a job, our own save during it, the declined
# state's Reload onto a cut file. The clipboard stub here models the
# routes' own token check: asked before the write takes effect, CANCELLED
# if the job is no longer current; a Gate holds the write before that check
# or after it.

CLIP = []           # what the stub's clipboard holds: (sha of png, size)
WRITES = []         # every write that took effect


def wait_raw(pred, seconds=30):
    """Wait WITHOUT draining the UI queue, so a posted callback stays
    queued."""
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.005)
    return False


def written(png):
    with open(png, "rb") as fh:
        data = fh.read()
    CLIP[:] = [(hashlib.sha1(data).hexdigest()[:10], png_size(data))]
    WRITES.append(CLIP[0])
    return result("WRITTEN")


def plain(png, pam, baseline, current=None):
    if current is not None and not current():
        return result("CANCELLED")
    return written(png)


class Gate:
    """A write held before the token check (`before`) or after it."""

    def __init__(self, block="after"):
        self.block = block
        self.entered, self.leave = threading.Event(), threading.Event()

    def __call__(self, png, pam, baseline, current=None):
        self.entered.set()
        if self.block == "before":
            self.leave.wait(20)
        if current is not None and not current():
            return result("CANCELLED")
        if self.block == "after":
            self.leave.wait(20)
        return written(png)


def fresh():
    del CLIP[:]
    del WRITES[:]


def to_plain():
    sublime.ROUTE[0] = sublime.FakeRoute(plain)
    del V._ROUTE[:]


def full_clone(name):
    path, view, viewer, other = cloned_tab(name)
    wait_for(lambda: len(viewer.pictures) == N_PAGES
             and viewer.index_state == "complete", 120)
    return path, view, viewer, other


@row(901)
def _():
    # A in its write, before its token check, then a press in B: A's write
    # answers CANCELLED, and A's held line comes down (U2). Reverts: the
    # write's token check not passed from the viewer (one more write); the
    # held line left up on a silent end (review 9's C1).
    fresh()
    _pa, a, va = scanned_tab("a 901.pdf")
    _pb, b, vb = scanned_tab("b 901.pdf")
    gate = Gate(block="before")
    with route_is(sublime.FakeRoute(gate)):
        click(a, press(va, a, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        held = sync_line(a)
        to_plain()
        click(b, press(vb, b, PAGE_FORMATS, 120.0, 182.0))
        gate.leave.set()
        settled_copy(b, 30)
        run_for(6000)
    check("row 9.01 A's write cancelled by B's press: A's held line down",
          held == V.COPYING_LINE and sync_line(a) != V.COPYING_LINE,
          repr(sync_line(a)))
    check("row 9.01 one write, B's (16 x 16)",
          [w[1] for w in WRITES] == [(16, 16)], repr(WRITES))


@row(902)
def _():
    # A's write past its check (it writes), B pressed meanwhile: A says
    # nothing (R1), and its held line does not stay up. Revert: the silent
    # end leaves it.
    fresh()
    _pa, a, va = scanned_tab("a 902.pdf")
    _pb, b, vb = scanned_tab("b 902.pdf")
    gate = Gate(block="after")
    with route_is(sublime.FakeRoute(gate)):
        click(a, press(va, a, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        to_plain()
        click(b, press(vb, b, PAGE_FORMATS, 120.0, 182.0))
        settled_copy(b, 30)
        gate.leave.set()
        settled_copy(a, 30)
        run_for(6000)
    check("row 9.02 A wrote after B's press: A says nothing, its held line "
          "down", sync_line(a) != V.COPYING_LINE and len(WRITES) == 2,
          repr((sync_line(a), WRITES)))


@row(911)
def _():
    # The paint done, its check queued, then the tab closed: no write, no
    # folder left, the clone's (the heir's) held line down -- with a closed
    # view answering no buffer (C2).
    fresh()
    path, view, viewer, other = full_clone("close 911.pdf")
    with route_is(sublime.FakeRoute(plain)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_raw(lambda: not copy_threads(), 30)
        close(view)
        sublime.drain()
        run_for(300)
    check("row 9.11 check queued, closed: no write, no folder, the heir's "
          "line down", WRITES == [] and copy_folders() == []
          and sync_line(other) != V.COPYING_LINE,
          repr((WRITES, copy_folders(), sync_line(other))))


@row(912)
def _():
    # During the write, before its check, the tab closed with a clone open:
    # no write, the heir's line down.
    fresh()
    path, view, viewer, other = full_clone("close 912.pdf")
    gate = Gate(block="before")
    with route_is(sublime.FakeRoute(gate)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        close(view)
        gate.leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(300)
    check("row 9.12 closed in the write before its check: no write, the "
          "heir's line down", WRITES == [] and sync_line(other)
          != V.COPYING_LINE, repr((WRITES, sync_line(other))))


@row(913)
def _():
    # During the write, past its check, the tab closed with a clone open:
    # the write happens, nothing said (R1), the heir's line down. Revert:
    # the silent end leaves it.
    fresh()
    path, view, viewer, other = full_clone("close 913.pdf")
    gate = Gate(block="after")
    with route_is(sublime.FakeRoute(gate)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        close(view)
        gate.leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(6000)
    check("row 9.13 closed past the write's check: one write, the heir's "
          "line down", len(WRITES) == 1 and sync_line(other)
          != V.COPYING_LINE, repr(sync_line(other)))


@row(914)
def _():
    # The write done, its line queued, then the tab closed with a clone:
    # the heir's line down. Revert: say()'s silent end leaves it.
    fresh()
    path, view, viewer, other = full_clone("close 914.pdf")
    with route_is(sublime.FakeRoute(plain)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_raw(lambda: not copy_threads(), 30)
        sublime.drain()                         # the check: the write starts
        wait_raw(lambda: not copy_threads(), 30)
        close(view)
        run_for(6000)
    check("row 9.14 written, then closed: the heir's line down",
          len(WRITES) == 1 and sync_line(other) != V.COPYING_LINE,
          repr(sync_line(other)))


@row(916)
def _():
    # Two presses in one tab, the first mid-paint: the first, cancelled,
    # leaves the second's held line standing -- its erase is its own line's
    # only (sync_status_gen). Revert: the erase ignores the generation.
    fresh()
    path, view, viewer = scanned_tab("own line 916.pdf")
    slow = Slow(seconds=5.0, first_only=False)
    with route_is(sublime.FakeRoute(plain)), painting(slow):
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        slow.started.clear()
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        ended = wait_for(lambda: slow.stopped is not None, 10)
        run_for(500)                        # the first job's erase, queued
        held = sync_line(view)
    settled_copy(view, 30)
    check("row 9.16 the plant: the first job was killed by the second press",
          ended, repr(slow.stopped))
    check("row 9.16 the cancelled first job leaves the second's held line",
          held == V.COPYING_LINE, repr(held))


@row(922)
def _():
    # 8.8 by a real plugin reload: the final line queued after WRITTEN, then
    # the reload: the copied line said in K-8's place. The queue is run only
    # until the write starts (run_until_written), so the write's own line
    # is still queued at the reload however fast the write is -- once with
    # nothing else queued, once with forty slow callbacks queued after the
    # check (review 10's R10-4, which let a whole drain() run that line
    # before the reload: right for the product, a false failure here).
    for slow in (0, 40):
        fresh()
        path, view, viewer = scanned_tab("reload 922 %d.pdf" % slow)
        route = sublime.FakeRoute(plain)
        with route_is(route):
            click(view, press(viewer, view, *UPRIGHT))
            wait_raw(lambda: not copy_threads(), 30)
            for _k in range(slow):
                sublime.set_timeout(lambda: time.sleep(0.005), 0)
            run_until_written(route)        # the check: the write starts
            wait_raw(lambda: not copy_threads(), 30)
            held = sync_line(view)
            said = len(STATUS)
            reloaded(922, "vouched", "314")
            run_for(300)
        check("row 9.22 (%d queued) the plant: written, its line still "
              "queued" % slow, len(WRITES) == 1 and held == V.COPYING_LINE,
              repr((WRITES, held)))
        check("row 8.8 (%d queued) a real reload after the write, its line "
              "queued: the copied line, never K-8" % slow,
              "PdfPane: copied the image (64 x 48 px)" in STATUS[said:]
              and V.sublime.LATE not in STATUS[said:], repr(STATUS[said:]))


@row(931)
def _():
    # Our own save (ctrl+s) during the paint: kept_read's "again" copies
    # once more, once: one write, no changed line. Revert: no rerun.
    fresh()
    path, view, viewer = scanned_tab("save 931.pdf")
    mark(viewer)
    slow = Slow(seconds=1.5)
    with route_is(sublime.FakeRoute(plain)), painting(slow):
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        ctrl_s(view)
        settled_copy(view, 30)
        run_for(300)
    check("row 9.31 our own save mid-paint: copied once, no changed line",
          len(WRITES) == 1 and sync_line(view)
          == "PdfPane: copied the image (64 x 48 px)", repr(sync_line(view)))


@row(940)
def _():
    # 8.17 (b): the declined state, Copy > Image, Reload, and the file cut
    # at the reload: master's failure line only, the old document shown,
    # the state changed, the stub never called.
    fresh()
    path, view, viewer = scanned_tab("declined cut 940.pdf")
    event = press(viewer, view, *UPRIGHT)
    world_on()
    try:
        viewer.view.settings().set("pdf_pane_reload_on_change", False)
        replaced(path, PICTURES)
        tick(viewer)
        with open(path, "rb") as fh:
            data = fh.read()
        stamp = os.path.getmtime(path) + 30
        with open(path + ".cut", "wb") as fh:
            fh.write(data[:len(data) // 3] + b"\n%%EOF\n")
        os.utime(path + ".cut", (stamp, stamp))
        os.replace(path + ".cut", path)
        tick(viewer)
        check("row 8.17 (b) the plant: declined, the file cut",
              viewer.disk[0] == V.declined.CHANGED, repr(viewer.disk))
        with route_is(sublime.FakeRoute(plain)):
            del ASKED[:]
            ANSWERS[:] = [True]
            said = len(STATUS)
            click(view, event)
            run_for(3000)
            wait_for(lambda: viewer.disk[0] != V.declined.RELOADING, 30)
            settled_copy(view)
            run_for(1000)
        now = V.for_view(view)
        check("row 8.17 (b) a cut file at the Reload: still declined, no "
              "write, no line of Copy > Image's", now is not None
              and now.disk[0] == V.declined.CHANGED and WRITES == []
              and now.n_pages() == N_PAGES    # the old document shown
              and "image" not in (sync_line(view) or "")
              and not any("image" in line for line in STATUS[said:]),
              repr((sync_line(view), STATUS[said:])))
    finally:
        world_off()


# ------------------------------- the held line across a reload (review 10)
#
# Review 10's F5: a plugin reload at each step of a job. A stopped
# generation's timers never run (host.py), and the next generation's
# Viewer does not know the old one's held line, so the job's late call
# takes it down: after the write (nothing said, R1), with the check
# queued (K-8), mid-paint (K-8), the line queued after the write (the
# copied line). Read on the view once the new generation has settled, and
# at each K-8 line said: the held line is never beside it. Revert: the
# late call says its line and leaves the held line up.

@contextlib.contextmanager
def k8_beside(view):
    """Each K-8 line said meanwhile, with the view's sync line at that
    moment: [(held line then)]."""
    seen, real = [], sublime.status_message

    def recording(message):
        if message == V.sublime.LATE:
            seen.append(sync_line(view))
        return real(message)
    sublime.status_message = recording
    try:
        yield seen
    finally:
        sublime.status_message = real


def run_until_written(route, limit=400):
    """The UI queue run one callback at a time until the copy's write has
    begun -- its check ran and started it -- and no further: the write's
    own line, queued by its thread, stays queued. A whole drain() can run
    that too, once the write is fast (review 10's F6)."""
    for _ in range(limit):
        if route.writes or copy_threads():
            return True
        if not sublime.drain(limit=1):
            time.sleep(0.005)
    return False


@row(1001)
def _():
    # R10-1: the reload during the write, which then writes: no line, and
    # the held line down.
    path, view, viewer = scanned_tab("reload in write 1001.pdf")
    entered, leave = threading.Event(), threading.Event()

    def slow_write(*_args):
        entered.set()
        leave.wait(10)
        return result("WRITTEN")
    route = sublime.FakeRoute(slow_write)
    with route_is(route):
        click(view, press(viewer, view, *UPRIGHT))
        check("row 10.1 the plant: the write began, the held line up",
              wait_for(entered.is_set, 30)
              and sync_line(view) == V.COPYING_LINE, repr(sync_line(view)))
        said = len(STATUS)
        reloaded(1001, "vouched", "314")
        leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(3000)
    check("row 10.1 a reload during the write, which wrote: the held line "
          "down, nothing said", len(route.writes) == 1
          and sync_line(view) != V.COPYING_LINE and STATUS[said:] == [],
          repr((sync_line(view), STATUS[said:])))


@row(1002)
def _():
    # R10-2: the reload with the check queued: K-8, no write, and the held
    # line down before K-8 is said.
    path, view, viewer = scanned_tab("reload check queued 1002.pdf")
    route = sublime.FakeRoute(plain)
    with route_is(route), k8_beside(view) as k8:
        click(view, press(viewer, view, *UPRIGHT))
        wait_raw(lambda: not copy_threads(), 30)
        check("row 10.2 the plant: the check queued, the held line up",
              sync_line(view) == V.COPYING_LINE and not route.writes,
              repr(sync_line(view)))
        reloaded(1002, "vouched", "314")
        run_for(3000)
    check("row 10.2 a reload with the check queued: K-8 once, no write, "
          "the held line down", k8 and route.writes == []
          and sync_line(view) != V.COPYING_LINE,
          repr((k8, sync_line(view))))
    check("row 10.2 and never beside K-8", V.COPYING_LINE not in k8,
          repr(k8))


@row(1003)
def _():
    # 8.7's flow, the reload mid-paint: K-8, and the held line down before
    # it is said.
    path, view, viewer = scanned_tab("reload mid paint 1003.pdf")
    slow, route = Slow(), stub()
    with route_is(route), painting(slow), k8_beside(view) as k8:
        click(view, press(viewer, view, *UPRIGHT))
        slow.started.wait(10)
        reloaded(1003, "vouched", "314")
        wait_for(lambda: not copy_threads(), 30)
        run_for(3000)
    check("row 10.3 a reload mid-paint: K-8, no write, the held line down "
          "and never beside K-8", k8 and V.COPYING_LINE not in k8
          and route.writes == [] and sync_line(view) != V.COPYING_LINE,
          repr((k8, sync_line(view))))


@row(1004)
def _():
    # 8.8's flow by a real reload: the write done, its line queued, then
    # the reload: the copied line said, the held line down.
    fresh()
    path, view, viewer = scanned_tab("reload line queued 1004.pdf")
    route = sublime.FakeRoute(plain)
    with route_is(route):
        click(view, press(viewer, view, *UPRIGHT))
        wait_raw(lambda: not copy_threads(), 30)
        run_until_written(route)
        wait_raw(lambda: not copy_threads(), 30)
        check("row 10.4 the plant: written, its line queued, the held line "
              "up", len(WRITES) == 1 and sync_line(view) == V.COPYING_LINE,
              repr(sync_line(view)))
        said = len(STATUS)
        reloaded(1004, "vouched", "314")
        run_for(3000)
    check("row 10.4 a reload with the copied line queued: that line, the "
          "held line down", STATUS[said:] == ["PdfPane: copied the image "
                                             "(64 x 48 px)"]
          and sync_line(view) != V.COPYING_LINE,
          repr((STATUS[said:], sync_line(view))))


HEIRS_LINE = "PdfPane: a line of the heir's own"


@row(1010)
def _():
    # Review 10's m10 gap: the tab closed with its clone open while the
    # write runs past its check, and the heir says a line of its own before
    # the write ends: the copy's erase takes down only its held line, so
    # the heir's line stays. Revert: the erase takes any line down.
    fresh()
    path, view, viewer, other = full_clone("heir's line 1010.pdf")
    gate = Gate(block="after")
    with route_is(sublime.FakeRoute(gate)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        close(view)
        heir = V.for_view(other)
        check("row 10.10 the plant: the clone's heir, the held line on it",
              heir is not None and heir is not viewer
              and sync_line(other) == V.COPYING_LINE,
              repr((heir, sync_line(other))))
        heir._set_sync_status(HEIRS_LINE, hold=True)
        gate.leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(3000)
    check("row 10.10 the copy's erase leaves the heir's own line",
          len(WRITES) == 1 and sync_line(other) == HEIRS_LINE,
          repr(sync_line(other)))


@row(1012)
def _():
    # The kept-line review's F3: the tab closed with its clone open while
    # the write runs past its check, and the heir's load fails, so it is
    # kept (_kept, kept_lines_gone). The keep takes the heir's sync line
    # down, but not the copy's held line: its job runs on, and its late
    # call takes the line down. Revert: the keep erases it too.
    fresh()
    path, view, viewer, other = full_clone("kept heir 1012.pdf")
    gate = Gate(block="after")
    with route_is(sublime.FakeRoute(gate)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_for(gate.entered.is_set, 30)
        with heir_load_fails(other) as fail:
            close(view)
            wait_for(lambda: V.for_view(other) is None and not fail[0], 30)
            run_for(300)
        kept, at_keep = is_kept(other), sync_line(other)
        gate.leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(3000)
    print("row 10.12: kept %r; at the keep %r; after the job %r; writes %d"
          % (kept, at_keep, sync_line(other), len(WRITES)))
    check("row 10.12 the plant: the heir kept, the write past its check",
          kept and not fail[0], repr((kept, fail)))
    check("row 10.12 the keep leaves the copy's held line; the job's late "
          "call takes it down", at_keep == V.COPYING_LINE
          and len(WRITES) == 1 and not sync_line(other),
          repr((at_keep, len(WRITES), sync_line(other))))


@row(1011)
def _():
    # And across a plugin reload: the new generation's Viewer says a line
    # of its own during the old one's write; the old job's late call takes
    # down only its held line. Revert: any line taken down.
    path, view, viewer = scanned_tab("heir's line reload 1011.pdf")
    entered, leave = threading.Event(), threading.Event()

    def slow_write(*_args):
        entered.set()
        leave.wait(10)
        return result("WRITTEN")
    with route_is(sublime.FakeRoute(slow_write)):
        click(view, press(viewer, view, *UPRIGHT))
        wait_for(entered.is_set, 30)
        reloaded(1011, "vouched", "314")
        heir = V.for_view(view)
        check("row 10.11 the plant: the new generation's Viewer, the held "
              "line still up", heir is not None
              and sync_line(view) == V.COPYING_LINE, repr(sync_line(view)))
        heir._set_sync_status(HEIRS_LINE, hold=True)
        leave.set()
        wait_for(lambda: not copy_threads(), 30)
        run_for(3000)
    check("row 10.11 the old job's late call leaves the heir's own line",
          sync_line(view) == HEIRS_LINE, repr(sync_line(view)))


# ------------------------------------- S9: the self-check's line (review 10)
#
# Review 10's F2 and F3: what selfcheck.clipboard_lines() RETURNS, for each
# state of the route at the start and now. The route is the clipboard
# module's own route_status() asked on a world of the row's making -- the
# platform, the tools `which` finds (or a which that raises), the session's
# variables -- never this machine's, and never a write. The start's look is
# the tabs' (V.clipboard_route_status(), cached); the self-check runs
# after the world has moved on. Each line is written out here, never
# computed by the code under test. Reverts: lines empty; the live route
# read in the cache's place; the cached reason replaced by a look now.

class World:
    """What route_status() sees: a platform, the tools found, the session's
    variables, and whether `which` raises (True: an OSError; or the
    exception to raise)."""

    def __init__(self, platform="linux", tools=(), variables=(),
                 raises=False, load=None):
        self.set(platform, tools, variables, raises, load)

    def set(self, platform="linux", tools=(), variables=(), raises=False,
            load=None):
        self.platform, self.tools = platform, set(tools)
        self.environ = {name: ":0" for name in variables}
        self.raises, self.load = raises, load

    def which(self, name):
        if self.raises is True:
            raise OSError("which broke")
        if self.raises:
            raise self.raises
        return "/usr/bin/" + name if name in self.tools else None

    def __call__(self):
        return sublime.REAL_ROUTE[0](self.platform, self.load, self.which,
                                     self.environ)


def self_check_lines(start, now):
    """clipboard_lines() after the tabs' look at `start` (a World's
    arguments) and the world moved to `now`; or the raise, as a string."""
    import importlib
    world = World(**start)
    with route_is(world):
        V.clipboard_route_status()                  # the tabs' look
        world.set(**now)
        selfcheck = importlib.import_module("PdfPane.core.selfcheck")
        try:
            return selfcheck.clipboard_lines()
        except Exception as e:
            return "RAISES %r" % e


def windows_dlls():
    import ctypes
    from unittest import mock
    return ctypes, mock.MagicMock(), mock.MagicMock()


def no_dlls():
    raise OSError("no user32")


IMAGE = "Copy ▸ Image: "
UNTESTED = " -- untested so far, please report problems"
TAIL = (" (looked for once, at the start: restart Sublime after installing "
        "a tool)")
X11 = dict(tools=["xclip"], variables=["DISPLAY"])
SELF_CHECK_STATES = [
    ("xclip, X11", X11, X11,
     IMAGE + "Linux clipboard via xclip (X11)" + UNTESTED),
    ("wl-copy, Wayland", dict(tools=["wl-copy"], variables=["WAYLAND_DISPLAY"]),
     dict(tools=["wl-copy"], variables=["WAYLAND_DISPLAY"]),
     IMAGE + "Linux clipboard via wl-copy (Wayland)" + UNTESTED),
    ("both variables, both tools",
     dict(tools=["xclip", "wl-copy"], variables=["DISPLAY", "WAYLAND_DISPLAY"]),
     dict(tools=["xclip", "wl-copy"], variables=["DISPLAY", "WAYLAND_DISPLAY"]),
     IMAGE + "Linux clipboard via xclip (X11)" + UNTESTED),
    ("both variables, only wl-copy",
     dict(tools=["wl-copy"], variables=["DISPLAY", "WAYLAND_DISPLAY"]),
     dict(tools=["wl-copy"], variables=["DISPLAY", "WAYLAND_DISPLAY"]),
     IMAGE + "Linux clipboard via wl-copy (Wayland)" + UNTESTED),
    ("no display", dict(tools=["xclip"]), dict(tools=["xclip"]),
     IMAGE + "not available -- no display"),
    ("no tool", dict(variables=["DISPLAY"]), dict(variables=["DISPLAY"]),
     IMAGE + "not available -- install xclip (X11)" + TAIL),
    ("a tool installed since the start", dict(variables=["DISPLAY"]), X11,
     IMAGE + "not available -- found xclip (X11) since the start: restart "
     "Sublime"),
    ("the tool removed since the start", X11, dict(variables=["DISPLAY"]),
     IMAGE + "Linux clipboard via xclip (X11)" + UNTESTED),
    ("which raises at the start", dict(X11, raises=True), X11,
     IMAGE + "not available -- found xclip (X11) since the start: restart "
     "Sublime"),
    ("which raises at the start and now", dict(X11, raises=True),
     dict(X11, raises=True),
     IMAGE + "not available -- looking for a clipboard tool failed "
     "(OSError: which broke)"),
    ("an error with no message, at the start and now",
     dict(X11, raises=RuntimeError()), dict(X11, raises=RuntimeError()),
     IMAGE + "not available -- looking for a clipboard tool failed "
     "(RuntimeError)"),
    ("which raises now", dict(variables=["DISPLAY"]),
     dict(X11, raises=True),
     IMAGE + "not available -- install xclip (X11)" + TAIL),
    ("macOS", dict(platform="darwin", tools=["osascript"]),
     dict(platform="darwin", tools=["osascript"]),
     IMAGE + "macOS pasteboard via osascript" + UNTESTED),
    ("macOS, no osascript", dict(platform="darwin"), dict(platform="darwin"),
     IMAGE + "not available -- osascript was not found" + TAIL),
    ("Windows", dict(platform="win32", load=windows_dlls),
     dict(platform="win32", load=windows_dlls),
     IMAGE + "Windows clipboard"),
    ("Windows, its DLLs not loaded", dict(platform="win32", load=no_dlls),
     dict(platform="win32", load=no_dlls),
     IMAGE + "not available -- the Windows clipboard could not be loaded "
     "(OSError: no user32)"),
    ("another platform", dict(platform="sunos5"), dict(platform="sunos5"),
     IMAGE + "not available -- not built for sunos5"),
]


@row(1020)
def _():
    for label, start, now, line in SELF_CHECK_STATES:
        got = self_check_lines(start, now)
        check("row 10.20 the self-check's line: %s" % label, got == [line],
              repr(got))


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
        check("row %s ran to its end" % (
            "6.%d" % number if number < 100 else
            "5.%d" % (number - 500) if number < 600 else
            "8.%d" % (number - 800) if number < 900 else
            "9.%02d" % (number - 900) if number < 1000 else
            "10.%d" % (number - 1000)), False, repr(e))
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
