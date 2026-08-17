"""The viewer itself: a read-only buffer of one line per page, each line
carrying a block phantom that holds the rasterised page.

Why this shape rather than an html sheet: a phantom can be replaced
individually without disturbing the viewport (measured drift: 0.0 layout
units), so pages stream in under the user's scroll and a recompiled PDF
refreshes in place. An html sheet would have to be rebuilt wholesale.

Two measured facts on ST 4200 drive the design:

  * Phantom images load from data: URLs only -- file:// and res:// are
    silently ignored -- so page images are inlined as base64 and only a
    window of pages can be resident at a time.
  * A declared width *and* height reserves the box even for an image that
    never decodes, so non-resident pages hold their exact height with a 1x1
    placeholder. Total document height is therefore constant, and neither the
    scrollbar nor the scroll position moves as pages come and go.

Everything that can be computed without Sublime lives in layout.py, and
everything that shells out lives in renderer.py. What is left here is the
plumbing between a view and a document: the buffer, the phantoms, the render
scheduler, and the lifecycle of both.

Threading. Three threads touch a Viewer:

  * the UI thread, which owns every mutation of the view and of the caches;
  * Sublime's async thread, which runs poll();
  * one long-lived render worker per viewer.

The worker never calls into the Sublime API except sublime.set_timeout(), and
it never reads the Layout. It works from a snapshot -- the wanted page list --
that sync_wanted() recomputes from the live viewport on every poll and after
every navigation, so when the worker finishes a batch it picks up the page set
the user wants *now*. That is the whole reason this is a Condition and not a
queue.Queue (FIFO) or a PriorityQueue (priority fixed at insert): neither can
reprioritise when the user jumps from page 3 to page 500 while a batch is in
flight.
"""

import os
import threading
import time

import sublime

from . import overlay
from . import pdftext
from .layout import Layout
from .renderer import (DamagedDocument, RendererError, detect_backend,
                       encode_png, parse_color, solid_png, translucent_png)

SETTINGS_FILE = "PdfPane.sublime-settings"

# Pages per index chunk. Small enough that the first pages become searchable
# while the rest are still being read, large enough that the ~130 ms of
# subprocess spawn is amortised.
INDEX_CHUNK = 64

# Pages per XML request. The measurement that sets this: one page costs
# 0.117 s and three cost 0.119 s, so spawn dominates and asking for a run of
# candidates together is nearly free. A query measured on the pstricks manual
# proposed 204 pages of which 183 had no real hits, 45 of them consecutive --
# one request each would be five seconds of silence on a single keypress.
XML_BATCH = 8

# Every hit, and the one under the cursor. Alpha is what makes these usable:
# an opaque band would hide the word it marks.
BAND_ALL = translucent_png((255, 224, 0, 90))
BAND_CURRENT = translucent_png((255, 140, 0, 140))

# A link hotspot is a click target, not decoration: fully transparent, so a
# document does not gain a rectangle over every cross-reference.
BAND_LINK = translucent_png((0, 0, 0, 0))

VIEWERS = {}                    # view id -> Viewer
_ticking = False

# Discovery costs several subprocesses and, on macOS, a login shell -- several
# seconds in the bad case. It runs once, off the UI thread, and callers wait
# on the result instead of doing it themselves.
_backend = None
_backend_error = None
_discovery_started = False
_discovery_key = None
_discovery_waiters = []
_discovery_lock = threading.Lock()
_tick_lock = threading.Lock()


def settings():
    return sublime.load_settings(SETTINGS_FILE)


def backend():
    """The discovered Backend, or None if discovery has not finished (or
    found nothing -- backend_error() says which)."""
    return _backend


def backend_error():
    return _backend_error


def _tool_overrides():
    """Explicit tool paths from the settings file.

    Only one Poppler key is exposed (`pdftoppm_path`), because someone with
    one Poppler binary has the other two beside it; deriving the siblings
    beats asking for three paths that must agree.
    """
    s = settings()
    overrides = {}
    mutool = (s.get("mutool_path") or "").strip()
    if mutool:
        overrides["mutool"] = mutool
    pdftoppm = (s.get("pdftoppm_path") or "").strip()
    if pdftoppm:
        overrides["pdftoppm"] = pdftoppm
        directory = os.path.dirname(pdftoppm)
        suffix = ".exe" if pdftoppm.lower().endswith(".exe") else ""
        for name in ("pdfinfo", "pdftotext"):
            sibling = os.path.join(directory, name + suffix)
            if os.path.isfile(sibling):
                overrides[name] = sibling
    return overrides


def discover_backend(force=False):
    """Start backend discovery on a worker thread. Idempotent.

    `force` re-runs it, but only if the settings that feed it actually
    changed: Sublime fires the settings callback on every save of the file,
    and discovery is several subprocesses.
    """
    global _discovery_started, _discovery_key
    key = (settings().get("backend", "auto"),
           tuple(sorted(_tool_overrides().items())))
    with _discovery_lock:
        if _discovery_started and (not force or key == _discovery_key):
            return
        _discovery_started = True
        _discovery_key = key
    threading.Thread(target=_discover, daemon=True).start()


def _discover():
    preference = settings().get("backend", "auto")
    overrides = _tool_overrides()
    found, error = None, None
    try:
        found = detect_backend(preference, overrides)
    except RendererError as e:
        error = str(e)
    except Exception as e:                  # a broken PATH, a dead wsl.exe
        error = "%s: %s" % (type(e).__name__, e)
    sublime.set_timeout(lambda: _discovered(found, error), 0)


def _int_setting(key, default):
    """A settings file is hand-edited text; a bad value must not be fatal.

    `int(None)` raising inside the heartbeat would leave _ticking True with
    nothing scheduled, which stops polling permanently rather than noisily.
    """
    try:
        value = settings().get(key, default)
        return default if value is None else int(value)
    except (TypeError, ValueError):
        print("PdfPane: ignoring bad %r setting %r" % (key, value))
        return default


def _discovered(found, error):
    global _backend, _backend_error
    # Publishing the answer and draining the waiters has to be one atomic
    # step. Assigning outside the lock leaves a window where with_backend()
    # has already read "no answer yet" but has not yet appended itself: its
    # callback then lands in a list nobody drains again, and because
    # discovery is flagged as started nothing re-runs it. The tab just never
    # opens, with no status line and no console output. The window is widest
    # during startup, i.e. exactly when the first PDF of a session is opened.
    with _discovery_lock:
        _backend, _backend_error = found, error
        waiters = list(_discovery_waiters)
        del _discovery_waiters[:]
    for callback in waiters:
        try:
            callback()
        except Exception as e:
            print("PdfPane: deferred command failed:", e)


def with_backend(callback):
    """Run `callback()` on the UI thread once discovery has an answer.

    Commands use this instead of touching detect_backend themselves, so a
    command invoked in the first second after startup waits rather than
    freezing the UI or reporting a renderer that is merely not found *yet*.
    """
    with _discovery_lock:
        answered = _backend is not None or _backend_error is not None
        if not answered:
            _discovery_waiters.append(callback)
    if answered:
        sublime.set_timeout(callback, 0)
        return
    sublime.status_message("PdfPane: looking for a PDF renderer...")
    discover_backend()


def report_no_backend():
    """Non-destructive failure: status bar, console, and a way out."""
    sublime.status_message(
        "PdfPane: no PDF renderer found -- see the console (ctrl+`)")
    print("PdfPane: no PDF renderer found.\n" + (_backend_error or "") +
          "\n\nTo stop PdfPane taking over .pdf tabs, run "
          "'PdfPane: Disable auto-open' from the command palette.")


def for_view(view):
    return VIEWERS.get(view.id()) if view else None


# --------------------------------------------------------------- heartbeat

def ensure_ticking():
    global _ticking
    # Locked against _tick's own read: without it, _tick can see an empty
    # VIEWERS, a viewer can be registered here and find _ticking still True,
    # and _tick then clears the flag -- leaving nothing polling at all, so
    # scrolling stops rendering until the tab is refocused.
    with _tick_lock:
        if _ticking:
            return
        _ticking = True
    sublime.set_timeout_async(_tick, 50)


def _tick():
    """Sublime exposes no scroll event, so the viewport has to be polled.

    Runs on Sublime's async thread, which is allowed to read view geometry;
    everything it schedules that mutates a view goes through set_timeout.
    """
    global _ticking
    for viewer in list(VIEWERS.values()):
        try:
            viewer.poll()
        except Exception as e:
            print("PdfPane: poll failed:", e)
    with _tick_lock:
        if not VIEWERS:
            _ticking = False
            return
    sublime.set_timeout_async(_tick, max(20, _int_setting("poll_ms", 120)))


class Viewer:

    def __init__(self, view, path, back):
        self.view = view
        self.path = path
        self.backend = back
        self.layout = None
        self.zoom = 1.0
        self.invert = False
        self.width = 0              # current raster width in px
        self.cache = {}             # 0-based page -> data: URL
        self._html = {}             # 0-based page -> memoised phantom html
        self.failed = set()         # pages the backend could not produce
        self.inflight = set()       # pages the worker is rendering right now
        self.wanted = []            # page snapshot for the worker, best first
        self.cap = 1                # pages per batch, alongside self.wanted
        self.visible = (0, -1)
        self.generation = 0         # bumped to invalidate in-flight renders
        self.anchor = None          # (page, fraction) to restore after reflow
        self.mtime = 0.0
        self.warning = ""
        self.last_extent = None
        self.last_layout = None
        self.last_stat = 0.0
        self.last_refit = 0.0
        self.ps = sublime.PhantomSet(view, "pdfpane")
        self.placeholder = solid_png((48, 56, 65))
        self.tint = None            # (ink, paper) for scheme-matched dark mode
        self.cond = threading.Condition()
        self._wake = False
        self._stopped = False
        self.worker = None

        # -- search ---------------------------------------------------------
        # Everything here is owned by the UI thread except the queues below,
        # which are guarded by text_cond. poll() runs on Sublime's async
        # thread and never reads any of it: the search's status line is
        # written straight to the view from the UI thread under its own key,
        # so there is nothing for the async side to want. Lock order, where
        # both are held: text_cond first, self.cond second, never the
        # reverse.
        self.search = None          # pdftext.SearchSession, or None
        self.search_gen = 0         # stamps text requests; bumped per query
        self.doc_gen = 0            # bumped by reload/close
        self.index_state = "absent"  # absent | building | complete | failed
        self.index_next = 0         # next page to feed to the index
        # The index belongs to the document, not to a query. Keeping it only
        # inside the SearchSession meant a second search started from
        # nothing and parked forever waiting for an index that was already
        # complete and had just been thrown away.
        self.index_probes = {}      # page -> (haystack, ...)
        self.has_text = False       # did the index find any text at all?
        self.text_rects = {}        # page -> (page_width_pt, [[rect, ...]])
        self._pad = 0               # centring pad, one value per layout
        self._pending_step = None   # direction awaited by find-next
        self.text_cond = threading.Condition()
        self.text_worker = None
        self._text_stopped = False
        self._text_wake = False
        self._index_want = None     # (lo, hi) chunk the worker should read
        self._links_want = False    # one whole-document link pass
        self._xml_urgent = []       # interactive requests, drained first
        self._xml_want = []         # background requests for visible pages
        self._xml_inflight = set()
        # The query the worker should use, published with search_gen under
        # text_cond as one unit. Reading it off self.search would be two
        # separate loads of an attribute the UI thread rebinds, which can
        # pair a new stamp with an old query -- or raise, if clear_search
        # lands between the truth test and the attribute access.
        self._text_query = ""
        # Link rectangles: one pass for the whole document, kept for the
        # life of the tab. Started at load rather than on first search --
        # every other text job is search-driven, and a reader who clicks a
        # cross-reference without searching first must not get nothing.
        self.links_by_page = {}
        self.links_state = "absent"

    # -- loading -----------------------------------------------------------

    def start(self, on_ready=None, on_error=None):
        """Read page geometry off the UI thread, then lay the document out.

        geometry() is one subprocess, but it is 20 ms on a local file and
        upwards of 350 ms for a PDF on /mnt/c, and this runs while the user is
        looking at the tab appear.
        """
        self.view.set_status(
            "pdfpane", "PdfPane: loading %s..." % os.path.basename(self.path))
        gen = self.generation

        def work():
            boxes, warning, error = None, "", None
            try:
                boxes = self.backend.geometry(self.path)
            except DamagedDocument as e:
                # A repaired document is still readable; refusing to show it
                # helps nobody. Say so in the status bar and carry on.
                if e.boxes and e.recoverable:
                    boxes, warning = e.boxes, str(e)
                else:
                    error = str(e)
            except Exception as e:
                error = str(e)
            sublime.set_timeout(
                lambda: self._loaded(gen, boxes, warning, error,
                                     on_ready, on_error), 0)

        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, gen, boxes, warning, error, on_ready, on_error):
        if gen != self.generation or not self.view.is_valid():
            return
        if error:
            self.view.set_status("pdfpane", "PdfPane: %s" % error)
            print("PdfPane: %s: %s" % (self.path, error))
            if on_error:
                on_error(error)
            return

        self.warning = warning
        if warning:
            print("PdfPane: %s" % warning)
        self.layout = Layout(boxes)
        # Clamped like set_zoom does: a corrupted or hand-edited session value
        # of 0 would collapse target_width() to its 120 px floor with no way
        # back except the fit command.
        self.zoom = max(0.1, min(
            float(self.view.settings().get("pdf_pane_zoom") or 1.0), 8.0))
        self.invert = self._initial_invert()
        self.stat()
        self.refresh_placeholder()
        self.apply_width()
        self.write_buffer()
        self.apply_phantoms()
        self._ensure_worker()
        self.sync_wanted()
        # Links are read now, not on the first search: a reader who clicks a
        # cross-reference without searching first must not get nothing.
        self.start_links()
        self.update_status()
        ensure_ticking()
        if on_ready:
            on_ready()

    def _initial_invert(self):
        """Inversion is per-tab, but seeded from the setting.

        A tab restored after a restart keeps whatever the user last chose;
        otherwise the setting decides, and it ships as "off". Remapping a
        page changes how someone else's document looks, which is a thing to
        offer rather than to assume -- "auto" is there for anyone who wants
        it to follow the colour scheme.
        """
        stored = self.view.settings().get("pdf_pane_invert")
        if stored is not None:
            return bool(stored) and self.backend.supports_invert
        if not self.backend.supports_invert:
            return False
        mode = settings().get("invert", "off")
        if mode == "on":
            return True
        if mode != "auto":
            return False
        style = self.view.style() if hasattr(self.view, "style") else {}
        r, g, b = parse_color(style.get("background"))
        return (r + g + b) / 3.0 < 110

    def stat(self):
        try:
            self.mtime = os.path.getmtime(self.path)
        except OSError:
            self.mtime = 0.0

    def close(self):
        VIEWERS.pop(self.view.id(), None)
        self.generation += 1
        self.doc_gen += 1
        # Two sequential blocks, never nested. The text delivery runs on the
        # UI thread and goes text_cond -> self.cond (it repaints, which
        # evicts); nesting the other way round here would be the other half
        # of an ABBA deadlock, and close() is reachable from both the UI
        # thread and the async one.
        with self.cond:
            self._stopped = True
            self.cond.notify_all()
        with self.text_cond:
            self._text_stopped = True
            self.text_cond.notify_all()
        try:
            self.ps.update([])
        except Exception:
            pass                    # the view is already gone; nothing to clear

    # -- geometry ----------------------------------------------------------

    def n_pages(self):
        return self.layout.n_pages() if self.layout else 0

    def target_width(self):
        vw = self.view.viewport_extent()[0]
        margin = settings().get("horizontal_margin", 28)
        limit = settings().get("max_raster_width", 4000)
        return int(max(120, min((vw - margin) * self.zoom, limit)))

    def apply_width(self):
        self.width = self.target_width()
        self.layout.set_width(self.width)
        # The declared width/height in each phantom is derived from this, so
        # the memo is stale by definition once the width moves.
        self._html.clear()

    def current_page(self):
        """0-based index of the topmost page in the viewport."""
        return self.visible[0]

    def write_buffer(self):
        """One line per page. The page number is a fallback rather than a
        label: it is what the user sees if a page fails to rasterise."""
        n = self.n_pages()
        digits = len(str(n))
        lines = ["%*d / %d" % (digits, i + 1, n) for i in range(n)]
        self.view.set_read_only(False)
        self.view.run_command("pdf_pane_replace", {"text": "\n".join(lines)})
        self.view.set_read_only(True)

    # -- phantoms ----------------------------------------------------------

    def refresh_placeholder(self):
        """Rebuild the 1x1 stretched placeholder.

        Inversion is an exact per-channel inversion in the renderer, so a
        white page comes back black; a theme-coloured placeholder would then
        flash a light rectangle into a black document every time a page is
        evicted. Hence: rebuilt on every toggle, not set once at load.
        """
        style = self.view.style() if hasattr(self.view, "style") else {}
        background = parse_color(style.get("background"))
        self.tint = self._tint_colours(style)
        if self.tint is not None:
            # Scheme-matched dark mode: paper becomes the editor background,
            # so that is what a page not yet resident must show. A black
            # placeholder here would flash a hole in the document.
            rgb = background
        elif self.invert:
            rgb = (0, 0, 0)
        else:
            rgb = background
        self.placeholder = solid_png(rgb)
        self._html.clear()          # placeholders are baked into the html

    def _tint_colours(self, style):
        """(ink, paper) for the scheme-matched dark mode, or None.

        None means the plain per-channel inversion -- which is what
        "invert_style": "simple" selects, and it costs nothing extra because
        the tinted path is simply never taken.
        """
        if not self.invert or not self.backend.supports_tint:
            return None
        if settings().get("invert_style", "scheme") != "scheme":
            return None
        ink = parse_color(style.get("foreground"), (216, 222, 233))
        paper = parse_color(style.get("background"), (48, 56, 65))
        return ((ink[0] << 16) | (ink[1] << 8) | ink[2],
                (paper[0] << 16) | (paper[1] << 8) | paper[2])

    def html(self, i):
        """Per-page minihtml, memoised.

        Rebuilding this for every page on every delivery means copying the
        whole resident base64 cache each time -- measured at 168 ms of blocked
        UI thread with a 64 MB budget filled, several times a second while
        scrolling, and it worsens the longer the tab is open. Memoised, the
        same rebuild is ~0.02 ms, and PhantomSet.update() gets to reuse the
        interned hashes of the unchanged strings when it diffs.

        Every writer of self.cache must drop the matching entry here.
        """
        cached = self._html.get(i)
        if cached is not None:
            return cached
        w, h = self.layout.page_size(i)
        src = self.cache.get(i, self.placeholder)
        # overlay.py owns the markup, so the construct that took three
        # measured-but-wrong attempts to get right lives in one tested place.
        # The page is wrapped in a <div> whether or not it carries bands:
        # section 11 of the self-check measured <div><img></div> at the same
        # width and height as the bare <img> this used to emit, so the shape
        # never changes underneath layout.py's offsets.
        bands, hrefs = self.page_bands(i, w, h)
        built = overlay.page_body(
            src, w, h, bands=bands, pad_left=self._pad,
            href_of=(lambda k, band: hrefs[k]) if any(hrefs) else None)
        self._html[i] = built
        return built

    def centre_pad(self, page_width_px):
        """Left padding that centres a narrow page, or 0.

        text-align:center is a measured no-op here -- LAYOUT_BLOCK
        shrink-wraps to the image -- so the page is moved with the same
        padding-left that positions a highlight band.
        """
        if not settings().get("centre_pages", True):
            return 0
        if not self.view.is_valid():
            return 0
        # A little room for the scrollbar, or centring can be what raises it.
        return overlay.centre_pad(page_width_px,
                                  self.view.viewport_extent()[0], margin=24)

    def apply_phantoms(self):
        view = self.view
        # The pad is a property of the layout and the window, not of a page,
        # but html() is memoised per page -- so computing it per page let one
        # document hold pages built with two different pads, visibly ragged
        # after a resize that did not change the raster width. Settled once
        # here, and a change drops every memo.
        pad = self.centre_pad(self.layout.page_size(0)[0]) if self.n_pages() \
            else 0
        if pad != self._pad:
            self._pad = pad
            self._html.clear()
        phantoms = []
        for i in range(self.n_pages()):
            pt = view.text_point(i, 0)
            # on_navigate is passed on every rebuild. A bound method compares
            # and hashes equal to itself, so PhantomSet's diff still sees an
            # unchanged phantom and does not redraw a page that has not
            # changed.
            phantoms.append(sublime.Phantom(sublime.Region(pt, pt),
                                            self.html(i), sublime.LAYOUT_BLOCK,
                                            self._navigate))
        self.ps.update(phantoms)

    # -- the scheduler -----------------------------------------------------

    def prefetch(self):
        """Pages to keep ready on each side of the visible range.

        Scaled by the backend's measured cost per page: the 2-page window that
        costs ~80 ms on MuPDF costs nearly half a second on Poppler, and a
        user scrolling fast would spend all of it on pages already passed.
        """
        wanted = int(settings().get("prefetch_pages", 2) or 0)
        if wanted <= 0:
            return 0
        return max(1, int(round(wanted / self.backend.speed_factor)))

    def batch_cap(self):
        """Pages per render call. Batching is most of the speed -- 134 ms for
        the first page against 42 ms for each further one -- but an over-long
        batch is time the scheduler cannot reprioritise."""
        return max(1, int(round(8 / self.backend.speed_factor)))

    def sync_wanted(self):
        """Recompute the wanted page set from the live viewport and wake the
        worker. Cheap (two bisects), so poll() can afford it every 120 ms.

        This is where reprioritisation happens: the worker takes whatever this
        last wrote, so a jump to page 500 is honoured as soon as the batch in
        flight finishes rather than after the whole backlog drains.
        """
        if not self.layout or not self.view.is_valid():
            return
        y = self.view.viewport_position()[1]
        h = self.view.viewport_extent()[1]
        first, last = self.layout.visible_range(y, h)
        self.visible = (first, last)
        window = self.layout.window(first, last, self.prefetch())

        def priority(page):
            if first <= page <= last:
                return (0, page - first)
            # Below the viewport before above it: scrolling forward is the
            # common case, and a page just passed is the least urgent.
            if page > last:
                return (1, page - last)
            return (2, first - page)

        order = sorted(window, key=priority)
        cap = self.batch_cap()
        with self.cond:
            self.wanted = order
            self.cap = cap          # read here so the worker never touches
            self._wake = True       # the settings API
            self.cond.notify()

    def _ensure_worker(self):
        if self.worker is None:
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()

    def _next_batch(self):
        """Called with self.cond held. The pages to render next, or []."""
        missing = [p for p in self.wanted
                   if p not in self.cache and p not in self.failed
                   and p not in self.inflight]
        batch = sorted(missing[:self.cap])
        self.inflight.update(batch)
        return batch

    def _run(self):
        while True:
            with self.cond:
                while not self._wake and not self._stopped:
                    self.cond.wait()
                if self._stopped:
                    return
                self._wake = False
                batch = self._next_batch()
                gen, width, invert = self.generation, self.width, self.invert
                tint = self.tint
            if not batch:
                continue

            data, error = {}, None
            try:
                if tint is not None:
                    rendered = self.backend.render_tinted(
                        self.path, [p + 1 for p in batch], width,
                        tint[0], tint[1], page_count=self.n_pages())
                else:
                    rendered = self.backend.render(
                        self.path, [p + 1 for p in batch], width,
                        invert=invert, page_count=self.n_pages())
                for page, png in rendered.items():
                    data[page - 1] = encode_png(png)
            except Exception as e:
                error = str(e)
            # Every one of these is bound as a default argument, gen/width/
            # invert included. They are locals of this loop, so a closure over
            # them would read whatever the *next* iteration had already
            # reassigned by the time the UI thread ran the callback -- which
            # is precisely the staleness check in deliver(), and it would pass
            # a render made at the old width or the old inversion as current.
            sublime.set_timeout(
                lambda g=gen, w=width, iv=invert, t=tint, b=batch, d=data,
                e=error: self.deliver(g, w, iv, t, b, d, e), 0)
            # Re-check immediately: the batch is out of the picture as far as
            # _next_batch is concerned (it is in `inflight`), so the worker can
            # start the next one without waiting for the delivery to land.
            with self.cond:
                self._wake = True

    def deliver(self, gen, width, invert, tint, batch, data, error):
        # Under the lock so that the worker, which reads these three
        # collections while deciding what to render next, never sees a batch
        # half-retired.
        with self.cond:
            self.inflight.difference_update(batch)
            # tint is part of the identity of a raster, exactly as width and
            # invert are: a page rendered for the previous colour scheme is
            # as wrong as one rendered at the previous width.
            stale = (gen != self.generation or width != self.width
                     or invert != self.invert or tint != self.tint)
            if not stale:
                self.cache.update(data)
                for page in data:
                    self._html.pop(page, None)
                # Do not retry a page that failed: the same call would fail
                # the same way every 120 ms forever. An encrypted document or
                # a page mutool cannot draw lands here.
                self.failed.update(p for p in batch if p not in data)
        if stale or not self.view.is_valid():
            return

        if error:
            self.view.set_status("pdfpane_err", "PdfPane: %s" % error)
            print("PdfPane: render failed for pages %s: %s"
                  % ([p + 1 for p in batch], error))
        else:
            self.view.erase_status("pdfpane_err")

        self.evict()
        self.apply_phantoms()
        self.update_status()
        self.sync_wanted()              # the viewport may have moved meanwhile
        # On the UI thread, which is the only place the session may be read.
        self.sync_text()

    def evict(self):
        # `or 64` would be wrong here: 0 is a legitimate value meaning "keep
        # only what is visible", and falsiness cannot tell it from unset.
        budget = max(0, _int_setting("cache_budget_mb", 64)) * 1024 * 1024
        first, last = self.visible
        # Snapshot under the lock: the worker and _drop_rasters both mutate
        # self.cache, and a clear() landing mid-iteration would raise
        # "dictionary changed size during iteration" straight out of a
        # set_timeout callback, losing the delivery -- with the pages already
        # retired from `inflight`, so they would simply never appear.
        with self.cond:
            resident = dict((p, len(url)) for p, url in self.cache.items())
        dropped = self.layout.evict(resident, first, last, budget)
        with self.cond:
            for page in dropped:
                self.cache.pop(page, None)
                self._html.pop(page, None)

    def _drop_rasters(self):
        """Forget every raster. Bumping the generation first is what makes the
        results already in flight land on the floor instead of on the page.

        `wanted` goes with them. It is a snapshot taken for the old layout, and
        the worker is free to wake between here and the sync_wanted() that
        follows: measured, that window is wide enough for a whole batch of the
        pre-zoom page set to be rendered *with the new settings*, so it is not
        even stale enough to be rejected on delivery -- it just puts the user's
        first post-zoom render several hundred pages away from the viewport.
        """
        self.generation += 1
        with self.cond:
            self.cache.clear()
            self._html.clear()
            self.failed.clear()
            del self.wanted[:]

    # -- search ------------------------------------------------------------

    def _ensure_text_worker(self):
        # is_alive() as well as None: a thread that died takes its queue with
        # it, and `is None` would never notice, leaving every later search
        # waiting forever with no status line.
        if self.text_worker is None or not self.text_worker.is_alive():
            self._text_stopped = False
            self.text_worker = threading.Thread(target=self._run_text,
                                                daemon=True)
            self.text_worker.start()

    def _next_text_job(self):
        """Called with text_cond held. Interactive first, then the index.

        The order is the point. An interactive find-next must not queue
        behind a background chunk, and the index must not queue behind the
        prefetch of pages the reader can already see.
        """
        if self._xml_urgent:
            pages = self._xml_urgent[:XML_BATCH]
            del self._xml_urgent[:len(pages)]
            self._xml_inflight.update(pages)
            return ("xml", pages)
        if self._links_want:
            self._links_want = False
            return ("links",)
        if self._index_want is not None:
            lo, hi = self._index_want
            self._index_want = None
            return ("index", lo, hi)
        if self._xml_want:
            pages = self._xml_want[:XML_BATCH]
            del self._xml_want[:len(pages)]
            self._xml_inflight.update(pages)
            return ("xml", pages)
        return None

    def _run_text(self):
        """The text thread. Never touches self.cond, never touches the view.

        Everything inside the loop is wrapped, because none of the failure
        modes announce themselves: stext() returns "" rather than raising on
        a timeout or an emptied page range, and parse_json("") raises
        JSONDecodeError. An unguarded exception here kills the thread, and a
        dead thread means search stops working for the life of the tab.
        """
        while True:
            with self.text_cond:
                while not self._text_wake and not self._text_stopped:
                    self.text_cond.wait()
                if self._text_stopped:
                    return
                self._text_wake = False
                job = self._next_text_job()
                doc_gen, search_gen = self.doc_gen, self.search_gen
                query = self._text_query
            if not job:
                continue

            payload, error = None, None
            try:
                if job[0] == "index":
                    payload = self._read_index(job[1], job[2])
                elif job[0] == "links":
                    payload = self.backend.links(self.path)
                else:
                    payload = self._read_hits(job[1], query)
            except Exception as e:
                error = str(e) or e.__class__.__name__

            sublime.set_timeout(
                lambda g=doc_gen, s=search_gen, j=job, p=payload, e=error:
                    self.deliver_text(g, s, j, p, e), 0)
            with self.text_cond:
                self._text_wake = True

    def _read_index(self, lo, hi):
        """One chunk of the cheap index. Parsed here, off the UI thread."""
        raw = self.backend.stext(self.path, list(range(lo + 1, hi + 2)),
                                 "json", page_count=self.n_pages())
        if not raw:
            raise RendererError("no structured text for pages %d-%d"
                                % (lo + 1, hi + 1))
        return pdftext.parse_json(raw)

    def _read_hits(self, pages, query):
        """Exact hits and rects for `pages`, in stext units.

        Matching and rect building happen here rather than on delivery: a
        page of dense text is thousands of character quads, and the UI thread
        already loses 7 ms per tick to rebuilding phantoms.
        """
        raw = self.backend.stext(self.path, [p + 1 for p in pages], "xml",
                                 page_count=self.n_pages())
        if not raw:
            raise RendererError("no structured text for pages %s"
                                % [p + 1 for p in pages])
        parsed = pdftext.parse_xml(raw)
        numbers = pdftext.page_numbers(raw)
        out = {}
        for number, page in zip(numbers, parsed):
            index = number - 1
            hits = pdftext.search_page(page, query, index)
            out[index] = (page.width, hits,
                          [pdftext.hit_rects(page, hit) for hit in hits])
        return out

    def deliver_text(self, doc_gen, search_gen, job, payload, error):
        """UI thread. Everything that touches the session happens here."""
        if doc_gen != self.doc_gen or not self.view.is_valid():
            # Whatever was in flight describes a document that is gone. The
            # link pass has to be re-armed or start_links() would decline
            # forever, having already moved off "absent".
            if job[0] == "links":
                self.links_state = "absent"
            return

        # Links carry no query, so the search stamp must not gate them.
        # Gating them meant that starting *or clearing* a search during the
        # pass -- measured at 425 ms for a 338-page document on /mnt/c --
        # threw the links away, left links_state at "reading" so nothing
        # retried, and silently cost the tab every hotspot until a reload.
        if job[0] == "links":
            self._deliver_links(payload, error)
            return

        # A query the user has moved on from must not record its hits into
        # the session that replaced it: doc_gen does not change when a new
        # search starts, so it cannot catch this on its own.
        if search_gen != self.search_gen:
            if job[0] == "xml":
                with self.text_cond:
                    self._xml_inflight.difference_update(job[1])
            return

        if job[0] == "index":
            self._deliver_index(job[1], job[2], payload, error)
        else:
            self._deliver_hits(job[1], payload, error)

    def _deliver_index(self, lo, hi, pages, error):
        if error or pages is None:
            # "failed", not "absent". Absent means "rebuild on the next
            # search", and a chunk that fails will fail the same way, so
            # that pair would queue a chunk, fail, re-queue and spin.
            self.index_state = "failed"
            self._set_search_status("PdfPane: could not index the text (%s)"
                                    % (error or "no data"))
            self._abandon_step()
            return
        # parse_json has no page numbers in it, so a short chunk would shift
        # every later page's probes by one and quietly point the search at
        # the wrong pages. mutool is already known to abort a batch mid-way:
        # the raster path falls back to per-page rendering for exactly this.
        if len(pages) != hi - lo + 1:
            self.index_state = "failed"
            self._set_search_status(
                "PdfPane: text index came back short for pages %d-%d"
                % (lo + 1, hi + 1))
            self._abandon_step()
            return
        # Retained on the viewer, so a later query -- or a search started
        # after this one was cleared -- can derive its candidates without
        # reading the document again.
        chunk = {}
        for offset, page in enumerate(pages):
            probes = pdftext.probes_of(page)
            chunk[lo + offset] = probes
            if probes:
                self.has_text = True
        self.index_probes.update(chunk)
        if self.search is not None:
            self.search.absorb(chunk)
        self.index_next = hi + 1
        if self.index_next >= self.n_pages():
            self.index_state = "complete"
        else:
            self._queue_index_chunk()
        self._resume_step()

    def _deliver_hits(self, pages, payload, error):
        with self.text_cond:
            self._xml_inflight.difference_update(pages)
        session = self.search
        if session is None:
            return
        if error or payload is None:
            # Requested-but-absent is the same as failed: a page that cannot
            # be read once reads the same way every time, and without this
            # the search waits on it forever.
            for page in pages:
                session.mark_failed(page)
            self._set_search_status("PdfPane: could not read text on page %d"
                                    % (pages[0] + 1))
            self._resume_step()
            return
        touched = []
        for page in pages:
            got = payload.get(page)
            if got is None:
                session.mark_failed(page)
                self.text_rects.pop(page, None)
                continue
            width_pt, hits, rects = got
            session.record_page(page, hits)
            if hits:
                self.text_rects[page] = (width_pt, rects)
            else:
                self.text_rects.pop(page, None)
            touched.append(page)
        if touched:
            self.repaint_pages(touched)
        self._resume_step()

    def start_links(self):
        """Read the document's link rectangles once. Cheap and idempotent."""
        if self.links_state != "absent" or not self.layout:
            return
        self.links_state = "reading"
        self._ensure_text_worker()
        with self.text_cond:
            self._links_want = True
            self._text_wake = True
            self.text_cond.notify()

    def _deliver_links(self, links, error):
        if error or links is None:
            self.links_state = "failed"
            print("PdfPane: could not read links: %s" % (error or "no data"))
            return
        by_page = {}
        for link in links:
            by_page.setdefault(link.page, []).append(link)
        self.links_by_page = by_page
        self.links_state = "ready"
        if by_page:
            self.repaint_pages(set(by_page))

    def _navigate(self, href):
        """A hotspot was clicked. Targets are path segments, never a query
        string: '?' is rewritten to '/' in transit."""
        parts = href.split("/")
        if len(parts) != 3 or parts[0] != "pdfpane:link":
            return
        try:
            page, index = int(parts[1]), int(parts[2])
        except ValueError:
            return
        links = self.links_by_page.get(page) or []
        if not (0 <= index < len(links)):
            return
        link = links[index]
        if link.target is not None:
            self.goto(link.target + 1)
            return
        # target is None for two very different things: a genuine external
        # URI, and a named destination that resolveLink could not place --
        # a dangling \ref, which every draft has. Handing the second to a
        # browser opens a search for "#nameddest=fig:missing", so only
        # schemes that mean something outside the document get shelled out.
        uri = link.uri or ""
        scheme = uri.split(":", 1)[0].lower() if ":" in uri else ""
        if scheme not in ("http", "https", "mailto", "ftp", "ftps"):
            self.view.set_status(
                "pdfpane_err",
                "PdfPane: that cross-reference does not resolve (%s)"
                % (uri[:60] or "no target"))
            return
        import webbrowser
        try:
            webbrowser.open(uri)
        except Exception as e:
            self.view.set_status("pdfpane_err",
                                 "PdfPane: could not open %s (%s)"
                                 % (uri, e))

    def _queue_index_chunk(self):
        lo = self.index_next
        hi = min(self.n_pages() - 1, lo + INDEX_CHUNK - 1)
        if lo > hi:
            self.index_state = "complete"
            return
        with self.text_cond:
            self._index_want = (lo, hi)
            self._text_wake = True
            self.text_cond.notify()

    def start_search(self, query):
        """Begin a new search. Returns a message for the status line."""
        if not self.layout:
            return "PdfPane: nothing loaded"
        if not self.backend.supports_stext:
            return ("PdfPane: the %s backend cannot locate text, so search "
                    "is unavailable" % self.backend.name)
        query = query or ""
        if not pdftext.squash(query):
            self.clear_search()
            return ""
        previous = set(self.text_rects)
        session = pdftext.SearchSession(query, self.n_pages(),
                                        self.current_page())
        # Whatever has been indexed so far belongs to the document, so the
        # new query starts from it rather than from nothing. This is a
        # substring scan over strings already in memory.
        session.absorb(self.index_probes)
        self.text_rects = {}
        self._pending_step = None
        # The stamp, the session and the worker's copy of the query change
        # together: the worker reads search_gen and _text_query in one
        # acquisition, so publishing them separately could pair a new stamp
        # with the previous query and record its hits as if they were this
        # query's.
        with self.text_cond:
            self.search_gen += 1
            self.search = session
            self._text_query = query
            del self._xml_urgent[:]
            del self._xml_want[:]
            self._xml_inflight.clear()
        if previous:
            self.repaint_pages(previous)
        self._ensure_text_worker()
        if self.index_state in ("absent", "failed"):
            self.index_state = "building"
            self.index_next = 0
            self._queue_index_chunk()
        elif self.index_state == "building":
            # A chunk may already be in flight; the queue was cleared above
            # only of XML, so the index carries on from where it was.
            self._queue_index_chunk()
        return self.step_search(1)

    def step_search(self, direction):
        self._ensure_text_worker()
        return self._drive_search(direction)

    def _resume_step(self):
        """Re-enter the walk only if one is actually outstanding.

        Without the guard every background delivery would advance the cursor
        and yank the viewport, so scrolling a document with a live search
        would fight the reader.
        """
        if self._pending_step is not None:
            direction = self._pending_step
            self._pending_step = None
            self._drive_search(direction)

    def _abandon_step(self):
        """Give up on an outstanding walk, without pretending to answer.

        Used where the index has failed: re-driving would only queue the
        chunk that just failed, and leaving _pending_step set would park the
        search forever with nothing able to wake it.
        """
        self._pending_step = None

    def _drive_search(self, direction):
        session = self.search
        if session is None:
            return ""
        if self.index_state == "failed":
            self._pending_step = None
            return self._set_search_status(
                "PdfPane: the text of this document could not be read, so "
                "search is unavailable -- reload to try again")
        if self.index_state == "absent":
            # Rebuilt rather than answered from nothing: a failed reload
            # leaves the index empty, and "no matches" would be a lie.
            self.index_state = "building"
            self.index_next = 0
            self._queue_index_chunk()
        outcome = session.advance(direction)
        kind = outcome[0]
        if kind == pdftext.HIT:
            page = outcome[1]
            self._pending_step = None
            self.reveal_hit(page, session.current())
            return self._describe_hit(session, page)
        if kind == pdftext.NEED:
            self._pending_step = direction
            wanted = session.unresolved_candidates(direction, outcome[1],
                                                   XML_BATCH)
            with self.text_cond:
                for page in wanted:
                    if (page not in self._xml_urgent
                            and page not in self._xml_inflight):
                        self._xml_urgent.append(page)
                self._text_wake = True
                self.text_cond.notify()
            return self._set_search_status("PdfPane: searching page %d..."
                                           % (outcome[1] + 1))
        if kind == pdftext.PENDING:
            self._pending_step = direction
            return self._set_search_status(
                "PdfPane: searching, %d/%d pages indexed"
                % (outcome[1], outcome[2]))
        self._pending_step = None
        # has_text is a property of the document, accumulated as the index
        # arrives. Deriving it from the session's candidates instead would
        # make every unmatched query -- a typo, a word that simply is not
        # there -- claim the PDF has no text layer.
        if self.index_state == "complete" and not self.has_text:
            return self._set_search_status(
                "PdfPane: this PDF has no text layer (probably scanned), so "
                "it cannot be searched")
        return self._set_search_status("PdfPane: no match for %r"
                                       % session.query)

    def _describe_hit(self, session, page):
        hit = session.current()
        total = len(session.resolved.get(page) or [])
        index = (session.cursor[1] + 1) if session.cursor else 0
        return self._set_search_status(
            "PdfPane: %r -- page %d, match %d of %d on this page"
            % (session.query, page + 1, index, total))

    def _set_search_status(self, text):
        # Set straight onto the view from the UI thread, under its own status
        # key so it composes with update_status()'s page/zoom line rather
        # than fighting it. Nothing on the async thread reads it, which is
        # the point: it is the only thing poll() might have wanted from the
        # search, and it never has to ask.
        if self.view.is_valid():
            if text:
                self.view.set_status("pdfpane_find", text)
            else:
                self.view.erase_status("pdfpane_find")
        return text

    def reveal_hit(self, page, hit):
        """Scroll so the hit is on screen, and repaint the pages involved."""
        was = getattr(self, "_cursor_page", None)
        self._cursor_page = page
        pages = set(p for p in (was, page) if p is not None)
        if pages:
            # The current hit is drawn in a different colour from the rest,
            # so both the page being left and the page being entered change.
            # html() is memoised, and without this the highlight would never
            # move off the first match.
            self.repaint_pages(pages)
        if not self.layout:
            return
        y = self.layout.offsets()[page]
        rects = self.text_rects.get(page)
        if rects and hit is not None:
            width_pt, per_hit = rects
            index = self.search.cursor[1] if self.search.cursor else 0
            if 0 <= index < len(per_hit):
                w, _h = self.layout.page_size(page)
                scaled = pdftext.scale_rects(per_hit[index], width_pt, w)
                if scaled:
                    y += self.layout.chrome + scaled[0][1]
        height = self.view.viewport_extent()[1]
        x = self.view.viewport_position()[0]
        self.view.set_viewport_position((x, max(0.0, y - height / 3.0)), False)

    def clear_search(self):
        pages = set(self.text_rects)
        self.text_rects = {}
        self._pending_step = None
        self._cursor_page = None
        # Same atomic publish as start_search: the worker reads the stamp and
        # the query together, and self.search must not be rebound outside
        # this lock or a concurrent read of it can see None between the test
        # and the use. index_probes deliberately survives -- the index is a
        # property of the document, and throwing it away here would make the
        # next search re-read the whole file.
        with self.text_cond:
            self.search = None
            self.search_gen += 1
            self._text_query = ""
            del self._xml_urgent[:]
            del self._xml_want[:]
            self._xml_inflight.clear()
        if pages:
            self.repaint_pages(pages)
        self._set_search_status("")

    def repaint_pages(self, pages):
        """Drop the memoised html for `pages` and redraw."""
        for page in pages:
            self._html.pop(page, None)
        if self.view.is_valid():
            self.apply_phantoms()

    def sync_text(self):
        """Ask for the text of visible candidate pages. UI thread only.

        Deliberately not called from sync_wanted: that runs on the async
        thread, where reading the session would race every UI-thread
        mutation of it.
        """
        session = self.search
        if session is None or not self.layout:
            return
        first, last = self.visible
        pages = [p for p in range(first, last + 1)
                 if p in session.candidates and p not in session.resolved
                 and p not in session.failed]
        if not pages:
            return
        with self.text_cond:
            for page in pages:
                if (page not in self._xml_want
                        and page not in self._xml_inflight):
                    self._xml_want.append(page)
            self._text_wake = True
            self.text_cond.notify()

    def page_bands(self, page, width_px, height_px):
        """(bands, hrefs) for a page, in image pixels, already clamped.

        Clamping happens band by band rather than over the whole list so the
        two stay aligned: overlay.clamp_bands drops what does not fit, and a
        dropped band would otherwise shift every later href onto the wrong
        rectangle.
        """
        bands, hrefs = [], []

        def add(rect_list, width_pt, src, href):
            for rect in pdftext.scale_rects(rect_list, width_pt, width_px,
                                            pad=0.5):
                kept = overlay.clamp_bands([rect + (src,)], width_px,
                                           height_px)
                if kept:
                    bands.append(kept[0])
                    hrefs.append(href)

        entry = self.text_rects.get(page)
        if entry and self.search is not None:
            width_pt, per_hit = entry
            cursor = self.search.cursor
            current = cursor[1] if (cursor and cursor[0] == page) else -1
            for i, rects in enumerate(per_hit):
                add(rects, width_pt, BAND_CURRENT if i == current
                    else BAND_ALL, None)

        links = self.links_by_page.get(page)
        if links and self.layout:
            width_pt = self.layout.boxes[page].w_pt
            for i, link in enumerate(links):
                add([link.box], width_pt, BAND_LINK,
                    "pdfpane:link/%d/%d" % (page, i))
        return bands, hrefs

    # -- state changes -----------------------------------------------------

    def invalidate(self, keep_anchor=True):
        """Drop every raster and re-lay out: zoom, resize, invert."""
        if not self.layout:
            return
        if keep_anchor:
            self.anchor = self.layout.anchor_from(self.view.viewport_position()[1])
        self._drop_rasters()
        self.apply_width()
        self.apply_phantoms()
        self.restore_anchor()
        self.update_status()
        self.sync_wanted()

    def restore_anchor(self):
        if not self.anchor or not self.layout:
            return
        page, fraction = self.anchor
        y = self.layout.position_from_anchor(page, fraction)
        x = self.view.viewport_position()[0]
        self.view.set_viewport_position((x, max(0.0, y)), False)
        self.anchor = None

    def set_zoom(self, zoom):
        self.zoom = max(0.1, min(float(zoom), 8.0))
        self.view.settings().set("pdf_pane_zoom", self.zoom)
        self.invalidate()

    def set_invert(self, invert):
        if invert and not self.backend.supports_invert:
            sublime.status_message(
                "PdfPane: the %s backend cannot invert colours"
                % self.backend.name)
            return
        self.invert = bool(invert)
        self.view.settings().set("pdf_pane_invert", self.invert)
        self.refresh_placeholder()
        self.invalidate()

    def goto(self, page):
        """Scroll to a 1-based page number."""
        if not self.layout:
            return
        i = max(0, min(int(page) - 1, self.n_pages() - 1))
        x = self.view.viewport_position()[0]
        self.view.set_viewport_position((x, self.layout.offsets()[i]), False)
        self.sync_wanted()
        self.update_status()

    def scroll_by(self, dy):
        """Move the viewport by `dy` layout units, clamped to the document."""
        if not self.layout:
            return
        x, y = self.view.viewport_position()
        limit = max(0.0, self.view.layout_extent()[1] -
                    self.view.viewport_extent()[1])
        self.view.set_viewport_position((x, min(max(0.0, y + dy), limit)), False)
        self.sync_wanted()
        self.update_status()

    def scroll_to_end(self, start=False):
        if not self.layout:
            return
        x = self.view.viewport_position()[0]
        y = 0.0 if start else max(0.0, self.view.layout_extent()[1] -
                                  self.view.viewport_extent()[1])
        self.view.set_viewport_position((x, y), False)
        self.sync_wanted()
        self.update_status()

    def reload(self):
        """Re-read the file after it changed on disk, holding position.

        This is the point of the package if you are recompiling LaTeX, so the
        anchor is taken before anything else and the buffer is only rewritten
        when the page count actually changed.
        """
        if not self.layout:
            return
        self.anchor = self.layout.anchor_from(self.view.viewport_position()[1])
        self._drop_rasters()
        self._drop_text()
        gen = self.generation
        chrome = self.layout.chrome

        def work():
            boxes, warning, error = None, "", None
            try:
                boxes = self.backend.geometry(self.path)
            except DamagedDocument as e:
                if e.boxes and e.recoverable:
                    boxes, warning = e.boxes, str(e)
                else:
                    error = str(e)
            except Exception as e:
                error = str(e)
            sublime.set_timeout(
                lambda: self._reloaded(gen, chrome, boxes, warning, error), 0)

        threading.Thread(target=work, daemon=True).start()

    def _reloaded(self, gen, chrome, boxes, warning, error):
        if gen != self.generation or not self.view.is_valid():
            return
        if error:
            self.view.set_status("pdfpane_err", "PdfPane: %s" % error)
            print("PdfPane: reload of %s failed: %s" % (self.path, error))
            # The index stays *absent*, not merely empty. poll() has already
            # claimed the new mtime so nothing retries, and an empty index
            # would answer "no match" for every search for the rest of the
            # session -- which the reader would take for an answer about
            # their document rather than about a failed reload.
            self.index_state = "absent"
            return
        self.view.erase_status("pdfpane_err")
        self.warning = warning
        self.stat()

        old_pages = self.n_pages()
        # Keep the calibrated chrome: it is a property of the editor's
        # rendering, not of the document, and re-measuring it costs a frame.
        self.layout = Layout(boxes, chrome=chrome)
        self.apply_width()
        if self.n_pages() != old_pages:
            self.write_buffer()
        self.apply_phantoms()
        self.restore_anchor()
        self.update_status()
        self.sync_wanted()
        self.start_links()
        if self.search is not None:
            # The document changed underneath the search, so the old hits
            # describe text that may not be there any more. Rebuild rather
            # than paint stale rectangles.
            self.index_state = "building"
            self.index_next = 0
            self._ensure_text_worker()
            self._queue_index_chunk()

    def _drop_text(self):
        """Forget everything derived from the document's text.

        doc_gen is what makes the requests already in flight land on the
        floor: without it a chunk read from the previous revision would be
        absorbed as if it described the file now on disk.
        """
        self.doc_gen += 1
        self.index_state = "absent"
        self.index_next = 0
        self.index_probes = {}
        self.has_text = False
        self.links_by_page = {}
        self.links_state = "absent"
        pages = set(self.text_rects)
        self.text_rects = {}
        self._pending_step = None
        if self.search is not None:
            self.search.forget()
        with self.text_cond:
            self._index_want = None
            del self._xml_urgent[:]
            del self._xml_want[:]
            self._xml_inflight.clear()
        for page in pages:
            self._html.pop(page, None)

    def update_status(self):
        if not self.layout:
            return
        parts = ["Page %d / %d" % (self.current_page() + 1, self.n_pages()),
                 "%d%%" % round(self.zoom * 100)]
        if self.invert:
            parts.append("inverted")
        if self.warning:
            parts.append(self.warning)
        self.view.set_status("pdfpane", "  ".join(parts))

    # -- polling -----------------------------------------------------------

    def _complete_on_disk(self):
        """True when the file ends in %%EOF within its last 2 KB.

        The prototype waited for the size to stop changing. That is the wrong
        test: mutool repairs a half-written PDF rather than failing, and
        reports a plausible-but-wrong page count, so a reload timed a fraction
        early silently shows a truncated document as if it were whole. An
        atomic-rename writer (latexmk) passes this check on the first poll.
        """
        try:
            size = os.path.getsize(self.path)
            with open(self.path, "rb") as f:
                f.seek(max(0, size - 2048))
                tail = f.read()
        except OSError:
            return False
        return b"%%EOF" in tail

    def poll(self):
        view = self.view
        if not view.is_valid():
            self.close()
            return
        if not self.layout:
            return

        # A width change means a refit. The threshold and the cooldown both
        # matter: an appearing scrollbar moves the width by a few pixels, and
        # re-rasterising on every such twitch can oscillate into a loop.
        extent = view.viewport_extent()
        now = time.time()
        if self.last_extent is None:
            self.last_extent = extent
        elif (abs(extent[0] - self.last_extent[0]) > 4
                and now - self.last_refit > 0.3):
            self.last_extent = extent
            self.last_refit = now
            # poll() runs on Sublime's async thread, and invalidate() mutates
            # the view: PhantomSet.update() is pure Python and not thread
            # safe, so a refit landing on the same tick as a delivery (which
            # runs on the UI thread) can orphan phantoms permanently -- the
            # other caller's ids are missing from this one's old list, so they
            # are never erased and no later update([]) can reach them. The
            # result is doubled pages and a layout height that no longer
            # matches Layout, which then poisons calibrate().
            sublime.set_timeout(self.invalidate, 0)
            return

        # Layout settled or shifted: correct the per-page chrome from the real
        # reading rather than trusting the measured ~24. Placeholders hold the
        # height constant, so this converges immediately and stays put.
        measured = view.layout_extent()
        if measured != self.last_layout:
            self.last_layout = measured
            before = self.layout.chrome
            anchor = self.layout.anchor_from(view.viewport_position()[1])
            if self.layout.calibrate(measured[1]) != before:
                self.anchor = anchor
                sublime.set_timeout(self.restore_anchor, 0)

        if settings().get("reload_on_change", True) and now - self.last_stat > 0.7:
            self.last_stat = now
            try:
                mtime = os.path.getmtime(self.path)
            except OSError:
                mtime = self.mtime
            if mtime > self.mtime and self._complete_on_disk():
                # Claim the mtime here, not in reload(). reload() only records
                # it on the success path, so a file that changes and then
                # fails geometry() -- encrypted after a recompile, replaced by
                # a corrupt file -- would be retried every 0.7 s forever, each
                # retry spawning a thread and a subprocess.
                self.mtime = mtime
                sublime.set_timeout(self.reload, 0)
                return

        self.sync_wanted()
        self.update_status()


# ------------------------------------------------------------------- opening

VIEW_SETTINGS = {
    "word_wrap": False,
    "gutter": False,
    "line_numbers": False,
    "highlight_line": False,
    "draw_indent_guides": False,
    "draw_white_space": "none",
    "rulers": [],
    "scroll_past_end": False,
    "caret_style": "solid",
    "translate_tabs_to_spaces": False,
}


def restyle_all():
    """Re-evaluate scheme-dependent render state for every open viewer.

    Called when the settings file changes, because invert_style decides
    whether a page is rendered through the tinted path at all -- and a
    raster made the other way is as stale as one made at the wrong width.
    Only viewers whose colours actually moved are re-rendered.
    """
    for viewer in list(VIEWERS.values()):
        if not viewer.view.is_valid() or viewer.layout is None:
            continue
        before = viewer.tint
        viewer.refresh_placeholder()
        if viewer.tint != before:
            viewer.invalidate()


def prepare_view(view, path):
    """Mark a view as ours and strip the editor furniture off it.

    `pdf_pane` is what the keymap contexts test, and `pdf_pane_path` is what
    survives a restart -- the sweep in plugin_loaded() finds tabs by it.
    """
    s = view.settings()
    s.set("pdf_pane", True)
    s.set("pdf_pane_path", path)
    for key, value in VIEW_SETTINGS.items():
        s.set(key, value)
    view.set_scratch(True)
    view.assign_syntax("Packages/Text/Plain text.tmLanguage")


def find_view(window, path):
    """The tab in `window` already showing `path`, if there is one.

    Scoped to one window deliberately: the prototype searched every viewer in
    the process and then called *this* window's focus_view() on a view owned
    by another one, which does nothing visible and loses the click.
    """
    target = os.path.normcase(os.path.abspath(path))
    for view in window.views():
        shown = view.settings().get("pdf_pane_path")
        if shown and os.path.normcase(shown) == target:
            return view
    return None


def open_pdf(window, path, transient=False, on_ready=None):
    """Open `path` in a PdfPane tab, or focus the tab already showing it.

    Callable from any thread -- on_load_async is the usual caller -- and every
    view operation is marshalled onto the UI thread.
    """
    sublime.set_timeout(lambda: _open_pdf(window, path, transient, on_ready), 0)


def _open_pdf(window, path, transient, on_ready):
    path = os.path.abspath(path)
    existing = find_view(window, path)
    if existing is not None:
        window.focus_view(existing)
        if on_ready:
            on_ready()
        return

    if _backend is None:
        if _backend_error is not None:
            report_no_backend()
            return
        with_backend(lambda: _open_pdf(window, path, transient, on_ready))
        return

    if not os.path.isfile(path):
        sublime.status_message("PdfPane: no such file: %s" % path)
        return

    view = window.new_file(flags=sublime.TRANSIENT if transient else 0)
    view.set_name(os.path.basename(path))
    prepare_view(view, path)
    viewer = Viewer(view, path, _backend)
    VIEWERS[view.id()] = viewer
    viewer.start(on_ready=on_ready,
                 on_error=lambda message: _open_failed(view, path, message))


def _open_failed(view, path, message):
    """Only ever closes a tab this module created a moment ago."""
    VIEWERS.pop(view.id(), None)
    if view.is_valid():
        view.set_scratch(True)
        view.close()
    sublime.status_message("PdfPane: could not open %s -- see the console"
                           % os.path.basename(path))
    print("PdfPane: could not open %s\n  %s" % (path, message))


def rebuild_views():
    """Re-attach a Viewer to every PdfPane tab that has lost one.

    Viewer state lives in this module's VIEWERS dict while the tab itself is a
    persisted scratch buffer, so both a Sublime restart and a Package Control
    auto-upgrade (which reloads the plugin and empties the dict) leave a tab
    showing nothing but page numbers, with no way to get the pages back. This
    runs at plugin_loaded, after discovery, and closes the tabs it cannot
    rebuild rather than leaving them dead.
    """
    for window in sublime.windows():
        for view in window.views():
            path = view.settings().get("pdf_pane_path")
            if not path or view.id() in VIEWERS:
                continue
            if not os.path.isfile(path):
                print("PdfPane: %s is gone; closing its tab" % path)
                view.set_scratch(True)
                view.close()
                continue
            if _backend is None:
                print("PdfPane: no renderer for %s; closing its tab" % path)
                view.set_scratch(True)
                view.close()
                continue
            prepare_view(view, path)
            viewer = Viewer(view, path, _backend)
            VIEWERS[view.id()] = viewer
            viewer.start(on_error=lambda message, v=view, p=path:
                         _open_failed(v, p, message))


def shutdown():
    """Clear every phantom and stop every worker. Called at plugin_unloaded,
    which is also what runs immediately before an upgrade replaces us."""
    for viewer in list(VIEWERS.values()):
        try:
            viewer.close()
        except Exception as e:
            print("PdfPane: shutdown:", e)
    VIEWERS.clear()
