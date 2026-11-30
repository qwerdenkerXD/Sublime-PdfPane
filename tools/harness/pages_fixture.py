"""The harness's page fixture, shared by trusted_probe and sheet_probe: a
Viewer of n pages over the harness's one fake of the buffer's phantoms
(buffer_view.BufferView), with a few resident rasters, and the search
session as page_bands and the deliveries read it.

Not a probe: it runs nothing on import.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import API, BufferView
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout


class Box:
    def __init__(self, h_pt=842.0):
        self.w_pt, self.h_pt = 595.0, h_pt


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False
    speed_factor = 1.0


def raster(tag, page):
    """A page's raster: distinct per page and per tag."""
    return "data:image/png;base64," + tag * 40 + "%05d" % page


def make(n, view=None, resident=12, cls=None, write=True):
    """A Viewer of n pages on a fresh buffer -- or, given `view`, on that
    view (a clone's heir, a twin: no write, the buffer is ours already)."""
    if view is None:
        view = BufferView()
    else:
        write = False
    v = (cls or V.Viewer)(view, "/tmp/x.pdf", FakeBackend())
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.tab_place.visible = (0, 3)
    v._ranges = [v.tab_place.visible]
    # poll() and the deliveries run for their phantom half only.
    v._complete_on_disk = lambda: False
    v.sync_wanted = v.update_status = lambda: None
    for page in range(min(n, resident)):
        v.cache[page] = raster("A", page)
    if write:
        v.write_buffer()
    v.apply_phantoms()
    return v


def change(v, page, tag="B"):
    """A raster delivered for `page`: its memo dropped, as deliver() does."""
    v.cache[page] = raster(tag, page)
    v._html.pop(page, None)


class Calls:
    """The API calls from here on: each count's delta, and the id count of
    every query."""

    def __init__(self):
        self.api = dict(API)
        self.queries = len(sublime.QUERIES)

    def __call__(self):
        delta = {k: API[k] - self.api[k] for k in API}
        delta["queries"] = sublime.QUERIES[self.queries:]
        return delta


class Session:
    """The search session as page_bands and the deliveries read it."""

    def __init__(self):
        self.cursor = None
        self.candidates, self.resolved, self.failed = set(), set(), set()
        self.recorded = {}
        # The count's half (the find line's count): none in this fake, so
        # a delivery's _queue_count finds nothing to count, in front or not.
        self.counted = {}

    def record_page(self, page, hits):
        self.recorded[page] = hits
        self.resolved.add(page)

    def mark_failed(self, page):
        self.failed.add(page)

    def tally(self, unreadable=(), index_open=True):
        from PdfPane.core import pdftext
        return pdftext.Tally(0, None, None, False, False)

    def count_batch(self, cost, budget, max_pages, busy=()):
        return []


def hits_on(page, count, top=40.0, step=1.4):
    """`count` hits down a page: one rect each, in stext points."""
    return [[(50.0, top + k * step, 120.0, top + k * step + 1.0)]
            for k in range(count)]


def memo_stale(v):
    """Pages whose memo differs from a fresh build (attack-paths')."""
    saved = dict(v._html)
    stale = []
    for page, html in saved.items():
        v._html.pop(page, None)
        if v.html(page) != html:
            stale.append(page)
        v._html[page] = html
    return stale
