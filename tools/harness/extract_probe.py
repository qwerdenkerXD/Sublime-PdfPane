"""Extract Text works on an encrypted document opened with its password.

Until 2026-10-19 the command's backend.text call dropped the tab's
password, so it failed on every encrypted PDF with "... is encrypted and
needs a password" in the status bar, and no text tab opened.

Driven through the real command, the real Viewer and the real MuPDF
backend, on slides.pdf and on an aes-128 copy of it built the way
lock_probe.py builds its locked.pdf (user password "swordfish"), on a tab
opened with that password. The locked copy's text tab must hold exactly
what the plain file's does, for the current page and for the whole
document, and that text must be the document's.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 extract_probe.py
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

REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
FIX = os.path.join(REPO, "tests", "fixtures")
FAIL = []


def check(label, ok, detail=""):
    print("%-60s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class TextTab:
    """The tab the command opens for the text: its name and its text."""

    def __init__(self):
        self.name, self.text = None, None

    def set_name(self, name): self.name = name
    def set_scratch(self, flag): pass
    def set_read_only(self, flag): pass

    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self.text = args["text"]


class FakeWindow:
    def __init__(self):
        self.opened = []

    def new_file(self, flags=0):
        tab = TextTab()
        self.opened.append(tab)
        return tab


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self, ident, window):
        self._id = ident
        self._window = window
        self._s = sublime._Settings()
        self._st = {}

    def line_height(self): return 18.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return self._window
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_viewport_position(self, p, a): pass
    def text_point(self, r, c): return r
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass


# The command reports through sublime.status_message, which the stub drops.
MESSAGES = []
sublime.status_message = MESSAGES.append


def extract(v, whole, timeout=30.0):
    """Run the shipped command on `v`'s tab; answer (text tab, messages)."""
    del MESSAGES[:]
    window = v.view.window()
    del window.opened[:]
    P.PdfPaneExtractTextCommand(v.view).run(None, whole=whole)
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if window.opened or MESSAGES[-1:] != ["PdfPane: extracting text..."]:
            break
        time.sleep(0.02)
    return (window.opened[-1] if window.opened else None), list(MESSAGES)


backend = detect_backend("mupdf")
OUT = tempfile.mkdtemp(prefix="extract probe ")     # a space, on purpose
PASSWORD = "swordfish"
PLAIN = os.path.join(FIX, "slides.pdf")
LOCKED = os.path.join(OUT, "locked slides.pdf")

try:
    subprocess.run(["mutool", "clean", "-E", "aes-128", "-U", PASSWORD,
                    PLAIN, LOCKED], capture_output=True)
    # The fixture really is locked, or the encrypted case could not fail.
    try:
        backend.text(LOCKED, [1])
        refused = False
    except PasswordRequired:
        refused = True
    check("without its password the backend refuses the locked copy",
          refused)
    page_one = backend.text(PLAIN, [1])[1]
    check("slides.pdf's first page has text to extract",
          "Parallelization" in page_one, repr(page_one[:40]))

    got = {}
    ident = 0
    for name, pdf, password in (("slides.pdf", PLAIN, None),
                                ("locked slides.pdf", LOCKED, PASSWORD)):
        ident += 1
        v = V.Viewer(FakeView(ident, FakeWindow()), pdf, backend,
                     password=password)
        v.layout = Layout(backend.geometry(pdf, password=password),
                          chrome=24.0)
        v.layout.set_width(600)
        v.width = 600
        V.VIEWERS[ident] = v
        for whole in (False, True):
            label = "%s, %s" % (name, "whole document" if whole else "page")
            tab, lines = extract(v, whole)
            check("%s: a text tab opens" % label, tab is not None,
                  repr(lines))
            text = tab.text if tab is not None else None
            check("%s: it holds the page's text" % label,
                  text is not None and "=== page 1 ===" in text
                  and "Parallelization" in text,
                  repr((text or "")[:40]))
            check("%s: and is named after the file" % label,
                  tab is not None and tab.name == "%s (text)" % name,
                  repr(tab.name if tab is not None else None))
            got[(name, whole)] = text
        del V.VIEWERS[ident]

    for whole in (False, True):
        check("the locked copy's %s text is the plain file's"
              % ("whole-document" if whole else "page"),
              got[("locked slides.pdf", whole)] is not None
              and got[("locked slides.pdf", whole)]
              == got[("slides.pdf", whole)])
    whole_text = got[("slides.pdf", True)] or ""
    check("and the whole document has every page",
          all("=== page %d ===" % n in whole_text
              for n in range(1, len(backend.geometry(PLAIN)) + 1)))
finally:
    shutil.rmtree(OUT, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
