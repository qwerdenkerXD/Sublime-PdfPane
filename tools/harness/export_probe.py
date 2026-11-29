"""Export page as PNG writes the document's own colours.

An export goes into someone else's document, so it gets what print gets:
the page as the file draws it, never the tab's page appearance. Until 2026-10-17
it passed the tab's `invert` on to the backend, which is `mutool draw -I`
-- a plain inversion that is neither the document nor the tinted page the
tab shows: verify.pdf's white corner came out black.

Driven through the real command, the real Viewer and the real MuPDF
backend, on a tab in the invert and the scheme appearance (the plain
inversion and the scheme's tint) and on both polarities of paper: verify.pdf's white
page and slides.pdf's dark slide. The written file must be byte for byte
the backend's plain render, and a known pixel of it the document's.

And on an ENCRYPTED copy of slides.pdf, built the way lock_probe.py builds
its locked.pdf (aes-128, user password "swordfish"), on a tab opened with
that password. Until 2026-10-19 the export's render call dropped the tab's
password, so it failed on every encrypted document with "... is encrypted
and needs a password".

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 export_probe.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend, PasswordRequired
from appearance_fixture import appear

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


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self, ident):
        self._id = ident
        self._s = sublime._Settings()
        self._st = {}

    def line_height(self): return 18.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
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

PASSWORD = "swordfish"
LOCKED = os.path.join(OUT, "locked slides.pdf")
subprocess.run(["mutool", "clean", "-E", "aes-128", "-U", PASSWORD,
                os.path.join(FIX, "slides.pdf"), LOCKED], capture_output=True)

# (name, file, the tab's password, its page 1's top-left pixel as the
# document draws it)
CASES = (("verify.pdf", os.path.join(FIX, "verify.pdf"), None,
          (255, 255, 255)),                        # white paper
         ("slides.pdf", os.path.join(FIX, "slides.pdf"), None,
          (30, 30, 30)),                           # a dark slide
         ("locked slides.pdf", LOCKED, PASSWORD,
          (30, 30, 30)))                           # the same, encrypted
MODES = (("plain inversion", None),
         ("scheme tint", (0xd8dee9, 0x303841)))

try:
    ident = 0
    for name, pdf, password, corner in CASES:
        if password is not None:
            # The fixture really is locked, or this case could not fail.
            try:
                backend.render(pdf, [1], WIDTH, invert=False)
                refused = False
            except PasswordRequired:
                refused = True
            check("%s: without its password the backend refuses it" % name,
                  refused)
        boxes = backend.geometry(pdf, password=password)
        plain = backend.render(pdf, [1], WIDTH, invert=False,
                               page_count=len(boxes), password=password)[1]
        inverted = backend.render(pdf, [1], WIDTH, invert=True,
                                  page_count=len(boxes),
                                  password=password)[1]
        _w, _h, rows = decode_rgb_png(plain)
        check("%s: the fixture's corner is what this probe expects" % name,
              rows[0][0] == corner, repr(rows[0][0]))
        check("%s: and inverting it changes the file" % name,
              plain != inverted)
        for mode, tint in MODES:
            ident += 1
            v = V.Viewer(FakeView(ident), pdf, backend, password=password)
            v.layout = Layout(boxes, chrome=24.0)
            v.layout.set_width(WIDTH)
            v.width = WIDTH
            # The tab in that appearance, through the setting (hue rev3);
            # the export must ignore it.
            appear(v, "scheme" if tint is not None else "invert")
            gate = (v.appearance, v.tint) == (
                "scheme" if tint is not None else "invert", tint)
            check("%s, %s: the tab really is in that appearance"
                  % (name, mode), gate, repr((v.appearance, v.tint)))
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
            check("%s: and the tab is still in its appearance" % label,
                  v.appearance == ("scheme" if tint is not None else "invert")
                  and v.tint == tint)
            del V.VIEWERS[ident]
finally:
    V.settings().erase(V.APPEARANCE_SETTING)
    shutil.rmtree(OUT, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
