"""What the console says when a page does not come back, and why.

A page the backend cannot draw arrives as a page missing from the answer,
with no exception. Until 2026-09-29 the console said only THAT
("PdfPane: could not render page 69") and threw the tool's own reason away,
so a page mutool refuses ("too many separations"), a crashed tool and a
timeout were one and the same line. Now the reason rides along to the
console -- and ONLY to the console: the status bar says what it always said.

Driven through the real render worker and deliver(), with the real MuPDF
backend on verify.pdf's refused page, the real tint script failing a page
on the scheme-matched dark-mode path, and with stub backends for the cases
a real tool will not produce on demand (a timeout, a mixed batch).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 render_fail_probe.py
"""
import contextlib
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
from PdfPane.core.layout import Layout

REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
VERIFY = os.path.join(REPO, "tests", "fixtures", "verify.pdf")
SLIDES = os.path.join(REPO, "tests", "fixtures", "slides.pdf")
with open(os.path.join(REPO, "tests", "fixtures", "verify.json")) as f:
    FAILED_PAGE = json.load(f)["failed_page"]          # 1-based: 69

FAIL = []


def check(label, ok, detail=""):
    print("%-60s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    """Keeps every status write, in order: a later batch that succeeds
    erases pdfpane_err, so the write that matters is only in the log."""

    def __init__(self):
        self._s = sublime._Settings()
        self._st = {}
        self.writes = []                    # (key, value), every set_status
        self.y = 0.0

    def line_height(self): return 18.0
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 300000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass

    def set_status(self, k, v):
        self._st[k] = v
        self.writes.append((k, v))

    def erase_status(self, k): self._st.pop(k, None)

    def err_writes(self):
        return [v for k, v in self.writes if k == "pdfpane_err"]


class StubBackend:
    """Draws every page but the ones in `fail`, 1-based -> the reason its
    tool gave, or None for a tool that said nothing. `plain` answers with a
    plain dict, as every backend did before Rendered existed."""
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False    # no scan: Copy > Image is not this probe's
    speed_factor = 1.0

    def __init__(self, fail, plain=False):
        self.fail = fail
        self.plain = plain

    def render(self, pdf, pages, width, invert=False, page_count=None,
               password=None, max_pixels=R.MAX_RASTER_PIXELS):
        got = {} if self.plain else R.Rendered()
        for n in pages:
            if n not in self.fail:
                got[n] = PNG
            elif self.fail[n] and not self.plain:
                got.reasons[n] = self.fail[n]
        return got


def run_batch(v, pages, timeout=30.0):
    """Hand the worker exactly `pages` (0-based) as one batch and wait for
    it to land. Returns what deliver() printed."""
    with v.cond:
        v.wanted = list(pages)
        v.cap = len(pages)
        v.tab_place.visible = (min(pages), max(pages))
        v._ranges = [v.tab_place.visible]
        v._wake = True
        v.cond.notify()
    v._ensure_worker()
    printed = io.StringIO()
    deadline = time.time() + timeout
    while time.time() < deadline:
        with contextlib.redirect_stdout(printed):
            sublime.drain()
        with v.cond:
            done = (all(p in v.cache or p in v.failed for p in pages)
                    and not v.inflight)
        if done:
            with contextlib.redirect_stdout(printed):
                sublime.drain()
            break
        time.sleep(0.02)
    return printed.getvalue()


def stop(v):
    with v.cond:
        v._stopped = True
        v.cond.notify()


def stub_viewer(backend, n=12):
    # A file that exists: a missing one takes the "no longer on disk" branch.
    v = V.Viewer(FakeView(), VERIFY, backend)
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    v.layout.set_width(600)
    v.width = 600
    return v


def failure_lines(printed):
    return [l for l in printed.splitlines()
            if l.startswith("PdfPane: could not render")]


real = R.detect_backend("mupdf")
PNG = real.render(SLIDES, [1], 60, page_count=4)[1]     # what a stub draws

# ----------------------------------------------------------------------
# the real thing: verify.pdf's refused page through the real backend
# ----------------------------------------------------------------------
v = V.Viewer(FakeView(), VERIFY, real)
v.layout = Layout([Box() for _ in range(FAILED_PAGE + 1)], chrome=24.0)
v.layout.set_width(600)
v.width = 600
page = FAILED_PAGE - 1
printed = run_batch(v, [page - 1, page, page + 1])
lines = failure_lines(printed)
expected = "PdfPane: could not render page %d: too many separations" % (
    FAILED_PAGE)
check("verify.pdf: the console says why mutool refused",
      lines == [expected], repr(lines))
check("verify.pdf: the status bar is exactly what it was",
      v.view.err_writes() == ["PdfPane: could not render page %d"
                              % FAILED_PAGE], repr(v.view.err_writes()))
check("verify.pdf: the page is failed, its neighbours drawn",
      page in v.failed and page - 1 in v.cache and page + 1 in v.cache)
v.view.y = v.layout.page_top(page)         # the reader scrolls to it
v.sync_wanted()
v.update_status()
check("verify.pdf: the page's own status part is unchanged",
      "this page could not be drawn" in v.view._st.get("pdfpane", ""),
      repr(v.view._st.get("pdfpane")))
stop(v)

# ----------------------------------------------------------------------
# a timeout reads as a timeout
# ----------------------------------------------------------------------
timeout = R.failure_reason(-1, "TIMED OUT after 120s: mutool")
v = stub_viewer(StubBackend({3: timeout}))
lines = failure_lines(run_batch(v, [2]))
check("a timeout reads as one in the console",
      lines == ["PdfPane: could not render page 3: timed out after 120s"],
      repr(lines))
check("and the status bar does not change",
      v.view.err_writes() == ["PdfPane: could not render page 3"],
      repr(v.view.err_writes()))
stop(v)

# ----------------------------------------------------------------------
# several pages, several reasons: each reason names its own pages
# ----------------------------------------------------------------------
v = stub_viewer(StubBackend({3: "too many separations", 4: timeout,
                             5: "too many separations", 6: None}))
lines = failure_lines(run_batch(v, [2, 3, 4, 5]))
check("mixed reasons are each attributed to their pages",
      lines == ["PdfPane: could not render pages 3, 5: too many "
                "separations; page 4: timed out after 120s; page 6"],
      repr(lines))
check("and the status bar lists the pages as it always did",
      v.view.err_writes() == ["PdfPane: could not render pages 3, 4, 5, 6"],
      repr(v.view.err_writes()))
check("every one of them is failed, as before",
      all(p in v.failed for p in (2, 3, 4, 5)))
stop(v)

# ----------------------------------------------------------------------
# no reason known: the line is exactly what it was
# ----------------------------------------------------------------------
for label, backend in (("a plain dict", StubBackend({3: None, 4: None},
                                                    plain=True)),
                       ("a Rendered with no reasons",
                        StubBackend({3: None, 4: None}))):
    v = stub_viewer(backend)
    lines = failure_lines(run_batch(v, [2, 3]))
    check("no reason (%s): the old line" % label,
          lines == ["PdfPane: could not render pages 3, 4"], repr(lines))
    check("no reason (%s): the status bar agrees" % label,
          v.view.err_writes() == ["PdfPane: could not render pages 3, 4"],
          repr(v.view.err_writes()))
    stop(v)

# ----------------------------------------------------------------------
# the tinted path: the script's own "E <page>" line is the reason
# ----------------------------------------------------------------------
# verify.pdf page 69 draws on this path (toPixmap never counts separations),
# so it is no fixture here. What really fails the JS path is a width no
# pixmap can have -- tests/absurd_width.py says what, and where it is safe.
# The viewer never asks for that width (it passes the default bound), so
# this wrapper forwards the viewer's call to the REAL backend with it;
# mutool and the parsing are real.
sys.path.append(os.path.join(REPO, "tests"))       # appended: no shadowing
import absurd_width


class AbsurdTintBackend(StubBackend):
    def __init__(self):
        StubBackend.__init__(self, {})

    def render_tinted(self, pdf, pages, width, ink, paper, page_count=None,
                      password=None, max_pixels=R.MAX_RASTER_PIXELS,
                      readable=False):
        return real.render_tinted(SLIDES, pages, absurd_width.ABSURD_WIDTH,
                                  ink, paper, page_count=4, max_pixels=0,
                                  readable=readable)


sure, why = absurd_width.refusal_guaranteed(real.mode)
if not sure:
    print("tinted path: SKIPPED, %s" % why)
else:
    v = stub_viewer(AbsurdTintBackend(), n=4)
    v.tint = (0xd8dee9, 0x303841)
    lines = failure_lines(run_batch(v, [0]))
    prefix = "PdfPane: could not render page 1: "
    check("tinted: the console carries the script's own error",
          len(lines) == 1 and lines[0].startswith(prefix)
          and absurd_width.MALLOC_REFUSED.search(lines[0][len(prefix):])
          is not None, repr(lines))
    check("tinted: and the status bar does not change",
          v.view.err_writes() == ["PdfPane: could not render page 1"],
          repr(v.view.err_writes()))
    check("tinted: the page is failed, as before", 0 in v.failed)
    stop(v)

# ----------------------------------------------------------------------
# a death survives the cut: said first, however long the line beside it
# ----------------------------------------------------------------------
killed = R.failure_reason(-9, "Syntax Error (1234): Illegal character "
                          + "x" * 300 + "\n")
v = stub_viewer(StubBackend({3: killed}))
lines = failure_lines(run_batch(v, [2]))
check("a killed tool says so first, past a long line",
      len(lines) == 1 and lines[0].startswith(
          "PdfPane: could not render page 3: killed by signal 9 | "
          "Syntax Error") and lines[0].endswith("..."), repr(lines))
stop(v)

# ----------------------------------------------------------------------
# through wsl.exe a kill is only a status, " (exit 9)" -- and it too
# survives the cut, at the end where failure_reason puts it
# ----------------------------------------------------------------------
wsl_killed = R.failure_reason(9, "Syntax Error (1234): Illegal character "
                              + "x" * 300 + "\n", wsl=True,
                              refusals=(1, 2, 3, 99))
v = stub_viewer(StubBackend({3: wsl_killed}))
lines = failure_lines(run_batch(v, [2]))
check("through wsl.exe the kill's status survives the cut",
      len(lines) == 1 and lines[0].startswith(
          "PdfPane: could not render page 3: Syntax Error (1234)")
      and lines[0].endswith("... (exit 9)")
      and len(lines[0]) <= len("PdfPane: could not render page 3: ")
      + V.REASON_CHARS, repr(lines))
stop(v)

# a core dump through wsl.exe is 128 + N: a status of several digits must
# survive the cut just as whole
wsl_dumped = R.failure_reason(139, "Syntax Error (1234): Illegal character "
                              + "x" * 300 + "\n", wsl=True,
                              refusals=(1, 2, 3, 99))
v = stub_viewer(StubBackend({3: wsl_dumped}))
lines = failure_lines(run_batch(v, [2]))
check("through wsl.exe a status of several digits survives the cut",
      len(lines) == 1 and lines[0].endswith("... (exit 139)")
      and len(lines[0]) <= len("PdfPane: could not render page 3: ")
      + V.REASON_CHARS, repr(lines))
stop(v)

# ----------------------------------------------------------------------
# the 6-page cap still holds, and a long reason is bounded
# ----------------------------------------------------------------------
long_reasons = {n: ("reason %d " % n) + "x" * 400 for n in range(1, 9)}
v = stub_viewer(StubBackend(long_reasons))
lines = failure_lines(run_batch(v, list(range(8))))
line = lines[0] if len(lines) == 1 else ""
named = [n for n in range(1, 9) if ("reason %d " % n) in line]
check("eight pages fail: six are named, as before", named == list(range(1, 7)),
      repr(named))
check("each reason is cut to REASON_CHARS",
      all(len(part.split(": ", 1)[1]) <= V.REASON_CHARS
          for part in line[len("PdfPane: could not render "):].split("; ")),
      "%d chars" % len(line))
check("so the line is bounded", 0 < len(line) <= 6 * (V.REASON_CHARS + 12)
      + 40, "%d chars" % len(line))
check("and the status bar is the capped page list it was",
      v.view.err_writes() == ["PdfPane: could not render pages "
                              "1, 2, 3, 4, 5, 6"], repr(v.view.err_writes()))
stop(v)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
