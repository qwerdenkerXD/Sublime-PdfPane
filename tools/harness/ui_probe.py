"""pdfpane.py's three new answers: a page argument, a password, a fit.

None of them is reachable from tests/ -- they live in the command layer,
which imports sublime -- and each one is a decision made from measurements
that the code has to keep matching:

- "open this at page 42" has to work whether the tab is already open or not,
  and land on the page the caller named rather than near it;
- an encrypted document must be probed before it is asked about, because an
  owner-password-only PDF carries /Encrypt and still opens without one;
- a height fit is arithmetic against the page on screen, and the thing it
  must produce is a page that actually fits in the viewport.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 ui_probe.py
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import PageBox, PasswordRequired

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
PDF = os.path.join(FIX, "inherited-box.pdf")
FAIL = []

def check(label, ok, detail=""):
    print("%-58s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

def settle(rounds=40):
    """Let a worker thread finish and its delivery reach the UI thread."""
    for _ in range(rounds):
        sublime.drain()
        time.sleep(0.005)
    sublime.drain()


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self, ident=1):
        self._id = ident; self._s = sublime._Settings(); self._st = {}
        # BOTH, since 2026-08-28. x was hardcoded 0.0 here and
        # set_viewport_position kept only y, so a probe could not see a
        # horizontal move at all -- which is what the zoom anchor is.
        self.y = 0.0
        self.x = 0.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (self.x, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    # Laid out whole (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (900.0, laid_out.height(self, 40000.0))
    def set_viewport_position(self, p, a): self.x, self.y = p[0], p[1]
    def text_point(self, r, c): return r
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt): return (0.0, laid_out.row_top(self, pt, 0.0))
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    # A buffer of the pages, written as the load writes it (make).
    _text = ""
    def size(self): return len(self._text)
    def substr(self, region): return self._text[region.begin():region.end()]
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None):
        if n == "pdf_pane_replace":
            self._text = a["text"]


class FakeWindow:
    _next_id = 1

    def __init__(self, views=()):
        self._views = list(views); self.panels = []; self.focused = None
        # find_view() looks in every window now, not only the one it was
        # given, so a window has to be identifiable.
        self._id = FakeWindow._next_id
        FakeWindow._next_id += 1
    def id(self): return self._id
    def views(self, include_transient=False): return self._views
    def focus_view(self, view): self.focused = view
    def active_view(self): return self._views[0] if self._views else None
    def show_input_panel(self, caption, initial, on_done, on_change, on_cancel):
        self.panels.append((caption, on_done, on_cancel))


class StubBackend:
    """Only what a Viewer touches before it renders anything."""
    name = "stub"
    supports_outline = supports_invert = supports_stext = True
    supports_tint = supports_links = True
    supports_pictures = False    # no scan: Copy > Image is not this probe's
    speed_factor = 1.0
    def __init__(self, password=None):
        self.password = password; self.asked = []
    def geometry(self, pdf, password=None):
        self.asked.append(password)
        if self.password is not None and password != self.password:
            raise PasswordRequired("%s is encrypted" % os.path.basename(pdf))
        return [PageBox(595.0, 842.0) for _ in range(20)]


def viewer_on(pdf, ident=1, boxes=None, zoom=1.0):
    # What target_width() produces at zoom 1.0 (inline pages: the viewport
    # less the host line's reserve and a side each way, fit_room); the fake
    # state has to be consistent with that or the fit arithmetic is
    # measured against a tab that could not exist.
    view = FakeView(ident)
    width = int(V.fit_room(view) * zoom)
    view.settings().set("pdf_pane_path", os.path.abspath(pdf))
    v = V.Viewer(view, os.path.abspath(pdf), StubBackend())
    v.layout = Layout(boxes or [PageBox(595.0, 842.0) for _ in range(20)],
                      chrome=24.0)
    v.layout.set_width(width); v.width = width; v.zoom = zoom
    v.write_buffer()                    # as the load does
    V.VIEWERS[view.id()] = v
    return view, v


# -- 1. open at a page ------------------------------------------------------

view, v = viewer_on(PDF)
window = FakeWindow([view])
opened = []
real_open = V.open_pdf
# Stands in for the tab actually appearing: open_pdf calls on_ready both when
# it creates a tab and when it finds one already open, and "already open" is
# the case a page argument has to work in too.
V.open_pdf = lambda w, p, transient=False, on_ready=None, password=None, \
    add_to_selection=False: (
    opened.append(p), on_ready and on_ready())
V._backend = StubBackend()

P.PdfPaneOpenCommand(window).run(path=PDF, page=12)
sublime.drain()
# page_top, not offsets: a jump lands on the top of the page's IMAGE, which
# is a whole page away from either boundary. Landing on offsets[i] -- the
# boundary itself -- is what made the remembered page decrement by one on
# every reopen.
check("pdf_pane_open lands on the page it was given",
      abs(view.y - v.layout.page_top(11)) < 1,
      "y=%.0f wanted %.0f" % (view.y, v.layout.page_top(11)))
check("and reads back as that page, not the one before",
      v.layout.visible_range(view.y, 700.0)[0] == 11,
      "reads back as page %d" % (v.layout.visible_range(view.y, 700.0)[0] + 1))
check("and the jump is on the back stack", len(v.tab_place.back) == 1)

P.PdfPaneOpenCommand(window).run(path=PDF, page="7")
sublime.drain()
check("a page number arrives as a string from a key binding",
      abs(view.y - v.layout.page_top(6)) < 1, "y=%.0f" % view.y)

P.PdfPaneOpenCommand(window).run(path=PDF, page=400)
sublime.drain()
check("a page past the end clamps and says so",
      abs(view.y - v.layout.page_top(19)) < 1)

view.y = 0.0
P.PdfPaneOpenCommand(window).run(path=PDF)
sublime.drain()
check("no page argument leaves the position alone", view.y == 0.0)
check("is_visible tolerates the page argument",
      P.PdfPaneOpenCommand(window).is_visible(path=PDF, page=3) is True)


# -- 2. the password ---------------------------------------------------------

plain = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plain.pdf")
locked = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locked.pdf")
body = open(PDF, "rb").read()
open(plain, "wb").write(body)
# Not a real encryption -- the gate is a byte scan, and what it must get
# right is where it scans. /Encrypt goes in the trailer, which is the tail.
open(locked, "wb").write(body + b"\ntrailer\n<< /Encrypt 9 0 R >>\n%%EOF\n")
deep = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deep.pdf")
open(deep, "wb").write(b"/Encrypt" + b"\0" * (P.ENCRYPT_TAIL + 4096))

check("the gate is quiet about an ordinary PDF", not P.looks_encrypted(plain))
check("and fires on a trailer that names /Encrypt", P.looks_encrypted(locked))
check("it only looks at the tail it says it looks at",
      not P.looks_encrypted(deep), "%d KB back" % (P.ENCRYPT_TAIL // 1024))
check("a file that is not there is not encrypted",
      not P.looks_encrypted(plain + ".missing"))

# An owner-password-only document: /Encrypt is there, geometry() opens it
# anyway. Measured with mutool 1.23.10 on a real one -- so the gate must
# never prompt by itself.
V._backend = StubBackend()
window = FakeWindow(); went = []
P.unlock(window, locked, lambda pw: went.append(pw))
settle()
check("an encrypted-looking PDF that opens is never asked about",
      went == [None] and not window.panels,
      "proceeded with %r" % (went,))

# The real thing: the backend wants "secret".
V._backend = StubBackend(password="secret")
window = FakeWindow(); went = []
P.unlock(window, locked, lambda pw: went.append(pw))
settle()
check("a password-protected PDF asks", len(window.panels) == 1 and not went,
      window.panels[0][0] if window.panels else "no panel")

window.panels[0][1]("wrong")            # on_done
settle()
check("a wrong password asks again, and says so", len(window.panels) == 2
      and window.panels[1][0].startswith("Wrong password"), )
check("and nothing opened in the meantime", not went)

window.panels[1][1]("secret")
settle()
# The password comes back to the caller, because the Viewer is what holds
# it: the backends are stateless about passwords, so a password that lived
# only inside this prompt would unlock the geometry probe and nothing else.
check("the right password opens it, once, and comes back with it",
      went == ["secret"], "proceeded with %r" % (went,))
check("the password reached the backend",
      V._backend.asked[-1] == "secret", "%r" % (V._backend.asked,))

window2 = FakeWindow(); went2 = []
V._backend = StubBackend(password="secret")
P.unlock(window2, locked, lambda pw: went2.append(pw))
settle()
window2.panels[0][2]()                  # on_cancel: escape
sublime.drain()
check("escape leaves the document closed", not went2)

for junk in (plain, locked, deep):
    os.remove(junk)
V.open_pdf = real_open


# -- 3. fit page and fit height ---------------------------------------------

def fits(boxes, mode, page=0, zoom=1.0):
    view, v = viewer_on(PDF, ident=7, boxes=boxes, zoom=zoom)
    view.y = v.layout.offsets()[page]
    v.tab_place.visible = (page, page)
    v._ranges = [v.tab_place.visible]
    P.PdfPaneZoomCommand(view).run(None, fit=mode)
    sublime.drain()
    w, h = v.layout.page_size(page)
    return v, view, w, h

A4 = [PageBox(595.0, 842.0) for _ in range(20)]
LAND = [PageBox(842.0, 595.0) for _ in range(20)]

v, view, w, h = fits(A4, "height")
room = view.viewport_extent()[1] - v.layout.chrome
# Never taller than the room, at most a row short of it: since rowshort the
# declared height is the rasteriser's (layout.drawn_px), which _fit divides
# by, so the fitted page always fits (rowshort's review: round() left it 1-3
# rows taller in 1,181 of 62,370 cases).
check("fit height puts one page in the viewport",
      room - 1 <= h <= room, "page %d px, room %.0f" % (h, room))

v, view, w, h = fits(A4, "page")
check("fit page fits the height of a portrait page",
      h <= room + 1 and w <= view.viewport_extent()[0], "%dx%d" % (w, h))

v, view, w, h = fits(LAND, "page")
check("fit page never goes wider than the window on a landscape page",
      w <= view.viewport_extent()[0] and v.zoom <= 1.0,
      "%dx%d zoom %.2f" % (w, h, v.zoom))

v, view, w, h = fits(A4, "width")
check("fit width is still zoom 1.0", v.zoom == 1.0)

v, view, w, h = fits(A4, "height", zoom=2.5)
check("a height fit from any starting zoom lands in the same place",
      room - 1 <= h <= room, "page %d px, room %.0f" % (h, room))

view, v = viewer_on(PDF, ident=9)
before = v.zoom
P.PdfPaneZoomCommand(view).run(None, fit="pages")
check("an unknown fit changes nothing", v.zoom == before)

# -- 6. where the page sits, and what a zoom holds on to --------------------

# `target_width` reserves horizontal_margin (28) inside the page width, and
# `centre_pad` then reserved a hardcoded 24 on top -- so the room for a
# scrollbar was paid twice and unevenly, and the halves came out 12 px
# apart. At fit-width that is 2 px of gutter on the left against 26 on the
# right, which reads as a page pinned to the left edge of the window.
# Inline pages: the page is centred in fit_box's box -- the viewport less
# the host line's reserve on the right -- and the paper starts INLINE_LEFT
# right of the pad.
view, v = viewer_on(PDF, ident=90)
VW = v.view.viewport_extent()[0]
pad = v.centre_pad(v.width)
box_left, box_right, side = V.fit_box(VW, v.view.em_width(), 28)
paper = pad + V.INLINE_LEFT
check("the gutters are even at fit-width",
      paper - box_left == side and box_right - (paper + v.width) == side,
      "paper at %d, page %d, box %d-%d, side %s"
      % (paper, v.width, box_left, box_right, side))
check("and they really are both non-trivial",
      side >= 10, "side %s" % side)

# Above fit-width there is nothing to centre, and the reader's own
# horizontal scrolling must not be fought.
check("a page wider than the window gets no pad at all",
      v.centre_pad(int(VW) + 200) == 0)

# The horizontal anchor: the middle of the viewport keeps its place ACROSS
# the page, so magnifying grows the page around what is on screen instead of
# rightwards from x=0.
v._pad = pad
v.view.x = 0.0
here = v.tab_place._h_anchor_from()
# The viewport's middle is the box's middle moved by half the host's room.
centre = 0.5 + (VW - box_right - box_left) / 2.0 / v.width
check("the anchor is the viewport's middle across the page at fit-width",
      abs(here - centre) < 0.01, "%r, want %r" % (here, centre))

wide = v.width * 2
v.tab_place.h_anchor = here
v.width = wide
v._pad = 0                      # no room to centre once it is that wide
v.tab_place.anchor = None
v.tab_place.restore_anchor()
want = here * wide + V.INLINE_LEFT - VW / 2.0
check("and after a magnify it still is",
      abs(v.view.viewport_position()[0] - want) < 1.0,
      "x %.1f, wanted %.1f" % (v.view.viewport_position()[0], want))
check("the anchor is spent, like the vertical one",
      v.tab_place.h_anchor is None)

print()
# -- a zoom keeps the picture ----------------------------------------------
# The review, 2026-08-28: zoom, a resize refit, invert and every recompile
# dropped the rasters, so the page being read went flat for a few hundred ms.
# For a change of SIZE the old raster is still the right picture, only the
# wrong size -- so the pages in view keep it, stretched, until the
# re-render lands. At the END: these build their own viewers.

zview, zv = viewer_on(PDF, ident=77)
zv.tab_place.visible = (0, 1)
zv._ranges = [zv.tab_place.visible]
for p in range(6):
    zv.cache[p] = "data:image/png;base64,OLD%d" % p
zv.set_zoom(1.5)
w0 = zv.layout.page_size(0)[0]
check("a zoom keeps the page in view, drawn at the new size",
      "OLD0" in zv.html(0) and ('width="%d"' % w0) in zv.html(0),
      "%d px" % w0)
check("and the page below it", "OLD1" in zv.html(1))
check("but not the rest of the document -- that would double the memory",
      "OLD5" not in zv.html(5))
check("and the stretched copy is not mistaken for a finished render",
      0 not in zv.cache)
zv.deliver(zv.generation, zv.width, zv.invert, zv.tint, [0],
           {0: "data:image/png;base64,NEW0"}, None)
sublime.drain()
check("the re-render replaces it when it lands",
      "NEW0" in zv.html(0) and "OLD0" not in zv.html(0)
      and 0 not in zv.stale)
zv.set_zoom(2.0)
check("a second zoom before the first re-render keeps the picture too",
      "OLD1" in zv.html(1))
check("and carries the page that did land", "NEW0" in zv.html(0))
zv.refit()
check("a resize refit stretches as well", "OLD1" in zv.html(1))
V.settings().set(V.APPEARANCE_SETTING, "scheme")     # through the setting
zv.restyle()
check("a new page appearance keeps the pictures in view until the new look "
      "lands (hue rev3, F8)", zv.appearance == "scheme"
      and "OLD1" in zv.html(1) and "NEW0" in zv.html(0),
      "appearance %s" % zv.appearance)
zv.view.style = lambda: {"background": "#fdf6e3", "foreground": "#586e75"}
zv.restyle()
check("a new scheme tint keeps them too, until the new tint lands (his "
      "decision 2026-12-12: both swap in one step, no blank)",
      zv.tint == (0x586e75, 0xfdf6e3)
      and "OLD1" in zv.html(1) and "NEW0" in zv.html(0),
      "tint %r" % (zv.tint,))
V.settings().erase(V.APPEARANCE_SETTING)
del zv.view.style

eview, ev = viewer_on(PDF, ident=78)
ev.tab_place.visible = (0, 1)
ev._ranges = [ev.tab_place.visible]
ev.cache[1] = "data:image/png;base64,OLDB1"
ev.set_zoom(1.25)
ev.tab_place.visible = (10, 11)
ev._ranges = [ev.tab_place.visible]
ev.evict()
check("a stretched copy scrolled out of view is let go", 1 not in ev.stale)
ev.stale = {3: "data:image/png;base64,OLDR3"}
ev._drop_rasters()          # what reload() calls: its document may have changed
check("and every other drop takes them -- a reload's document may differ",
      not ev.stale)

import inspect as _inspect
check("and poll() refits with a stretch, not a plain invalidate",
      "set_timeout(self.refit" in _inspect.getsource(
          getattr(V.Viewer, "_poll_laid", V.Viewer.poll)))

print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
