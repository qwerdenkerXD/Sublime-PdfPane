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
from .layout import Layout
from .renderer import (DamagedDocument, RendererError, detect_backend,
                       encode_png, parse_color, solid_png)

SETTINGS_FILE = "PdfPane.sublime-settings"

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
        self.cond = threading.Condition()
        self._wake = False
        self._stopped = False
        self.worker = None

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
        self.update_status()
        ensure_ticking()
        if on_ready:
            on_ready()

    def _initial_invert(self):
        """Inversion is per-tab, but seeded from the setting.

        A tab restored after a restart keeps whatever the user last chose;
        otherwise "auto" follows the colour scheme, on the reasoning that
        someone on a dark scheme does not want a white rectangle in it.
        """
        stored = self.view.settings().get("pdf_pane_invert")
        if stored is not None:
            return bool(stored) and self.backend.supports_invert
        if not self.backend.supports_invert:
            return False
        mode = settings().get("invert", "auto")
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
        with self.cond:
            self._stopped = True
            self.cond.notify_all()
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
        if self.invert:
            rgb = (0, 0, 0)
        else:
            style = self.view.style() if hasattr(self.view, "style") else {}
            rgb = parse_color(style.get("background"))
        self.placeholder = solid_png(rgb)
        self._html.clear()          # placeholders are baked into the html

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
        built = overlay.page_body(src, w, h)
        self._html[i] = built
        return built

    def apply_phantoms(self):
        view = self.view
        phantoms = []
        for i in range(self.n_pages()):
            pt = view.text_point(i, 0)
            phantoms.append(sublime.Phantom(sublime.Region(pt, pt),
                                            self.html(i), sublime.LAYOUT_BLOCK))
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
            if not batch:
                continue

            data, error = {}, None
            try:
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
                lambda g=gen, w=width, iv=invert, b=batch, d=data, e=error:
                    self.deliver(g, w, iv, b, d, e), 0)
            # Re-check immediately: the batch is out of the picture as far as
            # _next_batch is concerned (it is in `inflight`), so the worker can
            # start the next one without waiting for the delivery to land.
            with self.cond:
                self._wake = True

    def deliver(self, gen, width, invert, batch, data, error):
        # Under the lock so that the worker, which reads these three
        # collections while deciding what to render next, never sees a batch
        # half-retired.
        with self.cond:
            self.inflight.difference_update(batch)
            stale = (gen != self.generation or width != self.width
                     or invert != self.invert)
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
