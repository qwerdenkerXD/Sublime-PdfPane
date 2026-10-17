"""Export page as PNG writes the document's own colours.

An export goes into someone else's document, so it gets what print gets:
the page as the file draws it, never the tab's dark mode. Until 2026-10-17
it passed the tab's `invert` on to the backend, which is `mutool draw -I`
-- a plain inversion that is neither the document nor the tinted page the
tab shows: verify.pdf's white corner came out black.

Driven through the real command, the real Viewer and the real MuPDF
backend, on a tab in each dark mode (the plain inversion and the
scheme-matched tint) and on both polarities of paper: verify.pdf's white
page and slides.pdf's dark slide. The written file must be byte for byte
the backend's plain render, and a known pixel of it the document's.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 export_probe.py
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
import PdfPane.pdfpane as P
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
FIX = os.path.join(REPO, "tests", "fixtures")
sys.path.append(os.path.join(REPO, "tests"))       # appended: no shadowing
from test_renderer import decode_rgb_png

FAIL = []


def check(label, ok, detail=""):
    print("%-60s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class FakeView:
    def __init__(self, ident):
        self._id = ident
        self._s = sublime._Settings()
        self._st = {}

    def line_height(self): return 18.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, 0.0)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_viewport_position(self, p, a): pass
    def text_point(self, r, c): return r
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841",
                             "foreground": "#d8dee9"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass


# The command reports through sublime.status_message, which the stub drops.
MESSAGES = []
sublime.status_message = MESSAGES.append


def export(v, path, timeout=30.0):
    """Run the shipped command on `v`'s tab and wait for its last line."""
    del MESSAGES[:]
    P.PdfPaneExportPngCommand(v.view).run(None, path=path)
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if MESSAGES and not MESSAGES[-1].endswith("..."):
            break
        time.sleep(0.02)
    return list(MESSAGES)


backend = detect_backend("mupdf")
OUT = tempfile.mkdtemp(prefix="export probe ")      # a space, on purpose
WIDTH = 300

# (fixture, its page 1's top-left pixel as the document draws it)
CASES = (("verify.pdf", (255, 255, 255)),          # white paper
         ("slides.pdf", (30, 30, 30)))             # a dark slide
MODES = (("plain inversion", None),
         ("scheme tint", (0xd8dee9, 0x303841)))

try:
    ident = 0
    for name, corner in CASES:
        pdf = os.path.join(FIX, name)
        boxes = backend.geometry(pdf)
        plain = backend.render(pdf, [1], WIDTH, invert=False,
                               page_count=len(boxes))[1]
        inverted = backend.render(pdf, [1], WIDTH, invert=True,
                                  page_count=len(boxes))[1]
        _w, _h, rows = decode_rgb_png(plain)
        check("%s: the fixture's corner is what this probe expects" % name,
              rows[0][0] == corner, repr(rows[0][0]))
        check("%s: and inverting it changes the file" % name,
              plain != inverted)
        for mode, tint in MODES:
            ident += 1
            v = V.Viewer(FakeView(ident), pdf, backend)
            v.layout = Layout(boxes, chrome=24.0)
            v.layout.set_width(WIDTH)
            v.width = WIDTH
            v.invert = True                 # the tab is in dark mode
            v.tint = tint
            V.VIEWERS[ident] = v
            target = os.path.join(OUT, "%s %s.png" % (name, mode))
            lines = export(v, target)
            label = "%s, %s" % (name, mode)
            check("%s: the export says it wrote the file" % label,
                  lines[-1:] == ["PdfPane: wrote %s" % target], repr(lines))
            written = b""
            if os.path.exists(target):
                with open(target, "rb") as f:
                    written = f.read()
            check("%s: the file is the document's own render" % label,
                  written == plain, "%d bytes" % len(written))
            got = decode_rgb_png(written)[2][0][0] if written else None
            check("%s: its corner is the document's %r" % (label, corner),
                  got == corner, repr(got))
            check("%s: and the tab is still in dark mode" % label,
                  v.invert is True and v.tint == tint)
            del V.VIEWERS[ident]
finally:
    shutil.rmtree(OUT, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
