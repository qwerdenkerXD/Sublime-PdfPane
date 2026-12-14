"""Example probe: drive a real search with Sublime and mutool faked.

Only `sublime`, the view and the backend are stubs. Every method exercised
here -- start_search, step_search, _drive_search, _deliver_index,
_deliver_hits, _next_text_job, clear_search -- is the shipped code.

This is the probe that caught "search works exactly once per tab": run it and
watch the second search resolve in one backend call, because the index is
retained on the Viewer rather than inside the SearchSession. Copy it as a
starting point for your own.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 example_probe.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout

N_PAGES = 20
JOBS = []

class Box:
    def __init__(self): self.w_pt, self.h_pt = 600.0, 800.0

class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self): self._status = {}; self.valid = True
    def id(self): return 1
    def is_valid(self): return self.valid
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (1000.0, 800.0)
    # Laid out whole, as Sublime lays a small PDF out by on_ready
    # (laid_out.py; fresh-open landings, step 0). This fake never scrolls.
    def layout_extent(self): return (1000.0, laid_out.height(self))
    def set_viewport_position(self, pos, animate): pass
    def text_point(self, row, col): return row
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt): return (0.0, laid_out.row_top(self, pt, 0.0))
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return sublime._Settings()
    def style(self): return {"background": "#303841"}
    # A buffer of the pages, written as the load writes it (make()).
    _text = ""
    def size(self): return len(self._text)
    def substr(self, region): return self._text[region.begin():region.end()]
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]

class FakeBackend:
    name = "mupdf"; supports_stext = True; supports_invert = True
    speed_factor = 1.0
    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        JOBS.append((form, list(pages)))
        if form == "json":
            out = []
            for p in pages:
                # every page has "beta"; page 1 also has "alpha"
                text = "alpha beta" if p == 1 else "beta gamma"
                out.append('{"blocks":[{"type":"text","bbox":{"x":0,"y":0,"w":10,"h":10},'
                           '"lines":[{"bbox":{"x":0,"y":0,"w":10,"h":10},"text":"%s"}]}]}' % text)
            return '{"pages":[%s]}' % ",".join(out)
        chunks = []
        for p in pages:
            text = "alpha beta" if p == 1 else "beta gamma"
            chars = "".join(
                '<char quad="%d 0 %d 0 %d 12 %d 12" c="%s"/>'
                % (i * 6, i * 6 + 6, i * 6, i * 6 + 6,
                   {'"': "&quot;", "&": "&amp;", "<": "&lt;"}.get(c, c))
                for i, c in enumerate(text))
            chunks.append('<page id="page%d" width="600" height="800"><block>'
                          '<line>%s</line></block></page>' % (p, chars))
        return "<document>%s</document>" % "".join(chunks)

def make():
    v = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
    v.layout = Layout([Box() for _ in range(N_PAGES)], chrome=24.0)
    v.width = 600
    v.write_buffer()                    # as the load does
    return v

def settle(v, rounds=40):
    for _ in range(rounds):
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        import time; time.sleep(0.01)
        sublime.drain()

def report(tag, v):
    print("%-22s jobs=%-3d state=%-9s indexed=%-4d cand=%-14s cursor=%s pending=%s"
          % (tag, len(JOBS), v.index_state,
             len(v.search.indexed) if v.search else -1,
             sorted(v.search.candidates)[:4] if v.search else None,
             v.search.cursor if v.search else None, v._pending_step))
    print("%-22s status: %s" % ("", v.view._status.get("pdfpane_find")))

v = make()
del JOBS[:]
v.start_search("alpha"); settle(v); report("search 1 'alpha'", v)
n1 = len(JOBS)
v.start_search("beta");  settle(v); report("search 2 'beta'", v)
print("   backend calls for search 2:", len(JOBS) - n1)
v.step_search(1); settle(v); report("find-next", v)
v.clear_search(); print("cleared; probes kept:", len(v.index_probes))
v.start_search("gamma"); settle(v); report("search 3 after clear", v)
ok = (v.search and v.search.cursor is not None and v._pending_step is None)
print("\nRESULT:", "PASS - searches after the first resolve" if ok else "FAIL - still parked")
