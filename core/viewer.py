"""The viewer itself: a read-only buffer of one line per page, each line
carrying an inline phantom that holds the page's header and the rasterised
page.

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

import contextlib
import copy
import itertools
import json
import math
import ntpath
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import traceback
import uuid

import sublime_plugin

from . import host as sublime
from . import overlay
from . import declined
from . import listing
from . import pdftext
from . import clipboard
from . import pictures
from .layout import Layout, dropped_for_budget, next_index_chunk, \
    page_priority, MAX_CHROME, MAX_TAIL, SETTLED_PX
from . import savenet
from . import scheme
from . import synctex
from . import viewport
from . import renderer as R
from .renderer import (encode_png, find_tool, parse_color, png_paper,
                       resolve,
                       resolve_appearance, APPEARANCES, ORIGINAL, SCHEME,
                       READABLE, INVERT,
                       solid_png, translucent_png, wsl_to_win)

# Every renderer EXCEPTION is named through the module, never imported by
# name. Sublime reloads plugin modules one at a time, importlib.reload
# re-executes a module in its existing namespace, and the classes it makes
# are new objects -- so a name bound by `from .renderer import X` at this
# module's import is the PREVIOUS class the moment renderer.py is reloaded
# on its own, while the backend, whose functions read the module dict,
# raises the new one. `except X` then does not catch X. That is not
# hypothetical: it is why an encrypted PDF opened without ever asking for
# a password (console, 2026-08-26), and tests/test_renderer.py
# reproduces it. The module object survives reload; its attributes do not
# go stale. So: R.PasswordRequired, R.DamagedDocument, R.RendererError.

SETTINGS_FILE = "PdfPane.sublime-settings"

# The furthest x a view will take is `layout_extent - viewport_extent + 17`,
# and that 17 is a constant, not slack: measured at five zooms in a running
# 4213 (../PdfPane-Rig, ANSWERS.md item 11) -- -13 -> 4.0 at fit-width,
# 647 -> 664.0 at zoom 2.0. So a PDF tab scrolls sideways by a few pixels
# even at fit-width, where the arithmetic alone says it cannot.
#
# The other half of that measurement is why anything setting x must do this
# arithmetic itself: **Sublime does not clamp x**. Asked for 1e9 where
# nothing scrolls sideways it answers 1e9, and the page is gone out of the
# window with no key that brings it back. y IS clamped by Sublime, and stops
# at layout - viewport to 0.0 px (item 12) -- the asymmetry is measured, not
# explained, and viewport.BOTTOM_SLACK is where the y half of it lives.
SIDE_SLACK = 17.0

# Inline pages (2026-11-20): an inline phantom draws its content INLINE_LEFT
# px right of where a block did (rig RI-4: constant across font, face,
# line_padding, scheme and margin), so the paper starts at the html pad +
# INLINE_LEFT -- Viewer.paper_left(), the one route to it for every x.
INLINE_LEFT = 4
# The find panel's host line, laid after an inline page (one space and the
# fold marker), in ems: 30 px at Consolas 11 (em 8.25), 31 at Courier New 11
# (em 9.0) (rig RI-6, I9). Fit width reserves it always (his "30px narrower
# pages are fine"), so the mark a query selects there stays inside the
# viewport. Not a horizontal scrollbar's room: Sublime draws one ~2 em
# before the layout reaches the viewport's width, and a laid host passes
# that -- so a search at fit width may bring a horizontal scrollbar. His
# decision 2026-11-22: "The two-sided padding for avoidong the scroll bar to
# appear on search can be dropped" ("yes, both sides"); that padding was a
# slack of 2 em + 1 on top of this reserve, each side (PLAN, 'The scrollbar
# slack dropped').
HOST_EMS = 3.75
# Where the fit page sits beside that reserve -- the one switch for it,
# read only by fit_box. True (his answer 2026-11-20: "centred"): centred in
# the full viewport, the reserve on both sides (the fit page vw - 2 host -
# 2 side). False: centred in the viewport less the host's room, which is
# then on its right only (the page ~16 px left of centre at Consolas 11).
HOST_RESERVE_BOTH_SIDES = True


def fit_box(vw, em, margin):
    """(left, right, side): the box across a viewport `vw` wide that a page
    is centred in, and the room kept on each side of a fitted page inside
    it, for an em of `em` and `horizontal_margin` `margin`. The fit page is
    `right - left - 2 * side` wide. Read at each call: a shield edit
    changes the em, and the refit that follows reads it anew.

    `side` holds the layout's own extra after the paper (em + 5, rig RI-4:
    11 / 13 / 17 at em 6.05 / 8.25 / 11.55) plus a pixel, or half the
    margin, whichever is more; the host line's room (HOST_EMS) is taken
    off the box's right, or off both sides (HOST_RESERVE_BOTH_SIDES), so
    the layout -- paper_left + paper + em + 5 + the host -- stays inside
    the viewport, with a query or without. Without a query it also stays
    clear of Sublime's horizontal scrollbar (drawn once the layout passes
    ~vw - (2 em + 0.5), the rig's 'Inline fixes (fadfd89)'); with a query's
    host laid it does not, and the bar may show (his decision 2026-11-22,
    HOST_EMS)."""
    host = int(math.ceil(HOST_EMS * em))
    side = max(margin / 2.0, math.ceil(em + 5) + 1)
    left = host if HOST_RESERVE_BOTH_SIDES else 0
    return left, vw - host, side


def fit_room(view):
    """The fit page's width in `view`: its viewport less the host line's
    reserve and a side each way (fit_box), its em read now."""
    # Through _int_setting like the rest: a settings file is hand-edited
    # text, and "28" in quotes or a stray null used to raise inside the
    # width calculation -- which runs for every page of every document,
    # so the package simply stopped opening PDFs until the file was
    # fixed, with a TypeError in a console nobody was reading.
    left, right, side = fit_box(view.viewport_extent()[0], view.em_width(),
                                _int_setting("horizontal_margin", 28))
    return right - left - 2 * side


def shown_across(x, extent, start, end):
    """The x that shows `start`..`end` (layout px) in a viewport `extent`
    wide now at `x`, the way Sublime's show() scrolls sideways to a goto's
    target: `x` itself when the span is in sight, else the least move that
    brings it all in; a span wider than the viewport shows its start (a
    line's beginning). The forward search's landing (his "scroll sideways
    to it", RQ6b, 2026-12-08)."""
    if end - start > extent or start < x:
        return start
    if end > x + extent:
        return end - extent
    return x

# Pages per index chunk. Small enough that the first pages become searchable
# while the rest are still being read, large enough that the ~130 ms of
# subprocess spawn is amortised.
INDEX_CHUNK = 64

# The remedy of the index's two failure lines, "could not index the text"
# and "came back short": a reload that lands reads the index again from
# nothing, every document's (_reloaded's _begin_index; triage 094 (a)).
INDEX_AGAIN = "PdfPane: Reload indexes again"

# Pages per XML request. The measurement that sets this: one page costs
# 0.117 s and three cost 0.119 s, so spawn dominates and asking for a run of
# candidates together is nearly free. A query measured on the pstricks manual
# proposed 204 pages of which 183 had no real hits, 45 of them consecutive --
# one request each would be five seconds of silence on a single keypress.
XML_BATCH = 8

# The count's reads (count/design.md): candidate pages in page order, as many
# as fit an estimated XML size -- the walk's 8-page batch of pgfmanual is
# ~4.5 MB, so a count read holds the GIL in its C passes (decode, regex,
# expat pieces) no longer than a walk's read does. Every other text job
# kills it: its mutool at once, its parse at the next piece (parse_xml's
# stop). Estimated from the index: bytes of XML per character of a page's
# probes, plus a page's own overhead (measured: pgfmanual 56 B/char,
# big20k ~860 B a page of 5 chars; count/design.md 3).
COUNT_XML_BUDGET = 4 * 1000 * 1000
COUNT_MAX_PAGES = 512
COUNT_BYTES_PER_CHAR = 60
COUNT_BYTES_PER_PAGE = 800
#: A count job's answer when another job killed its read: nothing learned,
#: its pages asked again.
COUNT_CANCELLED = "count cancelled"

# Every hit, and the one under the cursor. Alpha is what makes these usable:
# an opaque band would hide the word it marks.
BAND_ALL = translucent_png((255, 224, 0, 90))
BAND_CURRENT = translucent_png((255, 140, 0, 140))

# The most highlight bands one page will carry. Nothing bounded them, and a
# band is an <img> row in the phantom html, so the html grows with the
# density of the match. Measured by hits_probe.py on
# tests/fixtures/inherited-box.pdf, whose densest page holds 266 matches of
# "e", and then with that page's hit list replicated to stand in for a dense
# two-column page:
#
#      266 hits    70.9 KB   1.0 ms      2128 hits    563.8 KB    7.8 ms
#     1064 hits   282.2 KB   4.2 ms      8512 hits   2253.8 KB   33.8 ms
#
# Linear, at 0.27 KB and ~4 us per band -- so a single-letter query on a
# dense page is 30+ ms of blocked UI thread and 2 MB of html, per page,
# retained in the memo and charged against cache_budget_mb.
#
# 500 is where that stops being worth paying: 132.9 KB and 2.2 ms, and a
# page carrying more than 500 marks of one query is a page where the marks
# have stopped telling the reader anything. The cap keeps the ones nearest
# where the reader is looking, the current match always among them, and
# _cursor_line says when it bit -- a highlight silently missing is exactly
# the kind of failure this package has been bitten by before.
MAX_HIT_BANDS = 500

# A link hotspot is a click target, not decoration: fully transparent, so a
# document does not gain a rectangle over every cross-reference. A SyncTeX
# line hotspot is the same thing for the same reason -- it is one per line of
# text, and any tint at all would repaint the whole document.
BAND_LINK = translucent_png((0, 0, 0, 0))

# Annotations are drawn into the page image by mutool itself, so this band
# is a hit area and nothing else -- see page_bands.
BAND_ANNOT = BAND_LINK

# A PENDING annotation is a different matter: mutool has not drawn it,
# because it is not in the file yet. So this one is painted, and it is the
# only band on a page meant to be seen rather than felt.
#
# GREEN, and not the yellow it will become. It was (255, 224, 0, 90) --
# byte for byte BAND_ALL, so translucent_png returned the same data URL and
# an unsaved mark was pixel-identical to a search hit. The two mean opposite
# things: a search hit is transient and costs nothing to lose, an unsaved
# mark is work that a discard would take. Green also survives the moment it
# matters most, which is a search running over a page you have just marked.
#
# The colour is a promise rather than a preview: what lands in the file is
# HIGHLIGHT_COLOUR below, and the page is re-rendered on save, so the band
# turning yellow IS the confirmation that the write happened.
BAND_PENDING = translucent_png((110, 210, 90, 105))

# What a highlight is written with. Yellow because that is what a highlight
# is; the reader's other tools will show it the same way.
HIGHLIGHT_COLOUR = (1.0, 1.0, 0.0)

# What a page is made of, where nothing better is known.
#
# ASSUMED, and stated here rather than hidden in the one place it is used.
# Nothing tells us a document's real paper colour before a page is drawn:
# geometry() does not report it. White is right for effectively every
# document, and a dark-paper PDF trades one flash for another -- no worse
# than painting the editor background, which is what it did before. If that
# ever bites, the cheap refinement is a one-pixel render of page 1: its
# single averaged pixel IS the paper. Once a page IS drawn its raster's own
# paper is read (renderer.png_paper) and picks its marks' bands
# (Viewer.page_paper); the placeholder and the failed sheet still assume.
PAPER = (255, 255, 255)

# A mark on its way OUT. It has to be painted too, and differently: the
# annotation is still in the file, so mutool is still drawing it, and
# without this the page would look exactly as it did and the reader would
# have no sign that a save is about to take it away.
BAND_REMOVING = translucent_png((200, 60, 60, 70))

# THE SAME MARKS, over a page that is dark.
#
# Reported from the editor 2026-08-28: *"the color is not scheme-specific if
# I have inverted pages"*. The argument for leaving bands alone was that
# they sit on PAPER rather than on the editor background, so the reader's
# theme is none of their business -- which is true, and is exactly why this
# is needed. In the scheme appearance the paper IS derived from the scheme, so the
# bands inherit the dependency the argument claimed they did not have. A
# translucent wash tuned for white paper is a different colour over a dark
# page: the hue survives and the contrast does not.
#
# Lifted rather than re-hued: the same marks mean the same things, so a
# highlight stays yellow and a removal stays red. What changes is that they
# are mixed toward white instead of toward black, and carry a little more
# alpha, because a wash that reads on white paper disappears into a dark one.
#
# Keyed on the paper each page landed on, not on the appearance (bands_on,
# Viewer.page_paper): a tinted page on a light scheme is light paper, and
# under "readable" two pages of one document can land on two sides.
DARK_PAPER_BANDS = {
    "all": translucent_png((255, 238, 130, 115)),
    "current": translucent_png((255, 176, 74, 165)),
    "pending": translucent_png((150, 240, 130, 130)),
    "removing": translucent_png((255, 120, 120, 100)),
    "flash": translucent_png((130, 210, 255, 135)),
}

# A sticky note is an icon rather than a region, so it needs a box of its
# own. 18 pt is what mupdf draws one at, so the band painted while it is
# pending sits where the icon will.
NOTE_BOX_PT = 18.0


class PendingMark:
    """One unsaved change to the document's annotations.

    An addition and a removal are the same kind of thing -- something the
    reader has asked for and has not yet committed -- so they go in one
    ordered list, and undo walks back along it without caring which is
    which.

    `base` is, for a "note" or a "remove", the contents of the file's
    record the op was made against (savenet.note_text), never a pending
    edit's text (M5, K5): the script changes nothing if the file no longer
    says it. `stale` marks an op the last read of the file did not fit: it
    is hidden -- not shown, struck, found or applied -- until a read fits it
    again, and only the flush orphans it (M3, K4). `unsure` marks an op a
    save sent and cannot tell whether it wrote ("cannot tell", "may be
    damaged"; undo-edit F4): ctrl+z and ctrl+y of it claim nothing about
    the file.
    """

    __slots__ = ("op", "annot", "text", "base", "stale", "unsure")

    def __init__(self, op, annot, text=None, base=None):
        self.op = op                # "add", "remove" or "note"
        self.annot = annot
        self.text = text            # "note" only: what it will say
        self.base = base            # "note", "remove": the record's text
        self.stale = False
        self.unsure = False         # sent by a save that cannot tell

    def __repr__(self):
        return "PendingMark(%s, %r)" % (self.op, self.annot)

def annot_to_item(annot):
    """A mark's one plain form (SUB+ C-13), the mirror's and the reload's:
    its page, kind, rects, contents and colour, its identity in the file
    (obj), the record it was read as and a pending one's serial (M1, M3),
    and who made it and when, for a written record."""
    return {"page": annot.page, "kind": annot.kind,
            "rects": [list(r) for r in annot.rects],
            "contents": annot.contents,
            "colour": list(annot.colour) if annot.colour else None,
            "author": annot.author, "when": annot.when, "obj": annot.obj,
            "record": list(annot.record) if annot.record else None,
            "place": ([list(r) for r in annot.place]
                      if annot.place is not None else None),
            "serial": annot.serial}


def annot_from_item(item):
    """annot_to_item's mark again, of this generation's classes."""
    return R.PageAnnotation(
        int(item["page"]), item["kind"],
        [tuple(float(v) for v in r) for r in item["rects"]],
        item.get("contents", ""),
        tuple(item["colour"]) if item.get("colour") else None,
        item.get("author", ""), item.get("when", ""),
        obj=int(item.get("obj") or 0),
        record=tuple(item["record"]) if item.get("record") else None,
        serial=item.get("serial"),
        place=([tuple(float(v) for v in r) for r in item["place"]]
               if item.get("place") is not None else None))


def mark_to_item(mark):
    """A PendingMark's plain form: its mark's, and the op, its text, its
    base, whether it is stale (attack carry F7: a stale op stays refused)
    and whether a save that cannot tell sent it (`unsure`). An older
    mirror has neither `stale` nor `unsure`: read with .get."""
    item = annot_to_item(mark.annot)
    item.update(op=mark.op, text=mark.text, base=mark.base, stale=mark.stale,
                unsure=mark.unsure)
    return item


def mark_from_item(item):
    mark = PendingMark(item.get("op", "add"), annot_from_item(item),
                       item.get("text"), item.get("base"))
    mark.stale = bool(item.get("stale"))
    mark.unsure = bool(item.get("unsure"))
    return mark


# While a click is armed, the targets are shown. "Click a line" is not a
# usable instruction if the lines are invisible -- and a reader who clicks
# and gets nothing cannot tell an inert page from a missed line. Light
# enough to read the text through, solid enough to see where a line ends.
BAND_PROBE_FAINT = translucent_png((90, 175, 255, 46))

# The click test: one unmissable band, in the real tab, on the real
# document. Everything else about hotspots has been measured in a scratch
# view, which is not where they have to work.
# What a band is, which decides only what happens when two share a top edge:
# a link over a line takes the press, a highlight never wants one. Vertical
# position comes first for every kind -- see page_bands.
# The page itself: transparent, clickable, and keeping the pointer an arrow.
#
# Sublime moves focus when a press lands on buffer space and not when it
# lands on a phantom -- and a PdfPane tab is almost entirely phantom, so in
# a split window a click on the page left the editor focused and the next
# key went to the wrong pane. A mouse binding was tried first and never
# fired, and the reading at the time was that a phantom takes the press
# before any mousemap sees it.
#
# That reading is doubtful now: a right-click over a page opens the context
# menu and focuses the tab, so a phantom does not swallow mouse input as
# such -- it swallows what minihtml handles, which is button 1. And when
# the mousemap was tried, the page carried a transparent anchor over every
# pixel, so minihtml always had a link to activate. docs/VERIFY.md 0b asks
# it again now that the text has no anchor.
#
# The page therefore showed the hand pointer everywhere, which was reported
# as the price of click-to-focus. The reason given for it was wrong twice
# over -- `cursor` is not a minihtml property at all, and the hand is the
# anchor rather than a choice about styling.
#
# It shrank to an 8 pt strip at the left margin, and then went entirely:
# *"why the left margin strip for focussing? nobody will notice it anyway"*
# -- which is the whole case against it. An affordance that cannot be found
# does not deliver the thing it is justified by, and it still costs a hand
# where the pointer had just been made honest. **A right-click focuses this
# tab from any pixel of it, page or grey margin**, measured 2026-08-27, so
# the affordance exists; it is only the LEFT button that cannot reach us.
# A page now draws nothing but the document's own links.

# Every anchor M8 draws carries this and nothing else. minihtml runs a
# `subl:` href as a command, and a command with want_event() is handed the
# press -- so the anchor no longer has to encode which thing was clicked,
# which is what lets the anchors overlap, be padded, and be drawn in
# whatever order the platform likes.
#
# MEASURED IN THE EDITOR, 2026-08-27, and the answer is BOTH. Section 15's
# subl: link was on a phantom with no on_navigate; the page phantoms have
# one, and a single press printed both lines:
#
#     click -> page 13 at (298.7, 191.5) pt        <- the command, with the event
#     click -> subl:pdf_pane_page_click            <- and then on_navigate
#
# So minihtml runs the command AND calls the callback, in that order. The
# command is where the work happens, because only it is handed the press;
# the callback gets an href and nothing else. _navigate therefore has to
# recognise this href and do nothing that the command has not already
# done, or every press would be dispatched twice.
CLICK_HREF = "subl:pdf_pane_page_click"


# How much of a note the tooltip carries, and how wide it lets it get.
# Sublime's tooltip splits a title on newlines into one label per line and
# does no wrapping of its own, so an unwrapped paragraph would be one
# enormously wide line.
# The panel a note is shown in. Named, so it reuses itself: reading twenty
# annotations must not leave twenty of anything.
ANNOT_PANEL = "pdfpane_note"

ANNOT_TOOLTIP_COLS = 68
ANNOT_TOOLTIP_LINES = 24


# Every Viewer's annotation reads, numbered from one counter: a note
# panel's stamp taken under one Viewer is comparable in its heir's (a
# clone's), which reads the same buffer's panels (_PANELS).
_ANNOTS_READS = itertools.count(1)

# A stale `made` or `undone` entry: its ctrl+z or ctrl+y is refused (M3).
STALE = object()
# undo_mark's and redo_mark's answer for an op a lock refuses (refusal).
LOCKED = object()


class NotePanel:
    """An open note panel's mark (M10, K5): its identity, the record it
    was read as when the panel opened (None for a pending addition, which
    the file has not read back yet), and that record's contents. The
    commit asks whether the mark under the identity now is the same note
    (same_mark: kind, place, colour) and whether it is still what the
    panel has (unchanged: its text, author and date). A flush that writes
    the mark rebases both. `own_unconfirmed` is the read number current at
    PdfPane's own write of the mark that no read has shown yet, or None:
    a change found then may be PdfPane's own. `own_sent` is the text that
    write sent."""

    __slots__ = ("key", "record", "contents", "own_unconfirmed", "own_sent")

    def __init__(self, key, record, contents, own_unconfirmed=None,
                 own_sent=None):
        self.key = key
        self.record = record
        self.contents = contents
        # A number, never a bool: test it with `is None` (0 is a number).
        self.own_unconfirmed = own_unconfirmed
        self.own_sent = own_sent


def identity(annot):
    """A mark's identity (design 14.23.17.18 M1): ("obj", page, number)
    once it is in the file, ("serial", uuid) while it is pending, None for
    a direct dictionary, which has none and is never changed (M2)."""
    if annot is None:
        return None
    if annot.obj:
        return ("obj", annot.page, annot.obj)
    if annot.serial:
        return ("serial", annot.serial)
    return None


def placed_alike(old, new):
    """Do two marks lie in the same place -- as many boxes, each side
    strictly within savenet.NEAR_PT -- by their places, the PDF's own space,
    where both have one, else by their rects (R-RECT: rects are a mutool's
    page, which two mutools give differently where a CropBox reaches past
    its MediaBox; places are the file's)."""
    both = old.place is not None and new.place is not None
    mine, theirs = (old.place, new.place) if both else (old.rects, new.rects)
    return len(mine) == len(theirs) and all(
        abs(a - b) < savenet.NEAR_PT
        for r, q in zip(mine, theirs) for a, b in zip(r, q))


def same_record(old, new):
    """Is `new` (a read of the file) still the record `old` was read as,
    every field but its contents (M3, K2): the kind, the place
    (placed_alike) and the colour, author and date as readMark printed
    them."""
    return (old.kind == new.kind and placed_alike(old, new)
            and tuple(old.record or ()) == tuple(new.record or ()))


# Two colour components of one colour differ by less than this (a PDF real
# read back through float32); a recolour moves one by 1/255 or more.
NEAR_COLOUR = 1e-4


def colour_values(annot):
    """A mark's colour as numbers: readMark's printed form for a read
    record ("1,1,0"), the colour tuple for a mark PdfPane sent."""
    if annot.record:
        text = annot.record[0] or ""
        try:
            return tuple(float(v) for v in text.split(",") if v != "")
        except ValueError:
            return (text,)
    return tuple(float(v) for v in (annot.colour or ()))


def _centre(rect):
    return ((rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0)


def same_mark(old, new):
    """Is `new` the note an open panel's base `old` is: its kind, its
    place (placed_alike) and its colour (as many components, each within
    NEAR_COLOUR)? Not its text, author or
    date: those are `unchanged`'s. A Text PdfPane sent and has not read
    back (no record) by its rect's centre: mupdf sizes the icon by the
    page's /UserUnit (row 1580). PdfPane's own edit never changes what
    this compares (the raw note edit)."""
    old_colour, new_colour = colour_values(old), colour_values(new)
    if not old.record and old.kind == "Text" and len(old.rects) == 1:
        placed = len(new.rects) == 1 and all(
            abs(x - y) < savenet.NEAR_PT
            for x, y in zip(_centre(old.rects[0]), _centre(new.rects[0])))
    else:
        placed = placed_alike(old, new)
    return (old.kind == new.kind and placed
            and len(old_colour) == len(new_colour)
            and all(x == y if isinstance(x, str) or isinstance(y, str)
                    else abs(x - y) < NEAR_COLOUR
                    for x, y in zip(old_colour, new_colour)))


def sent_note_text(text, author, edit_mode):
    """What a note edit to `text` sends under annotation_author `author`
    and annotation_edit `edit_mode` (write_pending's rule): "keep" with an
    author adds the "Edited by" line; "claim", or no author, sends the
    text as typed."""
    claim = edit_mode == "claim" or not author
    return text if claim else _edited_by(text, author)


def own_write_could_explain(base, now, contents, sent):
    """Could PdfPane's own unconfirmed write of this note, under the
    current annotation_author and annotation_edit, have turned `base` into
    `now` (the same mark)? Such a write leaves the text the panel has
    (`contents`) or the text it sent (`sent`), never another; /M moved
    under the default and "claim" (write_pending's `claim`); /T only
    under "claim" with an author, to that author. A base PdfPane sent (no
    record) carries no date, and its author is the configured one.
    Anything else is another program's change, never offered for
    overwriting (his decision 2026-11-26)."""
    text = savenet.note_text(now.contents)
    if text != savenet.note_text(contents) and (
            sent is None or text != savenet.note_text(sent)):
        return False
    author = (settings().get("annotation_author") or "").strip()
    mode = settings().get("annotation_edit", "keep")
    stamps_date = mode == "claim" or not author
    if base is None:
        return True
    if not base.record:
        return (now.author or "") == author
    if not now.record:
        return False
    _colour, base_author, base_when = tuple(base.record)
    _colour, now_author, now_when = tuple(now.record)
    if now_author != base_author and not (
            mode == "claim" and author and now_author == author):
        return False
    if now_when != base_when and not stamps_date:
        return False
    return True


def unchanged(base, now, contents):
    """Is the note `now` (the same mark as `base`) still what the panel
    has: its text `contents`, and, when the base is a read record, that
    record whole -- its author and date too, so another program that only
    re-signs or re-dates it has changed it. A base PdfPane sent has no
    author or date to compare."""
    if savenet.note_text(now.contents) != savenet.note_text(contents):
        return False
    if base is not None and base.record:
        return same_record(base, now)
    return True


def _pending_label(mark):
    """What an unsaved change says on hover. It says what will happen.

    Wrapped and capped as an annotation's own tooltip is (_tooltip): a new
    note's hover is the only place its text shows before a save, and one
    enormous line of it was what a reader got (UX #7, his "fix all three",
    2026-12-01). Cut, it says so and promises no press: a pending band
    carries no anchor, and the press on a saved note is its own."""
    annot = mark.annot
    if mark.op == "remove":
        head = ("%s -- will be REMOVED on save, ctrl+z to keep it"
                % annot.kind)
        return _tooltip(head, annot.contents, "...")
    if mark.op == "note":
        head = "%s -- edited note, not saved yet" % annot.kind
        return _tooltip(head, mark.text, "...")
    head = "%s -- not saved yet, ctrl+s to keep it" % annot.kind
    return _tooltip(head, annot.contents, "...")


def _tooltip(head, body, more):
    """`head` on a line of its own, then `body` wrapped to
    ANNOT_TOOLTIP_COLS with its own line breaks kept (_wrap), at most
    ANNOT_TOOLTIP_LINES lines and then `more`. Just `head` for an empty
    body. The one shape of every mark's hover, saved or pending."""
    if not (body or "").strip():
        return head
    lines = [head] + _wrap(body, ANNOT_TOOLTIP_COLS)
    if len(lines) > ANNOT_TOOLTIP_LINES:
        lines = lines[:ANNOT_TOOLTIP_LINES]
        lines.append(more)
    return "\n".join(lines)


def _annot_label(annot, text=None):
    """What an annotation's tooltip says: its kind, then all of its text.

    All of it, wrapped here, because **the tooltip is the only thing this
    package can put NEAR THE POINTER.** A popup is placed at a text point,
    and this buffer holds one line per page -- so the only anchor available
    is the page's top line, which is precisely what is off screen when the
    reader is at the bottom of a page. That was reported from the editor:
    *"the popup appears in the top-left corner of the page, invisible if
    I'm at the bottom"*, and it is not a placement bug, it is the whole of
    what `show_popup` can be told.

    So the hover carries the note and the click opens what will not fit.
    """
    body = annot.contents if text is None else text
    # Who made it and when, on the heading: "who and when" is a caption on
    # the kind, not a second thing to read. Empty for a mark of the
    # reader's own, which PdfPane does not sign.
    byline = annot.byline() if hasattr(annot, "byline") else ""
    head = annot.kind + (" -- " + byline if byline else "")
    if not body.strip():
        return head
    # The heading gets a LINE OF ITS OWN, rather than running the note on
    # after a colon. Reported from the editor 2026-08-28, once the byline
    # made the heading long: *"the tooltip should have a line break after
    # the colon of the author info. The first line might be missed
    # otherwise."* A note's first line is the one that decides whether the
    # reader clicks, and it was arriving as the tail of a caption.
    return _tooltip(head + ":", body, "... click to read the rest")


_LONG_MONTHS = ("January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November",
                "December")

# The line `annotation_edit: "keep"` leaves in a note it did not write.
EDITED_BY = "Edited by: %s On: %s"
_EDITED_RE = re.compile(r"^Edited by: .* On: .*$")


def _edited_by(text, author, today=None):
    """`text` with a line saying who last edited it, and when.

    REWRITTEN rather than appended when one is already there. Five edits
    must not leave five lines: the note is the reader's document, and a
    package that grows it by a line every time somebody fixes a typo is
    worse than one that says nothing.

    A line is taken for one of ours only when it is the LAST one AND has a
    blank line above it, which is how this writes them. The trailing-line
    test alone was not enough, caught by the probe: a note whose whole text
    reads "Edited by: ... On: ..." -- somebody quoting the convention, or a
    reviewer writing it by hand -- is its own last line, and was being
    overwritten. There is no way to tell that apart from our own marker by
    its words, so the structure has to carry it.

    The provenance this protects is the /T and /M of the annotation itself,
    which "keep" does not touch -- so a reviewer's comment stays theirs in
    every other reader, and this line is what says it was since edited.
    """
    stamp = today or time.strftime("%d %b %Y")
    lines = (text or "").rstrip().split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if (len(lines) >= 2 and not lines[-2].strip()
            and _EDITED_RE.match(lines[-1].strip())):
        lines[-1] = EDITED_BY % (author, stamp)
    else:
        lines.append("")
        lines.append(EDITED_BY % (author, stamp))
    return "\n".join(lines)


def _annot_byline_long(annot):
    """"R. Marginal / 20 August 2024, 19:06" for the panel, or "".

    The tooltip gets `PageAnnotation.byline()`, which is the same facts
    abbreviated; this is the version for a surface with a line to spare.
    Either half may be missing -- plenty of producers write /T and no /M --
    so the parts are joined rather than formatted into a fixed shape.
    """
    author = getattr(annot, "author", "") or ""
    when = getattr(annot, "when", "") or ""
    stamp = ""
    if when:
        try:
            stamp = "%d %s %d, %s:%s" % (
                int(when[8:10]), _LONG_MONTHS[int(when[5:7]) - 1],
                int(when[0:4]), when[11:13], when[14:16])
        except (ValueError, IndexError):
            stamp = ""
    return "  ·  ".join(part for part in (author, stamp) if part)


def _wrap(text, cols, first=""):
    """Wrap to `cols`, KEEPING the line breaks the text already has.

    A note written as three paragraphs is three paragraphs, and collapsing
    them into one river of words is a different note. That is what this did
    at first -- `" ".join(text.split())` -- and it went unnoticed because
    the reader that fetched the text had already flattened it: 69 of the
    150 notes in the document that found this carry breaks, and none of
    them survived as far as here.
    """
    out = []
    prefix = first
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            # A blank line is a paragraph break and worth keeping: it is
            # how a reviewer separates two remarks.
            if out and out[-1]:
                out.append("")
            continue
        line = prefix
        prefix = ""
        for word in words:
            if line.strip() and len(line) + len(word) > cols:
                out.append(line.rstrip())
                line = ""
            line += word + " "
        if line.strip():
            out.append(line.rstrip())
    return out or [first.rstrip()]


def _annot_fits(annot):
    """Does the tooltip show the whole note?

    Only the label uses this now, to decide whether to end with "click to
    read the rest". The CLICK does not: every annotation carrying a comment
    opens, because it carries an anchor, and an anchor shows the hand.

    (The road not taken, recorded because it is real: a `title` works on a
    bare `<img>` with no anchor at all -- 16D measured exactly that -- so a
    short note could have a tooltip and NO hand, with only long ones
    clickable. Rejected because a reader cannot see how long a note is
    before hovering it, so the pointer would be unpredictable rather than
    honest.)
    """
    return not _annot_label(annot).endswith("click to read the rest")


def _link_label(link):
    """What a link's tooltip says: where it goes.

    Sublime's tooltip splits on newlines, so the label is one line. An
    external address is shown whole up to a point and then cut, because the
    reason to show it at all is to let a reader see the HOST before pressing
    -- and a host is at the front.
    """
    if link.target is not None:
        return "Go to page %d" % (link.target + 1)
    uri = (link.uri or "").strip()
    if not uri:
        # resolveLink could not place it: a dangling \ref, which every draft
        # has. Saying so is more use than an empty tooltip.
        return "This cross-reference does not resolve"
    return uri if len(uri) <= 80 else uri[:77] + "..."

# How much a row anchor is grown, as a fraction of its own height. The
# hit test can snap a press onto the nearest span (pdftext.span_at), but
# only for a press that ARRIVES: a press in the gap between two rows, where
# no anchor is, is not delivered at all. So the anchors have to close the
# gaps that the snapping then resolves.
#
# A quarter of a row's height is a little over half the leading on the
# fixtures, so consecutive rows meet. This is the rule the old per-span
# targets could not have: they carried identity, so a fatter rectangle
# stole its neighbour's presses. These carry none, and two of them meeting
# means the press is delivered twice as often and answered the same way.
# The focus strip: one narrow anchor down the left edge of the paper, on
# every rendered page, always.
#
# It exists because a hit area and a hand pointer are the same fact -- one
# minihtml function answers both -- so a page that can be clicked to focus
# shows the hand wherever it can be clicked. Covering the paper with a
# focus anchor therefore told the reader the whole sheet was a link, which
# is what this strip replaces: the hand appears on a sliver at the margin
# and the other 98% of the page is an honest arrow.
#
# In points rather than pixels, because the band pipeline works in points
# and a strip that changed width with the zoom would be a different target
# at every scale. Eight points is about a tenth of a normal left margin --
# wide enough to hit without aiming, narrow enough to stay out of the text.
# What the strip's tooltip says. A constant because the probes have to tell
# the strip from a row anchor, and every anchor carries the same href by
# design -- so shape was the alternative, and shape is a rounding error
# away from wrong: scale_rects rounds a band's height to whole pixels, and
# "as tall as the page" was already off by one on the fixtures.

# Ascending: a band with a higher rank is emitted LATER, and the later of
# two overlapping elements owns the pointer. Since M8 that decides only the
# TOOLTIP -- which band takes a PRESS is decided against the point, in
# Python, by the order the lookups run in click().
#
# MEASURED 2026-08-28, and worth knowing before reaching for these: the
# sort key is (top, rank, area), so **top dominates and rank only breaks a
# tie between two bands starting at the same y**. Swapping ANNOT and LINK
# to give an annotation the tooltip over a link it lies on was tried and
# changes nothing -- annot_probe emitted the identical html both ways,
# because a link box and an annotation rect are never at exactly the same
# top. Whether an annotation on a link should own the tooltip is his open
# decision: docs/PLAN.md, item 3 ("Decisions waiting for him").
BAND_RANK_FLASH = 0
BAND_RANK_HIT = 1
BAND_RANK_PROBE = 2
BAND_RANK_TEX = 3
BAND_RANK_ANNOT = 4
BAND_RANK_LINK = 5

# The four sheets a page's phantom can show under its bands, as
# Viewer.sheet() names them (C6): a raster rendered for the current width
# and colours; an older raster stretched to the new size while a zoom's
# re-render is on its way; the failed sheet, for a page the render answered
# without; and the placeholder, a page on its way. And a fifth, the previous
# build's raster, kept over a recompile until the new one lands (keep the
# old pages, his decision 2026-12-01). The placeholder withholds bands
# (Viewer.bands_held); the previous build's raster carries none at all
# (Viewer.bare).
SHEET_RASTER = "raster"
SHEET_STRETCHED = "stretched"
SHEET_FAILED = "failed"
SHEET_PLACEHOLDER = "placeholder"
SHEET_PREVIOUS = "previous"

# One colour per probe band, so a press can be reported by what was pressed
# rather than by where the reader thinks they pressed.
PROBE_BANDS = [
    translucent_png((0, 220, 120, 150)),        # green
    translucent_png((255, 120, 0, 150)),        # orange
    translucent_png((220, 0, 200, 150)),        # magenta
    translucent_png((0, 140, 255, 150)),        # blue
]
PROBE_COLOURS = ["GREEN", "ORANGE", "MAGENTA", "BLUE"]

# Where a forward search landed. Bright, and gone again shortly: it answers
# "which line did I just jump to", and a mark that stayed would be confused
# with a search highlight for the rest of the session.
BAND_FLASH = translucent_png((90, 190, 255, 110))
FLASH_MS = 1400

# How long a transient message stays in the status bar. Longer than the
# flash, because a band is seen out of the corner of the eye and a sentence
# has to be read -- and the reader may not be looking at the bar when it
# appears. Short enough that the bar is empty again by the time they do
# something else.
SYNC_STATUS_MS = 6000

# The find panel's answers get a key of their own. Not `pdfpane_sync`: four
# of that key's writers pass hold=True -- "reading the text...", "looking up
# the source...", a warning that is still true -- and a held line has NO
# timer that would bring it back, so a ctrl+h arriving in the middle of one
# wiped something that had not finished being true and left the bar blank
# (measured 2026-09-23). Two keys compose; one key is a race.
#
# Two writers, and the newest write wins (stale find line, R2.1):
#   * Viewer._set_search_status, the search's line, which stands until the
#     next write: the current match, derived from the session's cursor by
#     _set_cursor and only there, with the count (listing.count_words: "match
#     412 of 2,880 (page 900)", "... of at least N so far", "... on the
#     pages that could be read", or "page 900, match 3 of 7 on that page;
#     at least N in all so far" while pages before it are still to come),
#     said again as the count moves while the key still holds it
#     (_resay_cursor_line); a progress line ("searching page N...",
#     the retries, the declined "stopped"), which stands only while a step
#     is pending; an answer ("no match", "no text layer", a bad pattern);
#     and the index's own failure lines, true with or without a search.
#   * Viewer.set_find_status, an event line (ctrl+h, Find All's refusals,
#     a non-live row's follow, start_search's "nothing loaded"): erased
#     after FIND_STATUS_MS unless something was written since, and then no
#     find line until the next write.
# Every match line names its page ("(page 15)", "page 15, match 2 of 5 on
# that page"), and no line says "this page" or "here": the line shows on every view of the
# buffer, whatever page each shows. Erased also at a Viewer's birth (start) and for
# a stuck tab (STUCK_ERASED).
FIND_STATUS_KEY = "pdfpane_find"
FIND_STATUS_MS = SYNC_STATUS_MS

# A forward search's answer on the view it was pressed in (the forward
# line on the .tex, his (b), 2026-11-23): the command puts the focus back
# on the .tex before the answer comes, so the PDF's own line sits on a bar
# nobody looks at. Its own key on a view PdfPane does not own -- so erased
# at a reload of the PDF that wrote it (forward_drop, as _drop_text erases
# the PDF's) and by this generation at its stop (forward_erase_all), whose
# timers never run after it.
FORWARD_STATUS_KEY = "pdfpane_forward"

#: source view id -> [view, press token, gen of the line standing or None,
#: the Viewer that wrote that line or None]: the latest press from that
#: view, and its line if one stands.
_FORWARD = {}
_forward_gen = 0


def forward_press(source):
    """A forward-search press from `source` that passed the command's
    checks (UI thread): it becomes the latest press from that view, the line
    an earlier press left there goes (it answered that press, not this
    one), and entries of views that are no longer valid are dropped.
    Returns tell_source(text, viewer), which writes `text` on `source` only
    while this is still its latest press and `source` is valid, records
    `viewer` as the line's writer, and arms the 6 s clear."""
    for view_id, entry in list(_FORWARD.items()):
        if not entry[0].is_valid():
            del _FORWARD[view_id]
    source_id = source.id()
    previous = _FORWARD.get(source_id)
    if previous is not None and previous[2] is not None:
        source.erase_status(FORWARD_STATUS_KEY)
    token = object()
    _FORWARD[source_id] = [source, token, None, None]

    def tell_source(text, viewer):
        global _forward_gen
        entry = _FORWARD.get(source_id)
        if entry is None or entry[1] is not token or not source.is_valid():
            return
        _forward_gen += 1
        gen = _forward_gen
        entry[2], entry[3] = gen, viewer
        source.set_status(FORWARD_STATUS_KEY, text)
        sublime.set_timeout(lambda: _forward_clear(source_id, gen),
                            SYNC_STATUS_MS)
    return tell_source


def _forward_clear(view_id, gen):
    """The 6 s clear: a missing entry (pruned), a gen that is no longer the
    standing one, or an invalid view -- nothing. Else erase, gen and
    writer None."""
    entry = _FORWARD.get(view_id)
    if entry is None or entry[2] != gen or not entry[0].is_valid():
        return
    entry[0].erase_status(FORWARD_STATUS_KEY)
    entry[2] = entry[3] = None


def forward_drop(viewer):
    """A reload of `viewer`'s PDF (_drop_text): every line THAT Viewer
    wrote and that still stands on a valid view goes, with the PDF's line
    -- it named the document before. A pending press (gen None) is
    untouched: it still answers at the landing."""
    for entry in _FORWARD.values():
        if entry[2] is None or entry[3] is not viewer:
            continue
        if entry[0].is_valid():
            entry[0].erase_status(FORWARD_STATUS_KEY)
        entry[2] = entry[3] = None


def forward_erase_all():
    """At the generation's stop (shutdown): every line still standing on a
    valid view goes, since the timers that would take them down never run
    once retired; _FORWARD is emptied."""
    for entry in list(_FORWARD.values()):
        if entry[2] is None or not entry[0].is_valid():
            continue
        try:
            entry[0].erase_status(FORWARD_STATUS_KEY)
        except Exception:
            traceback.print_exc()
    _FORWARD.clear()

# The page line while a destination of ours waits for Sublime to lay the
# document out (fresh-open landings, design 3, 2.4; his wording,
# 2026-11-17): the page the view SHOWS, then where it is going --
# "Page 1 / 71 (laying out; going to 56)". "; going to" is dropped when the
# two are one page ("Page 56 / 71 (laying out)"), and the shown page is a
# dash while the view's rows are no pages ("Page \u2013 / 71 (laying out;
# going to 56)"). This is its one home.
LAYING_OUT = "(laying out%s)"
GOING_TO = "; going to %d"
NO_PAGE = u"\u2013"

# The one last exit for a view whose layout never qualifies (design 3,
# 2.6): this long after the poll first reached the check for it, a place
# with the buffer ours and its rows laid becomes master's -- its owed
# place written once, silently. The rule is max(60 s, 3 x the longest
# fresh-open wait to the whole layout); the dev rig's third round
# (7b92262, 2026-11-17) measured the longest at 37.9-39.9 s (scan300: 400
# pages, 282 MB; scan150, 141 MB: 17.2 s; a 10,368-page 27 MB PDF was
# whole at on_ready): 3 x 39.9 s, rounded up.
LAST_EXIT_S = 120.0

# The longest the poll's font tick waits for the new layout to settle
# before its readings resume anyway (the fold, BS-4): big20k's re-layout
# after a change of font_size took 4-6 s (the fold's rig, RX).
REGEOMETRY_S = 10.0

# The drawn window (docs/PLAN.md, "The drawn window (prototype)"): Sublime
# lays out every phantom of a tab at each re-layout, ~0.2 ms each whatever
# its html (rig 2026-12-02), so one phantom per page held big20k 3.4-9.5 s
# per act. Only the pages near sight carry their own phantom: the pages are
# cut into aligned blocks of DRAW_BLOCK, and a block is DRAWN (each page its
# own phantom, as before) or a SPACER (one phantom on its first line, as
# tall as the block less its bare lines). A block is drawn while it meets
# [y - DRAW_ABOVE_VH * vh, y + DRAW_BELOW_VH * vh] around any live place's
# reader y (vh its viewport's height), and goes back to a spacer only once
# it is DRAW_KEEP_VH * vh from every place (hysteresis). Module constants,
# so a probe can set them; one rule for every document.
DRAW_BLOCK = 64
DRAW_ABOVE_VH = 2.0
DRAW_BELOW_VH = 3.0
DRAW_KEEP_VH = 6.0

# What a spacer shows: nothing (False), or its block's placeholder sheets
# with their gaps, as the drawn pages would, no title text (True): a drag
# of the scrollbar then shows pages, not the background, until the poll
# draws them (CM-8, A-M3). One switch. The rig's cost (F3, 2026-12-02):
# a composite of 64 sheets WITH titles 2.11 ms a phantom against a page's
# 0.30 (and every page's title rebuilt in Python), so the titles stay out;
# without them its Python is ~12 ms per zoom at 20,000 pages (the empty
# spacer's ~3), headless.
SPACER_SHEETS = True

# How much a measured row pitch or chrome must move before it is taken: a
# reading of rows agrees with the one in use to well under this.
PITCH_EPSILON = 0.001

# How far each drawn page of a run may stray from the run's mean chrome and
# the run still be read as laid out: a block Sublime has not laid out yet
# answers rows of its line height, nowhere near a page's span.
CHROME_SPREAD = 1.0

# How much of a spacer's height the true-up may correct it by: a residual
# past this is no rounding of Sublime's, but rows that are not this
# spacer's (a view laid out otherwise), and is not taken.
RESIDUAL_SHARE = 0.25

# How much of a section title the status bar will carry. A LaTeX section can
# be a sentence long, and the bar is shared with every other package. Cut by
# overlay.shorten, which the page titles share.
SECTION_COLS = 44

# The light-paper palette, which is what every one of these has always been.
# Named here so the two sets are declared side by side and neither can drift
# without the other being looked at.
LIGHT_PAPER_BANDS = {
    "all": BAND_ALL,
    "current": BAND_CURRENT,
    "pending": BAND_PENDING,
    "removing": BAND_REMOVING,
    "flash": BAND_FLASH,
}


def _page_edge(paper, surround, near=60):
    """A hairline for the page, or None where the paper already shows.

    `near` is a plain channel-sum distance rather than a luminance one: two
    colours a reader cannot tell apart are what matters here, and the case
    this exists for is the one where they are the SAME colour and the
    distance is zero.

    The line itself is derived from the PAPER, not from the surround -- the
    review's proposal had that backwards, and in the scheme appearances the paper
    is the background, so a surround-derived line would be invisible
    against the very thing it bounds. Dark paper takes a lighter line and
    light paper a darker one, both at low alpha: an edge is a boundary, not
    a frame.
    """
    if not paper or not surround:
        return None
    if sum(abs(a - b) for a, b in zip(paper, surround)) > near:
        return None
    return translucent_png((0, 0, 0, 70) if paper_is_light(paper)
                           else (255, 255, 255, 60))


def paper_is_light(paper):
    """Is `paper` on the light side? The mean of its channels, at 128: the
    one test the edge, the failed sheet and the marks' bands all use."""
    return sum(paper) / 3.0 >= 128


def _failed_paper(paper, shift=28):
    """The sheet shown by a page the backend could not draw.

    Until 2026-09-07 there wasn't one: `page_html` fell back to the ordinary
    placeholder, so a page that had FAILED and a page still on its way were
    the same blank rectangle -- and `self.failed` was read in exactly one
    place, to stop re-requesting it. A page that will never arrive looked
    exactly like one arriving in a moment, forever, and nothing said
    otherwise. (`write_buffer`'s docstring still claimed the page NUMBER was
    what a reader saw in that case. It stopped being true when the
    placeholder landed.)

    Derived from the PAPER by the same rule as `_page_edge`: light paper
    darkens, dark paper lightens. That makes it a visibly different sheet in
    all three modes without ever becoming the editor background -- which is
    what a hole in the document looks like, and this is a sheet that failed,
    not a gap.
    """
    if not paper:
        return None
    step = -shift if paper_is_light(paper) else shift
    return tuple(max(0, min(255, c + step)) for c in paper)


# How much of one tool's reason the console line carries. A reason is one
# line of stderr and normally a few words ("too many separations"); this is
# only the bound on one that is not, so six pages with six different
# reasons still make a line that can be read.
REASON_CHARS = 100
_EXIT_TAIL_RE = re.compile(r" \(exit \d+\)$")


def _could_not_render(missing, reasons=None):
    """The console line for pages that did not arrive, with no exception.

    `missing` is 1-based and sorted; `reasons` maps a 1-based page to what
    its tool said (renderer.failure_reason). Pages are grouped by reason in
    the order they first appear, so each reason is said once and names its
    own pages: "pages 3, 5: too many separations; page 4: timed out after
    120s". Without any reason the line is the one the status bar shows.
    """
    shown = missing[:6]
    reasons = reasons or {}

    def pages(group):
        return "page%s %s" % ("" if len(group) == 1 else "s",
                              ", ".join(str(p) for p in group))

    if not any(reasons.get(p) for p in shown):
        return "PdfPane: could not render " + pages(shown)
    groups = {}                         # reason -> pages, in first-seen order
    for p in shown:
        groups.setdefault(reasons.get(p) or None, []).append(p)
    parts = []
    for reason, group in groups.items():
        if reason is None:
            continue
        if len(reason) > REASON_CHARS:
            # A " (exit 9)" that wsl.exe's status put at the end is the one
            # sign of a kill on that route (renderer.failure_reason): the
            # cut takes the words before it, never it.
            tail = _EXIT_TAIL_RE.search(reason)
            tail = tail.group(0) if tail else ""
            reason = reason[:REASON_CHARS - 3 - len(tail)] + "..." + tail
        parts.append("%s: %s" % (pages(group), reason))
    if None in groups:                  # the pages whose tool said nothing
        parts.append(pages(groups[None]))
    return "PdfPane: could not render " + "; ".join(parts)


def band_palette(dark_paper):
    """The painted bands, tuned for the paper they will lie on."""
    return DARK_PAPER_BANDS if dark_paper else LIGHT_PAPER_BANDS


def bands_on(paper):
    """The palette for bands that lie on `paper`, (r, g, b)."""
    return band_palette(not paper_is_light(paper))


def assumed_paper(tint, invert):
    """The paper a render of this identity is taken to show where its
    pixels were not read (renderer.png_paper gave None): the scheme's paper
    for a tinted one, black for an inverted one, PAPER for the original."""
    if tint is not None:
        return ((tint[1] >> 16) & 255, (tint[1] >> 8) & 255, tint[1] & 255)
    return (0, 0, 0) if invert else PAPER

VIEWERS = {}                    # view id -> Viewer


class _SharedBuffer:
    """What the Viewers of one buffer share.

    A clone -- File > New View into File, or a second view of one PDF
    restored after a restart -- is a second view on the same buffer, and it
    has no Viewer: one live Viewer per buffer (NO-TWIN: one key per buffer,
    attach's _drawn_already, and every heir's Viewer made after the old one
    closed). The text is the buffer's, so the find
    panel's host line is too. Kept per Viewer, each took the other's suffix
    for a foreign buffer and rewrote it (review of 2026-09-13, point 7).

      host        (page, suffix text) of the host line, or None
      generation  bumped by every edit of ours to the buffer: a Viewer's
                  cached line starts are fresh only at the generation they
                  were read at, since a clone's move of the host line to
                  another page keeps the buffer's size
      busy        up while any Viewer of the buffer edits it or parks: an
                  edit through one view moves the selection in the other,
                  whose event must not be read as a landing (Viewer.busy)
      owner       the id of the view the host line was laid for: only there
                  does a landing mean anything. A clone's find is laid by
                  the tab's Viewer for the clone (design 2.6b), and clones
                  in two windows can search the same query, so neither the
                  Viewer nor the suffix's text can tell whose it is
      decoys      the decoys laid on the host line (decoys.Layout), for
                  `owner`: one per buffer, with the line it describes
      rewrites    bumped by every rewrite of the whole buffer; a clone's
                  Viewer sees it and pushes its phantoms again, which the
                  rewrite moved with the old text (Viewer.poll)
      lost_owner  the owner of a host line a repair took away, until that
                  view's Viewer has asked its find wiring to lay it again
                  (Viewer._relay_if_mine): a clone's repair must not take
                  the line for itself (step 6)
      wrote       the page count the last write_buffer of any Viewer of the
                  buffer wrote, or None before the first: with `host`, what
                  PdfPane last put in the buffer (VI', v3.14). The buffer's,
                  so a twin's rewrite is not taken for a read's bytes (F6)
    """
    __slots__ = ("host", "generation", "busy", "owner", "decoys", "rewrites",
                 "lost_owner", "wrote")

    def __init__(self):
        self.host = None
        self.generation = 0
        self.busy = 0
        self.owner = None
        self.decoys = None
        self.rewrites = 0
        self.lost_owner = None
        self.wrote = None


_SHARED = {}                    # buffer key -> _SharedBuffer

# The note panels open on a buffer's marks, by window (M10, K5): the
# buffer's, not a Viewer's, and kept past its Viewers -- a panel opened in
# a tab that then closed onto its clone is rebased by the heir's flush,
# whose Viewer is made after the closing one is gone (review F6 (b)). Gone
# with the buffer's last view.
_PANELS = {}                    # buffer key -> {window id: NotePanel}


def _line_top(view, line):
    """The layout y where `line` starts in `view`, as that view lays it."""
    return view.text_to_layout(view.text_point(line, 0))[1]


def _round_px(y):
    """A layout y rounded to a whole px, halves up: where a block boundary
    sits (the drawn window's spacers), the same every time."""
    return float(math.floor(float(y) + 0.5))


def _line_at(view, n, above):
    """The last of the first `n` lines whose row top in `view` passes
    `above` (0 if none does): row tops grow down the buffer, so a binary
    search, O(log n) calls -- one call per page does not survive 10,000
    pages (layout.py)."""
    low, high = 0, n - 1
    while low < high:
        middle = (low + high + 1) // 2
        if above(_line_top(view, middle)):
            low = middle
        else:
            high = middle - 1
    return low


def select_panel_text(widget):
    """An input panel's text selected, so what he types next replaces it. A
    panel opens with its caret at the end and nothing selected (the rig's
    input panels, 4215, 2026-11-06), so a typed character is added to the
    text: page 10 and 150 read "10150" (NO-CLONE3, FINDING 5)."""
    try:
        widget.sel().clear()
        widget.sel().add(sublime.Region(0, widget.size()))
    except Exception:
        pass                    # a widget is a view, but not our view


def _drawn_already(view):
    """Has a live Viewer of this view's buffer laid its pages already? Then a
    second must not: phantoms being the buffer's, it would lay every page
    again (design 2.6). No route makes one -- one key per buffer (NO-TWIN),
    and every heir's Viewer comes after the old one closed -- so attach
    checks it."""
    key = _buffer_key(view)
    return any(other._shared_key == key and live(other.view)
               for other in list(VIEWERS.values()))


def _buffer_key(view):
    """The buffer behind `view`. Every View answers buffer_id(); a probe's
    fake that does not shares its buffer with no other view."""
    buffer_id = getattr(view, "buffer_id", None)
    if buffer_id is None:
        return ("view", view.id())
    return ("buffer", buffer_id())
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
# What the published discovery said beside its backend (R3-3), published
# with it under _discovery_lock and carried with it: the trouble entries
# (renderer.detect_backend's), the key that run was given (None for a
# result published without one), when it looked, and two strings computed
# once from them -- why the backend is not MuPDF (_mutool_why, R3-4) and
# the bar note's part (_bar_trouble, R3-5) -- so no poll computes them.
_tool_trouble = ()
_published_key = None
_looked_at = None
_mutool_why = ""
_bar_trouble = ""
_tick_lock = threading.Lock()

# The synctex binary is discovered separately and lazily: it is not a
# renderer, most documents never need it, and probing for it at startup would
# add subprocesses to the path every PDF takes.
_synctex_spec = None
_synctex_probed = False
_synctex_lock = threading.Lock()
# The probe's three results (find-all 8.2, v3.15, L3): "present" and
# "absent" are cached for the session (a settings change drops them,
# forget_synctex); a FAILED probe is not, and its short reason is kept here
# for what a list and a status line say. `_synctex_probing` is the Event of
# the one probe running (L9). A WSL synctex's distribution is renderer's
# one cache (default_distro, F15 C4), asked where a path needs it.
_synctex_failed = None
_synctex_probing = None
_synctex_last = None        # the last probe's own (state, spec, reason)
#: The set synctex_path's trouble entry (renderer's shape) beside a
#: "failed" or "absent" result, or None: it lives as long as the result it
#: explains (R3-3).
_synctex_refused = None
#: Bumped by forget_synctex (a settings change): a Viewer's "the load's probe
#: found no synctex" counts only within the generation that said it, so a
#: changed synctex_path is probed again (find-all v3.15, the coordinator's
#: call on Y8).
_synctex_gen = 0
#: How long a worker waits for another caller's probe: the probe's own
#: timeout per candidate, a few candidates.
SYNCTEX_PROBE_WAIT = 90.0


def settings():
    return sublime.load_settings(SETTINGS_FILE)


# ------------------------------------------------ the page's appearance
#
# One setting, `page_appearance` (hue design rev4, his decisions of
# 2026-11-28: "it is the appearance of the page"; five values). Global:
# every PDF tab shows it, as every view shows Preferences' color_scheme.
# The selector (pdfpane.PdfPaneSelectAppearanceCommand) previews a value by
# `preview_appearance`, never through the settings object, and writes the
# chosen one with save_settings_safely. The key-binding command has no
# memory: a value, a cycle through listed values, or original <-> scheme.
# `invert` and `invert_style`, the keys before it, are not read: one
# console line says so where a file still has them.

APPEARANCE_SETTING = "page_appearance"
OLD_APPEARANCE_KEYS = ("invert", "invert_style")
#: The key-binding command without an argument switches between these.
TOGGLED = (ORIGINAL, SCHEME)

_previewed = [None]                     # the selector's highlighted value
_confirmed = [None]                     # Enter pressed on it, run() to come
_seen_choice = [None]                   # the setting at the last callback
_said_appearance = set()                # unknown values already said
_said_old_keys = [False]


def chosen_appearance():
    """The value the reader chose: the setting, one of APPEARANCES. Anything
    else is "original", said once on the console."""
    value = settings().get(APPEARANCE_SETTING, ORIGINAL)
    if value in APPEARANCES:
        return value
    if repr(value) not in _said_appearance:
        _said_appearance.add(repr(value))
        print("PdfPane: page_appearance %r is not one of %s; the pages are "
              "shown as \"original\"" % (value, ", ".join(APPEARANCES)))
    return ORIGINAL


def shown_appearance():
    """What the pages show now: the selector's preview, else the choice."""
    return _previewed[0] or chosen_appearance()


def in_sight(view):
    """Is `view` a selected sheet of its group (C28, C45): on screen.
    Side-by-side tabs and Split View are selected sheets."""
    window = view.window() if view is not None else None
    if window is None:
        return False
    try:
        group, _index = window.get_view_index(view)
        sheet = view.sheet()
        if group < 0 or sheet is None:
            return False
        return any(other.id() == sheet.id()
                   for other in window.selected_sheets_in_group(group))
    except Exception:
        traceback.print_exc()
        return False


def select_in_group(window, group, wanted):
    """`window.select_sheets` with every group's selection as it is and only
    `group`'s set to `wanted`, so it holds whether Sublime sets the groups
    named or the whole window (find-all finding 16; rig Q-SG). It leaves the
    keyboard wherever Sublime puts it, which varies (rig): a focus_view
    follows."""
    window.select_sheets([sheet for each in range(window.num_groups())
                          for sheet in (wanted if each == group else
                                        window.selected_sheets_in_group(each))])


def _sheet_buffer(sheet):
    """The buffer id a sheet shows, or None for a sheet with no view (an
    image, an HTML sheet)."""
    shown = sheet.view()
    return shown.buffer_id() if shown is not None else None


def focus_keeping_selection(window, view, join_one=False):
    """`window.focus_view(view)` that keeps the sheets selected side by side
    in `view`'s group (item 084). focus_view on a sheet that is not selected
    collapses its group's multi-selection to that sheet; on a selected one it
    keeps it (rig UI-F, 4215). So where `view` is hidden behind two or more
    selected sheets it joins them first -- the results tabs' rule
    (select_sheets with every group's selection, then focus_view) -- and
    where it is selected, or its group shows one sheet, this is focus_view
    alone, as before. `join_one`: it joins one selected sheet too (Find
    All's reopen, which joins the pressing tab's selection, R5; forward
    search, the PDF beside its .tex, openinpdf rev 3).

    A view never joins beside another view of its own buffer: it takes that
    one's place, so a hidden tab brought forward beside its own Split View
    clone shows the PDF once (review F4)."""
    sheet = view.sheet()
    group = window.get_view_index(view)[0]
    if sheet is not None and group >= 0:
        selected = list(window.selected_sheets_in_group(group))
        if len(selected) > (0 if join_one else 1) \
                and sheet.id() not in {each.id() for each in selected}:
            buffer = view.buffer_id()
            kept = [each for each in selected
                    if _sheet_buffer(each) != buffer]
            select_in_group(window, group, kept + [sheet])
    window.focus_view(view)


#: The view setting that marks one of Find All's results tabs; matches.py's
#: TAB_SETTING is this one (review round 3, N2).
RESULTS_TAB_SETTING = "pdf_pane_matches_tab"


def open_source(window, path, line, column, pdf_buffer):
    """Inverse search's and Find All's source link's open: `path` at
    `line`:`column`, through Sublime's open_file with ENCODED_POSITION in
    every case, so the caret lands there.

    Measured (dev rig L1-L4, 4215 + 4213, PdfPane loaded or not): on a file
    selected beside the PDF open_file keeps the selection; on a file open
    but hidden, or not open, it collapses the group to that file alone, and
    the PDF leaves the screen. His decision (2026-11-29): a jump to the
    source NEVER lets the PDF leave the screen. So where the active group's
    selection holds a view of the PDF `pdf_buffer`, one rule:
      - views of the PDF and Find All's results tabs are never replaced and
        stay selected;
      - with exactly one other selected sheet (the .tex), the source takes
        its place: source | PDF, the PDF where it was, the replaced file a
        tab behind them;
      - with none, or two or more, the source joins as one more pane just
        left of the PDF (the leftmost view of it).
    The group is the active one; where its selection holds no view of the
    PDF, the group of the source's own hidden tab when that one's does, or,
    for a source not open, the first group showing a view of the PDF, where
    it then opens (_pdf_group, review P1). A file open but hidden is
    selected first, so open_file lands on a selected sheet; a file not open
    is opened (its collapse) and then selected. Unchanged, as open_file
    always was: the file selected already, the file open in another group
    than that one, no view of the PDF selected in any group concerned."""
    spec = "%s:%d:%d" % (path, line, column)
    existing = window.find_open_file(path)
    active = window.active_group()
    group, selected, pdfs = _pdf_group(window, active, existing, pdf_buffer)
    if not pdfs:
        return window.open_file(spec, sublime.ENCODED_POSITION)
    others = [each for each in selected
              if each not in pdfs and not _is_results_tab(each)]
    replaced = others[0] if len(others) == 1 else None
    if existing is not None and (
            existing.buffer_id() in {_sheet_buffer(each) for each in selected}
            or window.get_view_index(existing)[0] != group):
        return window.open_file(spec, sublime.ENCODED_POSITION)

    def placed(source):
        if replaced is not None:
            _take_side(window, group, source, replaced, pdfs[0])
        else:
            _left_of(window, group, source, pdfs[0])
        select_in_group(window, group, [source.sheet()] + [
            each for each in selected if each is not replaced])

    if existing is not None:
        placed(existing)
        source = window.open_file(spec, sublime.ENCODED_POSITION)
    else:
        source = window.open_file(spec, sublime.ENCODED_POSITION) \
            if group == active else \
            window.open_file(spec, sublime.ENCODED_POSITION, group)
        if source is None or source.sheet() is None \
                or window.get_view_index(source)[0] != group:
            return source
        placed(source)
    window.focus_view(source)
    return source


def _pdf_group(window, active, existing, pdf_buffer):
    """(group, its selected sheets, those that are views of the PDF) for
    open_source's rule: the active group when its selection holds a view of
    the PDF; else the group of the source's own tab when that group's does
    (a results tab or the panel in another group, the source hidden behind
    the PDF: review P1); else, for a source not open, the first group whose
    selection holds a view of the PDF, where it then opens. No PDF in sight:
    ([], []) under the active group."""
    def shown(group):
        selected = list(window.selected_sheets_in_group(group)) \
            if group >= 0 else []
        return selected, [each for each in selected
                          if _sheet_buffer(each) == pdf_buffer]
    selected, pdfs = shown(active)
    if pdfs:
        return active, selected, pdfs
    if existing is not None:
        candidates = [window.get_view_index(existing)[0]]
    else:
        candidates = range(window.num_groups())
    for group in candidates:
        selected, pdfs = shown(group)
        if pdfs:
            return group, selected, pdfs
    return active, [], []


def _is_results_tab(sheet):
    """Is `sheet` one of Find All's results tabs?"""
    shown = sheet.view()
    return shown is not None \
        and bool(shown.settings().get(RESULTS_TAB_SETTING))


def _tab_index(window, sheet):
    """`sheet`'s index in its group: a view's by get_view_index, an image's
    by get_sheet_index."""
    shown = sheet.view()
    return window.get_view_index(shown)[1] if shown is not None \
        else window.get_sheet_index(sheet)[1]


def _left_of(window, group, source, pdf):
    """`source` moved in `group` to just left of the sheet `pdf`, unless it
    is there."""
    at = window.get_view_index(source)[1]
    stays = _tab_index(window, pdf)
    if at != stays - 1:
        window.set_view_index(source, group, stays if at > stays else stays - 1)


def _take_side(window, group, source, replaced, pdf):
    """`source` moved in `group` to the sheet `replaced`'s side of the sheet
    `pdf` when it lies on the other one, so the pair keeps the PDF where it
    was drawn."""
    at = window.get_view_index(source)[1]
    gone = _tab_index(window, replaced)
    stays = _tab_index(window, pdf)
    if (at < stays) != (gone < stays):
        window.set_view_index(source, group, gone)


def focus_left_the_list(view):
    """A view that is not a widget took the focus while a preview is in
    force: the list is gone or out of focus. Measured on 4215 (hue rev3,
    L1): a click into the view, focus moving to another window and the
    list's window closing call no cancel(); ctrl+p, hide_overlay,
    backspace and Escape do. So the preview ends here too -- but not
    between Enter's confirm() and its run(), where Sublime activates the
    view (rev4, L10): that preview is about to be the choice."""
    if _previewed[0] is None or _confirmed[0] is not None:
        return
    try:
        if view.element() is not None:
            return              # the list's own input, or another widget
    except Exception:
        return
    try:
        preview_appearance(None)
    except Exception:
        traceback.print_exc()


def preview_appearance(value):
    """The selector's preview (None: the choice again). Not a setting:
    nothing is written, no settings callback runs, and a save_settings of
    the file from elsewhere cannot persist a value only previewed. Only the
    tabs in sight are redrawn, and so at its end: any other tab's activation
    ends the preview first (on_activated -> focus_left_the_list), so a tab
    out of sight never took it."""
    if value is not None and value not in APPEARANCES:
        return
    _confirmed[0] = None
    if _previewed[0] == value:
        return
    _previewed[0] = value
    restyle_all(in_sight_only=True)


def appearance_settings_changed():
    """The settings callback's part: a moved `page_appearance` ends any
    preview (a list closed without cancel() must not shadow a hand edit),
    and an old key is said once."""
    chosen = chosen_appearance()
    if _seen_choice[0] is not None and chosen != _seen_choice[0]:
        _previewed[0] = None
    _seen_choice[0] = chosen
    if not _said_old_keys[0]:
        old = [key for key in OLD_APPEARANCE_KEYS if settings().has(key)]
        if old:
            _said_old_keys[0] = True
            print("PdfPane: %s %s no longer read; what the pages look like "
                  "is \"page_appearance\": original, scheme, readable, invert or auto"
                  % (" and ".join('"%s"' % key for key in old),
                     "is" if len(old) == 1 else "are"))


def user_settings_broken():
    """Why the reader's own User/PdfPane.sublime-settings must not be
    saved over, or None (it parses, or there is none). Measured on 4215
    (hue rev3, L2): over a file that does not parse, save_settings comments
    out every line the reader wrote and appends the key. Read as Sublime
    reads it (rev4, L7): UTF-8 with or without a BOM."""
    path = os.path.join(sublime.packages_path(), "User", SETTINGS_FILE)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except ValueError:
        return "it is not UTF-8"
    try:
        sublime.decode_value(text)
    except ValueError as e:
        return str(e) or "it does not parse"
    return None


def save_settings_safely():
    """save_settings(SETTINGS_FILE), unless the reader's file must not be
    saved over: None when saved, else the words for the bar's LAST line
    (the caller's own line carries them: the bar holds one message)."""
    broken = user_settings_broken()
    if broken is None:
        sublime.save_settings(SETTINGS_FILE)
        return None
    return ("not saved: User/%s has an error (%s); this holds until "
            "Sublime restarts" % (SETTINGS_FILE, broken))


def choose_appearance(value):
    """The selector's Enter and the key-binding command: the setting,
    written (save_settings_safely), the tabs in sight redrawn (the rest at
    their activation). (True, None) when saved, (True, words) when not
    saved and why, (False, words) for a value that is not one of
    APPEARANCES."""
    if value not in APPEARANCES:
        return False, ("page appearance %r is not one of %s"
                       % (value, ", ".join(APPEARANCES)))
    _seen_choice[0] = value
    _confirmed[0] = None
    settings().set(APPEARANCE_SETTING, value)
    unsaved = save_settings_safely()
    # The settings callback redraws too; this does not wait on it, and a
    # second restyle that finds nothing moved is a comparison.
    _previewed[0] = None
    restyle_all(in_sight_only=True)
    return True, unsaved


def next_appearance(cycle=None):
    """The key-binding command's value: the one after the setting in
    `cycle` (its first when the setting is not in it), or with no cycle
    original <-> scheme. None for a cycle that is not a list of values."""
    chosen = chosen_appearance()
    if cycle is None:
        return TOGGLED[1] if chosen == TOGGLED[0] else TOGGLED[0]
    if not isinstance(cycle, list) or not cycle or \
            not all(value in APPEARANCES for value in cycle):
        return None
    if chosen not in cycle:
        return cycle[0]
    return cycle[(cycle.index(chosen) + 1) % len(cycle)]


def resolve_for(value, style, backend):
    """renderer.resolve_appearance on a tab's style: (drawn, why)."""
    return resolve_appearance(
        value, parse_color(style.get("background"), (48, 56, 65)),
        parse_color(style.get("foreground"), (216, 222, 233)), backend)


def _tool_overrides():
    """Explicit tool paths from the settings file.

    Only one Poppler key is exposed (`pdftoppm_path`), because someone with
    one Poppler binary has the others beside it; deriving the siblings
    beats asking for paths that must agree. pdftocairo is one of them, for
    printing only (renderer._POPPLER_PRINT_TOOLS). The siblings are on the
    override's own side (R.sibling_paths: inside WSL for a WSL path), each
    a ToolPath naming pdftoppm_path, so a failing one is said under the
    setting the user wrote (toolpath F4). On the UI thread (the settings
    callback): nothing here spawns, and a WSL path touches no file.
    """
    s = settings()
    overrides = {}
    mutool = (s.get("mutool_path") or "").strip()
    if mutool:
        overrides["mutool"] = R.ToolPath(mutool, "mutool_path")
    pdftoppm = (s.get("pdftoppm_path") or "").strip()
    if pdftoppm:
        overrides["pdftoppm"] = R.ToolPath(pdftoppm, "pdftoppm_path")
        for name, sibling in R.sibling_paths(
                pdftoppm, ("pdfinfo", "pdftotext", "pdftocairo")).items():
            overrides[name] = R.ToolPath(sibling, "pdftoppm_path", pdftoppm)
    return overrides



def backend():
    """This system's own side's Backend (on Windows: the drive PDFs'), or
    None if its discovery has not finished (or found nothing --
    backend_error() says which). A PDF's own is backend_for(path)."""
    return _backend


def backend_error():
    return _backend_error


# ------------------------------------------------------------ the tool map
#
# Design rev 10.1 (~/.claude-scratch/pdfpane/tool-map/design.md and the
# revs it keeps), step 4, the core: each PDF's tools are its location's
# (R-LOC, renderer.location). Each location has its own discovery -- its
# key, its run, its published answer and its waiters (R-LOOK, the rev-8
# R-WAIT: master's machinery, keyed per location) -- looked up only when
# this generation first needs it (an open, a wake, a heir, a restore) and
# on a settings change whose key for it changed. THIS system's own side is
# the location the module's globals above hold, as they always did (the
# harness's seams and the reload's carry name them); each WSL distribution
# on Windows is one _Location in _LOCATIONS. Off Windows there is only the
# first, and nothing here changes what it does.


class _Location:
    """One WSL distribution's discovery, as the globals above are this
    system's: `key` its casefold name (renderer.location), `name` as a
    path spelled it (wsl.exe's `-d` ignores case), the run's state and the
    published answer."""

    def __init__(self, key, name):
        self.key = key
        self.name = name
        self.backend = None
        self.error = None
        self.started = False
        self.run_key = None
        self.waiters = []
        self.trouble = ()
        self.published_key = None
        self.looked_at = None
        self.mutool_why = ""
        self.bar_trouble = ""
        self.share = None
        self.verdicts = ()
        self.cross_distro = None
        # R-PICK (rev 10.1 §1.5): its runs, counted as they start, and the
        # run its published answer is of.
        self.run_gen = 0
        self.published_gen = 0
        # Its synctex probe's state, as the synctex globals are this
        # system's (synctex_probe).
        self.sync_spec = None
        self.sync_probed = False
        self.sync_failed = None
        self.sync_refused = None
        self.sync_gen = 0
        self.sync_probing = None
        self.sync_last = None
        self.sync_key = None


def _module_slot(name):
    """A property over this module's global `name`: the native location's
    state is the globals (_Native), so one code reads either kind."""
    return property(lambda self: globals()[name],
                    lambda self, value: globals().__setitem__(name, value))


class _Native(_Location):
    """This system's own side: the module's globals, as _Location's fields.
    On Windows, the drive PDFs' and the network shares' location."""

    key = R.NATIVE
    name = ""
    backend = _module_slot("_backend")
    error = _module_slot("_backend_error")
    started = _module_slot("_discovery_started")
    run_key = _module_slot("_discovery_key")
    waiters = _module_slot("_discovery_waiters")
    trouble = _module_slot("_tool_trouble")
    published_key = _module_slot("_published_key")
    looked_at = _module_slot("_looked_at")
    mutool_why = _module_slot("_mutool_why")
    bar_trouble = _module_slot("_bar_trouble")
    share = _module_slot("_share")
    verdicts = _module_slot("_verdicts")
    cross_distro = _module_slot("_cross_distro")
    run_gen = _module_slot("_run_gen")
    published_gen = _module_slot("_published_gen")
    sync_spec = _module_slot("_synctex_spec")
    sync_probed = _module_slot("_synctex_probed")
    sync_failed = _module_slot("_synctex_failed")
    sync_refused = _module_slot("_synctex_refused")
    sync_gen = _module_slot("_synctex_gen")
    sync_probing = _module_slot("_synctex_probing")
    sync_last = _module_slot("_synctex_last")
    sync_key = _module_slot("_synctex_key")

    def __init__(self):
        pass


#: The native location's answer for a PDF on a network share (Windows
#: only: WSL cannot reach one, R-CROSS RL4), as (backend, error), or None
#: when it is the same as the drive PDFs'; its verdicts (R-VERDICT); the
#: default distribution its cross step named, whose entries its key reads.
_share = None
_verdicts = ()
_cross_distro = None
#: This system's discovery runs, counted as they start, and the one its
#: published answer is of (R-PICK).
_run_gen = 0
_published_gen = 0
#: The key the native synctex answer was probed under (synctex_probe).
_synctex_key = None

_NATIVE = _Native()
#: Each WSL distribution's _Location by its casefold name; made at its
#: first need, on the UI thread.
_LOCATIONS = {}


def location_of(path):
    """The _Location of `path`'s PDF (R-LOC): a WSL distribution's on
    Windows, else this system's own side. renderer.location is read through
    the module, so a harness may give a path a distribution."""
    key, name = R.location(path or "")
    return location_named(key, name)


def location_named(key, name=None):
    """The _Location of casefold `key` (R.NATIVE: this system's), made at
    its first need with `name`, as a path spells it."""
    if key == R.NATIVE:
        return _NATIVE
    state = _LOCATIONS.get(key)
    if state is None:
        state = _LOCATIONS[key] = _Location(key, name or key)
    return state


def all_locations():
    """This system's location, then every WSL distribution's made so far."""
    return [_NATIVE] + list(_LOCATIONS.values())


def answered(state):
    """Has `state`'s discovery published an answer (a backend or none)?"""
    return state.backend is not None or state.error is not None


def backend_for(path):
    """The Backend `path`'s PDF opens with: its location's published one
    (every Viewer is made on it, the tool map's §3), the network share's
    on Windows (R-CROSS); None when that location has not answered or
    found none."""
    state = location_of(path)
    if state.share is not None and R.on_share(path):
        return state.share[0]
    return state.backend


def error_for(path):
    """Why `path`'s location found no backend, or None."""
    state = location_of(path)
    if state.share is not None and R.on_share(path):
        return state.share[1]
    return state.error


def answered_for(path):
    """Has `path`'s location answered?"""
    return answered(location_of(path))


def no_renderer_for(path):
    """Has `path`'s location answered, with none? reader_state's read for
    one PDF: not "not discovered yet", which waits (RT2-1)."""
    return answered_for(path) and backend_for(path) is None


def _map_said(setting, why):
    """One console line for a map that is not used as written (R-VALID),
    once per value: a settings callback re-reads it at every save of the
    file."""
    if (setting, why) not in _MAP_SAID:
        _MAP_SAID.add((setting, why))
        print("PdfPane: %s %s" % (setting, why))


_MAP_SAID = set()
#: The tool map's three maps, by the tool each names (R-VALID).
MAP_SETTINGS = {"mutool": "wsl_mutool_paths",
                "pdftoppm": "wsl_pdftoppm_paths",
                "synctex": "wsl_synctex_paths"}


def wsl_map(setting):
    """One `wsl_*_paths` map as R-VALID reads it: {casefold name: (the key
    as written, its value stripped)}. Off Windows every one is ignored
    (R-LOC), with one line when it is set; a value that is not an object,
    a member that is not a string, and the second of two keys that differ
    only in case (X-MAP-CASE: the first wins) are ignored with one line
    each. On the UI thread or a worker: it reads the settings only."""
    value = settings().get(setting)
    if not value:
        return {}
    if sys.platform != "win32":
        _map_said(setting, "is read on Windows only, for PDFs inside WSL; "
                  "it is ignored here")
        return {}
    if not isinstance(value, dict):
        _map_said(setting, 'must be an object, like {"Debian": '
                  '"/usr/bin/%s"}; it is ignored' % setting[4:-6])
        return {}
    out = {}
    for key, member in value.items():
        if not isinstance(member, str):
            _map_said(setting, "has a %s entry that is not a string (%r); "
                      "it is ignored" % (key, member))
            continue
        fold = key.casefold()
        if fold in out:
            _map_said(setting, "names %s twice (%s and %s); the first is used"
                      % (fold, out[fold][0], key))
            continue
        out[fold] = (key, member.strip())
    return out


def _entry_overrides(name, distro):
    """`distro`'s entries for mutool and pdftoppm, with the Poppler
    siblings on their side, as ToolPaths naming the map and the entry
    (R-CAND for X)."""
    overrides = {}
    for tool in ("mutool", "pdftoppm"):
        setting = MAP_SETTINGS[tool]
        key, value = wsl_map(setting).get(distro.casefold(), (None, ""))
        if not value:
            continue
        overrides[tool] = R.ToolPath(value, setting, entry=key)
        if tool == "pdftoppm":
            for sibling, path in R.sibling_paths(
                    value, ("pdfinfo", "pdftotext", "pdftocairo")).items():
                overrides[sibling] = R.ToolPath(path, setting, value,
                                                entry=key)
    return overrides


def _plain(overrides):
    """Overrides as a key's plain pairs."""
    return tuple(sorted((name, str(path)) for name, path in overrides.items()))


def _plan(state):
    """(plan, key) of `state`'s lookup (renderer.resolve's plan), its
    settings read once, here (F14). The key holds every setting the lookup
    reads (R-LOOK, W2): this system's side reads "backend", mutool_path and
    pdftoppm_path -- off Windows exactly the key it always had -- and on
    Windows the entries of the default distribution its last answer named
    (the cross step's); X reads "backend", its own entries and the Windows
    paths (its native cross candidates)."""
    preference = settings().get("backend", "auto")
    if state.key == R.NATIVE:
        own = _tool_overrides()
        plan = {"preference": preference, "distro": None, "own": own}
        key = (preference, _plain(own))
        if sys.platform == "win32":
            maps = {}
            for tool in ("mutool", "pdftoppm"):
                for fold, (written, value) in wsl_map(
                        MAP_SETTINGS[tool]).items():
                    maps.setdefault(fold, (written, {}))[1][tool] = value
            plan["maps"] = maps
            key = key + (_cross_part(maps, state.cross_distro),)
        return plan, key
    own = _entry_overrides(state.key, state.name)
    cross = {name: path for name, path in _tool_overrides().items()
             if not R.is_wsl_override(str(path))}
    plan = {"preference": preference, "distro": state.name, "own": own,
            "cross": cross}
    return plan, (preference, _plain(own), _plain(cross))


def _cross_part(maps, distro):
    """The part of this system's key the cross step read: the named
    default distribution's entries, or None when none was named."""
    if not distro:
        return None
    _written, values = maps.get(distro.casefold(), (None, {}))
    return tuple(sorted(values.items()))


def discover_backend(force=False):
    """Start this system's own discovery (discover_for)."""
    discover_for(_NATIVE, force)


def discover_all(force=False):
    """A settings change: every location this generation has looked up
    looks again when its key changed (R-LOOK b); a location never needed
    is not looked up -- on Windows this system's side neither (its lookup
    may spawn in WSL's default distribution). Off Windows this system's
    side starts as it always did."""
    for state in all_locations():
        if state.started or (state.key == R.NATIVE
                             and sys.platform != "win32"):
            discover_for(state, force)


def discover_for(state, force=False):
    """Start `state`'s discovery on a worker thread. Idempotent.

    `force` re-runs it, but only if the settings that feed it actually
    changed: Sublime fires the settings callback on every save of the file,
    and discovery is several subprocesses (master's guard, per location).
    """
    plan, key = _plan(state)
    with _discovery_lock:
        if state.started and (not force or key == state.run_key):
            return False
        state.started = True
        state.run_key = key
        state.run_gen += 1
    threading.Thread(target=_discover, args=(key, plan, state),
                     daemon=True).start()
    return True


def _discover(key, plan, state=_NATIVE):
    resolution = None
    error = None
    try:
        resolution = resolve(plan)
    except R.RendererError as e:
        # PdfPane's own sentence, as it is; one with no message is named
        # by its class (clipboard.error_text), never an empty line.
        error = str(e) or clipboard.error_text(e)
    except Exception as e:                  # a broken PATH, a dead wsl.exe
        error = clipboard.error_text(e)     # no dangling ": " (089)
    if resolution is None:
        resolution = R.Resolution(None, error, [], [])
    sublime.set_timeout(
        lambda: _discovered_at(state, resolution, key, plan), 0,
        late_line=lambda: _a_command_waits(state))


def _discovered_at(state, resolution, key, plan):
    """A location's discovery's answer, on the UI thread: published unless
    a newer run took the key since this one started (R3-3, S3)."""
    _publish_for(state, resolution.backend, resolution.error,
                 resolution.trouble, key, newest_only=True,
                 resolution=resolution, plan=plan)


def _discovered(found, error, trouble=(), key=None, looked_at=None):
    """This system's discovery's answer, on the UI thread: published,
    unless a newer discovery took the key since this one was started (R3-3,
    S3): that one publishes and drains the waiters, so this one does
    neither. `key` None (a harness's own answer) publishes as it is."""
    _publish(found, error, trouble, key, looked_at, newest_only=True)


def _publish(found, error, trouble=(), key=None, looked_at=None,
             newest_only=False):
    """Publish this system's backend (_publish_for): _discovered's, and
    take_backend's with no stale check (F15, C21)."""
    _publish_for(_NATIVE, found, error, trouble, key, looked_at, newest_only)


def _publish_for(state, found, error, trouble=(), key=None, looked_at=None,
                 newest_only=False, resolution=None, plan=None):
    """Publish a location's backend and what discovery said beside it, and
    drain its waiters. `newest_only` drops it when `key` is not the latest
    one. With the run's `resolution`: its share answer and its verdicts,
    and -- this system's side on Windows -- the default distribution its
    cross step named, whose entries its key reads from now on (R-LOOK)."""
    trouble = tuple(tuple(entry) for entry in trouble or ())
    # Publishing the answer and draining the waiters has to be one atomic
    # step. Assigning outside the lock leaves a window where with_backend()
    # has already read "no answer yet" but has not yet appended itself: its
    # callback then lands in a list nobody drains again, and because
    # discovery is flagged as started nothing re-runs it. The tab just never
    # opens, with no status line and no console output. The window is widest
    # during startup, i.e. exactly when the first PDF of a session is opened.
    with _discovery_lock:
        if newest_only and key is not None and key != state.run_key:
            return
        # The latest run's answer (or one published as it is): R-PICK's
        # generation, which a pick waits for.
        state.published_gen = state.run_gen
        state.backend, state.error = found, error
        state.trouble = trouble
        state.share = getattr(resolution, "share", None)
        state.verdicts = tuple(tuple(verdict) for verdict in
                               getattr(resolution, "verdicts", None) or ())
        stale = False
        if resolution is not None and plan is not None and key is not None \
                and "maps" in plan:
            state.cross_distro = resolution.distro
            key = key[:2] + (_cross_part(plan["maps"], resolution.distro),)
            if newest_only:
                state.run_key = key
                stale = True
        state.published_key = key
        state.looked_at = looked_at or time.time()
        mutool = [entry for entry in trouble
                  if entry[R.ENTRY_NAME] == "mutool"]
        state.mutool_why = _mutool_why_of(mutool, key)
        state.bar_trouble = R.tool_trouble(
            [entry for entry in mutool if entry[R.ENTRY_SETTING] is not None])
        waiters = list(state.waiters)
        del state.waiters[:]
    for callback, _late_line in waiters:
        try:
            callback()
        except Exception as e:
            print("PdfPane: deferred command failed:", e)
    _picks_due()
    if stale and _plan(state)[1] != state.run_key:
        # The default distribution this run named was unknown when it
        # started, so a change of its entries meanwhile moved no key: the
        # run read them as they were then. Looked up again (R-LOOK (b),
        # the review's F7).
        discover_for(state, force=True)


# ------------------------------------------------ R-PICK (rev 10.1 §1.5)
#
# The pick box after his palette pick: the pick's write records the
# locations whose runs it started (a changed key), each with its run's
# generation; the box is shown from the publish that answers the last of
# them (never from a tick after the write, which reads the old answer: arm
# A). A write that started no run (the same value again) records nothing
# and shows no box (V5b); a location that never ran is never waited for
# (V5a). A later run of one of them -- a hand edit meanwhile -- answers it
# too (W3, W9c).

#: The picks waiting for their runs, oldest first: {"gens": {location key:
#: run generation}, "said": what the pick set, as the box's first words}.
_PICKS = []


def run_generations():
    """Each location's run count now, by its key: a pick's `before`."""
    return {state.key: state.run_gen for state in all_locations()}


def record_pick(before, said):
    """After a pick's write: the runs it started, against `before`
    (run_generations), recorded for the box. False when none started."""
    started = {state.key: state.run_gen for state in all_locations()
               if state.run_gen != before.get(state.key, 0)}
    if not started:
        return False
    _PICKS.append({"gens": started, "said": said})
    return True


def _picks_due():
    """At each publish: every pick whose locations have all answered under
    its runs or newer ones is consumed here, box or not, its box posted."""
    for record in list(_PICKS):
        if all(location_named(key).published_gen >= gen
               for key, gen in record["gens"].items()):
            _PICKS.remove(record)
            sublime.set_timeout(lambda r=record: _show_pick(r), 0)


def _show_pick(record):
    """pdfpane.consider_pick_box(record), through this generation's
    package (pdfpane imports this module); nothing while it is not
    loaded."""
    consider = getattr(getattr(_package, "pdfpane", None),
                       "consider_pick_box", None)
    if consider is not None:
        consider(record)


def _mutool_why_of(mutool, key):
    """Why the backend discovery published is not MuPDF, as one clause, or
    '' (R3-4): the mutool entry's short form, or the preference the run was
    given -- in the past tense, true while a newer discovery runs and after
    a carry."""
    short = R.tool_trouble(mutool)
    if short:
        return short + ' -- see "PdfPane: Self-check"'
    if key is not None and key[0] == "poppler":
        return '"backend" was "poppler" when PdfPane looked for a renderer'
    return ""


def discovery_trouble(path=None):
    """The published discovery's trouble entries (renderer's shape): this
    system's, or `path`'s location's."""
    return (location_of(path) if path else _NATIVE).trouble


def looked_at(path=None):
    """When the published discovery looked (time.time()), or None."""
    return (location_of(path) if path else _NATIVE).looked_at


def found_now(viewer, can):
    """The backend `viewer`'s location has found now, when it can do what
    `can(backend)` asks and this tab's cannot, as a clause -- a tab keeps
    the backend it opened with, and the Viewer belongs to the buffer, so
    only closing every view of it drops it; PdfPane: Reload keeps it --
    else ''."""
    published = backend_for(viewer.path)
    if published is not None and can(published) and not can(viewer.backend):
        return ("the %s backend is found now -- close every tab of %s "
                "and open it again to use it"
                % (published.name, os.path.basename(viewer.path)))
    return ""


def synctex_tool(pdf=None):
    """The synctex ToolSpec for `pdf` (its location's, the tool map: own
    side, then the other one, silently as before, H4), or None. Worker
    threads only -- it spawns. `pdf` None: this system's own side.

    Cached because find_tool() costs several subprocesses and, on macOS, a
    login shell. A settings change that moves what a location's probe reads
    drops its cache (forget_synctex), which is the only way a user can turn
    a "not found" into a "found". A probe that FAILED (synctex_probe) is
    not cached: None now, asked again by the next caller.
    """
    return synctex_probe(pdf)[1]


def _sync_state(pdf):
    return location_of(pdf) if pdf else _NATIVE


def synctex_probe(pdf=None):
    """(state, spec, reason) of `pdf`'s location's synctex probe, running
    it if nothing is cached (find-all 8.2, v3.15). Worker threads only --
    it spawns.

      * "present", the ToolSpec, None -- cached;
      * "absent", None, None -- no candidate answered, and none failed (a
        `file` reason is absent): cached;
      * "failed", None, its short reason -- a candidate's `-v` timed out,
        was killed or could not start, or WSL reported an error: NOT
        cached, the next caller probes again (L3).

    One probe at a time per location (L9): a caller that finds one running
    waits for its result instead of starting a second."""
    state = _sync_state(pdf)
    while True:
        with _synctex_lock:
            if state.sync_probed:
                spec = state.sync_spec
                return ("present", spec, None) if spec is not None \
                    else ("absent", None, None)
            running = state.sync_probing
            if running is None:
                running = state.sync_probing = threading.Event()
                mine = True
            else:
                mine = False
        if not mine:
            # The runner's own result (review 11, F5), not a guess.
            if running.wait(SYNCTEX_PROBE_WAIT):
                with _synctex_lock:
                    if state.sync_last is not None:
                        return state.sync_last
            return "failed", None, "timed out"
        result = ("failed", None, "the probe raised")
        try:
            result = _probe_synctex(state)
            return result
        finally:
            with _synctex_lock:
                state.sync_probing = None
                state.sync_last = result
            running.set()


def _synctex_plan(state):
    """(plan, key) of a location's synctex probe (renderer.resolve_synctex
    reads the plan): its own path setting -- synctex_path, or the
    distribution's wsl_synctex_paths entry -- and on Windows the other
    side's: for X, synctex_path when it is a Windows path; for this
    system's side, every wsl_synctex_paths entry, read for the default
    distribution once it named itself. The key is what it read."""
    path = (settings().get("synctex_path") or "").strip()
    if state.key == R.NATIVE:
        plan = {"distro": None,
                "own": R.ToolPath(path, "synctex_path") if path else None}
        if sys.platform == "win32":
            plan["maps"] = {fold: (written, {"synctex": value})
                            for fold, (written, value) in
                            wsl_map(MAP_SETTINGS["synctex"]).items()}
            return plan, (path, _cross_part(plan["maps"], state.cross_distro))
        return plan, (path,)
    written, entry = wsl_map(MAP_SETTINGS["synctex"]).get(state.key,
                                                          (None, ""))
    plan = {"distro": state.name,
            "own": R.ToolPath(entry, MAP_SETTINGS["synctex"], entry=written)
            if entry else None,
            "cross": R.ToolPath(path, "synctex_path")
            if path and not R.is_wsl_override(path) else None}
    return plan, (entry, path)


def _probe_synctex(state):
    """The probe itself, by the one caller that runs it (synctex_probe).
    It publishes only into the generation it read its settings in: a
    settings change while it ran (forget_synctex) leaves its result
    uncached, for its own caller only (R3-3, S2)."""
    with _synctex_lock:
        generation = state.sync_gen
        plan, key = _synctex_plan(state)
    # find_tool by this module's name: the seam a harness stands a probe
    # in at, as before the tool map.
    found, report, trouble, distro = R.resolve_synctex(plan, find_tool)
    refusal = trouble[0] if trouble else None
    failures = [reason for reason in report if R.is_failure(reason)]
    if found is None and failures:
        with _synctex_lock:
            if generation == state.sync_gen:
                state.sync_failed = failures[0]
                state.sync_refused = refusal
        return "failed", None, failures[0]
    with _synctex_lock:
        if generation == state.sync_gen:
            state.sync_spec, state.sync_probed = found, True
            state.sync_failed = None
            state.sync_refused = refusal if found is None else None
            if distro and state.key == R.NATIVE:
                key = (key[0], _cross_part(plan["maps"], distro))
            state.sync_key = key
    return ("present", found, None) if found is not None \
        else ("absent", None, None)


def synctex_known(pdf=None):
    """("present", spec) / ("absent", None) / ("unknown", None): what
    `pdf`'s location's probe cache says, without probing -- every
    UI-thread caller asks this, never synctex_tool(), which spawns
    (find-all 8.2, v3.15, L8). A failed probe reads as unknown."""
    state = _sync_state(pdf)
    with _synctex_lock:
        if not state.sync_probed:
            return "unknown", None
        return ("present", state.sync_spec) if state.sync_spec is not None \
            else ("absent", None)


def synctex_failure(pdf=None):
    """The last failed probe's short reason, or None."""
    state = _sync_state(pdf)
    with _synctex_lock:
        return state.sync_failed


def synctex_refusal(pdf=None):
    """The set path's trouble entry beside the probe's "failed" or "absent"
    (renderer's shape: name, setting, written, line, kind), or None: what
    the SyncTeX surfaces say in place of "not found"."""
    state = _sync_state(pdf)
    with _synctex_lock:
        return state.sync_refused


def synctex_generation(pdf=None):
    """The probe cache's generation (forget_synctex bumps it)."""
    state = _sync_state(pdf)
    with _synctex_lock:
        return state.sync_gen


def forget_synctex(moved=None):
    """Drop the synctex answers: every location's, or -- a settings change
    (`moved` True) -- only those whose probe's settings moved since they
    were probed (R-LOOK's rule, for synctex: each looks again when what it
    read changed)."""
    for state in all_locations():
        with _synctex_lock:
            if moved and state.sync_probed and state.sync_key is not None:
                if _synctex_plan(state)[1] == state.sync_key:
                    continue
            state.sync_gen += 1
            state.sync_spec, state.sync_probed = None, False
            state.sync_failed = None
            state.sync_refused = None
            state.sync_key = None


def to_tool(spec, path, pdf=None):
    """A host path, as the side synctex runs on spells it: for a WSL
    synctex its distribution's (R-GUARD). A .tex outside it -- reachable
    through pdf_pane_pdf or a magic root naming another place -- is said
    in its own true sentence (R3, P-8); a PDF outside it cannot reach it
    (R-LOC), and is renderer.doc_path's bug line."""
    if spec.mode != "wsl":
        return path
    unc = R._wsl_unc(path)
    runs_in = spec.distro
    if unc is not None and runs_in is not None and pdf is not None \
            and path != pdf \
            and unc.group(1).casefold() != runs_in.casefold():
        raise R.Said(tex_elsewhere_said(path, unc.group(1), pdf, runs_in))
    return R.doc_path(path, spec)


def tex_elsewhere_said(tex, named, pdf, runs_in):
    """R-GUARD's sentence for a .tex inside WSL's `named` and the synctex
    of `pdf` running in `runs_in`, which cannot read it: keep them in one
    place, or give the PDF's location a synctex that can -- a Windows one,
    which matches a source by its last path component (MEASURED, the paths
    attack) -- set where the PDF's location reads it."""
    unc = R._wsl_unc(pdf)
    if unc is not None:
        setting = "%s' %s entry" % (MAP_SETTINGS["synctex"], unc.group(1))
    else:
        setting = "synctex_path"
    return ("%s is inside WSL's %s, and the synctex for %s runs in %s, which "
            "cannot read it: keep the PDF and its sources in one place, or "
            "set %s to a Windows synctex"
            % (_leaf(tex), named, _leaf(pdf), runs_in, setting))


def _leaf(path):
    """A path's last part by either slash: a WSL UNC path's on every
    platform."""
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


def from_tool(spec, path, pdf=None):
    """The reverse: a path synctex printed, back on the host's side (the
    tool map's R-MAP, first match wins).

    A printed WSL UNC path comes back as it is; a path under /mnt/<l> as
    its drive letter (a native synctex's: on Windows only -- off Windows it
    is a path of this system, the review's F-B1); any other /... inside
    the distribution the tool ran in -- its argv's `-d` -- else, for a
    native synctex (MiKTeX or TeX Live for Windows) and a `pdf` inside
    WSL, the PDF's own distribution (R-SYNCMAP, attack6-cross C4). A WSL
    tool with no distribution to name (a stand-in without `-d`) has
    wsl_to_win raise rather than guess -- every caller of this runs inside
    the worker's try/except -- and a native one leaves the path as
    printed, so input_path's sibling fallback still runs.
    """
    if spec.mode != "wsl":
        if sys.platform == "win32" and R._MNT_RE.match(path):
            return wsl_to_win(path)
        unc = R._wsl_unc(pdf) if pdf and path.startswith("/") \
            and not R._wsl_unc(path) else None
        if unc is None:
            return path
        return wsl_to_win(path, unc.group(1))
    if R._wsl_unc(path):
        return path
    if not path.startswith("/") or R._MNT_RE.match(path):
        return wsl_to_win(path)
    distro = spec.distro
    if distro is None and pdf:
        unc = R._wsl_unc(pdf)
        distro = unc.group(1) if unc is not None else None
    return wsl_to_win(path, distro)


class SyncProblem(str):
    """A failed synctex run's short, path-free reason (find-all 8.2, L13),
    as a str, with the run's full `detail` -- its stderr's first line or
    the launch error, paths included -- for the console only."""

    def __new__(cls, reason, detail=""):
        self = str.__new__(cls, reason)
        self.detail = detail
        return self


def run_synctex(spec, args, timeout=20):
    """(records-text, problem). stdout and stderr stay separate.

    They have to: a missing synctex file makes `edit` print 2.6 KB of usage
    dump to stderr, and merging the streams would feed all of it to the
    record parser.

    `problem` is None only for an ANSWERED run (find-all 8.2, v3.15, L1):
    rc 0, no `SyncTeX ERROR` line, something on stdout, and stdout not
    wsl.exe's own UTF-16 diagnostic. Anything else is FAILED, its problem
    a SyncProblem with a short reason from a fixed table. The banner synctex
    prints is not relied on: it is measured for WSL's synctex 1.5 only, so
    a build that printed nothing for a no-answer would fail safe, as
    "printed nothing". `view` with the synctex file missing still answers
    (rc 0, its banner), and the caller reads that from the parsed output.
    """
    argv = list(spec.argv) + [str(a) for a in args]
    rc, raw_out, raw_err, how = R.run_raw(argv, timeout=timeout)
    out = R._decode(raw_out)
    err = R.without_wsl_notices(argv, R._decode(raw_err))   # RG1
    detail = (err.strip().splitlines() or [""])[0]
    if how == "timed out":
        return out, SyncProblem("timed out", "after %gs: %s" % (timeout,
                                                                argv[0]))
    if how is not None:
        return out, SyncProblem("could not be started", how)
    error = synctex.error_line(err)
    if error is not None:
        return out, SyncProblem("SyncTeX reported an error", error)
    if R.wsl_said(raw_out):
        # wsl.exe's own diagnostic, on stdout (8.2): its first line, which
        # names no path, is the reason (review 11, F2).
        said = R.wsl_line(raw_out)
        return out, SyncProblem(said, said.detail)
    if rc != 0:
        return out, SyncProblem("exited with code %s" % rc, detail)
    if not out.strip():
        return out, SyncProblem("printed nothing", detail)
    return out, None


def _lookup_answer(found, pdf=None):
    """What one lookup of Find All says (find-all 8.2, v3.15), from
    _lookup_source's result -- or ("raised", the exception) -- on the
    lookup's worker thread. `pdf`: the list's PDF, whose location's
    synctex it was."""
    kind = found[0]
    if kind == "raised":
        error = found[1]
        return ("failed", sync_reason(error), str(error), None)
    if kind == "tool":
        if synctex_known(pdf)[0] == "absent":
            return ("absent",)
        failure = synctex_failure(pdf)
        # A plain str: the answer is kept in the list's sources, which a
        # plugin reload carries as plain data (review F1). The reason's kind
        # is read from synctex_failure() where it matters (_pause_probe).
        return ("failed", str(failure or "the synctex probe failed"),
                getattr(failure, "detail", ""), "probe")
    if kind == "data":
        return ("failed", "the SyncTeX data is gone", "", "data")
    _kind, hit, path, error, stale, said = found
    if error:
        return ("failed", str(error), getattr(error, "detail", ""), None)
    if hit is None:
        return ("none", "SyncTeX could not place that line")
    if path is None:
        return ("none", "%s is not on this machine" % hit.path)
    # `stale` a plain bool and `said` a plain str (rule R): the answer is
    # kept in the list's sources, which a plugin reload carries as plain
    # data, and the header's note is worded from this `said`, never from a
    # second verdict.
    return ("source", path, hit.line, hit.column if hit.column > 0 else 1,
            bool(stale), str(said))


def _console_detail(problem):
    """A failed run's full detail, paths included, on the console."""
    detail = getattr(problem, "detail", "")
    print("PdfPane: SyncTeX failed -- %s%s" % (
        problem, " (%s)" % detail if detail else ""))


def sync_reason(error):
    """A plumbing exception's short, path-free reason (8.2, L13): a path
    WSL could not be handed, or the exception's kind."""
    if isinstance(error, R.RendererError):
        return "a path could not be converted for WSL"
    return "failed unexpectedly (%s)" % type(error).__name__


def debug(message):
    """Print only when "debug" is on.

    Everything under this switch was written during one long hunt for a
    hotspot that would not fire, and every line of it earned its place --
    but a package that narrates every click in the console is a package
    nobody can debug anything else in.
    """
    if settings().get("debug", False):
        print("PdfPane: " + message)


#: cache_budget_mb's value when it is not set: the shipped setting's.
DEFAULT_CACHE_BUDGET_MB = 128


def budget_bytes():
    """The raster budget in bytes: the one reader of cache_budget_mb. A
    settings read, so never under a Viewer's cond (sync_wanted reads it
    and publishes it as `self.budget`)."""
    # `or DEFAULT_CACHE_BUDGET_MB` would be wrong here: 0 is a legitimate
    # value meaning "keep only what is on screen, render nothing ahead",
    # and falsiness cannot tell it from unset.
    return max(0, tick_setting("cache_budget_mb",
                               DEFAULT_CACHE_BUDGET_MB)) * 1024 * 1024


#: The settings every tick reads -- poll_ms, cache_budget_mb and
#: prefetch_pages -- as _int_setting last answered them, by key (#4's C1:
#: six API calls a tick, the idle-lazy design 7.1). Emptied at every change
#: of PdfPane's settings (forget_tick_settings, from pdfpane's on_change), so
#: an edit takes effect at the next tick. Replaced, never cleared in place:
#: a read that began before the change stores into the dict it found, which
#: is no longer the one read.
_TICK_SETTINGS = [{}]


def tick_setting(key, default):
    """_int_setting(key, default) through _TICK_SETTINGS: asked of Sublime
    once per change of the settings, from either thread."""
    cache = _TICK_SETTINGS[0]
    try:
        return cache[key]
    except KeyError:
        value = cache[key] = _int_setting(key, default)
        return value


def forget_tick_settings():
    """PdfPane's settings changed: the next tick_setting reads them again."""
    _TICK_SETTINGS[0] = {}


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


#: The header every page is drawn with, (gap, title size) as drawn: his two
#: settings, page_gap and page_title_size, through overlay.effective_header,
#: read once per change (header_from_settings, at plugin_loaded and at every
#: change of PdfPane's settings). Viewers read only this, never the settings.
_HEADER = [(overlay.DEFAULT_PAGE_GAP, overlay.DEFAULT_TITLE_SIZE)]


def current_header():
    """(gap, title size) every page is drawn with now."""
    return _HEADER[0]


def _header_setting(key, default):
    """One of his two header settings as written, as an int: a float
    truncated, "22" taken; a bool (not int(True)) and anything else that
    is not a number the default, with the "ignoring bad" line."""
    value = settings().get(key, default)
    if value is None:
        return default
    try:
        if isinstance(value, bool):
            raise TypeError(value)
        return int(value)
    except (TypeError, ValueError):
        print("PdfPane: ignoring bad %r setting %r" % (key, value))
        return default


#: (written, drawn) of each header setting as header_from_settings last said
#: it: a line is said again only when that pair changes (the review's F5 --
#: every edit of any PdfPane setting reads the header again).
_HEADER_SAID = {}


def header_from_settings():
    """Read page_gap and page_title_size once, clamp them, and store the
    header every page is drawn with (current_header). One console line per
    setting whose value as drawn differs from the one written -- clamped,
    shrunk to fit the gap, or hidden -- from this one call, and only when
    that differs from what it last said. Returns the header."""
    gap = _header_setting("page_gap", overlay.DEFAULT_PAGE_GAP)
    size = _header_setting("page_title_size", overlay.DEFAULT_TITLE_SIZE)
    drawn = overlay.effective_header(gap, size)
    news = {key: pair for key, pair in (("page_gap", (gap, drawn[0])),
                                        ("page_title_size", (size, drawn[1])))
            if _HEADER_SAID.get(key) != pair}
    _HEADER_SAID.update(news)
    if drawn[0] != gap and "page_gap" in news:
        print("PdfPane: page_gap %d is outside %d-%d px; using %d"
              % (gap, overlay.PAGE_GAP_MIN, overlay.PAGE_GAP_MAX, drawn[0]))
    if drawn[1] != size and "page_title_size" in news:
        if size > overlay.TITLE_SIZE_MAX and drawn[1] == overlay.TITLE_SIZE_MAX:
            why = "the most is %d px" % overlay.TITLE_SIZE_MAX
        elif size < 0:
            why = "below 0; no titles"
        elif drawn[1] == 0:
            why = "a gap of %d px leaves no room for a title" % drawn[0]
        else:
            why = "shrunk to fit the %d px gap" % drawn[0]
        print("PdfPane: page_title_size %d is drawn at %d px (%s)"
              % (size, drawn[1], why))
    _HEADER[0] = drawn
    return drawn


def regap_all():
    """A change of his two settings, on every open document
    (header_from_settings first): Viewer.regap each."""
    now = time.time()
    for viewer in list(VIEWERS.values()):
        try:
            viewer.regap(current_header(), now)
        except Exception:
            traceback.print_exc()


# ------------------------------------------- R-TOOLGONE (rev 10.1, §1.4)
#
# The tool map's step 6: a tab's tool that vanished mid-session -- a path
# pinned into a versioned folder an upgrade replaced (winget's
# ...\mupdf-1.28.5-windows\mutool.exe), a bare name no longer on the PATH
# Sublime started with -- is found before a save fails (a stat at its pre)
# and at the first launch of it that fails with kind `file`. The tab's
# `tool_gone` is set then, never persisted, and cleared by a stat that finds
# it again or by any launch of it that succeeds (V10-N3: not sticky). The
# bar says it (TOOL_GONE_STATUS), naming the act that reaches the new tool
# with the marks: set the new one, then the reopen; or, for a PATH tool with
# hot exit on, a restart.

#: The palette commands the tool map's lines name (step 6).
CHOOSE_TOOLS = R.CHOOSE_TOOLS
REOPEN_COMMAND = "PdfPane: Reopen with the tool now set"
#: The bar's key for a tool gone (R-TOOLGONE): before every "pdfpane*" key,
#: so it leads, after the write-nothing warning's.
TOOL_GONE_STATUS = "pdf_tool_gone"
#: The save net's causes the tab's tool is the reason of (R-TOOLSAVE):
#: carried by no reopen, and cleared at a landing, which has a tool that
#: opened the file (rev 10.1 N1).
TOOL_REASONS = ("tool", "tool gone")


def _create_process_folders():
    """The folders Windows' CreateProcess searches a bare name in, in its
    order: the plugin host's own folder, the current folder, System32, the
    16-bit system folder, the Windows folder, then the PATH Sublime started
    with."""
    folders = [os.path.dirname(sys.executable), os.getcwd()]
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or ""
    if root:
        folders += [os.path.join(root, "System32"),
                    os.path.join(root, "System"), root]
    folders += [folder.strip('"') for folder in
                os.environ.get("PATH", "").split(os.pathsep) if folder]
    return folders


def native_where(exe):
    """Where a native tool's argv[0] would start from now, or None: an
    absolute path's file; a bare name searched as the spawn searches it --
    on Windows CreateProcess's order (`.exe` added to a name without an
    extension), elsewhere the PATH (shutil.which). Pure Python, never a
    spawn: a stat per folder."""
    try:
        if os.path.dirname(exe):
            return exe if os.path.isfile(exe) else None
        if sys.platform != "win32":
            return shutil.which(exe)
        name = exe if os.path.splitext(exe)[1] else exe + ".exe"
        for folder in _create_process_folders():
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    except (OSError, ValueError):
        return None
    return None


def gone_tool(backend):
    """The backend's native tool that would not start now -- an absolute
    path whose file is gone, a bare name no longer found where the spawn
    looks (native_where) -- or None. A WSL tool is not looked at (only its
    run can tell)."""
    for spec in (getattr(backend, "tools", None) or {}).values():
        if spec.mode == "native" and native_where(spec.argv[0]) is None:
            return spec
    return None


def tool_present(backend):
    """R-TOOLGONE's check (rev 10.1 §1.1), a stat or a search, never a
    spawn: False when a native tool of `backend` would not start now
    (gone_tool), True when every tool is native and would, None when its
    tools run in WSL -- not checked, only a run tells (§1.4)."""
    tools = list((getattr(backend, "tools", None) or {}).values())
    if gone_tool(backend) is not None:
        return False
    if tools and all(spec.mode == "native" for spec in tools):
        return True
    return None


def unreachable(backend, path):
    """Why `backend` cannot read or write `path`, or None: a WSL tool runs
    in its distribution (its argv's -d), which reaches drive paths through
    /mnt but no other distribution's files (R-GUARD). A Save As there would
    leave the tab on a tool that can never write it again, until a Save As
    into another place reopens the tab with that place's tools (R-SAVEAS,
    not built yet; the review's F1). A network share no WSL tool reaches
    at all (R-CROSS, RL4; the review's F1b)."""
    spec = (getattr(backend, "tools", None) or {}).get(
        getattr(backend, "doc_tool", "mutool"))
    runs_in = getattr(spec, "distro", None) if spec is not None else None
    if runs_in is None:
        return None
    if R.on_share(path):
        return ("this tab's %s runs in WSL's %s, which cannot reach %s on a "
                "network share" % (spec.name, runs_in,
                                   os.path.basename(path)))
    key, name = R.location(path)
    if key == R.NATIVE or key == runs_in.casefold():
        return None
    return ("this tab's %s runs in WSL's %s, which cannot reach %s inside "
            "WSL's %s" % (spec.name, runs_in, os.path.basename(path), name))


#: R-SAVEAS-SWITCH (his Q-B, 2026-12-03: "Windows mutool, once proven
#: safe"): which mutool writes a Save As copy -- PdfPane's own temp file,
#: on Windows' side -- for a tab whose document tool runs in WSL. "tab":
#: the tab's own, through W1 (1.1-2.1 s at 50 MB, 7 s at 200 MB); "windows":
#: the Windows mutool when one is known (copy_writer; in place, 0.27-0.69 s).
#: The ONE place that says which (T27): copy_writer reads nothing else.
#: "windows" since T28 ran green (rrect_probe RT1-RT13: both mutools read,
#: write and refuse alike, both ways, the repaired and cut files included).
SAVE_AS_COPY_TOOL = "windows"


def copy_writer(backend, copy):
    """The backend that writes a Save As copy at `copy` for a tab on
    `backend` (R-SAVEAS-SWITCH). Under "windows", for a tab whose document
    tool runs in WSL, the copy's own location's answer (R-LOC: the temp
    copy is a Windows-side file, so the Windows side's resolved tool,
    attack S-4) -- when that location has answered with a backend that
    writes marks and whose tools are native and there now (tool_present: a
    stat or a search, never a spawn; an unanswered location is not looked
    up, S-5). Else `backend`: a native tab always
    writes with its own tool, and a Windows side whose mutool is a WSL tool
    (Q-A's pin of a WSL distribution's mutool) gains nothing."""
    if SAVE_AS_COPY_TOOL != "windows":
        return backend
    own = (getattr(backend, "tools", None) or {}).get(
        getattr(backend, "doc_tool", "mutool"))
    if own is None or own.distro is None:
        return backend
    windows = backend_for(copy)
    if windows is None or windows is backend \
            or getattr(windows, "supports_annotations", False) is not True:
        return backend
    # True only when every tool of it is native and there (None for a WSL
    # tool, False for one gone).
    if tool_present(windows) is not True:
        return backend
    return windows


def check_tool(backend):
    """Raise ToolGone when `backend`'s native tool is no longer there
    (R-TOOLSAVE (b)): gone_tool, before a write of marks is attempted -- a
    save's pre, a print's marks -- for a launch would fail as "could not
    be started", which the save net read as "found it unwritable" and the
    print as "save (ctrl+s) and print again". Not for a backend that
    cannot write marks: its own refusal (ViewOnly) says it."""
    if getattr(backend, "supports_annotations", False) is not True:
        return
    gone = gone_tool(backend)
    if gone is not None:
        raise R.ToolGone("%s is gone" % gone.argv[0], gone)


def _hot_exit_on():
    """Does Sublime's hot exit keep a dirty tab across a restart? Its
    `hot_exit` setting, read now: false and "disabled" are off."""
    value = sublime.load_settings("Preferences.sublime-settings").get(
        "hot_exit", True)
    return value not in (False, "disabled")


def _setting_now(label):
    """The value the setting a tool was found by (ToolSpec.setting, as
    setting_label names it: "mutool_path", "wsl_mutool_paths' Debian
    entry") holds now, stripped, or ''."""
    if label.endswith(" entry") and "' " in label:
        setting, entry = label[:-len(" entry")].split("' ", 1)
        return wsl_map(setting).get(entry.casefold(), (None, ""))[1]
    value = settings().get(label)
    return value.strip() if isinstance(value, str) else ""


def tool_gone_line(viewer, tool, n):
    """R-TOOLGONE's line for `viewer`'s gone `tool`, with `n` marks
    unwritten (rev 10.1 §1.4's table): the bar's (TOOL_GONE_STATUS) and a
    refused save's console line (tool_gone_said) alike. Its kind is the
    tool's origin (`tool.setting`, kept at discovery), never the argv's
    shape:
      * a pinned path: set the new one, then the reopen -- a restart reads
        the same dead pin; once the setting names another, only the
        reopen is left;
      * a PATH tool: a restart, with hot exit on (the tab comes back with
        its marks), or set one now and reopen; with hot exit off only the
        second;
      * a WSL tool found on its distribution's PATH: `wsl -e` looks at each
        run, so installing it there again lets the next save write, or set
        one now and reopen.
    Without marks the marks clause goes."""
    name = os.path.basename(viewer.path)
    setting = getattr(tool, "setting", None)
    them = "it" if n == 1 else "them"
    if tool.mode == "wsl":
        exe = tool.argv[-1]
        distro = getattr(tool, "distro", None) or "WSL"
        where = ("%s in %s" % (exe, distro) if exe.startswith("/")
                 else "on %s's PATH" % distro)
    else:
        exe = tool.argv[0]
        where = exe if os.path.dirname(exe) \
            else "on the PATH Sublime started with"
    if setting:
        where += ", set in %s" % setting
    head = "PdfPane: %s's %s (%s) is gone" % (name, tool.name, where)
    if n:
        head += " -- your %s in this tab" % (
            "mark stays" if n == 1 else "%d marks stay" % n)
    set_one = "%s, then %s" % (CHOOSE_TOOLS, REOPEN_COMMAND)
    if setting:
        now = _setting_now(setting)
        if not now:
            # Cleared since (the review's F4): its place's search is what
            # it names now; only the reopen is left.
            remedy = "%s is empty now, so PdfPane searches for %s: %s." % (
                setting, tool.name, REOPEN_COMMAND)
        elif os.path.normcase(now) != os.path.normcase(exe) \
                and not now.replace("\\", "/").endswith(exe):
            remedy = "%s now names %s: %s." % (setting, now, REOPEN_COMMAND)
        else:
            remedy = "Set the new one (%s), then %s." % (CHOOSE_TOOLS,
                                                        REOPEN_COMMAND)
    elif tool.mode == "wsl":
        remedy = ("Install %s in %s again, then save again; or set one now: "
                  "%s." % (tool.name, distro, set_one))
    elif _hot_exit_on():
        remedy = "Restart Sublime%s, or set one now: %s." % (
            " (the tab comes back with %s)" % them if n else "", set_one)
    else:
        remedy = "Set one now: %s." % set_one
    return "%s. %s" % (head, remedy)


def tool_gone_said(viewer, tool, n):
    """The console's line for a save refused because the tab's `tool` is
    gone (R-TOOLSAVE (b); savenet's "tool gone"): the bar's own line
    (tool_gone_line), so the save line ends with the same remedy (rev 10.1
    §1.4). Never found_now's "close every tab ... and open it again":
    closing the tab drops its unwritten marks."""
    return tool_gone_line(viewer, tool, n)


def say_tool_gone(viewer):
    """The bar's R-TOOLGONE line on every view of `viewer`'s buffer while
    its tool is gone, worded by its marks now; gone from each when it is
    not. Never raises."""
    try:
        tool = getattr(viewer, "tool_gone", None)
        line = tool_gone_line(viewer, tool, unwritten(viewer.view)) \
            if tool is not None else None
        for other in buffer_views(viewer.view):
            if line:
                if other.get_status(TOOL_GONE_STATUS) != line:
                    other.set_status(TOOL_GONE_STATUS, line)
            elif other.get_status(TOOL_GONE_STATUS):
                other.erase_status(TOOL_GONE_STATUS)
    except Exception:
        traceback.print_exc()


def _resay_tool_gone(view):
    """The tool-gone line follows the marks' count (refresh_save_status)."""
    viewer = viewer_of(view)
    if viewer is not None and getattr(viewer, "tool_gone", None) is not None:
        say_tool_gone(viewer)


def _launch_key(argv):
    """What names a tool in a run's argv: a native run's argv[0], a WSL
    run's `wsl.exe -d X -e <tool>`; None for any other run."""
    argv = list(argv or ())
    if len(argv) >= 5 and argv[1] == "-d" and argv[3] == "-e":
        return tuple(argv[:5])
    return (argv[0],) if argv else None


#: R-TOOLGONE (b): the tools last seen gone by a launch, by _launch_key; a
#: change is posted to the UI thread, never each launch.
_LAUNCHES_GONE = set()
_LAUNCH_LOCK = threading.Lock()


def launch_seen(argv, gone):
    """renderer's launch observer (R-TOOLGONE (b)), on any thread: a launch
    of `argv` that failed with kind `file` (`gone`), or that started. Only
    a change of what is known is posted, to the UI thread."""
    key = _launch_key(argv)
    if key is None:
        return
    with _LAUNCH_LOCK:
        if gone == (key in _LAUNCHES_GONE):
            return
        if gone:
            _LAUNCHES_GONE.add(key)
        else:
            _LAUNCHES_GONE.discard(key)
    sublime.set_timeout(lambda: _launch_noted(key, gone), 0)


def forget_launches(backend):
    """A stat found `backend`'s tools there: their launches' record of a
    failure goes, so the next failing launch is posted (the review's F3)."""
    with _LAUNCH_LOCK:
        for spec in (getattr(backend, "tools", None) or {}).values():
            _LAUNCHES_GONE.discard(_launch_key(spec.argv))


def _launch_noted(key, gone):
    """Every open Viewer whose tool `key` names: gone, or back."""
    for viewer in list(VIEWERS.values()):
        for spec in (getattr(viewer.backend, "tools", None) or {}).values():
            if _launch_key(spec.argv) == key:
                if gone:
                    viewer.note_tool_gone(spec)
                else:
                    viewer.tool_works()
                break


R.LAUNCH_OBSERVERS[:] = [launch_seen]


def cannot_write_said(viewer, cause, error):
    """The console's line for a save refused by the tab's tool (savenet's
    "tool" and "tool gone"), or None for any other cause. A gone tool is
    the tab's from here on (R-TOOLGONE: the bar says it too)."""
    if cause == "tool":
        return view_only_said(viewer)
    if cause == "tool gone":
        tool = getattr(error, "tool", None) or viewer.tool_gone
        if tool is not None:
            viewer.note_tool_gone(tool)
            return tool_gone_said(viewer, tool, len(viewer.pending))
    return None


def view_only_said(viewer):
    """The console's line for a save of marks this tab's backend cannot
    write (R-POPSAVE, SA6-4; savenet's "tool"), with what can: R3-4's why
    (the setting or the trouble that kept mutool out), then where the
    marks go -- the reopen, when R-FOUND sees a mutool for this PDF's
    location now (found_clause), else the README's install section (rev 9
    §4's line after the tool map). Never found_now's "close every tab ...
    and open it again", which would drop these marks."""
    n = len(viewer.pending)
    stays = "your %s in this tab until it opens with mutool" % (
        "mark stays" if n == 1 else "%d marks stay" % n)
    published = backend_for(viewer.path)
    if published is not None \
            and getattr(published, "supports_annotations", False) \
            and not same_binary(published, viewer.backend):
        stays += ": " + REOPEN_COMMAND
    else:
        stays += " (%s)" % R.SEE_README
    why = location_of(viewer.path).mutool_why
    return ("PdfPane: %s is drawn by %s (view only), which cannot write "
            "annotations; %s%s" % (os.path.basename(viewer.path),
                                   viewer.backend.name,
                                   why + "; " if why else "", stays))


def backend_clause(viewer, can):
    """Why this tab's backend cannot do what `can(backend)` asks (R3-4): the
    backend found now (found_now), else why the one its location published
    is not MuPDF, or ''."""
    return found_now(viewer, can) or location_of(viewer.path).mutool_why


def _a_command_waits(state=None):
    """Does a command's callback wait for a location's answer (this
    system's when `state` is None)?"""
    state = state or _NATIVE
    with _discovery_lock:
        return any(late_line for _callback, late_line in state.waiters)


def with_backend(callback, late_line=False):
    """with_backend_for this system's own side (its drive PDFs on
    Windows)."""
    _with_state(_NATIVE, callback, late_line)


def with_backend_for(path, callback, late_line=False):
    """Run `callback()` on the UI thread once `path`'s location has an
    answer (R-LOOK (a): looked up at this first need).

    Commands use this instead of touching discovery themselves, so a
    command invoked in the first second after startup waits rather than
    freezing the UI or reporting a renderer that is merely not found *yet*.
    A command's own callback passes `late_line`: if this generation stops
    before it runs, that says so (round-2 F2 (b)). Posted even when the
    location has answered (master's own waiters keep that)."""
    _with_state(location_of(path), callback, late_line)


def _with_state(state, callback, late_line):
    with _discovery_lock:
        done = answered(state)
        if not done:
            state.waiters.append((callback, late_line))
    if done:
        sublime.set_timeout(callback, 0, late_line=late_line)
        return
    sublime.status_message(_looking_line(state))
    if state.key == R.NATIVE:
        discover_backend()          # this system's, by its name (a seam)
    else:
        discover_for(state)


def _looking_line(state):
    """The status line while a location is looked up."""
    if state.key == R.NATIVE:
        return "PdfPane: looking for a PDF renderer..."
    return "PdfPane: looking for a PDF renderer for %s's PDFs..." % state.name


def when_answered(path, callback):
    """`callback()` now, inline, when `path`'s location has answered -- the
    common case -- else once it has, through with_backend_for (the tool
    map's W4: a wake, a heir and a restored tab attach inline as before,
    and wait only for a location not looked up yet). True when it ran."""
    if answered_for(path):
        callback()
        return True
    with_backend_for(path, callback)
    return False


def no_renderer():
    """Has this system's discovery answered, with none? reader_state's read
    for one PDF is no_renderer_for."""
    return _backend is None and _backend_error is not None


def report_no_backend(path=None):
    """Non-destructive failure: status bar, console, and a way out. What
    kept a tool from being used is said first (R3-9 rows 2-3), and when to
    expect a new look (R3-6). `path`: the PDF whose location found none
    (this system's side when None)."""
    state = location_of(path) if path else _NATIVE
    trouble = state.trouble
    error = error_for(path) if path else state.error
    short = R.tool_trouble(trouble)
    if path and sys.platform == "win32" and state.verdicts:
        # (c) on Windows (R-TEXT): the PDF is named, the console says the
        # places looked in and what to do.
        sublime.status_message(
            "PdfPane: no PDF renderer for %s -- see the console (ctrl+`)"
            % os.path.basename(path))
    elif short:
        sublime.status_message(
            "PdfPane: no PDF renderer -- %s; see the console (ctrl+`)" % short)
    else:
        sublime.status_message(
            "PdfPane: no PDF renderer found -- see the console (ctrl+`)")
    again = ("\n" + R.look_again()) if R.look_again_said(trouble) else ""
    print("PdfPane: no PDF renderer found.\n" + (error or "") +
          again + "\n\nTo stop PdfPane taking over .pdf tabs, run "
          "'PdfPane: Disable auto-open' from the command palette.")


def complete_on_disk(path):
    """Is the file a complete PDF on disk -- does it END with %%EOF
    (R.ends_with_eof, EOF 1.1)? True, False, or None when it cannot be read
    now: falsy, so no reader takes it as complete, and the readers that
    must tell None apart (the tick, _answered, _failed_cause) do. The poll's
    test (Viewer._complete_on_disk), Q-ACT's, the ask's answer's and the
    save's cause's; the seam a row raises through."""
    return R.ends_with_eof(path)


def for_view(view):
    return VIEWERS.get(view.id()) if view else None


def front_view(window):
    """The view in front of `window`, if that window is the active one: its
    active sheet's view (RF-SH: a sheet in front is no tab), or None. The one
    notion of "in front" for the password prompt's ask (pdfpane._front,
    _in_front) and the count's (Viewer._count_in_front); here, since
    pdfpane imports this module and not the other way round."""
    active = sublime.active_window()
    if window is None or active is None or active.id() != window.id():
        return None
    sheet = window.active_sheet()
    return sheet.view() if sheet is not None else None


def viewer_of(view):
    """The Viewer that draws `view` (design 2.6b): its own, or for a view of
    a keyed buffer that carries no key -- a Split View clone -- its keyed
    view's, once loaded. None for a clone of a tab with no Viewer or not
    loaded yet (kept, locked, loading): its commands then say the tab's own
    line. Then `viewer.place(view)` is that view's own state."""
    viewer = for_view(view)
    if viewer is not None or view is None \
            or view.settings().get("pdf_pane_path"):
        return viewer
    keyed = live_keyed(view)
    viewer = for_view(keyed) if keyed is not None else None
    if viewer is None or viewer.layout is None:
        return None
    return viewer


def reader_state(view):
    """Can this PdfPane tab's document be printed now? From what is held here.

    "ready", or why not: "loading" (no geometry yet, or no Viewer yet while
    discovery or rebuild_views has still to run, at startup and after a
    reload), "missing" (the file is not there right now) or "no renderer".
    A keyed tab with no Viewer once discovery has answered is "not open":
    a kept tab (its load failed) or a tick before rebuild_views reaches it.
    "PdfPane: Reload" opens it; "loading" there would never become true.
    """
    # W4 (#6): an asleep tab wakes first, so "loading" is true.
    wake_buffer(view, "a print")
    viewer = for_view(view)
    if viewer is None:
        path = view.settings().get("pdf_pane_path") if view else None
        # Its PDF's location's answer (R-READERS).
        if no_renderer_for(path):
            return "no renderer"
        if path and not os.path.isfile(path):
            return "missing"
        if backend_for(path) is None:
            return "loading"
        return "not open"
    if viewer.layout is None:
        return "loading"
    if not os.path.isfile(viewer.path):
        return "missing"
    if viewer.backend is None:
        return "no renderer"
    return "ready"


def write_pending(backend, path, password, marks, author, edit_mode,
                  runner=None, w1=True, expect=None, read_pages=None,
                  full=None):
    """Write pending `marks` into the PDF at `path`: ONE mutool run, its
    removals, then its note edits, then its additions, then one
    incremental save (backend.apply_annotations; design 14.23.15.3).

    What a save writes, and nothing else. It touches no mark and no
    annotation -- no `contents`, and no pending, made or undone list -- so
    a print can write a deep copy of the marks into its own copy of the
    file and leave the tab exactly as it was; Viewer.flush_pending calls
    this and then does that bookkeeping itself.

    A removal and an edit name their mark by its object number, as READ,
    and carry their base (M5): an op whose mark the file no longer has as
    it was read is orphaned by the script, never applied to another mark.
    A direct dictionary has no number (M2): it is never put in the spec.
    A mark with both a removal and an edit pending is sent its removal
    only (M7): the edit is neither written nor orphaned. The mark is its
    identity, (page, number) (M1): one object in two pages' /Annots, edited
    through one page and removed through the other, keeps its edit, since
    the removal takes only that page's entry (M8; review F6 (a)).

    `runner` is a print job's KillableRunner, so a Cancel kills this run
    too (W-7); None is run()'s. `w1` False is the print's: its chain never
    takes W1's tail rule. `expect`, the tab's claim, is W1's check inside
    its hold (the declined-reload rule, design 2); the print passes none.
    `read_pages` ({an edited object: the pages the tab's read has it on},
    Viewer.read_pages) widens the read after the save to every entry of
    an edited object (M8, K7); the print passes none. `full` is the
    print's alone: where its copy is written whole when mutool will not add
    to it, as it had to repair it (apply_annotations; C-L8). The Flushed's
    `saved_to` then names it.

    `author` is annotation_author, `edit_mode` annotation_edit ("keep" or
    "claim"). Returns (written, edits, changed, done): what the save
    reports, the note edits as written -- with the "Edited by" line where
    "keep" adds one -- how many of them the file matched, and the run's
    Flushed, whose records are what the file now says (M4), with `sent`
    ({"remove", "edit", "add"}: the marks behind each spec index) and
    `dropped` (the edits M7 left out).
    """
    def base(mark):
        return (mark.base if mark.base is not None
                else savenet.note_text(mark.annot.contents))
    going = [m for m in marks if m.op == "remove" and m.annot.obj]
    removed = {(m.annot.page, m.annot.obj) for m in going}
    noted = [m for m in marks if m.op == "note" and m.annot.obj]
    dropped = [m for m in noted if (m.annot.page, m.annot.obj) in removed]
    noted = [m for m in noted if (m.annot.page, m.annot.obj) not in removed]
    coming = [m for m in marks if m.op == "add" and m.annot.rects]
    for mark in marks:
        if mark.op == "add" and not mark.annot.rects:
            # A damaged mark (a mirror item without its rectangles): the
            # script cannot place it, and sent it would fail every save of
            # the tab (review F8 7). Skipped, never sent, and said.
            print("PdfPane: not written: a %s on page %d has no place on "
                  "the page (a damaged unsaved mark), so it was left out"
                  % (mark.annot.kind, mark.annot.page + 1))
        if mark.op != "add" and not mark.annot.obj:
            print("PdfPane: not written: %s on page %d has no object of its "
                  "own (a direct dictionary), so it can be shown but not "
                  "changed" % (mark.annot.kind, mark.annot.page + 1))
    # "keep" without a name behaves as "claim": an edit note signed by
    # nobody says nothing, and leaving the date untouched as well would make
    # an edited note indistinguishable from an untouched one.
    claim = edit_mode == "claim" or not author
    edits = [(m.annot, sent_note_text(m.text, author, edit_mode))
             for m in noted]
    checked = {"expect": expect} if expect is not None else {}
    if read_pages:
        checked["read_pages"] = read_pages
    if full is not None:
        checked["full"] = full
    done = backend.apply_annotations(
        path, removals=[(m.annot, base(m)) for m in going],
        edits=[(m.annot, text, base(m)) for m, (_a, text)
               in zip(noted, edits)],
        additions=[m.annot for m in coming], password=password,
        author=author, claim=claim, runner=runner, w1=w1, **checked)
    done.sent = {"remove": going, "edit": noted, "add": coming}
    done.dropped = dropped
    written = len(done.removed) + len(done.changed) + len(done.added)
    return written, edits, len(done.changed), done


# Why an op a flush's script could not fit to the file was not written
# (M6), as its console line says it. "unsure": a save that cannot tell
# whether it wrote sent the op (F4), and PdfPane's own write of it explains
# the misfit -- never claimed as another program's change. Said also of an
# op amended after that save: PdfPane's write changed the record, whatever
# the op now holds (the orphan-unsure review's F1).
ORPHAN_CAUSES = {
    "page": "its page is gone",
    "locked": "it is locked in the file",
    "unsure": "PdfPane's own earlier save may have changed it",
    "other": "changed by another program"}

# The flush script's orphan reasons (_FLUSH_JS's found()) that PdfPane's own
# landed write of an op leaves behind, by the op: an edit moves the text
# ("edited"; "keep" with an author), and the date and author too
# ("another": the default and "claim"), never the place PdfPane reads (the
# raw write; a FreeText's redraw keeps its read rect, measured on 1.23.10
# and 1.28.5, but moves the place a record is matched by where 1.28.5's
# redraw rewrites its /Rect, a callout or a cloudy box: "another" under
# every mode, R-RECT); a removal leaves no object ("gone"). Never "hidden"
# (PdfPane writes no /F), "locked" (nor its locks), nor "undrawn": found()
# tests it after the record and the text, and an own write that left a
# mark painting nothing changed its text, so it reads "edited" or
# "another" first (a FreeText emptied, row 9302; hidden-marks delta
# check, finding 1). Not narrowed by mode:
# the op does not record the annotation_edit its unsure save sent it
# under. Any other reason -- an edited note gone, a removed note changed --
# PdfPane's write cannot give: another program's (the review's F2).
OWN_WRITE_LEAVES = {"note": ("edited", "another"), "remove": ("gone",)}


def orphan_causes(done):
    """(mark, cause) per op a flush's script could not fit to the file
    (M6): its PendingMark, and a key of ORPHAN_CAUSES."""
    sent = getattr(done, "sent", None)
    if not sent or not done.orphans:
        return []
    found = []
    for op, index, why in done.orphans:
        mark = sent[op][index]
        # "locked" says what the file says, never whose: PdfPane never
        # writes /F, so it is not its own and not another program's claim.
        found.append((mark, why if why in ("page", "locked")
                      else "unsure" if mark.unsure
                      and why in OWN_WRITE_LEAVES.get(mark.op, ())
                      else "other"))
    return found


def orphan_lines(found):
    """One console line per op a flush's script could not fit to the file
    (M6), from orphan_causes: its cause and any typed text. The tab's
    flush prints them (_orphan), and so does a print's flush into its copy
    (review F8 4)."""
    return ["PdfPane: not written (%s): %s on page %d, %s%s"
            % (ORPHAN_CAUSES[cause], mark.annot.kind, mark.annot.page + 1,
               "object %d" % mark.annot.obj
               if mark.annot.obj else "a new mark",
               " -- your text: %s" % json.dumps(mark.text or "")
               if mark.op == "note" else "")
            for mark, cause in found]


# The load's line, one stem for every form of it (the rebuild start, round
# 2: DRY): a load's start and a rebuild's past REBUILD_LINE_S say
# LOADING_LINE; the read's count (his decision 2026-11-19, option A) the
# file's name, then the pages read so far and the total, each with
# thousands separators (Viewer._say_count).
LOADING = "PdfPane: loading %s"
LOADING_LINE = LOADING + "..."
LOADING_COUNT = LOADING + " -- %s of %s pages read"
# Said when the read is done, before the layout holds the UI thread for
# seconds on a big document (round 2, P-1): the count whole, and what comes.
LOADING_DONE = LOADING_COUNT + "; laying them out..."
# The frame the bar gets to paint LOADING_DONE before the landing's hold
# (ms; Viewer._say_final, read at each load: the rig tries 50/100/200), and
# the most the read waits for the line's write before it goes on (s).
LOADING_PAINT_MS = 100
LOADING_PAINT_WAIT = 5.0
# A Viewer's own rebuild says LOADING_LINE only once its read has run this
# long (s; his decision 2026-11-20: "2s is ok"): under it the bar keeps the
# page line, which is true -- the old version's pages are on screen -- and a
# recompile's whole read fits inside it (the rig's RS-2: verify and fig10
# land within 0.85 s of the copy). Read at each reload, so the rig can try
# a value in memory; 0 says it on every rebuild, by the same code.
REBUILD_LINE_S = 2.0
# The landing's hold P-1's final line explains grows with the pages laid
# out, not with the read (attack-rs A1): a rebuild says the final line, with
# its frame, when it showed its line or when its landing is predicted to
# hold the UI about a second -- 1,000 pages when the count changed
# (write_buffer, then Sublime's first layout: pgfmanual's 1,321 pages
# 1.9-2.1 s, RIG-Q1), 10,000 when it kept it (big20k's 20,000 pages
# 1.7-1.9 s, the F1 build). Read at each reload, as REBUILD_LINE_S.
FINAL_PAGES_CHANGED = 1000
FINAL_PAGES_KEPT = 10000


def landing_holds(pages, changed):
    """Will a rebuild's landing of `pages` pages hold the UI about a second
    or more -- `changed`: its page count differs from the layout's?"""
    return pages >= (FINAL_PAGES_CHANGED if changed else FINAL_PAGES_KEPT)


# W1's fallback (W-5): its copy-in failed, and the save was written in
# place instead. Only what is known -- no room, a read error and a read the
# hold refused all end at 71 (review round 3, R3-5): the console has cat's
# and tee's own words.
W1_IN_PLACE = ("PdfPane: WSL could not make the save's working copy -- saved "
               "in place (slow); the console says why")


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


#: The buffers S found in sight at the tick before this one (P1's leaving
#: tick): written and read by _tick alone, on the async thread. Empty after
#: a plugin reload, whose new places are unlaid (P2) anyway.
_seen_before = frozenset()


def read_sight():
    """S, the tick's one sight reading (#4, idle-lazy design 3.1): (live,
    seen) -- every view id some window lists, its transient preview
    included (live()'s notion), and the buffer key (_buffer_key) of every
    view that is a selected sheet of its group (in_sight()'s notion, C28,
    C45). Keyed by buffer, so a clone in sight in any window makes its tab's
    Viewer poll fully. About 1 + per window (2 + per group (1 + 2 per
    selected sheet)) API calls, however many PDFs are open. None when a
    read raises: the tick then polls every Viewer fully."""
    live_ids, seen = set(), set()
    try:
        for window in sublime.windows():
            for view in window.views(include_transient=True):
                live_ids.add(view.id())
            for group in range(window.num_groups() or 0):
                for sheet in window.selected_sheets_in_group(group) or ():
                    view = sheet.view()
                    if view is not None:
                        seen.add(_buffer_key(view))
    except Exception:
        traceback.print_exc()
        return None
    return live_ids, frozenset(seen)


def _tick():
    """Sublime exposes no scroll event, so the viewport has to be polled.

    Runs on Sublime's async thread, which is allowed to read view geometry;
    everything it schedules that mutates a view goes through set_timeout.
    """
    global _ticking, _seen_before
    # A parse on a worker steps aside while this thread runs Python
    # (pdftext.courtesy). Its ident is the one stable name it has: Sublime
    # made it outside `threading`, so current_thread() is a new Dummy each
    # time (rig, Stream 5 round 2).
    pdftext.defer_to(threading.get_ident())
    # S (#4, idle-lazy design 3.1): which views are open and which buffers
    # are in sight, read once for every Viewer. None when the read raised:
    # then every Viewer polls fully, as before #4.
    sight = read_sight()
    seen_before = _seen_before
    _seen_before = sight[1] if sight is not None else frozenset()
    for viewer in list(VIEWERS.values()):
        try:
            if sight is None:
                viewer.poll()
            else:
                viewer.beat(sight[0], sight[1], seen_before)
        except Exception as e:
            print("PdfPane: poll failed:", e)
    # Find All's panel lists ride this poll (find-all 8.2, T8b): their
    # links, a stale panel shown from the switcher, a viewport his own.
    matches = getattr(_package, "matches", None)
    if matches is not None and matches.listing_now():
        sublime.set_timeout(matches.tick, 0)
    # R-BOX: a pending box looks for its moment once a tick -- "at startup,
    # once Sublime is in front" without an activation (F11).
    retry_boxes()
    with _tick_lock:
        if not VIEWERS:
            _ticking = False
            return
    sublime.set_timeout_async(_tick, max(20, tick_setting("poll_ms", 120)))


class Place:
    """What belongs to one view of a PDF's buffer, inside its one Viewer
    (design 2.6b): where that view is, its history, its selection, its
    pending restore. The tab's own view is one place among them, with no
    special road; a clone's place is made when the tab's poll first reads
    it, or a command first asks for it, and pruned once no window lists
    the clone. What belongs to the buffer stays on the Viewer: the pages,
    the zoom, the marks, the search.

    A view's y is its own layout's. The tab's layout IS the Viewer's
    Layout; a clone's is its own, taller wherever Split View wraps a
    page's line (NO-CLONE2 (a)), so to_layout and from_layout are the one
    road between a view's y and the Layout: the identity for the tab, the
    clone's own rows for a clone (Viewer.from_clone, Viewer.to_clone).
    """

    # Where the reader was before a jump, and where they were before going
    # back. Bounded because a session can be long and a place is cheap but
    # not free.
    HISTORY = 64

    def __init__(self, viewer, view, tab):
        self.viewer = viewer
        self.view = view
        self.tab = tab
        # The view put back after Sublime's own find moved it (docs/PLAN.md,
        # item 1, step 0, items 1-4). See viewport.py. One per view: a
        # landing in a clone is put back in the clone.
        self.restore = viewport.ViewportRestore(
            view.viewport_position,
            lambda position: view.set_viewport_position(position, False),
            sublime.set_timeout,
            bottom=lambda: view.layout_extent()[1] - view.viewport_extent()[1],
            current_line=self.host_line_bottom)
        # The pages this view shows, read at the last sync_wanted.
        self.visible = (0, -1)
        # Where the reader was, while the buffer still described the pages,
        # and the viewport it was read from (poll).
        self.last_anchor = None
        self.last_position = None
        # How many destinations this place has set with _scroll_to(), ever.
        # A number somebody else's frozen reading can be compared against to
        # ask "is that reading still current?", which the POSITION cannot
        # answer: poll() writes last_position from the async thread eight
        # times a second, so a position that changed says nothing about
        # whether a key of ours moved the view. _scroll_to bumps this, and
        # put_back (F4: the adoption's restore must not undo an Escape).
        # See findui._Revealed, its only reader.
        self.destinations = 0
        # The selection select() put there last, as (a, b) pairs: an event
        # finding the selection still there is ours, however late it comes.
        self.selected_by_us = None
        # (page, fraction) to restore after a reflow, and where the viewport
        # sat ACROSS the page: each view keeps its content.
        self.anchor = None
        self.h_anchor = None
        # `destinations` when `anchor` was taken (hold_anchor, N2): a
        # restore that finds the count moved since puts back the newer
        # destination of ours, `last_anchor`, instead.
        self.anchor_at = None
        # A forward search's band, (page, rect, destinations, position): the
        # landing's page and rect, the count right after its write and the
        # position written. While nothing has moved since (kept_band), the
        # landing's x is the BAND's, not pixels: a settle and a refit's
        # restore ask shown_across again on the layout they find (RQ6b's
        # round 2); y stays the anchor's, as every reflow's.
        # `_band_fresh`: kept_band as keep_anchor read it, before a reflow
        # moves the view; restore_anchor consumes it.
        self.band = None
        self._band_fresh = None
        # Fresh-open landings (design 3, 2.1). `laid`: this view has been a
        # reading of the pages -- its whole extent, the buffer ours, its
        # rows the pages' -- at least once (or its last exit ran); one-way,
        # UI thread only. `owed`: a destination of ours not yet written to
        # the view -- True, or the `then` to run once it is -- None when
        # nothing is owed. `unlaid_since`: the poll's clock at its first
        # tick that reached the settle check for this place (the last exit,
        # 2.6); written and read by the poll.
        self.laid = False
        self.owed = None
        self.unlaid_since = None
        # The poll's notes' reader_position() for reader_anchor, (thread
        # ident, position), while they read this place (R, 3.4 (b)).
        self._noted = None
        # A settle() posted and not run yet: the poll posts one at a time,
        # as it does ensure_buffer (`_repairing`), so a UI thread busy for
        # a while finds one landing to run, not one per tick.
        self._settling = False
        # The view's jump history, as anchors (page, fraction): a zoom or a
        # reload moves every y, and Back lands on the same content (call 40).
        self.back = []
        self.forward = []
        # What update_status last wrote here, so poll() can stay quiet.
        self._status_line = None
        # Told of every splice of the host line and of a move of it, by this
        # view's find wiring (findui._Tab), which tracks its points through
        # them and parks the selection again. None until a find panel needs
        # it (W1: one per view).
        self.suffix_watcher = None

    def live(self):
        return live(self.view)

    def take(self, old_place):
        """The history of this view's place in the Viewer before this one: a
        hand-over or an adoption keeps the view he is left with on its
        place, and its Back with it (V7, W4). As anchors, so the new
        Viewer's layout reads them as the old one's did."""
        self.back = list(old_place.back)
        self.forward = list(old_place.forward)

    def viewport_position(self):
        """The view's own viewport, whatever a restore holds."""
        return self.view.viewport_position()

    def viewport_extent(self):
        """The view's viewport extent. Inside a poll its thread reads it
        once per place and shares it -- the refit check, read_visible, the
        drawn window's window_wanted (#4's C2) -- under R's memo; every
        other caller asks Sublime. Only the extent: a position is never
        shared past the notes loop (design 3.4 (b), AP-1)."""
        memo = self.viewer._memo_now()
        if memo is None:
            return self.view.viewport_extent()
        key = ("extent", id(self))
        if key not in memo:
            memo[key] = self.view.viewport_extent()
        return memo[key]

    def window_to_layout(self, point):
        """A window point of a press in this view, in the Viewer's Layout:
        the clone's own rows for a clone (from_clone)."""
        x, y = self.view.window_to_layout(point)
        if self.tab:
            return x, y
        return self.viewer.from_clone(self.view, x, y)

    def put_back(self, position):
        """The view exactly where it was: a cancelled preview. Not laid out
        yet, it is parked like any move of ours (design 3, 2.2). Laid, the
        write, then the note -- and it counts (F4): the adoption's restore
        captured before an Escape or an outline cancel must not undo it."""
        if self._waits():
            self._note(position)
            self.owed = True
            self.destinations += 1
            return
        # Its pages drawn first (the drawn window): the write lands on them.
        self.viewer.draw_for([self.to_layout(position[1])], self)
        self.view.set_viewport_position(position, False)
        self._note(position)
        self.destinations += 1
        # The write may be the first on a whole reading (_waits() laid it
        # here, before the poll's settle): nothing is owed any more (R-1).
        self.owed = None

    def set_viewport_y(self, layout_y):
        """Put the view at `layout_y`, a y of the Viewer's Layout, its x
        kept unless its page fits it (fit_x): a place restored at a load,
        before the first paint, not a destination of the reader's (no
        `destinations`). Not laid out yet, it is owed until the view is
        (design 3, 2.2). fit_x because a fitted clone restored at a
        restart comes back at x 0 with the zoom kept, about 60 of its
        401 px in view (RIG-4 (3))."""
        x = self.fit_x(self.view.viewport_position()[0])
        # The destination's pages drawn (the drawn window): this write does
        # not go through _scroll_to.
        self.viewer.draw_for([layout_y], self)
        position = (x, self.from_layout(layout_y))
        if self._waits():
            self._note(position, layout_y)
            self.owed = True
            return
        self.view.set_viewport_position(position, False)
        self._note(position, layout_y)
        self.owed = None                # as put_back (R-1)

    def place_x(self):
        """The load's placement of a view set_viewport_y does not place
        (page 1, or no stored page): its x through fit_x, its y untouched,
        nothing done when the x is already that. Not a destination of the
        reader's (no `destinations`). Not laid out yet, it is parked as
        set_viewport_y parks -- noted, owed, the view not touched -- and
        settle writes it at the first reading (design 3: PdfPane moves no
        view that is not a reading)."""
        x, y = self.view.viewport_position()
        fitted = self.fit_x(x)
        if fitted == x:
            return
        position = (fitted, y)
        self.viewer.draw_for([self.to_layout(y)], self)
        if self._waits():
            self._note(position)
            self.owed = True
            return
        self.view.set_viewport_position(position, False)

    def layout_extent(self):
        return self.view.layout_extent()

    # -- mapping -----------------------------------------------------------

    def to_layout(self, y):
        """This view's y, in the Viewer's Layout."""
        if self.tab:
            return y
        return self.viewer.from_clone(self.view, 0.0, y)[1]

    def from_layout(self, y, draw=True):
        """A y of the Viewer's Layout, in this view. In a clone the pages
        there are drawn FIRST (the drawn window, RW-4, A-M7): the clone's
        rows are then the pages', so the conversion is exact even where the
        clone lays a line out taller than the tab -- every caller converting
        a destination gets that by construction. `draw` False for a line
        that is always drawn (the host line's). UI thread when `draw`."""
        if self.tab:
            return y
        if draw:
            self.viewer.draw_for([y], self)
        return self.viewer.to_clone(self.view, y)

    def host_line_y(self):
        """The y of the host line in this view, where the find panel's
        landings and our parks are, or None while no line holds one."""
        y = self.viewer.host_line_y()
        return None if y is None else self.from_layout(y, draw=False)

    def host_line_bottom(self):
        """The y of the host line's BOTTOM in this view, or None: where
        Sublime's find scrolls its text to -- an inline page's line is
        page-tall, and the text sits at its baseline (inline pages, C3) --
        so ViewportRestore reads its centring off it. The landing itself
        keeps host_line_y, the line's top."""
        y = self.viewer.host_line_bottom()
        return None if y is None else self.from_layout(y, draw=False)

    # -- where the reader is -----------------------------------------------
    #
    # Sublime's own find scrolls to the line it found, and under the native
    # find panel that is the host line, usually a page away (docs/PLAN.md,
    # item 1, step 0, item 1). Until the view is put back, the viewport is
    # not where the reader is, and nothing may read it as that (item 4).

    def reader_position(self):
        """The viewport, or a pending restore's target instead of it.

        What the poll and every keystroke read. Read once, the target first:
        poll() asks from the async thread, and a restore resolving between
        two reads would pair its target with the displaced view.
        """
        target = self.restore.target
        if target is not None:
            return target
        # While the view is no reading of the pages, the stored place is
        # where the reader is (design 3, 2.1): a landing owed, the bytes of
        # a read-back or rebuild in the buffer, a clone's unlaid rows.
        stored = self.last_position
        if stored is not None and not self.reads():
            return stored
        return self.view.viewport_position()

    # -- is the view a reading? (fresh-open landings, design 3) ------------
    #
    # PdfPane must not move or record against a view that is not a reading
    # of the pages; what it wants to do then is held, and done at the first
    # reading that is one. Sublime lays a long buffer out over seconds after
    # it is written, and until then its scrolls are clamped to the part laid
    # out (FS-1/2/3, the rig's 7b92262 runs). One predicate says "the view
    # reads", and one stored place -- `last_position` / `last_anchor` -- is
    # where the reader is while it does not: every move of ours writes it at
    # once (_note), the poll writes it from the view only while it reads.

    def reads(self):
        """Is this view a reading of where the reader is? Laid out whole once
        (`laid`), nothing of ours still to write (`owed`), the buffer one
        line per page, and -- a clone -- its rows the pages'."""
        return self.laid and self.owed is None \
            and self.viewer.buffer_is_ours() and self.rows_laid()

    def qualifies(self):
        """Is the view, now, the reading `laid` waits for: an extent
        Layout.settled takes (the adoption's own test), the buffer ours, and a
        clone's rows the pages' (G-3: always all three)?"""
        viewer = self.viewer
        if not viewer.layout:
            return False
        extent = self.layout_extent()
        return viewer.layout.settled(extent[1]) and viewer.buffer_is_ours() \
            and self.rows_laid()

    def _waits(self):
        """Not laid out yet? The first time the reading qualifies it sets
        `laid` and nothing else: an owed place stays readable until a write
        clears it (B1). UI thread only."""
        if self.laid:
            return False
        if self.qualifies():
            self.laid = True
            return False
        return True

    def _note(self, position, layout_y=None):
        """A move of ours IS where the reader is, from now on (N1): a
        repair restoring `last_anchor` puts back this, not the poll's
        older reading (RL-1). The anchor from `layout_y` when the Layout y
        is known; otherwise through this view's rows, and only while they
        are the pages' (F2's B): a clone over unlaid rows keeps its older
        anchor."""
        self.last_position = position
        layout = self.viewer.layout
        if layout_y is not None:
            self.last_anchor = layout.anchor_from(layout_y)
            return
        anchor = layout.anchor_from(self.to_layout(position[1]))
        if self.rows_laid():
            self.last_anchor = anchor

    def bottom(self):
        """The lowest y this view scrolls to: master's `layout_extent -
        viewport` while it reads, the Layout's height otherwise (A2) -- a
        partial or a bytes extent would clamp a far target to it."""
        viewport = self.view.viewport_extent()[1]
        if self.reads():
            return max(0.0, self.view.layout_extent()[1] - viewport)
        return max(0.0, self.viewer.layout.total_height() - viewport)

    def band_landing(self, page, rect, x):
        """Where a forward search's band on `page` lands in this view now
        (reveal_rect's rule): a third down; across, on a page wider than
        the view, shown_across from `x` -- the band cropped to its page as
        the overlay draws it -- inside the across clamp, and `x` kept on a
        page the view holds, so fit width never moves sideways. `rect`
        None: the page's top."""
        viewer = self.viewer
        layout = viewer.layout
        width, height = self.view.viewport_extent()
        y = layout.offsets()[page]
        if rect is not None:
            w, _h = layout.page_size(page)
            scale = float(w) / layout.boxes[page].w_pt
            y += layout.chrome + rect[1] * scale
            if w > width:
                left = viewer.paper_left()
                x = shown_across(x, width,
                                 left + max(0.0, rect[0] * scale),
                                 left + min(float(w), rect[2] * scale))
                # Within the across clamp (scroll_by's, PdfPane's own
                # paper): a stale x from before a refit (RV2b) would else
                # show the band with the page cut off and blank beside it.
                # It never takes the band out of sight: the band ends on
                # the paper.
                x = max(0.0, min(x, left + w + SIDE_SLACK - width))
        return x, max(0.0, y - height / 3.0)

    # How far the reader may be from the band's landing and still be on it:
    # Sublime's own rounding of a written position, not a scroll of his.
    BAND_SLACK = 2.0

    def kept_band(self, moved=True):
        """The forward search's band while nothing has moved since its
        landing, else None (and forgotten): no destination of ours since
        (`destinations`), and -- `moved` -- the reader still where it put
        him, so a wheel of his is never undone. Owed, only the count: the
        view is no reading yet, and a refit in the wait moves the stored
        place itself."""
        band = self.band
        if band is None:
            return None
        page, _rect, count, position = band
        here = self.reader_position()
        if count == self.destinations and page < self.viewer.n_pages() \
                and (not moved or self.owed is not None
                     or (abs(here[0] - position[0]) <= self.BAND_SLACK
                         and abs(here[1] - position[1]) <= self.BAND_SLACK)):
            return band
        self.band = None
        return None

    def _restamp(self, band, position):
        """A write of ours that kept `band` (a settle, a refit's restore,
        a held reveal's retry): the band goes on from it."""
        if band is not None:
            self.band = (band[0], band[1], self.destinations, position)

    def hold_anchor(self, anchor, count=None):
        """`anchor` for a later restore, with the `destinations` count it
        was read at -- an async capture passes the count it read BEFORE the
        anchor (F5): a move of ours since then wins at the restore (N2)."""
        self.anchor = anchor
        self.anchor_at = self.destinations if count is None else count

    def settle(self, expired=False):
        """The poll's landing, on the UI thread (design 3, 2.3): the first
        reading that qualifies makes this view laid, and an owed place is
        written then, its `then` with it. `expired` is the last exit (2.6):
        the extent never qualified, so it is waived -- the buffer and the
        rows never are (G-3) -- and the owed place is written once, with
        no `then`."""
        self._settling = False
        viewer = self.viewer
        if self.laid or viewer._closed or not viewer.layout \
                or not self.live():
            return
        if not (viewer.buffer_is_ours() and self.rows_laid()):
            return
        if not expired and not self.qualifies():
            return
        self.laid = True
        owed = self.owed
        if owed is not None:
            then = owed if owed is not True and not expired else None
            position = self.last_position
            if self.last_anchor is not None:
                y = viewer.layout.position_from_anchor(*self.last_anchor)
                position = (position[0], max(0.0, self.from_layout(y)))
            # Its x through fit_x (F-1): a PgDn parked in the wait reaches
            # here with the stored x, through no reflow and no load.
            position = (self.fit_x(position[0]), position[1])
            # A forward search's landing nothing has moved since brings its
            # band into sight across on the layout as it is now: a refit in
            # the wait changed the width the parked x was read at (RV2). Its
            # y is the anchor's, as every parked place's.
            band = self.kept_band()
            if band is not None:
                position = (self.band_landing(band[0], band[1],
                                              position[0])[0], position[1])
            self._scroll_to(position, then)
            self._restamp(band, position)
        viewer.sync_wanted()
        self.update_status()

    def remembered_position(self):
        """The viewport from BEFORE an event of Sublime's find.

        A pending restore's target, else the last poll's reading: a landing
        has scrolled the view by the time its handler runs, so the view
        cannot say, and the poll is at most one tick old (step 5).
        """
        target = self.restore.target
        if target is not None:
            return target
        if self.last_position is not None:
            return self.last_position
        return self.view.viewport_position()

    def remembered_page(self):
        """The page of remembered_position(). Where a search from the find
        panel starts -- not current_page(), which a landing has just
        scrolled away -- and where the host line goes when the panel opens."""
        return self.viewer.layout.anchor_from(
            self.to_layout(self.remembered_position()[1]))[0]

    def rows_laid(self):
        """Do this view's rows describe the pages, as of now? Asked AFTER a
        reading of them, so a read that lands under it is seen: a clone's
        rows are read off the view, and from the async thread a poll can
        read them over a read-back's bytes, or before write_buffer's push,
        when every line lies above a far clone's y and it reads as the last
        page -- which the repair then put it on (NO-CLONE3, FINDING 2; the
        road and its numbers: PLAN). The size first: the rig saw the last
        row back at its page's y with the bytes still in the buffer. The
        tab's place reads no rows. Half the Layout's last line: a clone's
        rows are its own, never that far from the tab's."""
        if self.tab:
            return True
        viewer = self.viewer
        last = viewer.n_pages() - 1
        return viewer.buffer_is_ours_now() and last >= 0 and _line_top(
            self.view, last) >= viewer.layout.offsets()[last] / 2.0

    def reader_anchor(self):
        """(page, fraction) of where the reader is, in the Layout; the last
        good one while this view's rows are no pages (rows_laid), and the
        stored one while the view is no reading (reads()). Inside the poll's
        notes, on its own thread, the reader_position() they just read for
        this place (`_noted`: R, the idle-lazy design 3.4 (b), shared by that
        pair only -- every other anchor reads the view afresh, so none is
        older than its count, F5/N2)."""
        stored = self.last_anchor
        if stored is not None and not self.reads():
            return stored
        noted = self._noted
        if noted is not None and noted[0] == threading.get_ident():
            position = noted[1]
        else:
            position = self.reader_position()
        anchor = self.viewer.layout.anchor_from(
            self.to_layout(position[1]))
        return anchor if self.rows_laid() else self.last_anchor or anchor

    def current_page(self):
        """0-based index of the topmost page in this view. Never past the
        document's end: `visible` is the last read_visible's, and a reload
        that shortened the document replaces the Layout before the next
        read -- the bar said "Page 8 / 5" in between (the poll's thread
        too), and the place kept was a page the file no longer has. The
        last page is where the reload's anchor lands then
        (position_from_anchor clamps the same way)."""
        return min(self.visible[0], max(0, self.viewer.n_pages() - 1))

    def shown_page(self):
        """The page the bar names as ON SCREEN while a destination is owed
        -- only when certain (his decision 2026-11-18, "as recommended":
        A). Certain is one state: an EMPTY buffer with our phantoms up (a
        fresh open's wait: the rig's RIG-5 measured the tab's buffer at
        size 0 from on_ready until it is ours) puts every phantom at point
        0, page 1's phantom first, so page 1 while the viewport's
        top is inside that first slot. Every other state of the wait is the
        dash (None): below page 1's slot (build2b's re-check: page 1's sheet
        again at slot 2, the target's at slot 3); the turn to our page lines
        just before the landing, whose rows are not laid at the view's y yet
        (the rig on 2715427: "Page 93 / 93", "Page 47 / 93", "Page 1321 /
        1321" for 151-682 ms -- the rows' reading, the tab's rows_laid()
        being True by definition); a partial layout over page lines; a
        read-back's bytes; a clone's rows.

        Inline pages push nothing over a buffer that is not ours (never the
        one-point state, apply_phantoms), so the certain state is never made
        any more -- nor was it on master since F1 (rig RI-7: a fresh open
        pushes nothing until _loaded, then N distinct points) -- and this
        answers the dash. Kept: it is the one state that would be certain."""
        layout = self.viewer.layout
        if not layout or self.view.size() != 0 \
                or not self.viewer.phantoms_up():
            return None
        # Page 1's slot: its line (one chrome) and its sheet.
        slot = layout.offsets()[1] if layout.n_pages() > 1 \
            else layout.total_height()
        return 0 if self.view.viewport_position()[1] < slot else None

    def read_visible(self):
        """The pages this view shows now, by its own rows -- or, while it is
        no reading, the pages at the stored place (design 3, 2.1)."""
        layout = self.viewer.layout
        stored = self.last_anchor
        if stored is not None and not self.reads():
            self.visible = layout.visible_range(
                layout.position_from_anchor(*stored),
                self.viewport_extent()[1])
            return self.visible
        if self.tab:
            self.visible = layout.visible_range(
                self.reader_position()[1], self.viewport_extent()[1])
        else:
            visible = self.viewer.clone_range(self.view)
            if self.rows_laid():
                self.visible = visible
        return self.visible

    def _scroll_to(self, position, then=None):
        """The viewer moving this view itself: a zoom, a refit, a reload, a
        jump, a key. A restore still pending from an event of Sublime's find
        puts back THIS from now on, rather than writing back the position
        from before and fighting it (review of step 6, B3) -- a zoom inside
        its 32 ms used to end on the pre-zoom position. What it watches for
        as Sublime's undoing is unchanged.

        AND THIS IS WHERE THE READER IS, from this moment (2026-09-23).
        `last_position` is what remembered_position() answers when no
        restore is pending, and only poll() wrote it -- eight times a
        second -- so for up to `poll_ms` after any destination this package
        set, "where the reader was" meant "where he was before the key he
        just pressed". A landing inside that window then put the key's own
        scroll back: measured in review as `down`, then shift+down in the
        same window, snapping back.

        Here rather than in each caller, because this method IS the
        definition of PdfPane moving the view on purpose -- that is why
        restore.follow() lives here too -- and every one of its callers is
        a destination of the reader's: a scroll key, goto, back, forward,
        the end keys, a forward search's reveal, and restore_anchor putting
        the same content back at a new width. A second line each caller had
        to remember is a line a caller eventually forgets, which is exactly
        what happened: reveal_hit() remembered it, and scroll_by(), added
        later, did not. reveal_hit() now calls this and keeps nothing of
        its own.

        AND IT COUNTS ITSELF (`destinations`), for the same reason and in
        the same one place. `last_position` self-refreshes: a reader who
        holds a stale position can at least read the current one again.
        A reading somebody FROZE cannot -- findui's pre-hook takes one at
        on_text_command and restores to it a frame later -- so it needs to
        ask "has this package set a destination since I read?" and only a
        counter answers that. Not the position: poll() writes that from
        the async thread eight times a second, so "it changed" would fire
        on the reader sitting still, and a fallback armed by the poll
        would undo the very fix the pre-hook is.

        AND NOT BEFORE THE VIEW IS A READING (fresh-open landings, design
        3, 2.2). Not laid out yet, the destination is parked: noted as the
        reader's place, owed (`then` with it), counted, and the view not
        touched -- the poll's settle() writes it at the first reading that
        qualifies. Laid, the note comes BEFORE the write (a poll inside the
        write reads this destination, B1) and `owed` is cleared only AFTER
        it; a superseded owed `then` is dropped, and this call's own runs
        last.
        """
        if self._waits():
            self._note(position)
            self.owed = then or True
            self.destinations += 1
            return
        # The destination's pages drawn first (the drawn window): the one
        # draw of every move of ours through here -- a clone's caller drew
        # it already when it converted the Layout y (from_layout), and this
        # finds nothing to do.
        self.viewer.draw_for([self.to_layout(position[1])], self)
        self._note(position)
        self.restore.follow(position)
        self.last_position = position
        self.destinations += 1
        self.view.set_viewport_position(position, False)
        self.owed = None
        if then is not None:
            then()

    # -- moving it ---------------------------------------------------------

    def goto(self, page, remember=True, keep_place=True):
        """Scroll this view to a 1-based page number.

        `remember` pushes where the reader was onto the back stack. It is on
        for the jumps that come out of nowhere -- a link, an outline entry, a
        forward search, "go to page" -- and off for the ones that are just
        scrolling, because a back button that undoes a keypress is noise.

        `keep_place` is for a PREVIEW, and False is the whole of what makes
        one safe. Arrowing through an outline scrolls the page behind the
        panel; every one of those is a `goto`, and a goto ends in
        update_status(), whose first line is remember_place() -- which
        writes `pdf_pane_page` AND calls remember_page(), the one that
        persists to places.json OUTSIDE the session. So a reader who opened
        the outline, arrowed past forty entries and pressed escape would
        have the last previewed page recorded as where they left off, across
        restarts, having navigated nowhere. `remember=False` does not cover
        it: that is the back stack, a different thing.
        """
        viewer = self.viewer
        if not viewer.layout:
            return
        if remember:
            self.push_history()
        i = max(0, min(int(page) - 1, viewer.n_pages() - 1))
        x = self.reader_position()[0]
        top = viewer.layout.page_top(i)
        self._scroll_to((x, self.from_layout(top)))
        viewer.sync_wanted()
        if keep_place:
            self.update_status()
        else:
            self._status_line = None    # so the next real tick rewrites it

    def step_page(self, amount):
        """PgDn and PgUp (his key spec, 2026-11-05): a page's top. PgDn the
        next page's, and on the last page the document's bottom; PgUp, from
        the middle of a page, that page's own top, and from its top the page
        above's (his Q-G answer). The topmost page
        in this view counts, read now: a wheel since the last poll moved it.
        No back entry: they move as scrolling does (call 36)."""
        viewer = self.viewer
        if not viewer.layout:
            return
        current = self.read_visible()[0]
        target = current + int(amount)
        if amount > 0 and target >= viewer.n_pages():
            # Past the last page (his answer, 2026-11-05): the document's
            # bottom; pressed again there, nothing. Never back up to the
            # last page's top from below it.
            x, y = self.reader_position()
            bottom = self.bottom()
            if y < bottom - 0.5:
                self._scroll_to((x, bottom))
                viewer.sync_wanted()
                self.update_status()
            return
        if amount < 0:
            top = self.from_layout(viewer.layout.page_top(current))
            if self.reader_position()[1] > top + 1.0:
                target += 1             # this page's top first
        self.goto(target + 1, remember=False)

    def push_history(self, anchor=None):
        """Where the reader is goes on the back stack -- or `anchor`, where
        he was before a preview moved the view (the outline)."""
        if not self.viewer.layout:
            return
        self.back.append(anchor or self.reader_anchor())
        del self.back[:-self.HISTORY]
        del self.forward[:]

    def _jump_to_anchor(self, anchor):
        """Back and Forward: the anchor's content, through _scroll_to --
        never restore_anchor, whose anchor is a reflow's alone."""
        x = self.reader_position()[0]
        y = self.viewer.layout.position_from_anchor(*anchor)
        self._scroll_to((x, max(0.0, self.from_layout(y))))
        self.viewer.sync_wanted()
        self.update_status()

    def go_back(self):
        """Undo the last jump. Returns False if there is nothing to undo."""
        if not self.back or not self.viewer.layout:
            return False
        self.forward.append(self.reader_anchor())
        self._jump_to_anchor(self.back.pop())
        return True

    def go_forward(self):
        if not self.forward or not self.viewer.layout:
            return False
        self.back.append(self.reader_anchor())
        self._jump_to_anchor(self.forward.pop())
        return True

    def scroll_by(self, delta, across=False):
        """Move this view by `delta` layout units, clamped to the document.

        `across` is the same key sideways -- left and right, bound since
        2026-09-23. One method and one clamp rather than a second path,
        because every viewport move in here goes through _scroll_to() and a
        second one would be a second thing to keep following a pending
        restore. What differs is the limit, and both are measured in a
        running 4213 (../PdfPane-Rig, ANSWERS.md items 11 and 12):

          y stops at `layout_extent - viewport_extent`, to 0.0 px, and
            Sublime clamps it there itself;
          x stops SIDE_SLACK px past that -- and Sublime does NOT clamp x,
            so this has to. Asked for an x nothing can scroll to, the view
            takes it and the page leaves the window.

        At fit-width the layout is narrower than the viewport and the whole
        sideways travel is those few pixels. The key moves the view to the
        clamp once and then does nothing more -- which is exactly what
        `down` already does at the end of the document, and the reason
        there is no bounce, no beep and no line on the console: a key that
        answered back at one zoom and not at another would be reporting the
        zoom, not the press.

        The view's own extents: a clone's layout is its own.
        """
        if not self.viewer.layout:
            return
        x, y = self.reader_position()
        if across:
            # The view's own extent, and PdfPane's own paper too (attack-
            # inline D2): an extent millions of px wide (a transient) must
            # not carry x there.
            vw = self.view.viewport_extent()[0]
            viewer = self.viewer
            limit = max(0.0, min(
                self.view.layout_extent()[0] - vw + SIDE_SLACK,
                viewer.paper_left() + viewer.width + SIDE_SLACK - vw))
            self._scroll_to((min(max(0.0, x + delta), limit), y))
            # No sync_wanted and no update_status: which pages are visible is
            # read off y alone (sync_wanted), and so is the page the status
            # line names. Nothing sideways changes either.
            return
        limit = self.bottom()
        self._scroll_to((x, min(max(0.0, y + delta), limit)))
        self.viewer.sync_wanted()
        self.update_status()

    def keep_anchor(self):
        """Before a reflow: where this view's reader is, to be put back
        after it (restore_anchor). The reader's position, never the view:
        while a restore is pending the view is where Sublime's find put it,
        and _scroll_to would then defend THAT (review of step 6, round 3)."""
        if self.viewer.layout:
            self.hold_anchor(self.reader_anchor())
            self.h_anchor = self._h_anchor_from()
            # Read before the reflow moves the view (restore_anchor).
            self._band_fresh = self.kept_band()

    def _h_anchor_from(self):
        """Where the middle of the viewport sits ACROSS the page, 0..1.

        The vertical anchor has always been a page and a fraction of it;
        this is the same idea sideways, and without it a zoom kept `x`
        verbatim -- so magnifying past fit-width grew the page rightwards
        from x=0 and pushed the body text off the right of the window.
        Measured against the page rather than the layout because the page
        is what changes width.
        """
        viewer = self.viewer
        if not viewer.width:
            return None
        x = self.reader_position()[0]
        vw = self.view.viewport_extent()[0]
        return (x + vw / 2.0 - viewer.paper_left()) / float(viewer.width)

    def point_left(self):
        """Where this view stands, as pdf_pane_anchor holds it for the Viewer
        it gets next (_place_left): the page, the fraction down it, the
        point across it."""
        page, fraction = self.reader_anchor()
        return [page, fraction, self._h_anchor_from()]

    def fit_x(self, x):
        """The x this view shows its page at, the page fitting it (F-1,
        batch1 item 4): centred, or -- when centring needs more than
        Sublime's SIDE_SLACK of travel past the page -- the furthest x
        Sublime allows, the page whole. `x` itself for a page wider than
        the view, where his point across it is kept.

        The pages are one set, sized and padded for the TAB's width, so a
        narrower clone shows them shifted by the tab's pad: kept as an x,
        that cut a fitted clone's page at its right (FINDING 1; RIG-4 had
        x 294 with the page cut at 1660). Centred, it holds through his
        wheel, PgDn, a click, a drag and a find (RIG-4 (2)).

        PdfPane's own pad and width, not layout_extent(), which can still
        be the old width here: one px short of the measured extent
        (341 = pad + width - vw + 1), so it errs inside. In the tab the
        pad is int((vw - width) / 2) and this is 0, as before.
        """
        viewer = self.viewer
        if not viewer.layout or not viewer.width:
            return x
        width = viewer.width            # every page's (Layout.page_size)
        vw = self.view.viewport_extent()[0]
        if width > vw:
            return x
        left = viewer.paper_left()
        # The furthest x Sublime allows is its extent's: inline, the layout
        # runs em + 5 past the paper (rig RI-4), read from this view now.
        extra = self.view.em_width() + 5
        return max(0.0, min(left - (vw - width) / 2.0,
                            left + width + extra - vw + SIDE_SLACK))

    def restore_anchor(self):
        viewer = self.viewer
        if viewer._closed or not viewer.layout:  # a closed Viewer writes
            return                               # nothing (C4)
        # A forward search's band nothing had moved since when the reflow
        # began (keep_anchor): put back in sight across at the new width
        # (RV3, RV4: a join's refit after the landing). Only through a
        # reflow keep_anchor began; a reload's restore has none.
        band, self._band_fresh = self._band_fresh, None
        if self.owed is not None:
            # An owed place already holds this content (design 3, 2.3):
            # the adoption's restore at the settling tick, a repair in the
            # wait, a zoom or refit -- consumed, and the landing stays.
            self.anchor = self.anchor_at = self.h_anchor = None
            # And the stored position moved to the new Layout, from the
            # anchor: a relative key in the wait reads it (R-2); its x
            # through fit_x, so a fit in the wait lands centred (F-1). A
            # forward search's band is asked again by the settle, on the
            # layout it lands on.
            if self.last_anchor is not None and self.last_position:
                y = viewer.layout.position_from_anchor(*self.last_anchor)
                self.last_position = (self.fit_x(self.last_position[0]),
                                      max(0.0, self.from_layout(y)))
            return
        if self.anchor and self.anchor_at is not None \
                and self.anchor_at != self.destinations \
                and self.last_anchor is not None:
            # A move of ours since this anchor was taken (N2, F7): put back
            # the newer destination, not the place from before it.
            self.anchor = self.last_anchor
        self.anchor_at = None
        here = self.reader_position()
        x = here[0]
        if self.h_anchor is not None and viewer.width:
            # The same point across the page, at the new width. Clamped,
            # because at or below fit-width there is nowhere to scroll and
            # a negative x is not a position.
            vw = self.view.viewport_extent()[0]
            left = viewer.paper_left()
            want = self.h_anchor * float(viewer.width) + left - vw / 2.0
            x = max(0.0, min(want, max(0.0, viewer.width + left - vw)))
            # And a page that fits this view centred in it (F-1): a clone
            # narrower than the tab, whose pad is the tab's.
            x = self.fit_x(x)
            self.h_anchor = None
        if band is not None:
            x = self.band_landing(band[0], band[1], x)[0]
        if not self.anchor:
            # Single-use, and separately: a horizontal restore alone is
            # still worth making, and rebuild_buffer's repair path depends
            # on the vertical anchor having been consumed exactly once.
            if x != here[0]:
                self._scroll_to((x, here[1]))
                self._restamp(band, (x, here[1]))
            return
        page, fraction = self.anchor
        y = viewer.layout.position_from_anchor(page, fraction)
        position = (x, max(0.0, self.from_layout(y)))
        self._scroll_to(position)
        self._restamp(band, position)
        self.anchor = None

    # -- the selection -----------------------------------------------------

    def select(self, regions):
        """Put this view's selection at `regions`, as an edit of our own
        (busy()).

        Nothing at all when it is there already: a park that changes nothing
        raises no event, so none can come back to be parked again.
        """
        self.selected_by_us = [(r.a, r.b) for r in regions]
        selection = self.view.sel()
        if [(r.a, r.b) for r in selection] == self.selected_by_us:
            return
        with self.viewer.busy():
            selection.clear()
            for region in regions:
                selection.add(region)

    def set_status(self, key, text):
        self.view.set_status(key, text)

    def _set_sync_status(self, text, hold=False):
        """A line about an act, on the view it came from (F-STATUS)."""
        return self.viewer._set_sync_status(text, hold, [self])

    def erase_status(self, key):
        self.view.erase_status(key)

    def splice(self, a, b, text):
        """An edit of the host line, through this view (Viewer._splice)."""
        self.view.run_command("pdf_pane_splice",
                              {"a": a, "b": b, "text": text})

    def collapse_selection(self):
        """One empty region at the buffer's start: a rewrite leaves the
        selection over what it wrote (write_buffer)."""
        try:
            self.view.sel().clear()
            self.view.sel().add(sublime.Region(0))
        except Exception:
            pass                    # a view is a view, but not always ours

    def landing_waits(self):
        """Has the selection left where select() put it, on a tab holding
        the suffix, with a find wiring there to handle it? Then Sublime's
        find has landed -- and scrolled -- and the handler has not run yet.
        Without a live watcher nobody will: after a reload of findui.py the
        poll stayed gated for good (review of 2026-09-13). Read once, from
        either thread."""
        viewer = self.viewer
        ours, host, watcher = self.selected_by_us, viewer._host, \
            self.suffix_watcher
        if ours is None or host is None or watcher is None \
                or not watcher.active():
            return False
        # A line laid for another view of the buffer: its edits moved this
        # view's selection, and no handler here will ever answer that.
        if not viewer.owns_suffix(self.view):
            return False
        return [(r.a, r.b) for r in self.view.sel()] != ours

    # -- what it says ------------------------------------------------------

    def update_status(self):
        """This view's place kept (pdf_pane_page), and its status line: its
        own page, the buffer's zoom, on this view (F-STATUS). Written only
        when it says something new -- but not while a rebuild's read counts
        (round 2, P-3): the count owns the `pdfpane` key until the reload
        ends, and the place is still kept."""
        self.remember_place()
        if self.viewer.count_owns_line():
            return
        if self.owed is None:
            line = self.viewer.status_line(self.current_page())
        else:
            # In the wait the stored place is the target, not the screen
            # (design 3, 2.1): the bar names both (W-1).
            line = self.viewer.status_line(self.shown_page(),
                                           going_to=self.current_page())
        if line is not None and line != self._status_line:
            self._status_line = line
            self.set_status("pdfpane", line)

    def remember_place(self):
        """This view's page, so reopening lands where it was left: its own
        pdf_pane_page. The tab's also goes outside the session, as the
        document's last place (remember_page)."""
        viewer = self.viewer
        valid = viewer.tab_valid() if self.tab else self.view.is_valid()
        if not viewer.layout or not valid:
            return
        # Nothing is recorded from a view that is no reading of the pages
        # (design 3, 2.1): FS-2's p. 1 came from a clamped one.
        if not self.reads():
            return
        page = self.current_page() + 1
        # Read before writing, on the same eight-times-a-second path as the
        # status line and for the same reason: this is a settings write that
        # Sublime persists with the session, and the value is unchanged on
        # all but the tick that turns the page. status_probe.py counts it --
        # 240 writes over 240 polls, 12 of which changed anything.
        if self.view.settings().get("pdf_pane_page") != page:
            self.view.settings().set("pdf_pane_page", page)
        if self.tab:
            # And outside the session, so closing the tab does not forget
            # it. remember_page() is a dict lookup on the unchanged tick.
            remember_page(viewer.path, page)

    def take_focus(self):
        """Give this view the focus, the way clicking a buffer would."""
        window = self.view.window() or sublime.active_window()
        if window is not None and self.view.is_valid():
            window.focus_view(self.view)


#: The clipboard route and why there is none, asked once per generation
#: (design v4.1 10.4, 10.14): [] until asked, then [(route, None)] or
#: [(None, why)] -- one look, so the self-check's reason is the look the
#: tabs use (review 10's F2). A route_status() that raised is (None, its
#: error), kept, so it is never asked again (row 5.13).
_ROUTE = []


# -- Copy > Image's one job (design v4 4.4, C22) ---------------------------
#
# There is one clipboard, so there is one copy job for the whole process: a
# press in a tab, in its clone or in another document supersedes the job
# running. A per-Viewer slot would let a slow copy in tab A finish after a
# later one in tab B and pass the sequence check, the last number being our
# own (V9). The slot holds (viewer, token, runner), read and written under
# _COPY_GUARD; the job holds its Viewer, never a place.

_COPY_GUARD = threading.Lock()
_COPY_SLOT = [None]
_COPY_TOKENS = [0]
#: The held line of a copy, and the lines of its end (v4 4.5, v4.1 2.4).
COPYING_LINE = "PdfPane: copying the image..."
NO_IMAGE_LINE = "PdfPane: no image there"
GONE_SINCE_MENU_LINE = ("PdfPane: the document changed since the menu "
                        "opened -- nothing was copied")
PICTURE_CHANGED_LINE = ("PdfPane: the document changed while copying -- "
                        "nothing was copied")


def _take_copy_slot(viewer):
    """A new job's (token, runner), the job before it superseded: its
    runner cancelled and its mutool stopped (kill_all(0) waits for
    nothing), its token dead."""
    with _COPY_GUARD:
        before = _COPY_SLOT[0]
        _COPY_TOKENS[0] += 1
        token, runner = _COPY_TOKENS[0], R.KillableRunner()
        _COPY_SLOT[0] = (viewer, token, runner)
    if before is not None:
        before[2].cancel()
        before[2].kill_all(wait=0)
    return token, runner


def _copy_current(token):
    with _COPY_GUARD:
        return _COPY_SLOT[0] is not None and _COPY_SLOT[0][1] == token


def _drop_copy_job(viewer):
    """Viewer.close(): its own job, if it holds the slot, is killed, so
    nothing is written for a Viewer that is gone (v4 3.7)."""
    with _COPY_GUARD:
        held = _COPY_SLOT[0]
        if held is None or held[0] is not viewer:
            return
        _COPY_SLOT[0] = None
    held[2].cancel()
    held[2].kill_all(wait=0)


def clipboard_route_status():
    """clipboard.route_status(), once: total, cached (_ROUTE)."""
    if not _ROUTE:
        try:
            found = clipboard.route_status()
        except Exception as e:
            found = (None, "looking for a clipboard tool failed (%s)"
                     % clipboard.error_text(e))
        _ROUTE.append(found)
    return _ROUTE[0]


def clipboard_route():
    """The route the tabs use, or None (clipboard_route_status)."""
    return clipboard_route_status()[0]


def pictures_possible(backend):
    """Can Copy > Image show here at all (design v4.1 10.4, 10.14)? The
    backend scans pictures and the platform has a clipboard route. Total:
    it never raises, whatever route() or the backend does -- it runs on
    the load path and in every poll tick, where a raise would leave links,
    annotations, the outline, the index and the marks unread (G1). Its two
    callers: the scan's offer (here, S5) and the entry's is_visible (S6)."""
    try:
        return bool(getattr(backend, "supports_pictures", False)) and \
            clipboard_route() is not None
    except Exception:
        return False


class Viewer:

    def __init__(self, view, path, back, password=None):
        self.view = view
        self.path = path
        self.backend = back
        # Made by rebuild_views (a restart, a plugin reload): its landing
        # owes the find panel's half rather than running it (findui
        # viewer_ready; attach's `restored`).
        self.restored = False
        # The password an encrypted document was opened with, if any. Held
        # for the life of the tab and passed to every backend call: the
        # prompt happens once, before the tab exists, and each of the calls
        # below would otherwise meet the same lock again. Never written to a
        # setting, so it does not survive the session -- and it does travel
        # on the tool's command line, because that is the only interface
        # either mutool or pdftoppm offers.
        self.password = password
        # Set when geometry() refused the document for want of a password, so
        # the open failure can be answered with a prompt rather than a line
        # in the console. A tab restored from a session and a tab opened
        # before renderer discovery answered both arrive here.
        self.locked = False
        self.layout = None
        self.zoom = 1.0
        # What the pages are drawn as: ORIGINAL, SCHEME or INVERT, resolved
        # from shown_appearance() (resolve_appearance), and why it is
        # ORIGINAL against the choice, or None.
        self.appearance, self.appearance_why = ORIGINAL, None
        self.style_used = {}        # the style the appearance was resolved on
        self.width = 0              # current raster width in px
        self.cache = {}             # 0-based page -> data: URL
        # 0-based page -> the paper (r, g, b) of the raster last delivered
        # for it, which is the one `cache` or `stale` holds (deliver is the
        # only writer of both): what its bands are picked by (page_paper).
        self.papers = {}
        # Rasters kept across a change of SIZE, drawn at the new size until
        # their re-render lands -- see invalidate(stretch=True). Never
        # charged to the cache budget: bounded by the viewport instead.
        self.stale = {}
        # The previous build's rasters, kept over a recompile until the new
        # ones land (keep the old pages, his decision 2026-12-01; reload,
        # _reloaded): only pages near sight, only where the page's box is
        # the new build's. A picture only -- nothing of ours is drawn on it
        # and nothing acts on it (bare, redrawing). Charged to the budget in
        # its page's slot (evict), dropped once scrolled away.
        self.previous = {}
        # The boxes those rasters were drawn for, from reload to _reloaded.
        self._previous_boxes = {}
        self._html = {}             # 0-based page -> memoised phantom html
        # And the header in each page's body, memoised the same way.
        # Everything a title is made of is document-wide, so the memo is
        # dropped whole when any of it moves -- apply_phantoms compares them
        # all, and drops _html with it (the body carries the title).
        self._titles = {}
        self._title_inputs = None
        self._title_outline = None
        # How much wider than measured a title's characters are taken to be:
        # 1.0 until a title is seen to run past its page. See _tighten_titles.
        self._title_scale = 1.0
        self.failed = set()         # pages the backend could not produce
        self.inflight = set()       # pages the worker is rendering right now
        self.wanted = []            # page snapshot for the worker, best first
        self.cap = 1                # pages per batch, alongside self.wanted
        self.budget = None          # budget_bytes() at the last sync_wanted
        # What each page cost at the last evict that saw it, in bytes, at
        # this raster generation (the budget's rule, PLAN "The budget holds
        # the prefetch"). K1, keep: evict drops resident pages off screen,
        # farthest first, until the charges fit. K2, ask: _next_batch
        # renders a window page only if K1 would keep it were it rendered
        # now -- charged its entry here, or 1 byte if it has none. K3,
        # forget: an entry goes when the page's raster can differ (its
        # delivery, _drop_rasters, _drop_saved_rasters).
        self.charged = {}
        self._ranges = []           # every view's pages on screen, with it
        # Set by a press the page-click command placed, until the
        # on_navigate that follows it: that callback must not focus again.
        self._press_focused = False
        self.generation = 0         # bumped to invalidate in-flight renders
        # THE CLAIM (the declined-reload rule, design 0.1): the file this
        # tab's document is of, (mtime_ns, size), and a counter, as ONE
        # tuple (claim_gen, claim): taken just before the read that builds
        # the layout (a load, a reload), after our own save, and at Save As
        # on its target. Every reader takes it at its start and keeps its
        # result only while it is still the version, and the file still
        # the claim (0.2).
        self.version = (0, None)
        self.claim_by_save = False
        # What poll's tick last decided (0.3): (state, seen), the state one
        # of declined.STATES and `seen` the file_state it was decided on.
        # Every transition sets seen, starting from the claim.
        self.disk = (declined.CLAIMED, None)
        # An outside change a reader saw (same claim_gen): nothing starts
        # until the next decide (0.2). Every decide clears it, and so does
        # _reloaded.
        self.paused = False
        # The reads gate, a plain attribute the workers read under their
        # locks: the state is claimed and not paused.
        self.reads_open = True
        # The kinds a drop outside `claimed` set absent, started at the
        # edge into it (v9 0.2).
        self.rearm = set()
        # The file_state a reload last failed on, and why: step 5 never
        # retries it (0.3).
        self.failed_at = None
        self.failed_why = None
        # (file_state, complete) of the last completeness read: poll's
        # tick reads it again only when the file moved (v5 0.3).
        self._complete_seen = (None, True)
        # A carried build whose renderer.py is not this one: it reloads at
        # the next complete tick (v5 0.1, the renderer arm), once -- a
        # reload of the claimed file ends it, failed or not (M-10).
        self._renderer_stale = False
        # The stored identity, read before start() claims (0.5): what the
        # restart, hand-over and adoption arm of the warning compares.
        self._stored_identity = None
        # Run once after the next successful reload: a forward search, the
        # latest press only -- pressed while the tab reloads or a build
        # writes the PDF, or answered with the dialog's Reload (v4 1.1, v5
        # 0.2). A failed reload drops it, and a dialog's answer replaces it.
        # Kept while a build wrote the PDF, it runs if the file is put back
        # and is dropped if the build ends declined -- the held line then
        # says so (_press_dropped, review2 N1).
        self._after_reload = []
        self._press_dropped = False
        # What the file is -- savenet.identity() -- so a rename under the
        # tab can be followed: recorded at every claim, and at start(). See
        # follow_rename.
        self.identity = None
        # The time of the build the document's text and its SyncTeX data
        # come from, mtime_ns (find-all 0.1, ID-1): what a Find All link's
        # `(build of ...)` says and what rule R's age hedge compares a
        # sidecar with (synctex.verdict).
        # Our own saves never move it; `_built_claim` is the claim it is
        # known to hold for (_keep_built).
        self.built_ns = None
        self._built_claim = None
        # What rule R reads of the build (synctex.verdict): `_build_seq`
        # moves with every new build -- never with our own save, as
        # built_ns -- and `_build_facts` holds (seq, (mark, receipt)), the
        # PDF's head mark and TeX's receipt read at the build's claim and
        # kept with it. `shown_verdict` is the worker's last verdict,
        # (seq, pages, verdict), which the UI thread reads and nothing
        # else: no file is read there (sync_verdict).
        self._build_seq = 0
        self._build_facts = None
        self.shown_verdict = None
        self.warning = ""
        # The warning is the no-%%EOF load line (EOF 1.4): a save that
        # leaves %%EOF at the file's end clears it (flush_pending).
        self._warning_no_eof = False
        # The poll's own observation of the file (EOF 2, evidence E2): the
        # last (mtime_ns, size) _tick_disk stat'ed, and the _mono() it first
        # saw it. Set only there; never carried (C-L18).
        self._observed = None
        self._seen_at = _mono()
        # The file as PdfPane's own stopped save left it ("may be damaged",
        # evidence E1): the stopped tier while the file is still that.
        self._stopped_at = None
        # The quiet or stopped tier's line was posted once by the tick
        # (the quiet edge); reset when the file changes or the state does.
        self._quiet_said = False
        # The (mtime_ns, size) the tick last saw and could not read: the
        # unread tier, which says nothing about those bytes (EOF 2).
        self._unread = None
        self.last_extent = None
        self.last_layout = None
        self.last_stat = 0.0
        self.last_refit = 0.0
        # The font tick's (poll; the fold, BS-4): the tab's line height as
        # the last tick read it (None until the first), and when a change of
        # it opened the window in which the views' readings wait for the
        # new layout (None while none is open).
        self._line_height = None
        self._regeometry_since = None
        self.ps = sublime.PhantomSet(view, PHANTOM_KEY)
        # Each view's own: where it is, its history, its selection, its
        # pending restore (Place). The tab's is made here; a clone's when it
        # is first read or asked for.
        self.tab_place = Place(self, view, True)
        self.places = {view.id(): self.tab_place}
        # Paper until refresh_placeholder has read the scheme, which is one
        # tick away. It was a hardcoded Mariana grey, which meant the very
        # first paint of a document was the one colour it would never be.
        self.paper = PAPER          # the tab's paper: the placeholder's
        self.placeholder = solid_png(PAPER)
        self.failed_paper = solid_png(_failed_paper(PAPER))
        self.bands = LIGHT_PAPER_BANDS
        self.edge = None            # the page's own hairline, or None
        self.tint = None            # (ink, paper[, READABLE]): _tint_colours
        self.sync_status_gen = 0    # stamps a transient message's expiry
        # Remove's own line's stamp: a ctrl+z or ctrl+y after it takes that
        # line down while it is still the current one (-1: none yet).
        self.mark_line_gen = -1
        # The line that tells him to save an op ("ctrl+s to do it":
        # Remove's of a saved mark, a highlight's): its stamp and the op it
        # names. Once that op is pending no more -- saved, undone,
        # discarded -- the line goes, while it is still the current one
        # (drop_false_save_line; -1 and None: none yet).
        self.save_line_gen = -1
        self.save_line_mark = None
        # The stamp of PdfPane: Reload's "reloading": its landing, or its
        # failure, takes it down while it is still the current one.
        self.reload_line_gen = -1
        # A hand-over (take_sync_lines): the Viewer that took this one's
        # sync line over with its view, which every later clear of this
        # one's goes on to (None: none); and, in the heir, the index in the
        # mirror of the op the line it took names, which _load_pending
        # finds (None: none).
        self._sync_heir = None
        self._save_line_at = None
        self.find_status_gen = 0    # the same, for the find panel's key
        self.cond = threading.Condition()
        self._wake = False
        self._stopped = False
        self.worker = None
        # close() is final. _stopped and _text_stopped are not enough on
        # their own: _ensure_text_worker() cannot tell "the thread died"
        # from "close() stopped it", so it cleared _text_stopped and started
        # a fresh daemon thread. PdfPaneFindCommand is the way in -- it
        # captures the Viewer in the closure it hands to show_input_panel(),
        # so closing the tab with the find panel open and then pressing
        # enter indexed the whole document, with real subprocesses, for a
        # tab that no longer exists. close_probe.py reproduces it.
        self._closed = False
        # The tools this Viewer reads with (R-READ-END): every one started
        # by its reading threads -- the geometry read, the render worker
        # and the text worker -- is killed by close() with no wait, and
        # none starts after it.
        self.readers = R.Readers()
        # The slots last pushed, the html each holds, and the text points
        # they were pushed at. A SLOT is one phantom of the pages' key: a
        # drawn page, ("page", i) at _points[i], or a spacer, ("spacer", k)
        # at _points[k * DRAW_BLOCK], the first line of its block (the drawn
        # window). `_slots` lists them in slot order (by point), `_pushed`
        # their html in the same order. See apply_phantoms, whose trusted
        # path rests on two rules:
        #
        # I1 `_pushed is not None` means: the phantoms up are, slot for slot,
        # page_record()[j], holding _pushed[j], at the point of _slots[j]
        # (or where Sublime moved them with a splice that _splice mirrored
        # into _points). Two kinds of code remove or move them:
        #   - those that set `_pushed = None`: write_buffer, the point
        #     refresh and a raise in apply_phantoms, close, _follow_rewrite,
        #     and the eraser (_erase_through_the_buffer) for the OTHER
        #     Viewers of the buffer;
        #   - the buffer-wide erasers: that eraser, and boot's
        #     _to_plain_text, which the generation's stop follows in the
        #     same unload.
        # Every Sublime action that moves or removes them also changes the
        # text, which _points_fresh (size, our generation, n) or
        # buffer_is_ours notices. A drop or a collapse that changes no text
        # is caught by the canary (_last_slot_holds: the LAST slot's phantom
        # at that slot's point); a partial drop that spares the last slot is
        # declared (no known trigger: every eraser of Sublime's replaces the
        # text, and another plugin erasing ids of our key is a key
        # collision). The bulk and close erase BY KEY, which rests on
        # NO-TWIN -- one live Viewer per buffer (_drawn_already; adopt and
        # on_pre_close close the old Viewer first) -- and on the old
        # generation closing before the new one pushes: boot.plugin_unloaded
        # runs shutdown() before _forget_generation, and the new core
        # imports after that, in the same reload_plugin call (rig
        # 2026-11-23: the old close at 06:16:40.945, the new first push at
        # 06:16:41.016).
        #
        # I2 after PhantomSet.update with m distinct regions, the record is
        # that list in input order (Sublime's `self.phantoms = [p for p in
        # new_phantoms.values()]`, 4213/4215 py314 and py33); the length
        # check sends any dedup to the full path. The trusted path leaves it
        # in slot order too. The record-id rule: a Phantom enters the record
        # only once add_phantom has returned its id, and at once (appended in
        # the same step), so no record entry ever has the id None -- py314's
        # update queries the ids that are not None but zips the answer over
        # the whole list, so a None would shift every region after it. A
        # raise half-way through the trusted path sets `_pushed = None`: the
        # record then holds every phantom up (the new ones appended, the old
        # ones not yet taken out), and the next push takes the full path,
        # which keeps what matches and erases the rest. Declared: a raise
        # inside erase_phantom_by_id leaves that slot's old phantom up only
        # until that full push (master leaked 2 there).
        self._pushed = None
        self._slots = None
        self._points = []
        self._points_size = -1
        self._points_generation = -1
        # The drawn window (DRAW_BLOCK). UI thread only, except `_window`,
        # the snapshot each push publishes at its end and the poll reads
        # (push generation, the blocks drawn, the blocks drawn whatever the
        # places: the host line's and those too short for a spacer). The
        # measured bare pitch (None: line_height() until a spacer's rows are
        # read), each spacer's height as pushed, the true-up's residual per
        # block, and each spacer's html memo.
        self._window = (0, frozenset(), frozenset())
        self._push_gen = 0
        self._bare_pitch = None
        self._spacer_px = {}
        self._residual = {}
        self._spacer_html = {}
        # A _redraw_window or an _adopt_geometry posted by the poll and not
        # run yet: one at a time, as `_repairing`.
        self._redraw_posted = False
        self._adopt_posted = False
        # What this view's buffer shares with its clones: the page line
        # holding the find panel's folded suffix (_host, see set_suffix)
        # and the generation of our edits. See _SharedBuffer.
        self._shared_key = _buffer_key(view)
        self._shared = _SHARED.setdefault(self._shared_key, _SharedBuffer())
        self._seen_rewrites = self._shared.rewrites
        # The place whose find stepped last: the hit is revealed there.
        self._stepping = None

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
        # absent | building | complete | failed; through index_state, which
        # publishes it to the text worker (_index_busy, the scan, C30)
        self._index_state = "absent"
        # The chunks delivered (chunk numbers), in whatever order the pick
        # chose: the index is complete when every chunk is in it. Its own
        # set, not derived from index_probes, because C-11 sets "absent"
        # and keeps the probes, and the next start must read them again.
        self._index_read = set()
        # The chunk the text worker has taken and not delivered yet: while
        # it is set nothing else is queued, so each chunk is read once (F2).
        self._index_taken = None
        # A reload's hold on the index: ("reading", doc_gen) while its
        # geometry is read, "failed" after it failed, None otherwise. No
        # chunk is read under the old page count (A1, A5, F3).
        self._reload_hold = None
        # The doc_gen of a rebuild whose read counts on the bar (P-3).
        self._count_owner = None
        # The index belongs to the document, not to a query. Keeping it only
        # inside the SearchSession meant a second search started from
        # nothing and parked forever waiting for an index that was already
        # complete and had just been thrown away.
        self.index_probes = {}      # page -> (haystack, ...)
        # Pages whose text mutool stopped at, recorded as the index arrives.
        # Their slots are empty; this is what lets a search admit to them.
        self.unreadable_pages = set()
        self.has_text = False       # did the index find any text at all?
        self._sync_ready_said = False   # "SyncTeX ready", said for this index
        self.text_rects = {}        # page -> (page_width_pt, [[rect, ...]])
        # page -> (bands shown, hits found) where MAX_HIT_BANDS bit. Written
        # by page_bands as the html of a page that carries its bands is
        # built (C6: not on the placeholder), and read only by
        # refresh_placeholder's carve-out, which re-centres those pages. The
        # find line's cap note is derived from text_rects instead, so it is
        # said whatever the page shows (_cursor_line).
        self._hits_capped = {}
        self._pad = 0               # centring pad, one value per layout
        self._pending_step = None   # direction awaited by find-next
        self.text_cond = threading.Condition()
        self.text_worker = None
        self._text_stopped = False
        self._text_wake = False
        self._index_want = None     # (lo, hi) chunk the worker should read
        self._links_want = False    # one whole-document link pass
        self._annots_want = False   # and one for the annotations
        self._annots_gen = 0        # which read of them is the latest
        self._outline_want = False  # and one for the outline
        # Which outline read is current: a landing's install bumps it, so a
        # worker read taken before it is dropped (Part 1 P1-2, A8).
        self._outline_gen = 0
        self._repairing = False     # a buffer repair is queued on the UI thread
        self._handing = False       # its hand-over is queued (_hand_on)
        # A restored tab not in sight, asleep until it is seen (#6, the
        # idle-lazy design 4.1): (on_error, carry) -- attach's handler and
        # the carry the generation before handed it, untaken -- while
        # asleep; None once started. Nothing of the Viewer runs meanwhile.
        self.asleep = None
        # The full poll's memo (R, design 3.4): (thread ident, {}) while
        # poll() runs, the tab's is_valid() and buffer_is_ours() read once.
        self._memo = None
        # Opens waiting for this Viewer's landing (W3, AS-11): run, posted,
        # once its load lands.
        self._landing_waiters = []
        # A wake waiting for its location's lookup (wake): one at a time.
        self._waking = False
        self._xml_urgent = []       # interactive requests, drained first
        self._xml_want = []         # background requests for visible pages
        # Pages split out of a batch that came back unreadable as a batch,
        # drained one page per job. See _deliver_hits: XML_BATCH is 8, and
        # one page mutool cannot parse used to condemn the seven it was
        # asked for alongside.
        self._xml_solo = []
        # Find All's XML (design find-all 6.2): the pages the lists' frontier
        # needs, below the index and the screen's XML, above the idle scan.
        self._xml_list = []
        self._xml_inflight = set()
        # The count (count/design.md): the next read wanted, the pages in
        # flight, its runner (killed by any other text job), and the pages
        # of a failed batch, asked one at a time. Under text_cond.
        self._count_want = []
        self._count_inflight = set()
        self._count_runner = None
        self._count_split = set()
        # The count waits while no view of this buffer is in front
        # (_count_in_front, his answer 2026-11-30): poll asks again.
        self._count_paused = False
        # poll's _count_resume queued and not run yet: one at a time, so a
        # UI stall cannot pile them up (as _repairing).
        self._count_resume_queued = False
        # (find_status_gen, unread_passed) of the last current-match line
        # _set_cursor wrote: a count's answer says the line again only
        # while the key still holds it.
        self._cursor_said = None
        # Find All's lists, by token (their surface: a panel's window, a
        # tab's buffer), each a listing.Subscription fed by _drive_list
        # (0.4); the rows of pages read for them that some frontier has not
        # passed yet, page -> (width_pt, rects per hit, snippet per hit);
        # the preview band, (token, page, width_pt, rects) or None (0.2);
        # and why the index failed, for a list's stopped line (0.3).
        self._lists = {}
        self._listing = False       # some list reads: snippets are made
        self._snippet_width = pdftext.SNIPPET_WIDTH
        self._list_store = {}
        self._previewed = None
        self._index_error = None
        self._index_failed_at = None
        # Copy > Image's scan (design v4.1 10.1): its queue and its take
        # rule (pictures.ScanQueue), and `pictures`, where each page's
        # pictures are: 0-based page -> pictures.Scanned or Failed, absent
        # while not scanned. The buffer's, so one scan serves every view.
        # All of it under text_cond, written on the UI thread and read by
        # the worker; so are the running job's runner, whether the index is
        # building (the idle gate, C30), whether a reload is reading the
        # document again (from _drop_text to _reloaded's end), and how many
        # text jobs are done and not yet delivered.
        self._scan = pictures.ScanQueue(INDEX_CHUNK)
        self._scan_runner = None
        # A belt: the job order and the owed-delivery wait already keep an
        # idle job off the index's gaps (rows 4.9 and 4.29 hold that rule;
        # with this flag dropped they stay green -- both reviews' F7/F4).
        self._index_busy = False
        # A belt too: the rule's reads gate (`reloading` during a reload,
        # _scan_claimed) and the queue's emptied index hold the same
        # window, and rows 4.2, 4.9 and 4.24 test them.
        self._scan_reading = False
        self._deliveries_owed = 0     # text jobs done, not yet delivered
        # The query the worker should use, published with search_gen under
        # text_cond as one unit. Reading it off self.search would be two
        # separate loads of an attribute the UI thread rebinds, which can
        # pair a new stamp with an old query -- or raise, if clear_search
        # lands between the truth test and the attribute access.
        self._text_query = ""
        # Published with the query and read with it, for the same reason:
        # the same words with "regex" newly on is a different search, and a
        # delivery carrying the old flags would record the wrong hits.
        self._text_flags = pdftext.PLAIN
        # Link rectangles: one pass for the whole document, kept for the
        # life of the tab. Started at load rather than on first search --
        # every other text job is search-driven, and a reader who clicks a
        # cross-reference without searching first must not get nothing.
        self.links_by_page = {}
        self.links_state = "absent"

        # The annotations already in the file, page -> [PageAnnotation].
        # Read on the same pass and for the same reason: they describe the
        # document rather than a query, and mutool draws them into the page
        # image, so what is missing without this is their TEXT, not their
        # picture.
        self.annots_by_page = {}
        self.annots_state = "absent"

        # The document's own table of contents: (depth, title, page),
        # page 1-based, in the order the file lists them -- and where it
        # cannot name the section, with the index section_at reads it by
        # (R.OutlineGaps: a cut, holes; outlines of damaged PDFs, B-3).
        self.outline = []
        self.outline_gaps = R.NO_GAPS
        self.outline_state = "absent"

        # Annotations the reader has made and not yet saved. They live on
        # the VIEW's settings as well as here, because a plugin reload
        # rebuilds every Viewer from scratch and would otherwise drop them
        # on the floor -- silently, which is the worst way to lose someone's
        # work. They are small: a kind, some rects and a string.
        self.pending = []
        # And what undo has taken off it. Emptied whenever the pending list
        # is committed, because a redo after a save would put a second copy
        # of a mark into a document that already has it.
        self.undone = []
        # And what this session has actually written, so that ctrl+z can
        # reach a mark the reader has already saved: undoing one queues its
        # removal, which the next save carries out. Each as the flush's own
        # fresh read of the file has it (M4), and as each later flush that
        # edited it read it back with the text it wrote.
        self.made = []
        # The last flush's (added or edited, removed): its save line says
        # them apart (savenet.wrote_line, copy_marks).
        self.flushed = (0, 0)
        # A written addition's serial -> its record in the file, from the
        # same read (M4): a note panel opened on it while it was pending
        # finds it there. And the identities of `made` and `booked` records
        # the last read of the file did not fit: stale, refused on use (M3).
        self.booked = {}
        self.unfit = set()
        # The identities of `made` and `booked` records whose last save
        # PdfPane never confirmed: never read back (U1-2), or a save that
        # cannot tell (F4; its ops carry `unsure`). ctrl+z claims nothing
        # about them.
        self.unconfirmed = set()
        # PdfPane's own note writes it has not read back: {identity: (the
        # read number current at the write, the text it sent)}. A note
        # panel opened on one takes both (NotePanel.own_unconfirmed,
        # own_sent); a later read that delivers drops the older ones
        # (_deliver_annots).
        self.written_unread = {}
        # The search a reload carried (C-7): the prompt prefills it, and a
        # find-next with no search starts it again, from the page he is on.
        self.last_query = None
        self.last_flags = None
        # The file as its geometry was last read, (mtime_ns, size): what a
        # reload carries with the boxes (C-5'). It moves only at a geometry
        # read, taken before it, and at PdfPane's own annotation write.
        self.geometry_stamp = None

        # -- SyncTeX ---------------------------------------------------------
        # Unmerged text boxes, page -> array('f') of flat quads in rendered
        # points, filled from the same index chunks search builds and kept
        # for the life of the document. They are the click targets for
        # inverse search: one per span, because a merged row can span two
        # source lines and the horizontal position is what tells them apart.
        self.line_boxes = {}
        # The synctex file beside the document, if it has one. Looked up at
        # load and after a reload rather than per repaint.
        self.sync_sidecar = None
        # (page, (x0, y0, x1, y1)) in rendered points, or None: where a
        # forward search just landed. Points rather than pixels so it
        # survives a zoom, like every other band.
        self.flash = None
        self.flash_gen = 0
        # [(rect, label), ...] on `probe_page` for the click test, or None.
        self.probe = None
        # Set once the tool has been looked for and not found. Without it a
        # machine with no TeX installation would index a whole document at
        # load and tile every page with click targets whose only possible
        # answer is "synctex was not found".
        self.sync_absent = False
        # True between "jump to source" and the click that answers it. In
        # "always" mode it is irrelevant; in the default "armed" mode it is
        # what puts the click targets on the page at all.
        # Reasons already reported in a dialog, so a second attempt is quiet.
        self._sync_told = set()
        # What the pages on screen were last built with, so a settings change
        # that flips it can redraw them and nothing else has to.

    # -- loading -----------------------------------------------------------

    def start(self, on_ready=None, on_error=None, carried=None):
        """Read page geometry off the UI thread, then lay the document out.

        geometry() is one subprocess, but it is 20 ms on a local file and
        upwards of 350 ms for a PDF on /mnt/c, and this runs while the user is
        looking at the tab appear.

        The file's identity is taken first, so a tab renamed while it is
        still loading can be followed (follow_rename).
        """
        if sublime.retired:
            return made_late(self.path)
        settings = self.view.settings()
        # The record a restart, a hand-over or an adoption compares its new
        # claim with, read before anything here claims (0.5).
        self._stored_identity = savenet.identity_of_text(
            settings.get("pdf_pane_identity"))
        # The build's time the same record kept (find-all 0.1, ID-1): it
        # holds while the file is the one recorded -- a restart, a
        # hand-over (the heir takes both keys), an adoption -- which the
        # first claim decides (_keep_built).
        built = _built_of_text(settings.get("pdf_pane_built"))
        stored = self._stored_identity
        if built is not None and stored is not None:
            self.built_ns = built
            self._built_claim = (stored[3], stored[2])
        # A Viewer's birth: a hot-exit-restored declined setting never
        # outlives a restart (v4 0.4). A carried declined tab sets it again.
        settings.erase("pdf_pane_disk_changed")
        # And no find line outlives its Viewer (stale find line, R2.2 item
        # 10): a new Viewer has no search, so an old Viewer's line -- the
        # heir's, a re-run's (set_status survives one, rig) -- goes from
        # every view of the buffer, as _end_old_lines erases: no Viewer is
        # live then (attach refuses while one is). Here and not in
        # _end_old_lines, which the carried start (C-5', a re-run's route)
        # returns before.
        for other in buffer_views(self.view):
            other.erase_status(FIND_STATUS_KEY)
        if self._start_carried(carried, on_ready, on_error):
            return
        # The identity alone, in memory, so a tab renamed while it is still
        # loading can be followed; the claim is the read's (0.1).
        st = _stat(self.path)
        if st is not None:
            self.identity = savenet.identity(st)
        self._say_load(LOADING_LINE % os.path.basename(self.path))
        self._end_old_lines()
        gen = self.generation
        # The read's count, on the UI thread (the loading line, his decision
        # 2026-11-19): only a backend whose class says its geometry() takes
        # it (the class's own attribute: a stand-in forwarding to a real
        # backend by __getattr__ is called as it always was).
        counted = {}
        if getattr(type(self.backend), "geometry_progress", False):
            counted["progress"] = R.LoadProgress(
                lambda done, total: sublime.set_timeout(
                    lambda: self._say_count(gen, done, total), 0))

        def work():
            boxes, warning, error, locked = None, "", None, False
            entries, no_eof = None, False
            # Just before the read that builds the layout: the claim (0.1),
            # and C-5''s stamp, from one stat.
            st = _stat(self.path)
            stamp = _state_of(st)
            try:
                boxes, entries = self._read_geometry(counted)
            except R.DamagedDocument as e:
                # A repaired document is still readable; refusing to show it
                # helps nobody. Say so in the status bar and carry on.
                if e.boxes and e.recoverable:
                    boxes, warning = e.boxes, str(e)
                    no_eof = bool(getattr(e, "no_eof", False))
                    entries = getattr(e, "outline", None)
                else:
                    error = str(e)
            except R.PasswordRequired as e:
                error, locked = str(e), True
            except Exception as e:
                error = declined.said_text(e)
            if boxes and not error and counted:
                # P-1: the read is done; the layout's hold comes next. Past
                # the throttle, whose last quarter second never posted.
                self._say_final(lambda: self._say_count(
                    gen, len(boxes), len(boxes), final=True))
            sublime.set_timeout(
                lambda: self._loaded(gen, boxes, warning, error, locked,
                                     on_ready, on_error, stamp, st,
                                     outline=entries, no_eof=no_eof), 0)

        threading.Thread(target=work, daemon=True).start()

    def _read_geometry(self, counted):
        """(boxes, outline entries | None): the read that builds the
        layout, on the read's thread. The outline comes with it where the
        backend's CLASS has geometry_outline (Part 1 P1-2, A5: a stand-in
        forwarding to a real backend by __getattr__ keeps its geometry()),
        so the landing installs it with the layout it describes. Its tools
        are this Viewer's readers (R-READ-END)."""
        with self.readers.reading():
            if getattr(type(self.backend), "geometry_outline",
                       None) is not None:
                return self.backend.geometry_outline(
                    self.path, password=self.password, **counted)
            return self.backend.geometry(self.path, password=self.password,
                                         **counted), None

    @staticmethod
    def _say_final(say):
        """P-1's final line, then a frame for the bar to paint it before the
        landing's hold, on the read's own thread: the line is posted, its
        write waited for (LOADING_PAINT_WAIT at most), then LOADING_PAINT_MS
        more before the caller posts the landing. Measured (the rig README
        'Loading round 2 (3e6f3d7)'): posted back to back, the line was
        written 12/12 but painted 3/9, never on big20k. The UI thread is
        free through the wait: the landing's own guards drop a load closed
        or superseded in it, as before. Read at each load, so the rig can
        set LOADING_PAINT_MS in memory.

        The frame only after a confirmed write (the rebuild start, A5): `say`
        returns whether it wrote. A wait that timed out (the UI held past
        LOADING_PAINT_WAIT), a `say` that raised and one that wrote nothing
        sleep nothing, and the caller posts the landing at once."""
        written = threading.Event()
        said = []

        def write():
            try:
                said.append(bool(say()))
            finally:
                written.set()
        sublime.set_timeout(write, 0)
        if written.wait(LOADING_PAINT_WAIT) and said and said[0]:
            time.sleep(max(0, LOADING_PAINT_MS) / 1000.0)

    def _say_load(self, text):
        """The load's own line, on every view of the buffer -- a clone's
        too, whose place this Viewer has not made yet (a heir's clone showed
        no line through its load: rig 'Batch 3' F), the views 2-a's erase
        reaches."""
        for other in buffer_views(self.view):
            other.set_status("pdfpane", text)

    def count_owns_line(self):
        """Is a rebuild's read live and counting on the bar (round 2, P-3)?
        Then the count owns the `pdfpane` key: no place writes its page
        line over it until _reloaded."""
        return (self._count_owner is not None
                and self._count_owner == self.doc_gen
                and self._reload_hold == ("reading", self.doc_gen))

    def _live(self):
        """Is this Viewer one that may still write: its generation of the
        package not retired, the Viewer open, its view valid? The common
        half of every load line's guard -- a fresh open's counts
        (_say_count) and a rebuild's (_rebuild_live)."""
        return (not sublime.retired and not self._closed
                and self.view.is_valid())

    def _rebuild_live(self, gen):
        """Is the rebuild of doc_gen `gen` still reading, in a live Viewer of
        this generation of the package? The one guard of the rebuild's line
        -- its counts, its final line and REBUILD_LINE_S's timer (the
        rebuild start, A3: one list, so they cannot drift).

        The hold's term is a belt, pinned by no row (the review's C3-2, the
        implementer's pick: a comment, not a row): no state was found in
        which it alone refuses -- a count dies on the owner, the timer on
        the read's `ended`, and a `take` final always runs before
        _reloaded ends the hold. It stays, so the guard says what a live
        rebuild IS, whatever later caller asks it."""
        return (self._live() and gen == self.doc_gen
                and self._reload_hold == ("reading", gen))

    def _say_rebuild(self, gen, ended):
        """REBUILD_LINE_S into a rebuild's read: LOADING_LINE on every view
        of the buffer, and the line is the rebuild's from now on
        (`_count_owner`: P-3's count_owns_line holds until _reloaded) --
        unless the read has ended (`ended`, set by the read the moment
        geometry() returns or raises: a read ending just before this ran
        would flash the line over its landing) or the rebuild is no longer
        live (_rebuild_live).

        Always LOADING_LINE, never a count (the rebuild start, round 2,
        simplification 1): the next count replaces it within the throttle.
        And never `LoadProgress.done` read live here: a late timer can run
        before an older count's queued post, and the bar would go
        backwards."""
        if ended or not self._rebuild_live(gen):
            return
        self._say_load(LOADING_LINE % os.path.basename(self.path))
        self._count_owner = gen

    def _say_count(self, gen, done, total, rebuild=False, final=False,
                   take=False):
        """A count the read's LoadProgress posted, said while it is still
        news: the live generation's Viewer, open, and not landed yet -- a
        post queued before _loaded and run after it, or a closed Viewer's,
        or another load's, says nothing. True if it wrote.

        `rebuild`: the read of the Viewer's own reload (his decision
        2026-11-19: "yes, would be consistent"), `gen` its doc_gen, news
        while _rebuild_live, and only once the rebuild's line is shown
        (`_count_owner`, set by _say_rebuild at REBUILD_LINE_S): a count
        before it is dropped, the page line on the bar being true. The line
        is the rebuild's until _reloaded (P-3), which hands it back to the
        places. `final`: the read is done (round 2, P-1), the count whole
        and "laying them out..." -- posted by the read itself when
        geometry() returns, past the throttle. `take`: a rebuild's final
        line the read decided to show (its landing holds, landing_holds):
        written though the line was not shown yet, and the line is the
        rebuild's from it, so no poll tick writes the page line over it in
        its frame."""
        if rebuild:
            if not self._rebuild_live(gen):
                return False
            if take:
                self._count_owner = gen
            elif self._count_owner != gen:
                return False
        elif not self._live() or gen != self.generation \
                or self.layout is not None:
            return False
        self._say_load((LOADING_DONE if final else LOADING_COUNT)
                       % (os.path.basename(self.path), "{:,}".format(done),
                          "{:,}".format(total)))
        return True

    def _end_old_lines(self):
        """A new Viewer's load start (not the carried one) ends the lines of
        the state before it, on every view of the buffer -- a clone's too,
        whose place this Viewer has not made yet (attack 3-a):
          * 2-a (batch 2 item 2): `pdfpane_err`, every line about why there
            was no loaded document (locked, checking, missing, no renderer,
            could not open) and about an earlier Viewer's pages or presses.
            A load that fails again says its fresh line at its evidence. Only
            the buffer's save state outlives it: a stuck buffer's S-6 line (a
            belt -- a stuck tab gets no Viewer, S-4, measured on both reload
            routes).
          * A-1 (batch 3 (a)): the previous Viewer's disk line and its
            setting (`pdfpane_disk`, `pdf_pane_disk_changed`): no Viewer is
            live then (attach refuses while one is), this load IS the read
            the line asks for, and a disk line is not about saves -- no stuck
            exception."""
        keep_err = stuck(self.view)
        for other in buffer_views(self.view):
            if not keep_err:
                other.erase_status("pdfpane_err")
            erase_disk_line(other)

    def _start_carried(self, carried, on_ready, on_error):
        """C-5', the carried build: a reload's boxes for this tab lay it out
        at once, and no file is read -- a PDF a build is writing is never
        read half-written (midwrite: a geometry read then closed tabs), and
        the first frame is the old one's.

        It claims what the generation before claimed, with its claim_gen
        and its state (v5 0.1, A4). A declined tab stays declined: the
        boxes, nothing drawn yet and nothing read, the line and the
        setting. A claimed tab whose claim is not the file is decided by
        poll's tick like any change (reload_on_change and B). The renderer
        arm stays: a renderer.py other than the one that read the boxes
        reloads at the next complete tick, and waits for the Reload in the
        declined state. True if it built."""
        try:
            boxes = [R.PageBox(*box)
                     for box in (carried or {}).get("boxes") or ()]
        except (TypeError, ValueError) as e:
            print("PdfPane: the reload's pages of %s were dropped (%s)"
                  % (os.path.basename(self.path), e))
            boxes = None
        if not boxes:
            return False
        if carried.get("password_needed") and self.password is None:
            # Its password did not come (an off/on: never held while
            # PdfPane is off): the file is read, and asks for it (S-7).
            return False
        stamp = carried.get("stamp")
        stamp = tuple(stamp) if stamp else None
        # The boxes' own file is what this tab shows: their stamp is the
        # claim (the same form; equal to the carried claim but for a claim
        # that moved without a read, which nothing makes any more).
        claim = stamp or carried.get("claim")
        claim = tuple(claim) if claim else None
        try:
            claim_gen = int(carried.get("claim_gen") or 0)
        except (TypeError, ValueError):
            claim_gen = 0
        state = carried.get("disk")
        built = _built_of_text(carried.get("built"))
        self._loaded(self.generation, boxes, carried.get("warning") or "",
                     None, False, on_ready, on_error, stamp, None,
                     carried=(claim_gen, claim, state, built),
                     no_eof=bool(carried.get("no_eof")))
        if RENDERER_STAMP is None \
                or carried.get("renderer") != RENDERER_STAMP:
            self._renderer_stale = True
        return True

    def held_password(self):
        """The document's password this Viewer holds, or None: its own, or
        -- asleep, nothing read -- its held carry's (#6; the review's V-2).
        What a hand-over gives the heir, whichever road closed the tab."""
        if self.password is not None:
            return self.password
        carry = self.asleep[1] if self.asleep else None
        return carry.get("password") if carry else None

    def wake(self, why, by_him=False):
        """#6 (the idle-lazy design 4.3): this asleep Viewer's tab is seen
        -- W1 its activation, W2 S found its buffer in sight, W3 an open of
        its document, W4 a "loading" verdict outside the save net. UI
        thread. Returns the tab's new Viewer, or None.

        Guards first (AS-10): only an asleep Viewer not closed, and
        `asleep` cleared before anything else, so a second posted wake does
        nothing. A tab closed with no hook while asleep is left to the
        hand-over (the poll's liveness, _hand_on): its heir loads.

        Then (AS-1, DRY): the asleep Viewer leaves VIEWERS -- a quiet close,
        nothing was started -- its held carry goes back to _carried, and
        attach runs again, so every world check (stuck, rename-follow,
        missing, renderer) is judged NOW by the one existing code. The
        woken load's failure handler is _kept: a tab he chose to look at is
        never closed by a failure (his question 1). `by_him` (W1, W3):
        the new Viewer is not `restored` -- a real activation, so the find
        panel's half is not owed (AS-7).

        The tool map (R-LOOK (a), W4): a tab that slept before its
        location was looked up wakes once it is. Till then the asleep
        Viewer stays registered, asleep -- one wake pending (RL3) -- so an
        open meanwhile queues its ending on it (after_landing), which the
        woken Viewer takes over (_woken)."""
        if not self.asleep or self._closed or self._waking:
            return None
        if not live(self.view):
            return None
        if not answered_for(self.path):
            self._waking = True
            with_backend_for(self.path, lambda: self._woken(why, by_him))
            return None
        return self._woken(why, by_him)

    def _woken(self, why, by_him):
        """wake's steps, its location answered (inline, or once it has).
        The opens that waited on this asleep Viewer go to the woken one's
        landing; with none -- missing, stuck, made late, or closed meanwhile
        (the deferred re-check: CLOSED, live) -- each is posted, as close()
        posts them, and says its own line then (W9a)."""
        self._waking = False
        if not self.asleep or self._closed or not live(self.view) \
                or self.view.id() in CLOSED:
            self._post_landing_waiters()
            return None
        _on_error, carry = self.asleep
        self.asleep = None
        if VIEWERS.get(self.view.id()) is self:
            del VIEWERS[self.view.id()]
        self._closed = True
        self.generation += 1
        self.doc_gen += 1
        if carry is not None:
            _carried[self.view.id()] = carry
        print("PdfPane: %s woke (%s)" % (os.path.basename(self.path), why))
        woken = attach(self.view, on_error=_kept,
                       restored=self.restored and not by_him, sleep=False)
        waiting, self._landing_waiters = self._landing_waiters, []
        for fn in waiting:
            if woken is not None and not woken.layout \
                    and not woken._closed:
                woken.after_landing(fn)
            else:
                sublime.set_timeout(fn, 0)
        return woken

    def after_landing(self, fn):
        """`fn` once this Viewer's load lands, posted (W3, AS-11): an
        open's ending for a tab still loading. Posted too if the load fails
        or the Viewer closes first (the review's V-1): `fn` reads the state
        then and says its own line -- the forward search's say_own_line,
        Find All's _reopened refusal."""
        self._landing_waiters.append(fn)

    def _post_landing_waiters(self):
        """The opens that waited for this landing (after_landing), each
        posted: after the open's own focus, whatever ran it. Once."""
        waiting, self._landing_waiters = self._landing_waiters, []
        for fn in waiting:
            sublime.set_timeout(fn, 0)

    def _loaded(self, gen, boxes, warning, error, locked, on_ready, on_error,
                stamp=None, claim_st=None, carried=None, outline=None,
                no_eof=False):
        if gen != self.generation or not self.view.is_valid():
            return
        self.locked = locked
        if error:
            # The load's line goes from every view it was said on, a clone
            # without a place included (_say_load); the failure's own line
            # comes below.
            for other in buffer_views(self.view):
                other.erase_status("pdfpane")
            if on_error:
                # The failure's handler writes the tab's own line (_kept,
                # say_locked, _open_failed): the renderer's raw text beside
                # it read double in the status bar -- and a tool's multi-line
                # stderr hid every key after it (B-1, rig F). Erased, not
                # just unwritten: this key still says "loading X...".
                self.unsay("pdfpane")
            else:
                self.say("pdfpane", "PdfPane: could not open %s%s" % (
                    os.path.basename(self.path), declined.reason(error)))
            print("PdfPane: %s: %s" % (self.path, error))
            if on_error:
                on_error(error)
            return

        self.warning = warning
        self._warning_no_eof = bool(warning) and no_eof
        self._stopped_at = None
        if warning:
            print("PdfPane: %s" % warning)
        self._overwritten_gone()
        self.announce_backend()
        # R-BOX's hook (F5): every route that loads a Viewer lands here.
        want_box(self)
        # The header's height is the chrome (inline pages): the offsets are
        # right before the adoption's first reading (_adopt_geometry),
        # which reads the rest off the rows.
        self.layout = Layout(boxes, chrome=current_header()[0])
        self.geometry_stamp = stamp
        # Clamped like set_zoom does: a corrupted or hand-edited session value
        # of 0 would collapse target_width() to its 120 px floor with no way
        # back except the fit command.
        self.zoom = max(0.1, min(
            float(self.view.settings().get("pdf_pane_zoom") or 1.0), 8.0))
        self.appearance, self.appearance_why = resolve_for(
            shown_appearance(), self._tab_style(), self.backend)
        # The mirror of a pending ask is the generation before's; this one
        # took it at plugin_loaded (rule 7, V9-4).
        self.view.settings().erase(ASK_PENDING)
        if carried is not None:
            self._claim_carried(*carried)
        else:
            # The claim is the stat just before the read (0.1): a change
            # during the read is the next tick's, never swallowed.
            self._claim(claim_st)
        # Find All's lists a closing original handed this heir (L22).
        try:
            self._lists_adopt()
        except Exception:
            traceback.print_exc()
        self.refresh_placeholder()
        self.apply_width()
        self.write_buffer()
        # The outline read with the geometry, before the first push: the
        # titles and the bar name each page's section from the first draw,
        # and no second full push follows (Part 1 P1-2). None: the worker
        # reads it (start_outline below).
        if outline is not None:
            self._install_outline(*outline)
        self.apply_phantoms()
        # Where this document was last left. Restored before the first paint
        # so the reader never sees page 1 flash past. A reload's own place
        # first (C-6), on the view: the exact point, not the page's top.
        placed = self._place_left()
        remembered = self.view.settings().get("pdf_pane_page")
        try:
            remembered = int(remembered)
        except (TypeError, ValueError):
            # No session value means a tab that was opened rather than
            # restored, and that is exactly when the cross-session store is
            # the only thing that knows where this document was left.
            remembered = remembered_page(self.path)
        if not placed and 1 < remembered <= self.n_pages():
            self.tab_place.set_viewport_y(self.layout.page_top(remembered - 1))
        elif not placed:
            self.tab_place.place_x()
        # And each clone on its own page, before its first paint (v4.1): a
        # clone's pdf_pane_page is its own (R28: its settings survive a
        # restart). One on page 1, or with no page, still gets its x
        # (F-1): a restart on p. 1 is as common as any other.
        for clone in self.clones():
            place = self.place(clone)
            if place is None:
                continue
            try:
                page = int(clone.settings().get("pdf_pane_page"))
            except (TypeError, ValueError):
                page = None
            if page is not None and 1 < page <= self.n_pages():
                place.set_viewport_y(self.layout.page_top(page - 1))
            else:
                place.place_x()
        self._ensure_worker()
        self.sync_wanted()
        # Links are read now, not on the first search: a reader who clicks a
        # cross-reference without searching first must not get nothing. The
        # annotations go with them: both describe the document rather than
        # a query, both are one cheap pass, and a highlight someone else
        # made should be on the page the first time it is drawn.
        self.start_links()
        self.start_annots()
        # And the outline, which the status line wants on every tick
        # and the quick panel wants without a subprocess in front of
        # it. One pass, like the two above -- unless the read brought it,
        # which leaves nothing to start.
        self.start_outline()
        self._load_pending()
        if carried is None:
            # A restart, a hand-over or an adoption: the file this tab read
            # last, field by field, against the one it reads now (0.5, V1).
            self._warn_at_load()
        # A save refused because this tab could not write yet has its reason
        # gone now: the next save writes the marks. Any other line is
        # rewritten: its remedy has a Viewer to write with now (K3e).
        # So has one the tab's tool was the reason of (TOOL_REASONS): this
        # landing's tool opened the file, and the next save's pre judges it
        # again -- a reopen with the tool now set, a hot-exit restart that
        # found the new one (rev 10.1 N1).
        if save_reason(self.view)[0] in ("loading", "not open") \
                + TOOL_REASONS:
            clear_save_status(self.view)
        refresh_save_status(self.view)
        # Opened: Q-ACT's memory of the last failure goes (K7).
        _locked.discard(self.view.id())
        _failed_at.pop(self.view.id(), None)
        # And the text index, for EVERY document. It used to be started
        # only where synctex data existed -- its line boxes are the click
        # targets for inverse search, and a click cannot wait for them --
        # and an ordinary PDF indexed lazily, on its first search.
        #
        # The right-click menu made that untenable. `text_near` reads the
        # same line boxes to tell text from blank paper, so an unindexed
        # document could not gate its own menu: Highlight, the four Copy
        # text units and the source entry all showed over a margin, on
        # every PDF without a sidecar. Reported 2026-08-29, after the gate
        # was built on a cache most documents never filled -- which is the
        # SECOND time in one day that "some documents keep this" produced a
        # menu that behaved one way on his thesis and another everywhere
        # else.
        #
        # MEASURED before choosing it, on this machine: 21 pages cost
        # mutool 134 ms and the parse 62 ms; 338 pages cost 2.1 s and 1.1 s
        # and 516 KB of boxes. It runs on the text worker in chunks of
        # INDEX_CHUNK pages, so the pages being read gate correctly long
        # before the sweep finishes, and the first search no longer pays
        # for the index because it is already there.
        self.start_index()
        self.find_sidecar()
        self.warm_sync()
        # An open asks; a plugin reload's adopted tab does not (re-check
        # RC2: opens only, as decided).
        self.prepare_sync(at_load=carried is None)
        self.update_status()
        ensure_ticking()
        # The find panel's half for the view in front, now that there is a
        # layout (X-FIND-NOTARGET's rule): its re-show or swap was dropped
        # while the tab loaded. Through this generation's package, as
        # _prompt_password: findui imports this module.
        findui = getattr(_package, "findui", None)
        if findui is not None:
            try:
                findui.viewer_ready(self.view, restored=self.restored)
            except Exception:
                traceback.print_exc()
        if on_ready:
            on_ready()
        # And the opens that waited for this landing (W3, AS-11).
        self._post_landing_waiters()

    # -- the one warning (design 0.5) --------------------------------------

    def _marks_to_warn(self):
        """The marks a changed file can move or drop: pending ones, or ones
        this tab wrote that fit the file it read (`made` minus `unfit`)."""
        return bool(self.pending) or any(
            identity(annot) not in self.unfit for annot in self.made)

    def _warn(self):
        """The one warning, in the console and the window's status message,
        once per set of marks: `pdf_pane_warned` is set here, and cleared
        when a mark is added, redone or newly written."""
        own = self.view.settings()
        if own.get("pdf_pane_warned"):
            return
        own.set("pdf_pane_warned", True)
        line = declined.warning_line(self.path)
        print(line)
        try:
            window = self.view.window() or sublime.active_window()
            if window is not None:
                sublime.window_status_message(window, line)
        except Exception:
            traceback.print_exc()

    def _warn_at_load(self):
        """A new Viewer's load (a restart, a hand-over, an adoption): the
        stored identity, read before start() claimed, against the new claim
        -- like with like, its last two fields (st_size, st_mtime_ns)
        against the claim's (mtime_ns, size), never dev or inode (V1) --
        with the mirror of pending marks not empty."""
        stored, claim = self._stored_identity, self.claim
        if stored is None or claim is None \
                or not self.view.settings().get("pdf_pane_pending"):
            return
        if (stored[3], stored[2]) != tuple(claim):
            self._warn()

    def stat(self, by_save=False, text_kept=True):
        """Claim the file as it is now (0.1): our own save's post-write
        claim (`by_save`), and Save As's on its target, with nothing
        compared.

        Our own save is an incremental append of annotations, and the scan
        and the copy read the page without them (toDisplayList(false), row
        3.20, branch A): so every picture record of the version before the
        write takes the new one (copy-image v4.1 2.2, 10.3: U1's re-stamp,
        rows 8.11 and 8.18). A record of any other version stays stale."""
        before = self.version
        self._claim(_stat(self.path), by_save, text_kept)
        if by_save:
            for state in list(self.pictures.values()):
                if state.version == before:
                    state.version = self.version

    @property
    def claim(self):
        """The file this tab's document is of, (mtime_ns, size), or None."""
        return self.version[1]

    @property
    def claim_gen(self):
        return self.version[0]

    def _claim(self, st, by_save=False, text_kept=True):
        """Claim the file `st` describes (an os.stat_result, or None for
        one that was not there): the version moves -- claim_gen bumped, the
        claim and its counter replaced as one tuple -- and the state is
        `claimed` on it (`gone` for none). The identity, which
        follow_rename compares, comes from the same stat, and goes on the
        view only here (0.1, A one-liner): the stored record is the claim,
        which a restart compares (0.5)."""
        claim = _state_of(st)
        before = self.version[1]
        self.version = (self.version[0] + 1, claim)
        self._keep_built(claim, by_save, st)
        if by_save and st is not None and self.built_ns is not None:
            # Our own save: the file is the build plus our marks (0.7).
            record_own_save(self.path, st, self.built_ns)
        if by_save and text_kept:
            # Our own save of his marks: the text is the one every list
            # read, so their rows stay valid on the new claim.
            self._lists_rebase(before)
        elif by_save:
            # A save that added, removed or edited a mark whose appearance
            # may draw text (a FreeText, a stamp): the page's text is not
            # the one the lists read, so they are told it changed (review 2,
            # F3), as a reload of another version tells them.
            self._lists_changed(before)
        # Whether our own save made this claim: Export's and Print's line
        # say "was saved" for that, "changed on disk" for anything else.
        self.claim_by_save = bool(by_save)
        if st is not None:
            self.identity = savenet.identity(st)
            # On the view, which the session keeps (Sublime's state, as
            # pdf_pane_page is): a restart, whose new Viewer has recorded
            # nothing, still follows a rename it restored (14.23.17.18 L).
            # As strings, every digit kept (savenet.identity_text). Never a
            # raise: every open comes through here.
            try:
                if self.view.is_valid():
                    self.view.settings().set(
                        "pdf_pane_identity",
                        savenet.identity_text(self.identity))
                    if self.built_ns is not None:
                        self.view.settings().set("pdf_pane_built",
                                                 str(int(self.built_ns)))
            except Exception as e:
                print("PdfPane: could not keep the identity of %s on its "
                      "tab (%s)" % (os.path.basename(self.path), e))
        self.failed_at = self.failed_why = None
        self._enter(declined.CLAIMED if claim is not None
                    else declined.GONE, claim)
        if by_save and not text_kept and claim is not None:
            # The page's text may be another one now (a FreeText): the
            # text read of the version before goes, and is read again.
            self._text_changed()
        if by_save and text_kept and claim is not None:
            # The ninth identity mover (find-all 0.1; v3.17 F9; v3.18 R7,
            # R8): Find All's tabs frozen when this PDF closed hold no
            # subscription here, yet their rows reopen it. Moved after the
            # claim's own bookkeeping, keyed on the path after the save (at
            # Save As the target), each list in its own try there.
            matches = getattr(_package, "matches", None)
            if matches is not None:
                try:
                    matches.frozen_saved(self.path, before, claim)
                except Exception:
                    traceback.print_exc()

    def _keep_built(self, claim, by_save, st=None):
        """The build's time across the claim `claim` (find-all 0.1, ID-1;
        0.7): our own save (`by_save`, text kept or not -- a FreeText save
        is no build either) never moves it. Any other claim (B8): of the
        file it is known to hold for, it keeps it (a Reload of the
        unchanged file, a restart's or an heir's claim of the file its
        pdf_pane_built names); else the own-saves record the file `st`
        describes matches gives it (a PDF we saved, closed and opened again,
        or restored in place); else the claim's mtime. No claim (the file
        gone) leaves it, and a list made then has none."""
        if claim is None:
            return
        if by_save:
            if self.built_ns is None:
                self.built_ns = claim[0]
                self._new_build()
        elif self.built_ns is None or claim != self._built_claim:
            found = own_save_build(st) if st is not None \
                and _state_of(st) == claim else None
            self.built_ns = found if found is not None else claim[0]
            self._new_build()
        self._built_claim = claim

    def _new_build(self):
        """The build on screen is another one: what rule R read of the last
        one (its head mark, its receipt, the worker's verdict) is not its."""
        self._build_seq += 1
        self._build_facts = None

    def _claim_carried(self, claim_gen, claim, state, built=None):
        """The claim of the generation before this one, its counter and its
        state (v5 0.1): declined stays declined; anything else is claimed on
        the carried claim, and poll's tick decides a file that is not it.
        `built`, the build's time it carried (find-all 0.1, ID-1)."""
        self.version = (max(claim_gen, self.version[0]), claim)
        if built is not None and claim is not None:
            self.built_ns, self._built_claim = built, claim
            self._new_build()
        else:
            self._keep_built(claim, False, _stat(self.path))
        if self.identity is None and self._stored_identity is not None:
            self.identity = self._stored_identity
        if state == declined.CHANGED and claim is not None:
            self._enter(declined.CHANGED, file_state(self.path))
        else:
            self._enter(declined.CLAIMED if claim is not None
                        else declined.GONE, claim)

    # -- the declined-reload rule: the state (design 0.3, 0.4) -------------

    def _enter(self, state, seen):
        """The one transition: `state` decided on the file `seen`. Sets
        `seen` (every transition does, D9), clears `paused` (every decide
        does), opens or closes the reads gate, writes or erases the held
        line and the keymap's setting, and on the edge into `claimed` runs
        `rearm` and wakes both workers (v5 0.2)."""
        was_open = self.reads_open
        left = self.disk[0]
        self._quiet_said = False
        self.disk = (state, seen)
        self.paused = False
        self.reads_open = state == declined.CLAIMED
        if was_open and not self.reads_open:
            self._reads_closed()
        # Keep the old pages only while something will redraw them: in
        # `changed` and `gone` nothing reads until Reload or the file's
        # return, so the previous build's rasters go, and the placeholder
        # shows (keep-pixels rev 2, the attacks' F1/F4). A failed reload of
        # a changed file comes here too: the screen is pushed now, where
        # master's old phantoms stood over a placeholder sheet until some
        # other push (the pages on screen are the kept ones, so this push
        # is that screen's). In `writing` they stay: the build's end
        # reloads, and their row says it waits.
        if state in (declined.CHANGED, declined.GONE) and self.previous:
            self._retire_previous()
            self.apply_phantoms()
        # A forward search kept while a build wrote the PDF (disk_allows),
        # and the build ended in no reload: in `changed` or `gone` it is
        # dropped, and the held line says so -- no dialog from a tick, and
        # no later Reload runs it; on a put-back (`claimed`) it runs now.
        # A dropped press is never run: only its .tex is told (the forward
        # line on the .tex, C19).
        kept, dropped = [], []
        self._press_dropped = False
        if left == declined.WRITING and self._after_reload \
                and state not in (declined.WRITING, declined.RELOADING):
            kept, self._after_reload = self._after_reload, []
            if state != declined.CLAIMED:
                kept, dropped, self._press_dropped = [], kept, True
        self._say_disk()
        if self.reads_open and not was_open:
            self._reads_resumed()
        # Every edge of the reads state is said on Find All's lists at once,
        # not at a delivery that never comes (find-all 0.3, F2).
        self._lists_say()
        for step in kept:
            try:
                step()
            except Exception:
                traceback.print_exc()
        if dropped:
            self._tell_dropped(dropped, self._disk_line())

    def _tell_dropped(self, steps, line):
        """Kept forward-search presses that will never run (the build ended
        declined, or the reload failed): each one's .tex is told `line`, the
        line the PDF now holds. A step with no teller (not a press of the
        command) is passed over; each call is guarded, as each kept step
        is."""
        if line is None:
            return
        for step in steps:
            teller = getattr(step, "tell_source", None)
            if teller is None:
                continue
            try:
                teller(line, self)
            except Exception:
                traceback.print_exc()

    def _disk_line(self):
        """The declined state's held line, or None when the state holds
        none: what _say_disk writes, and what a dropped forward search's
        .tex is told (_tell_dropped)."""
        state = self.disk[0]
        line = None
        if state == declined.CHANGED:
            line = (declined.failed_line(self.path, self.failed_why)
                    if self.failed_why is not None
                    and self.disk[1] == self.failed_at
                    else declined.disk_line(self.path))
        elif state == declined.GONE:
            line = declined.gone_line(self.path)
        elif state == declined.WRITING and not self.view.get_status(
                OVERWRITTEN):
            tier = self._writing_tier()
            if tier == "quiet" or (tier == "stopped" and save_reason(
                    self.view)[0] != "may be damaged"):
                line = self._writing_reply(tier)
        if line is not None and self._press_dropped:
            line = declined.press_dropped_line(line, state)
        return line

    def _writing_tier(self):
        """WRITING's tier (EOF 2), first match wins: "unread" (the poll last
        saw the file change and could not read it -- nothing is said about
        bytes PdfPane did not read), "stopped" (the file is as PdfPane's
        own stopped save left it), "quiet" (the poll has seen no change for
        WRITING_QUIET_S), else "writing"."""
        seen = self.disk[1]
        if self._observed is not None and self._observed == self._unread:
            return "unread"
        if self._stopped_at is not None and seen == self._stopped_at:
            return "stopped"
        if seen is not None and seen == self._observed \
                and _mono() - self._seen_at >= declined.WRITING_QUIET_S:
            return "quiet"
        return "writing"

    def _writing_reply(self, tier=None):
        """WRITING's line for an action or an answer, by the tier now."""
        return declined.writing_line(self.path,
                                     tier or self._writing_tier())

    def _say_disk(self):
        """The declined state's line and setting on every view of the
        buffer, a clone included; gone at every exit (0.4)."""
        line = self._disk_line()
        try:
            for place in self.live_places():
                self._say_disk_on(place.view, line)
        except Exception:
            traceback.print_exc()

    def _say_disk_on(self, view, line):
        if not view.is_valid():
            return
        if line is None:
            view.erase_status(declined.DISK_STATUS)
        else:
            view.set_status(declined.DISK_STATUS, line)
        if self.disk[0] == declined.CHANGED:
            view.settings().set("pdf_pane_disk_changed", True)
        else:
            view.settings().erase("pdf_pane_disk_changed")

    def _reads_resumed(self):
        """The edge into `claimed` and not paused (v5 0.2): what a drop
        outside `claimed` set absent is started, and both workers wake."""
        kinds, self.rearm = self.rearm, set()
        for kind in sorted(kinds):
            start = {"links": self.start_links, "annots": self.start_annots,
                     "outline": self.start_outline}.get(kind)
            if start is not None:
                start()
        self._wake_workers()
        # A list that waited goes on (find-all 0.1: not a final stop).
        self._drive_list()
        # And the count (count/design.md): its dropped read asked again.
        self._queue_count()

    def _wake_workers(self):
        """Both workers, under their locks."""
        with self.cond:
            self._wake = True
            self.cond.notify()
        with self.text_cond:
            self._text_wake = True
            self.text_cond.notify()

    def _pause(self):
        """A reader saw the file move under the same claim_gen: nothing
        starts until the next decide (0.2). Only poll's tick decides."""
        was_open = self.reads_open
        self.paused = True
        self.reads_open = False
        if was_open:
            self._reads_closed()
        self._lists_say()

    def _reads_closed(self):
        """The edge out of reads-open, in _enter and in _pause (S-1; review3
        F2, his "yes" 2026-11-17): the running scan job is killed, so no
        scan process goes on reading a file being written, replaced or
        gone, only for _book_scan to throw its answer away. Its pages go
        back unscanned (a cancel, or the version or the file moved), neither
        FAILED nor said, and are scanned at the edge back into `claimed`.
        ONLY the scan: an index chunk and renders in flight run to their
        end, as before. claimed -> claimed (our own save's re-claim) is no
        edge. text_cond is a Condition, so an RLock: _book_scan's own
        _pause, with it held, is safe (and a no-op: its runner is gone).
        The order is text_cond -> cond, and no caller holds self.cond
        (pinned: picture_scan_probe row 4.36 (h))."""
        with self.text_cond:
            self._preempt_scan(any_kind=True)

    def reading_state(self):
        """What an explicit action meets (v4 1.1, v5 0.2): None when it may
        read, else the state that stops it -- "changed", "writing",
        "reloading", "gone" or "paused"."""
        state = self.disk[0]
        if state != declined.CLAIMED:
            return state
        return "paused" if self.paused else None

    def decide(self, now, complete, claim_gen, st=None):
        """Poll's tick, on the UI thread (0.3). A `claim_gen` that is not
        the current one is a stat taken before our own save or a reload
        claimed: ignored. `st`, the tick's stat: what the file is, which
        follow_rename compares, follows the file as master's poll did --
        in memory only, never a claim, never the view's record (0.1)."""
        if self._closed or claim_gen != self.version[0] \
                or self.disk[0] == declined.RELOADING or complete is None:
            return
        # D-4: whatever the verdict, the warning goes once the file is a
        # PDF again -- read here, never the tick's `complete`, which a tick
        # crossing the save's claim assumed (attack2 (3)).
        self._overwritten_gone()
        if st is not None:
            self.identity = savenet.identity(st)
        # Step 4 (F1, his "ok" 2026-11-20): the tab asks first -- PdfPane's
        # own ask, at his next explicit action, decides (Q2); Sublime's box
        # never comes for a PdfPane tab (reload_file_on_change False).
        verdict = declined.decide(
            self.claim, now, complete, self.asks_first(),
            bool(settings().get("reload_on_change", True)), self.failed_at)
        if verdict == declined.RELOAD:
            return self.reload()
        if verdict == declined.CLAIMED and self._renderer_stale and complete:
            # The renderer arm (v5 0.1): boxes another renderer.py read are
            # read again once the file is complete.
            return self.reload()
        self._enter(verdict, now)

    @property
    def open_panels(self):
        """The note panels open on this buffer's marks, by window: what each
        was opened on (NotePanel). A flush that writes the mark rebases it
        on what it wrote (_rebase_panels). Kept per buffer (_PANELS)."""
        return _PANELS.setdefault(self._shared_key, {})

    def close(self, gone=None):
        # `gone`: what Find All's lists with no heir are told (_lists_closing)
        # -- the PDF CLOSED, unless the caller knows better (_kept: the
        # tab stays open, its load failed, E10K).
        #
        # The delivery gates first (round-2 F5'): every queued delivery
        # asks _closed or a generation, so none pushes onto a closed
        # Viewer once these are set. deliver and deliver_text ask both: a
        # worker that wakes between the bumps below and _stopped /
        # _text_stopped takes a job under the NEW generation or doc_gen,
        # and its delivery passed that alone -- the closed Viewer's page
        # then went into the place store after close (nav_probe's reopen
        # arm, 4 runs in 40), and a find walk's late hits scrolled the view.
        VIEWERS.pop(self.view.id(), None)
        self._closed = True
        self.generation += 1
        self.doc_gen += 1
        # Then the workers stop, before anything below that takes time --
        # a results tab's freeze, the phantoms' erase, save_places: a
        # worker that finished a job meanwhile could take the next one
        # and start a mutool for a Viewer already closing (the exit
        # sweep's E2). The gates above still answer for a job taken
        # before this.
        #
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
            self._preempt_scan(any_kind=True)   # its mutool too (M6)
            self.text_cond.notify_all()
        # And every tool they read with, killed with no wait, and none
        # started after (R-READ-END): a render, an index chunk, the links,
        # annotations or outline, the geometry read -- a native mutool.exe
        # ran on for seconds. No writer is one.
        self.readers.end()
        # The opens that waited for a landing that will not come (V-1): each
        # posted, to read the state it finds and say its own line.
        self._post_landing_waiters()
        # A flash held over a previous-build raster will see no delivery:
        # it goes (_drop_held_flash), and its pending timer finds nothing.
        self._drop_held_flash(set(self.previous))
        # Find All's lists: handed to the clone that inherits the document,
        # or told the PDF closed (find-all 4.5.4, L22) -- the lists parked
        # for this Viewer as an heir too, when it closes before its load
        # took them (review 2, F2). An heir whose load fails is closed here
        # too: finish_hand_over's on_error ends in _kept (review 3, r45).
        try:
            self._lists_unparked()
            self._lists_closing(gone or listing.CLOSED)
        except Exception:
            traceback.print_exc()
        # Then what Sublime itself calls back into, each on its own, so no
        # raise below can leave it up: the phantoms (their on_navigate) and
        # the tab's settings callback, the scheme record and, once its
        # window has no PDF tab, the window's reading (box 25).
        #
        # Phantoms belong to the buffer (rig "Phantoms across views", 3/3): a
        # set bound to a view gone from every window reaches none of them, so
        # an heir's Viewer would lay every page a second time (rig "Master:
        # orphan phantoms": the extent doubled, a mark on another page). So
        # they go by this set's key through a view of the buffer still open
        # -- the tab's own or a clone's -- before an heir pushes: every road
        # to one closes this Viewer first. One call by the key, not an erase
        # by id per page (PhantomSet.update([]) queried every id and erased
        # 20,000 on big20k, 0.82-0.88 s; by the key 26-28 ms, rig
        # 2026-11-23). Then the record empties, so the set erases nothing by
        # id when it is collected.
        try:
            self._erase_through_the_buffer()
            record = self.page_record()
            if record is not None:
                del record[:]
        except Exception:
            # Nothing here raises today: the eraser reports its own failure
            # and the record is a list or None. Kept so that a raise could
            # never cost the rest of close(), the copy job's drop included.
            pass
        # The phantoms are gone, so the record of what was pushed must go
        # with them, or apply_phantoms would compare against a list that is
        # no longer up and skip a push it now owes.
        self._pushed = None
        try:
            _unwatch_tab(self.view)
        except Exception:
            traceback.print_exc()
        if not any(other.id() != self.view.id() and other.is_valid()
                   for other in buffer_views(self.view)):
            _PANELS.pop(self._shared_key, None)
        # The buffer's record goes with its last Viewer: a clone still open
        # keeps it, host line and all.
        # A copy: close() is reachable from the async thread, and a dict
        # changing size under an iteration would raise before the rest
        # of close() (review of the clone fix).
        if not any(other._shared_key == self._shared_key
                   for other in list(VIEWERS.values())):
            _SHARED.pop(self._shared_key, None)
        save_places()
        # And its copy job, if it holds the one slot: nothing is written for
        # a Viewer that is gone (design v4 3.7).
        _drop_copy_job(self)
        # Last, the document's big stores, once nothing above reads them.
        self._drop_stores()

    def _drop_stores(self):
        """close()'s last step (perf2, item 2): the big per-document stores
        go at the close -- the index, the line boxes, the links, the find's
        rects and Find All's store, the rasters and their html. A closed
        Viewer is cyclic garbage until a full collection, which an idle
        host may not run for long: measured headless on pgfmanual (843a078),
        41.4 MB of Python objects alive after the close, the index and the
        links almost all of it.

        Each is REBOUND to an empty container of its kind, never None and
        never cleared in place: a thread still holding the old one reads it
        whole, and a late reader of the closed Viewer finds nothing to trip
        on. Nothing writes them again: every delivery asks _closed or a
        generation that close() moved. The marks (pending, made, undone,
        ...), the annotations read, the outline, the layout and the search
        session stay: small, and a hand-over or a carry may read them."""
        self.index_probes = {}
        self.line_boxes = {}
        self.text_rects = {}
        self._list_store = {}
        self.links_by_page = {}
        with self.cond:
            self.cache = {}
            self.stale = {}
            self.previous = {}
            self._html = {}
        self._spacer_html = {}

    def _erase_through_the_buffer(self):
        """The ONE place in core/ that erases the pages' key (I1 at
        `_pushed`), for close() and apply_phantoms' bulk. erase_phantoms is
        buffer-wide (measured), so this Viewer's key goes from every view of
        its buffer, through one still open. Another Viewer of the same
        buffer loses its pages with it, and pushes them again. True if the
        key was erased; False when no view of the buffer is open (an
        orphan's last), or the erase raised."""
        erased = False
        try:
            survivors = live_views(self._shared_key)
            if not survivors:
                return False
            survivors[0].erase_phantoms(self.ps.key)
            erased = True
            for other in list(VIEWERS.values()):
                if other is not self and other._shared_key == self._shared_key:
                    other._pushed = None
                    sublime.set_timeout(other.apply_phantoms, 0)
        except Exception:
            traceback.print_exc()
        return erased

    def _hand_on(self):
        """The orphan's own hand-over (C-59), queued by poll() for the UI
        thread: its tab closed without a hook, it finds the views of its
        buffer still open -- from the windows, by the buffer key it keeps,
        never by asking its closed view -- and the first is adopted with its
        marks (adopt, which closes this Viewer). With no view of the buffer
        left open, or one keyed already (a twin with its own Viewer), it
        closes, as the close's on_pre_close would have. Re-tested here, when
        it runs (F9): a view open again, or this Viewer closed meanwhile,
        ends it."""
        self._handing = False
        if self._closed or live(self.view):
            return
        survivors = live_views(self._shared_key)
        if survivors and not any(other.settings().get("pdf_pane_path")
                                 for other in survivors):
            try:
                adopt(survivors[0], orphan=self)
            except Exception:
                traceback.print_exc()
        if not self._closed:
            self.close()

    # -- geometry ----------------------------------------------------------

    @property
    def index_state(self):
        return self._index_state

    @index_state.setter
    def index_state(self, state):
        """Every move of the index's state, wherever it is made, told to
        the text worker and the scan's queue: an idle scan job is never
        taken while the index builds, a gap between two chunks included
        (C30), and past a failed index every page is the scan's (10.1)."""
        self._index_state = state
        with self.text_cond:
            busy = state == "building"
            self._scan.index = state
            if self._index_busy and not busy:
                # Idle now, as far as the index goes: the scan may start.
                self._text_wake = True
                self.text_cond.notify()
            self._index_busy = busy

    @property
    def pictures(self):
        """The scan's records, page by page (see __init__)."""
        return self._scan.states

    def n_pages(self):
        return self.layout.n_pages() if self.layout else 0

    def target_width(self):
        limit = _int_setting("max_raster_width", 4000)
        return int(max(120, min(fit_room(self.view) * self.zoom, limit)))

    def apply_width(self):
        self.width = self.target_width()
        self.layout.set_width(self.width)
        # The declared width/height in each phantom is derived from this, so
        # the memo is stale by definition once the width moves.
        self._html.clear()

    # -- the views' places --------------------------------------------------

    def place(self, view):
        """The place of `view`: the tab's own, or a clone's, made the first
        time it is asked for. None for a view this Viewer does not draw
        into: another buffer's, a keyed twin's, one no window lists."""
        place = self.places.get(view.id())
        if place is not None:
            return place
        if _buffer_key(view) != self._shared_key \
                or view.settings().get("pdf_pane_path") or not live(view):
            return None
        place = self.places[view.id()] = Place(self, view, False)
        # A clone made during the declined state: its line and its setting
        # with its Place (v3 vU9, D23).
        if self.disk[0] in (declined.CHANGED, declined.GONE):
            try:
                self._say_disk()
            except Exception:
                traceback.print_exc()
        # And the write-nothing warning, while the tab carries it (D-3).
        try:
            line = self.view.get_status(OVERWRITTEN)
            if line:
                place.set_status(OVERWRITTEN, line)
        except Exception:
            traceback.print_exc()
        return place

    def _overwritten_gone(self):
        """D-4 (batch 1 item 1): the warning goes when it stops being true
        -- the file ends with %%EOF again, read now (complete_on_disk, the
        strict end rule of EOF 1.1, only while the tab carries the line;
        None, unreadable now, is not complete). At the poll's decide and at
        every successful read (_loaded, _reloaded); never at a render
        delivery, never at close; and at a refused mark
        (overwritten_mark_line). Its own try: a raise here never stops the
        load, the reload or the verdict it rides on."""
        overwritten_gone(self.view, self.path)

    def live_places(self):
        """Every place whose view a window still lists, the tab's first. A
        clone's place goes once no window lists it (V.live)."""
        for view_id, place in list(self.places.items()):
            if not place.tab and not place.live():
                del self.places[view_id]
        return [self.tab_place] + [place for place in self.places.values()
                                   if not place.tab]

    def say(self, key, text):
        """A line about the document -- loading, an error, the search's
        count -- on every view of its buffer, as the save line is (K3;
        F-STATUS): a clone shows it too."""
        for place in self.live_places():
            place.set_status(key, text)

    def unsay(self, key):
        for place in self.live_places():
            place.erase_status(key)

    def taken_place(self, view):
        """`view`'s place, taken from this Viewer as it lets go, for the
        Viewer `view` gets next (finish_hand_over): None if it had none. Its
        exact point goes on the view, as a reload's does (C-6): the page
        alone would land the heir at that page's top (FINDING 6)."""
        place = self.places.pop(view.id(), None)
        if place is not None and self.n_pages():
            view.settings().set("pdf_pane_anchor", place.point_left())
        return place

    def host_line_y(self):
        """The layout y of the host line, where the find panel's landings
        and our parks are, or None while no line holds one."""
        page = self.host_page
        if not self.layout or page is None:
            return None
        return self.layout.offsets()[page]

    def host_line_bottom(self):
        """The layout y of the host line's bottom -- the next page's line's
        top, or the document's end for the last page -- or None while no
        line holds one (Place.host_line_bottom)."""
        page = self.host_page
        if not self.layout or page is None:
            return None
        if page + 1 < self.n_pages():
            return self.layout.offsets()[page + 1]
        return self.layout.total_height()

    def write_buffer(self):
        """One EMPTY line per page: scaffolding, and no longer a label.

        It used to say the page number was "what the user sees if a page
        fails to rasterise". That stopped being true when the placeholder
        landed -- page_html() falls back to a sheet, not to this -- and the
        claim outlived it by long enough to make the line look load-bearing
        for a job it was no longer doing. A failed page has its own sheet
        and its own status line now; see `_failed_paper`.

        What the line IS load-bearing for: it is the page's own point --
        each line carries its page's one inline phantom, and grows to
        exactly its content, so the header on it is Layout.chrome, from
        which every page offset, scroll target, anchor and click-to-page
        mapping is derived; and right of the paper it is the only real
        buffer space in the tab, where a press reaches Sublime -- and
        PdfPane's mousemap turns it into a focus and nothing else
        (pdf_pane_press; inline pages, S6). Neither needs text. An empty
        line measured exactly as tall as a numbered one (80.0 px against
        80.0, 2026-09-12). So the "  3 / 338" that stood here went on
        2026-09-13, and the number is drawn by a phantom on the same line
        instead -- see title(). Sublime's find matching the digits, and
        ctrl+a copying them, went with it.

        buffer_is_ours() compares the size this writes, exactly, plus the
        host line's space and suffix while set_suffix() has laid one.
        """
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        n = self.n_pages()
        # A read-back's bytes, about to be written over: its read is done
        # (v3.13; read_landed). Asked first, while the host line is still
        # known to buffer_was_written, and before the write makes the buffer
        # ours again.
        landed = bool(_reading) and read_landed(self.view)
        # Our fold goes before the text it folded. Nothing measured says
        # whether a fold outlives a replace of all of its text, and one left
        # at the host line's start would hide that page's title and page in
        # the buffer about to be written (step 0, item 14). The whole buffer,
        # not suffix_region(): a repair runs over a buffer that is not ours.
        # And whenever a view holds a fold at all, not only while a host is
        # known: a tab restored from the last session can come back with an
        # old suffix and its fold, and a new Viewer knows of no host
        # (step 6). A probe's fake without folds has none to take away.
        for view in self._buffer_views():
            folded = getattr(view, "folded_regions", None)
            if self._host is not None or (folded is not None and folded()):
                view.unfold(sublime.Region(0, view.size()))
        # And no line holds a suffix: what is about to be written is empty
        # lines, and no decoys describe it. So every rebuild and every
        # repair starts clean, including the one after Edit > Undo from the
        # menu took back a splice -- that route is unmeasured on 4213 and
        # taken to reach no hook (see _UNDO_COMMANDS in pdfpane.py), and
        # buffer_is_ours() is what notices it. Before the write rather than
        # after, so the selection events the write raises find no host line
        # and no find panel reads them as a landing.
        self._host = None
        self._shared.decoys = None
        self.view.set_read_only(False)
        self.view.run_command("pdf_pane_replace", {"text": "\n" * (n - 1)})
        self.view.set_read_only(True)
        self._shared.wrote = n
        # AND COLLAPSE THE SELECTION. Sublime's `replace` leaves it over
        # what it wrote, so writing the buffer selects the whole buffer --
        # and Sublime describes the selection in the status bar, which read
        # "279 characters selected" for the life of the tab. The same fact
        # was found this morning for the annotation panel, one `replace`
        # away, and fixed there; this is where it actually mattered.
        #
        # It has to be HERE, not in prepare_view. write_buffer runs after
        # it, and on every reload and repair besides, so anything
        # prepare_view does to the selection is written over the next time
        # the buffer is.
        #
        # One empty region rather than none: no regions at all reports "0
        # selection regions", because zero is a count, and
        # show_line_column="disabled" governs the line and column but
        # neither of those. One empty region reports the line and column,
        # which it does govern -- so the bar says nothing.
        #
        # In every view of the buffer (F-SEL): a clone's selection lies over
        # the same rewritten text, and no view keeps a stale park.
        for place in self.live_places():
            place.collapse_selection()
        # Every text point apply_phantoms cached describes the buffer that
        # was just replaced, and the phantoms already up have to be
        # re-established against the new one whatever their content says.
        self._points = []
        self._points_size = -1
        self._pushed = None
        self._shared.generation += 1
        self._shared.rewrites += 1
        self._seen_rewrites = self._shared.rewrites
        if landed:
            read_back_done(self.view)

    def buffer_is_ours(self):
        """Is the buffer still one empty line per page?

        MEASURED, 2026-08-26: retargeting a tab back onto its PDF makes
        Sublime read the file into the buffer, and that is NOT reported as
        a reload -- `on_reload` never fires, so nothing called
        rebuild_buffer() and the phantoms ended up laid over the document's
        own bytes ("the PDF view vanishes, it becomes the original text").

        Every offset in layout.py is derived from the one-line-per-page
        shape, so that shape is the invariant, and anything that could have
        disturbed it asks here rather than assuming. write_buffer() writes
        n - 1 newlines and nothing else, and set_suffix() adds one space and
        the suffix to one line of them, so the buffer is ours when its size
        is n - 1 plus that host line's length -- a PDF of n pages is far
        longer than n - 1 bytes -- and, while there is a host line, when it
        says what set_suffix() wrote. The second half because a size can be
        kept while the text is lost: Edit > Undo from the menu takes back a
        splice of the same length and changes no size (found in review,
        2026-09-13). The page-number lines needed two questions for the
        same reason, the line count and the last line's text.

        Answers True when it cannot tell. A rebuild replaces the reader's
        buffer, and doing that on a guess is worse than not doing it: the
        callers are all places where a wrong shape is visible anyway.

        Inside a poll, its thread asks once and reuses the answer (R,
        design 3.4); buffer_is_ours_now asks again whatever the memo holds.
        """
        memo = self._memo_now()
        if memo is not None and "ours" in memo:
            return memo["ours"]
        if not self.layout or not self.tab_valid():
            ours = True
        else:
            ours = self._page_lines(self.n_pages())
        if memo is not None:
            memo["ours"] = ours
        return ours

    def buffer_is_ours_now(self):
        """buffer_is_ours asked of Sublime now, the poll's memo dropped
        first and holding this newer answer after: rows_laid's "asked after
        the rows" (NO-CLONE3 F2; AP-2)."""
        memo = self._memo_now()
        if memo is not None:
            memo.pop("ours", None)
        return self.buffer_is_ours()

    def buffer_was_written(self):
        """Is the buffer what write_buffer last WROTE -- its page count, and
        the host line while one is laid -- whatever layout is installed now
        (VI', v3.14)? read_landed asks this, not buffer_is_ours: a reload
        installs its new Layout before it writes, so against the layout the
        reload's own rewrite read its predecessor's page lines as foreign
        and ended a read-back early. A read's bytes are not page lines under
        any layout, so they still end it. Before the buffer's first write
        (a clone heir's new record, PdfPane: Reload): buffer_is_ours."""
        n = self._shared.wrote
        if n is None:
            return self.buffer_is_ours()
        if not self.view.is_valid():
            return True
        return self._page_lines(n)

    def _page_lines(self, n):
        """Is the buffer n - 1 empty lines, plus the host line's space and
        suffix while one is laid? True when it cannot tell."""
        # Read once. poll() asks from the async thread, so it can see the
        # buffer and the host from either side of a splice and answer False
        # for a buffer that is ours; the repair it schedules asks again on
        # the UI thread, where the two agree, and does nothing.
        host = self._host
        try:
            if host is None:
                return self.view.size() == n - 1
            page, text = host
            if self.view.size() != n + len(text):
                return False
            start = self.line_start(page)
            return self.view.substr(sublime.Region(
                start, start + 1 + len(text))) == " " + text
        except Exception:
            return True

    def ensure_buffer(self):
        """Repair the buffer if something replaced it. True if it did.

        Must run on the UI thread: it writes to the view. poll() only ever
        schedules it.
        """
        if self._closed:                # a closed Viewer writes nothing (C4)
            return False
        self._repairing = False
        if self.buffer_is_ours():
            return False
        # His File > Revert or Reopen with Encoding is seen by the PDF's
        # bytes landing (the declined-reload rule, 0.4; v1.1 2.6; under F1
        # Sublime's own box never comes for a PdfPane tab): asked before the
        # repair takes them out.
        landed = self.his_reload_landed()
        # After a completed save this is the read-back's expected end, not
        # damage: Sublime read the PDF back into the buffer (v3.12, VI), and
        # its bytes are taken out here.
        self._rewrite_buffer(
            ("Sublime read %s back after its save"
             if read_back_in_flight(self.view) else
             "the buffer of %s is not one line per page any more")
            % os.path.basename(self.path), relay=True)
        if landed:
            self.reload()
        return True

    def asks_first(self):
        """Does this tab ask before its file's change is read (step 4 of
        the declined-reload rule; F1, 2026-11-20): unsaved marks, or
        always_prompt_for_file_reload on? Then a change of the file is
        CHANGED, and PdfPane's own ask at his next explicit action decides
        (Q2 as of 2026-11-20); otherwise reload_on_change decides. The one
        predicate (attack-asks 6): unwritten() counts the mirror too, and
        scratch is the switch, so is_dirty() adds nothing reachable."""
        return bool(unwritten(self.view)) or bool(
            self.view.settings().get("always_prompt_for_file_reload", False))

    def his_reload_landed(self):
        """Did his own act -- File > Revert, Reopen with Encoding -- just
        put the PDF's bytes into the buffer (v1.1 2.6; his Q2 as of
        2026-11-20, "PdfPane's ask decides")? The buffer begins with the
        PDF's bytes (%PDF as text, 2550 4446 in a Hexadecimal view; the cheap
        substr keeps an Edit > Undo splice out), no save's read-back is in
        flight, the file is not the claim, and it is complete. Anything else
        is the existing repair only. Under F1 no watcher re-reads a PdfPane
        tab (reload_file_on_change False), so bytes outside a read-back land
        only by his explicit act, on a clean tab too: no setting or dirty
        test (attack-asks 7). The belt: a buffer someone set back to true
        lets a watcher re-read reload it (X-F1-BELT). Asked on the UI
        thread, where a read lands."""
        try:
            if read_back_in_flight(self.view):
                return False
            head = self.view.substr(sublime.Region(0, 9))
            if not (head.startswith("%PDF") or head.startswith("2550 4446")):
                return False
            # Complete by the strict end rule; None (unreadable now) is not.
            return file_state(self.path) != self.claim \
                and complete_on_disk(self.path) is True
        except Exception:
            traceback.print_exc()
            return False

    def _rewrite_buffer(self, why, relay=False):
        """Write the buffer again: Sublime read the PDF back into it after a
        save (a read-back's normal end), or something else replaced what
        PdfPane wrote.

        `relay`: a repair of something that was not ours, such as Edit >
        Undo from the menu taking back a splice. The host line it takes away
        is laid again by the find wiring of the view that owned it (step 6).
        Not after a splice of ours that did not take: its caller holds
        nothing laid and decides, and a relay could only fail the same way.
        """
        print("PdfPane: %s -- rebuilding it" % why)
        if relay and self._host is not None:
            self._shared.lost_owner = self._shared.owner
        # Where the reader was on the last tick at which the buffer still
        # described pages. Overriding whatever each anchor holds is the
        # point: between the clobber and this repair, anything that takes
        # an anchor -- a refit, a calibration -- computes it from a viewport
        # sitting over somebody else's lines, and gets (0, 0.0). That is
        # how a repaired tab ended up on page one while "PdfPane: Reload",
        # which captures its anchor before it drops anything, came back
        # exactly where it was.
        for place in self.live_places():
            place.hold_anchor(place.last_anchor)
        self.rebuild_buffer()
        self._relay_if_mine()

    def _font_tick(self, prior, now):
        """Open the font tick's window (poll; the fold, BS-4): each live
        place holds the anchor the previous tick read, `prior`'s (place,
        last_anchor, last_position, destinations) taken before this tick's
        readings; a reading this tick took since -- mixed, if the re-layout
        landed inside the tick -- is put back to it, unless a move of ours
        came since (its note stays, and wins at the restore by the count,
        N2)."""
        for place, anchor, position, count in prior:
            if place.destinations == count:
                place.last_anchor, place.last_position = anchor, position
            if anchor is not None:
                place.hold_anchor(anchor, count)
        self._regeometry_since = now

    def _follow_rewrite(self):
        """Push the phantoms again after a clone rewrote the buffer, and
        put the reader back. UI thread only."""
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        if not self.layout or not self.view.is_valid():
            return
        self._pushed = None
        self.apply_phantoms()
        self.restore_anchor()
        self._relay_if_mine()

    def _relay_if_mine(self):
        """A repair took away the host line laid for a view of this buffer:
        ask that view's find wiring to lay it again -- the tab's, or a
        clone's, so find goes on after a save in a clone (2.6b, V1). A tick
        later, never inside the repair, which can run inside set_suffix()
        itself; the wiring asks then whether the panel is still up with a
        query."""
        place = self.places.get(self._shared.lost_owner) \
            if self._shared.lost_owner is not None else None
        if place is None:
            return
        self._shared.lost_owner = None
        watcher = place.suffix_watcher
        if watcher is not None and watcher.active() and place.live():
            sublime.set_timeout(watcher.rewritten, 0)

    def rebuild_buffer(self):
        """Put the buffer back after Sublime reloaded the file into it.

        A tab that reports a filename is a tab Sublime watches, and when the
        PDF is rewritten -- which is the case this package exists for -- it
        may reload the file and replace one-line-per-page with the document's
        own bytes. Every offset in layout.py is derived from that shape, so
        the buffer is written again and the phantoms with it.

        The anchor is the one poll() recorded while the buffer was still
        ours. It cannot be taken here: by the time this runs the viewport
        describes somebody else's lines, `anchor_from` on it is meaningless,
        and `restore_anchor` -- whose own anchor was consumed the last time
        it ran -- would leave the tab sitting on page 1. Which it did, after
        the first save that repaired itself.

        ALWAYS that one (F8), never an anchor something else left behind:
        a reload's dropped answer, a restore that returned early, a clone
        missing from live_places() each left one, and this put the reader
        back on it after he had scrolled away. `last_anchor` is the newest
        place: the poll's while the view reads, every move of ours at once
        (Place._note).
        """
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        if not self.layout or not self.view.is_valid():
            return
        for place in self.live_places():
            place.hold_anchor(place.last_anchor)
        self.write_buffer()
        self._html.clear()
        self.apply_phantoms()
        self.restore_anchor()

    # -- the host line -----------------------------------------------------
    #
    # Sublime's own find panel searches the buffer, and a PdfPane buffer is
    # empty lines. So for the native find panel (docs/PLAN.md, item 1, B')
    # one page line at a time carries text for it to land on: one space,
    # then a suffix, folded from the character after the space to the
    # line's end. What is here knows that shape and nothing about find --
    # the decoder decides what the suffix says. UI thread only: all of it
    # writes to the view.
    #
    # Laying, moving and clearing it never touch the selection. Folding
    # moves a caret inside the fold to the fold's end, so whoever calls
    # these re-parks it afterwards, through select().

    def set_suffix(self, page, text, for_view_id=None):
        """Put `text` on page `page`'s line, folded, for the view whose id
        is `for_view_id` (the find's target: the tab or a clone, 2.6b); by
        default for whom the line was laid already, else this tab. Returns
        its region.

        On the line that already holds the suffix, one splice replaces it;
        on another, the old host line is emptied and " " + text inserted at
        the new line's start. An empty `text` takes the suffix away, as
        clear_suffix() does, and returns None: a host line of one space
        would have nothing to fold and nothing to be found.

        None, too, when a splice did not take. The buffer has then been
        rewritten -- every line empty, no suffix anywhere, every phantom
        pushed again -- so the caller holds nothing laid, exactly as after
        clear_suffix(), and lays the suffix again if it still wants one.
        """
        with self.busy():
            owner = for_view_id if for_view_id is not None \
                else self._shared.owner
            return self._set_suffix(page, text, owner)

    def _set_suffix(self, page, text, owner):
        if not text:
            self.clear_suffix()
            return None
        # Both are the caller's bugs, and neither would be noticed: a
        # newline keeps the size buffer_is_ours() compares while moving
        # every line after it off its page, and text_point() clamps a page
        # past the end to the last line.
        if "\n" in text:
            raise ValueError("a suffix is one line: %r" % (text,))
        if not 0 <= page < self.n_pages():
            raise ValueError("no page %r in %d" % (page, self.n_pages()))
        self.ensure_buffer()
        if self._host is not None and self._host[0] == page:
            old = self.suffix_region()
            done = self._splice(page, old.begin(), old.end(), text)
            start = old.begin() - 1
        else:
            done = self._remove_host()
            if done:
                start = self.line_start(page)
                # At the line's start, where its page's phantom is (the title
                # its first row): a phantom at an insertion point stays there
                # (step 0, item 19), so it ends up in front of the space, and
                # the fold after the space cannot hide it (item 14).
                done = self._splice(page, start, start, " " + text)
        if not done:
            self._rewrite_buffer("a splice of the host line in %s did not "
                                 "take" % os.path.basename(self.path))
            return None
        self._host = (page, text)
        self._shared.owner = owner if owner is not None else self.view.id()
        region = sublime.Region(start + 1, start + 1 + len(text))
        # Every time, the exact region, and never "only if lost": a fold
        # does not follow a replace of its text. Sublime's replace diffs the
        # old text against the new, and in round 19 (item 19) a suffix at
        # (3, 42) was left with its fold at (9, 42) -- six characters of it
        # unfolded -- until a refold in the same call merged it back. And in
        # every view of the buffer: see _buffer_views().
        for view in self._buffer_views():
            view.fold(region)
        # The host line's page drawn (the drawn window): Sublime's find
        # scrolls to this line, and a landing must land on pages, not on a
        # spacer. A splice pushes nothing; a host moved into a spacer's
        # block pushes that block, now, before any find can scroll there.
        if not self.drawn(page):
            self.apply_phantoms()
        return region

    def clear_suffix(self, relay=False):
        """Take the host line's space and suffix away: every line empty.

        `relay`, as _rewrite_buffer's: the find wiring of the view that laid
        it lays it again when it may (_relay_if_mine). A save's keyed pre
        clears it so (C1, round 3), and X's end relays."""
        if relay and self._host is not None:
            self._shared.lost_owner = self._shared.owner
        self._shared.decoys = None
        with self.busy():
            self.ensure_buffer()
            if not self._remove_host():
                self._rewrite_buffer("a splice of the host line in %s did "
                                     "not take" % os.path.basename(self.path))

    def _remove_host(self):
        """clear_suffix() without its repairs. False if the splice failed.

        Both callers have just run ensure_buffer(), so _host describes the
        buffer. It did not always: between Edit > Undo from the menu and
        the next poll() -- up to 125 ms -- it described a line that was not
        there, and a splice computed from it deleted across the next page
        lines or was refused and folded over anyway, hiding three pages'
        titles and pages (found in review, 2026-09-13; item 14).
        """
        region = self.suffix_region()
        if region is None:
            return True
        # Unfolded by the exact region before its text goes, rather than
        # left to go with it: a fold does not follow its text faithfully
        # (item 19), and one left behind at the line's start would sit
        # where the page's phantom is (item 14).
        for view in self._buffer_views():
            view.unfold(region)
        if not self._splice(self._host[0], region.begin() - 1, region.end(),
                            ""):
            return False
        self._host = None
        return True

    def suffix_region(self):
        """Where the suffix is, or None while no line holds one."""
        if self._host is None:
            return None
        page, text = self._host
        start = self.line_start(page)
        return sublime.Region(start + 1, start + 1 + len(text))

    @property
    def _host(self):
        """(page, suffix text) of the host line, or None while every line
        is empty: the buffer's, shared with its clones (_SharedBuffer)."""
        return self._shared.host

    @_host.setter
    def _host(self, host):
        # The view it is laid for owns it (_SharedBuffer.owner, set by
        # set_suffix); no line, no owner. The decoys go where the line is
        # taken away for good (clear_suffix, write_buffer), not when it
        # moves to another page with the same text (reveal_hit).
        self._shared.host = host
        if host is None:
            self._shared.owner = None

    def owns_suffix(self, view):
        """Was the host line laid for `view`? Not for another view of the
        buffer: the tab, a clone, a clone in another window
        (_SharedBuffer.owner)."""
        return self._host is not None and self._shared.owner == view.id()

    @property
    def decoys(self):
        """The decoys on the host line (decoys.Layout), or None: the
        buffer's, laid for owns_suffix's view."""
        return self._shared.decoys

    @decoys.setter
    def decoys(self, layout):
        self._shared.decoys = layout

    def _buffer_views(self):
        """Every view on this view's buffer, for the suffix's fold.

        Whether Sublime keeps folds per view or per buffer is unmeasured
        (docs/VERIFY.md, 8). Per view, a clone that is not searching would
        show the suffix unfolded: some 200 characters of invisible text, a
        horizontal scrollbar (word_wrap is off), a caret that can walk into
        it. So the fold goes into every view, which is harmless if they
        share it. See buffer_views().
        """
        return buffer_views(self.view)

    @property
    def host_page(self):
        """The page whose line holds the suffix, or None."""
        return self._host[0] if self._host is not None else None

    @property
    def host_text(self):
        """The suffix on the host line, or None."""
        return self._host[1] if self._host is not None else None

    def refold_suffix(self):
        """Fold the suffix again, exactly where it is.

        Sublime unfolds a folded match to show it (rule 2 of
        ../PdfPane-Brainstorming/native_find_panel.md), so every landing on
        the decoys leaves it open until this runs.
        """
        region = self.suffix_region()
        if region is None:
            return
        # Not where exactly that region is folded already. Folding moves a
        # selection inside it to its end (rule 2), perhaps even then, and a
        # park laid after it would come back as one more event to answer.
        # In every view of the buffer (_buffer_views).
        with self.busy():
            for view in self._buffer_views():
                if not any(fold.begin() == region.begin()
                           and fold.end() == region.end()
                           for fold in view.folded_regions()):
                    view.fold(region)

    @contextlib.contextmanager
    def busy(self):
        """Our own edits of the host line, and our parks, while they run.

        They raise selection events as a landing does, and the find panel's
        landing handler ignores what arrives while this is up (docs/PLAN.md,
        item 1, step 5). That assumes Sublime delivers the event during the
        call that caused it, and it does: measured 2026-09-23 in a portable
        4213 (../PdfPane-Rig, ANSWERS.md), a keystroke's whole dispatch --
        the modification, PdfPane's typing handler, the landing and its
        decode -- happens inside ONE turn of the main loop, 5.85 ms with no
        return to the message pump, and the next turn is PdfPane's own 0 ms
        timer. select() changing nothing when nothing moved keeps a late one
        from looping anyway.
        """
        self._shared.busy += 1
        try:
            yield
        finally:
            self._shared.busy -= 1

    @property
    def is_busy(self):
        """Is any Viewer of this buffer editing it or parking, right now?
        The buffer's, not this Viewer's: a clone's edit moves the selection
        here too (_SharedBuffer)."""
        return self._shared.busy > 0

    def _splice(self, line, a, b, text):
        """Replace a..b, which lies on page line `line`, with `text`.

        True if the buffer's size moved by what that asks for. A splice that
        did not take -- pdf_pane_splice refuses a region outside the buffer
        -- must not be folded over, or the fold lands on lines it was never
        meant for. A splice of the same length cannot be told by its size,
        and needs no telling: its region was read from a buffer that
        ensure_buffer() had just found ours, so it lies inside it.

        The cached line starts are shifted rather than thrown away: nothing
        up to `line` moved, everything after it moved by the same delta, and
        Sublime has moved the phantoms with their points already -- round 19
        found the next push keeping every phantom, adding and erasing none
        (item 19). So `_pushed` stays, and apply_phantoms, finding the size
        it expects, calls no text_point() and pushes nothing: a keystroke is
        one splice, one refold and a shift of integers.
        """
        size = self.view.size()
        fresh = self._points_fresh(size)
        # Through the view the line is laid for, as the tab's own splices
        # went through itself (W3): the buffer is one, the view the edit
        # comes through is the one whose selection it moves.
        place = self.places.get(self._shared.owner) or self.tab_place
        place.splice(a, b, text)
        delta = len(text) - (b - a)
        if self.view.size() != size + delta:
            return False
        # The bump is the record of OUR edits, read by _points_fresh alone:
        # the points shifted below stay fresh at the new generation, and
        # points cached before an edit that kept the size (a move of the
        # host line to another page) are not taken for fresh. A clone has
        # no Viewer and no points of its own (NO-TWIN, _SharedBuffer).
        self._shared.generation += 1
        if fresh:
            after = self._points[line + 1:]
            self._points[line + 1:] = [point + delta for point in after]
            self._points_size += delta
            self._points_generation = self._shared.generation
        # Every live place's wiring moves its points through it (W1): a
        # splice laid for the clone moves the tab's origin too.
        for any_place in self.live_places():
            if any_place.suffix_watcher is not None:
                any_place.suffix_watcher.spliced(a, b, len(text))
        return True

    def _points_fresh(self, size=None):
        """Do apply_phantoms' cached line starts describe the buffer now?"""
        if size is None:
            size = self.view.size()
        return len(self._points) == self.n_pages() \
            and self._points_size == size \
            and self._points_generation == self._shared.generation

    def line_start(self, page):
        return self._points[page] if self._points_fresh() \
            else self.view.text_point(page, 0)

    # -- phantoms ----------------------------------------------------------

    def _tab_style(self):
        """The tab's own colours, for the placeholder, the tint and
        automatic inversion.

        Once sync_scheme has put the generated scheme on the tab this is
        OURS, and only its `background` and `foreground` are the reader's,
        copied (step 4). That is all these three read. A scheme CHANGE is
        noticed through reader_colours, never here: the tab keeps our old
        colours until sync_scheme puts the new ones on. And restyle() does
        not read this when sync_scheme reports the pair it just applied.
        Read after a set has returned this is the new scheme, a just-written
        file included (4213, measured 2026-10-11); read inside a settings
        callback it may be the old one.
        """
        return self.view.style() if hasattr(self.view, "style") else {}

    def refresh_placeholder(self, style=None):
        """Rebuild the 1x1 stretched placeholder.

        Inversion is an exact per-channel inversion in the renderer, so a
        white page comes back black; a theme-coloured placeholder would then
        flash a light rectangle into a black document every time a page is
        evicted. Hence: rebuilt on every toggle, not set once at load.

        The rule is one sentence: **a page arriving should change its
        content, never its colour.** So the placeholder is whatever the
        page will be when it lands, which is a different answer in each of
        the three modes -- and getting it wrong is not a subtle defect. On
        a dark scheme with the shipped `invert: "off"` this used to paint
        the editor background, so every page flashed dark-to-white as it
        arrived and collapsed back into a dark hole when it was evicted
        behind the reader.
        """
        if style is None:
            style = self._tab_style()
        self.style_used = style
        # What this bakes into every page's html, before: the memo goes only
        # when one of them moved (below).
        baked = (self.placeholder, self.failed_paper, self.edge, self.bands)
        background = parse_color(style.get("background"))
        self.tint = self._tint_colours(style)
        # The scheme appearances: paper becomes the editor background, so
        # that is what a page not yet resident must show -- a black
        # placeholder there would flash a hole in the document. Inverted,
        # black; else PAPER.
        rgb = self.paper = assumed_paper(self.tint, self.invert)
        self.placeholder = solid_png(rgb)
        # The failed sheet moves with it, and for the same reason: `rgb` is
        # what a page will be when it lands, so it is also what a page that
        # never lands has to be told apart FROM.
        self.failed_paper = solid_png(_failed_paper(rgb))
        # And whether the page needs an edge at all, which is the same
        # question one step on: `rgb` IS the paper, and `background` is
        # what surrounds it. Where they are close the page has no visible
        # boundary -- the scheme appearances make them IDENTICAL by
        # design, and a white page on a light scheme comes near it -- and
        # the hairline is the only thing that says where a page stops.
        # Where they contrast, the boundary is already obvious and a border
        # would be decoration.
        self.edge = _page_edge(rgb, background)
        # The marks go with it, on the sheets that show this paper: the
        # placeholder's bands are its palette (a wash tuned for white paper
        # disappears into a dark one). A raster's bands follow the paper
        # that raster landed on, page by page (page_paper, PLAN "The marks'
        # bands follow the paper each page landed on").
        self.bands = bands_on(rgb)
        # The placeholder, the failed sheet, the edge and the bands are
        # baked into the html, so a move of any drops every page's memo.
        # Only a move: restyle() runs this on every activation, and a
        # whole-memo drop that changed nothing cost the next delivery a
        # rebuild of every page (pgfmanual 220-270 ms to redraw 8, rig
        # 2026-11-23). The tint goes to the rasters (restyle's
        # invalidate()), never into the html. One exception keeps what a
        # page shows as it was: a page whose hit bands were capped
        # (MAX_HIT_BANDS, _capped_hits) kept those nearest the viewport at
        # the build that carried its sheet (C6: a placeholder builds no hit
        # bands), and the whole-memo drop re-centred them at every
        # activation; those pages, and only those, are still rebuilt. An
        # entry left by a page that has since lost its raster costs that
        # page one cheap rebuild here, identical, so nothing is drawn.
        if (self.placeholder, self.failed_paper, self.edge,
                self.bands) != baked:
            self._html.clear()
        else:
            for page in self._hits_capped:
                self._html.pop(page, None)

    def restyle(self):
        """Pick up a colour change, and put it on the screen. True if so.

        One viewer's half of `restyle_all`, and also what
        `on_activated_async` hands to the UI thread -- a scheme can change
        while a tab is not focused, and there is no event for it that
        reaches a view. UI thread only, for the scheme's sake (sync_scheme).

        Cheap when nothing moved, which is the common case and the reason
        this can sit on an activation: one project_data() read, one style()
        read of the window's hidden panel (three for "auto"), a comparison
        of the tab's scheme settings, and a comparison of two short strings.
        No file is opened after the first sync of a session, and the pages'
        memo is kept (refresh_placeholder drops it only when what it bakes
        in moved), so the next delivery rebuilds only what changed.

        The tab's scheme first, and before the layout guard: it needs no
        document, and a tab still loading should wear it too. Then the
        render state, from the pair sync_scheme says the tab wears; when it
        says none, from the tab, which is fresh once the set has returned
        (the Esc reading relies on it), and only if _paper_from_tab_allowed
        says so: otherwise the pages keep their paper.
        """
        if not self.view.is_valid():
            return False
        worn = sync_scheme(self.view)
        # And every clone, each by its own window's reading (F-DRESS,
        # F-SCHEME): the pages are the tab's, their paper the tab's pair.
        for clone in self.clones():
            sync_scheme(clone)
        if self.layout is None:
            return False
        if worn is None and not _paper_from_tab_allowed(self.view):
            # The pages keep their paper (box 25, design v3.6); a new
            # appearance is still drawn, on the paper they keep.
            style = self.style_used or self._tab_style()
        else:
            style = ({"background": worn[0], "foreground": worn[1]} if worn
                     else self._tab_style())
        before_appearance = self.appearance
        self.appearance, self.appearance_why = resolve_for(
            shown_appearance(), style, self.backend)
        before_tint, before_paper = self.tint, self.placeholder
        self.refresh_placeholder(style)
        # The rasters are stale when their look moved: a new appearance
        # (the setting, a preview, "auto" following the scheme) or a new
        # tint. The inversion is baked into the PNG (mutool draw -I) and
        # its tint is None on both sides, so the tint alone would miss it
        # (the invert-auto bug, 2026-11-25).
        if self.appearance != before_appearance:
            # A new appearance: the pages in view keep their old look until
            # the new one lands (invalidate's stretch), so a row rested on
            # in the selector swaps each page once, never through a flat
            # sheet (hue rev3, F8). The colour IS the change here.
            self.invalidate(stretch=True)
            return True
        if self.tint != before_tint:
            self.invalidate()
            return True
        if self.placeholder != before_paper:
            self.apply_phantoms()   # only the gaps between pages moved
            return True
        return False

    def _tint_colours(self, style):
        """(ink, paper) for "scheme", (ink, paper, READABLE) for
        "readable", or None: the original or the plain per-channel
        inversion (mutool draw), which cost nothing extra because the
        tinted path is never taken."""
        if self.appearance not in (SCHEME, READABLE):
            return None
        ink = parse_color(style.get("foreground"), (216, 222, 233))
        paper = parse_color(style.get("background"), (48, 56, 65))
        pair = ((ink[0] << 16) | (ink[1] << 8) | ink[2],
                (paper[0] << 16) | (paper[1] << 8) | paper[2])
        # "readable" draws the same pair to another rule: part of a raster's
        # identity (deliver compares the tint), so it rides in the tuple.
        return pair + (READABLE,) if self.appearance == READABLE else pair

    def html(self, i):
        """Per-page minihtml, memoised.

        Rebuilding this for every page on every delivery means copying the
        whole resident base64 cache each time -- measured at 168 ms of blocked
        UI thread with a 64 MB budget filled, several times a second while
        scrolling, and it worsens the longer the tab is open. Memoised, the
        same rebuild is ~0.02 ms, and PhantomSet.update() gets to reuse the
        interned hashes of the unchanged strings when it diffs.

        Every writer of self.cache, self.stale and self.failed must drop
        the matching entry here: they decide the page's sheet, and with it
        its bands (sheet()).
        """
        cached = self._html.get(i)
        if cached is not None:
            return cached
        w, h = self.layout.page_size(i)
        src, _kind = self.sheet(i)
        # overlay.py owns the markup, so the construct that took three
        # measured-but-wrong attempts to get right lives in one tested place.
        # The page is wrapped in a <div> whether or not it carries bands:
        # section 11 of the self-check measured <div><img></div> at the same
        # width and height as the bare <img> this used to emit, so the shape
        # never changes underneath layout.py's offsets.
        bands, hrefs, titles = self.page_bands(i, w, h)
        built = overlay.page_body(
            src, w, h, bands=bands, pad_left=self._pad,
            href_of=(lambda k, band: hrefs[k]) if any(hrefs) else None,
            title_of=(lambda k, band: titles[k]) if any(titles) else None,
            edge=self.edge, head=self.title(i))
        self._html[i] = built
        return built

    def sheet(self, i):
        """(src, kind): the sheet page `i` shows under its bands, and its
        name (SHEET_*). The one reader of self.cache, self.stale and
        self.failed for what a page looks like; html() and page_bands()
        both go through it.

        Four sheets, looked up in this order: a raster in `cache`; a raster
        in `stale`, drawn at the new size while a zoom's re-render is on
        its way (invalidate); the failed sheet, for a page the render
        answered without (nothing retries it until _drop_rasters); and the
        placeholder, a page on its way. The failed one used to borrow the
        placeholder's rectangle.

        The rule (C6, his "6. ok" and "yes to both", 2026-11-24): the
        placeholder carries only the flash, the click test's bands and the
        pending marks. Every other band and anchor comes with the page's
        sheet: a raster, a stretched raster or the failed sheet
        (bands_held). So the sheet is an input of the memo: every writer of
        `cache`, `stale` and `failed` drops that page's html (or all of
        it), and the next push builds the page with its sheet and its bands
        together (pinned: test_wiring, sheet_probe c6-5).
        """
        src = self.cache.get(i)
        if src is not None:
            return src, SHEET_RASTER
        src = self.stale.get(i)
        if src is not None:
            return src, SHEET_STRETCHED
        src = self.previous.get(i)
        if src is not None:
            return src, SHEET_PREVIOUS
        if i in self.failed:
            return self.failed_paper, SHEET_FAILED
        return self.placeholder, SHEET_PLACEHOLDER

    def page_paper(self, page):
        """(r, g, b): the paper `page`'s sheet shows, which its bands are
        picked by (bands_for). A raster's or a stretched raster's is that
        render's own, read from its pixels where it was drawn (_run,
        renderer.png_paper; deliver records it): under "readable" two pages
        of one document land on two sides, and the original's paper is the
        document's. The failed sheet's and the placeholder's are their own
        colours."""
        kind = self.sheet(page)[1]
        if kind in (SHEET_RASTER, SHEET_STRETCHED, SHEET_PREVIOUS):
            return self.papers.get(page, self.paper)
        if kind == SHEET_FAILED:
            return _failed_paper(self.paper)
        return self.paper

    def bands_for(self, page):
        """The palette of `page`'s bands: its sheet's paper's -- on the
        placeholder the tab's own, `self.bands`."""
        if self.sheet(page)[1] == SHEET_PLACEHOLDER:
            return self.bands
        return bands_on(self.page_paper(page))

    def bands_held(self, page):
        """True while `page` withholds its bands: on the placeholder, the
        page about to change under the pointer. Its hits, Find All's
        preview band, its annotations' and its links' anchors come one
        render later, with the picture they point into. The failed sheet
        keeps them (his "yes", 2026-11-24): no picture will ever come
        there. Read by page_bands and the self-check's line. The previous
        build's raster carries no band at all (bare)."""
        return self.sheet(page)[1] == SHEET_PLACEHOLDER

    def bare(self, page):
        """True while `page` shows the previous build's raster: it carries
        no band at all -- not the flash, the click test's bands or the
        pending marks the placeholder keeps, because over a picture they
        would point at what the new build no longer has there. Its edge and
        its header stay: they are the slot's, the new layout's."""
        return self.sheet(page)[1] == SHEET_PREVIOUS

    def kept_waits(self):
        """Why a previous-build raster is not being replaced now, or None
        while a read or its render is on its way (reads open, or a reload
        reading). Each says only what PdfPane observed, as WRITING's lines
        do (EOF 2): in `writing` the PDF on disk is not complete (no
        %%EOF at its end; the build's end reloads), paused it is changing
        (the poll's next tick decides). In `changed` and `gone` there is
        no such raster: _enter retires them. The menu's row and the
        self-check's line say it; an action's run says the state's own
        line (disk_allows)."""
        state = self.reading_state()
        if state == declined.WRITING:
            return "the PDF on disk is not complete"
        if state == "paused":
            return "the PDF on disk is changing"
        return None

    def redrawing(self, page):
        """Is `page` showing the previous build's raster, its new one on its
        way -- or not drawn at all, its block a spacer until the poll draws
        it (the drawn window, CM-10)? Then nothing acts on a point of it --
        a press, a menu entry (pdfpane's layout_point) -- since every
        answer would be the new build's at a point the reader sees the old
        one at, or a page's he cannot see."""
        return self.layout is not None \
            and (self.bare(page) or not self.drawn(page))

    def sheet_note(self, page):
        """The self-check's word on `page`'s sheet, after its anchor count:
        nothing on a raster or a stretched raster (both carry their
        anchors), "(failed)" on the failed sheet, and on a page still on
        its way whether its links and notes are still to come."""
        kind = self.sheet(page)[1]
        if kind == SHEET_FAILED:
            return "  (failed)"
        if kind == SHEET_PREVIOUS:
            waits = self.kept_waits()
            return "  (the previous build's -- %s)" % (
                "waiting: " + waits if waits else "being redrawn")
        if not self.bands_held(page):
            return ""
        if self.links_by_page.get(page) or any(
                self.text_of(annot).strip()
                for annot in self.annots_by_page.get(page) or ()):
            return "  (no raster yet -- links and notes come with it)"
        return "  (no raster yet)"

    def title(self, i):
        """The header of page i -- the gap above it, its title, "page 3 of
        338 · 2.1 Methods", at the gap's bottom -- as the html that heads
        the page's body (html()), memoised beside it.

        Inline pages (2026-11-20): exactly the gap px tall whatever the
        editor's font (overlay.header), so it is every page's chrome, which
        _adopt_geometry reads off a drawn run of pages (the drawn window).
        apply_phantoms settles the inputs this reads
        before it builds a body; asked before the first push (a probe's
        html()), there are none yet, and the body carries no header -- the
        first push's input check drops that memo.
        """
        if self._title_inputs is None:
            return None
        cached = self._titles.get(i)
        if cached is not None:
            return cached
        n, _page_px, pad, scale, (gap, size) = self._title_inputs
        if not size:
            built = overlay.header(gap, 0)
        else:
            section = self.section_at(i)
            text, whole = overlay.title_text(
                i, n, section[1].strip() if section else "",
                overlay.title_columns(self.layout.page_size(i)[0], scale,
                                      size))
            built = overlay.header(gap, size, text, pad, whole)
        self._titles[i] = built
        return built

    def centre_pad(self, page_width_px):
        """The html pad that centres a page in fit_box's box -- the paper,
        INLINE_LEFT further right (paper_left), centred -- or 0 for a page
        the box cannot hold.

        text-align:center is a measured no-op here -- the phantom
        shrink-wraps to its content -- so the page is moved with the same
        padding-left that positions a highlight band. The box already
        holds the host line's reserve, and target_width the sides, so the
        rest is split evenly (a margin passed again here was once spent
        twice: the halves 12 px apart).
        """
        if not settings().get("centre_pages", True):
            return 0
        if not self.view.is_valid():
            return 0
        vw = self.view.viewport_extent()[0]
        left, right, _side = fit_box(vw, self.view.em_width(),
                                     _int_setting("horizontal_margin", 28))
        room = (right - left) - float(page_width_px)
        if room <= 0:
            # A page the box cannot hold but the viewport can (a fit page or
            # height, an absolute zoom): centred in the full viewport, not
            # left at x 4 (the review's F4).
            room, left = vw - float(page_width_px), 0
            if room <= 0:
                return 0
        return max(0, int(left + room / 2.0 - INLINE_LEFT))

    def paper_left(self):
        """Where the paper starts across the layout: the html pad, plus
        the INLINE_LEFT an inline phantom draws its content at. The one
        route from the pad to an x (a press's point, a fit, an h anchor,
        the across clamp, the title detector)."""
        return self._pad + INLINE_LEFT

    def apply_phantoms(self, extra=(), reflow=False):
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        # Never the one-point state (inline pages, R2-8): over a buffer that
        # is not one line per page every phantom would sit at one point,
        # side by side on one line -- a 9-12 s layout on big20k, and a
        # re-added page moved to the row's end (rig D3, D4). Nobody makes
        # that state today (RI-7); this keeps it out by construction, and
        # the repair's own push lays the pages once the buffer is ours.
        if not self.buffer_is_ours():
            return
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
        n = self.n_pages()
        # Everything a header is made of: the page count, the paper's
        # width, the pad, the per-character estimate, the gap and the
        # title's size as drawn (current_header, his two settings), and the
        # outline -- never the line's height: the header's px are pinned.
        # Compared here, where the pad has just been settled, and the title
        # memo dropped whole when any of it moved, rather than by each
        # writer remembering to -- the outline arrives long after the pages,
        # and _deliver_outline dropped no memo, which was right only while
        # nothing drawn came from the outline. The outline is compared by
        # identity: it is replaced, never edited. The page bodies carry the
        # titles, so _html goes in the same statement: one clear site.
        paper = self.layout.page_size(0)[0] if n else 0
        # A tightened estimate belongs to the paper and the header it was
        # tightened against, and it only ever tightens: kept across a zoom,
        # one reading taken mid-zoom cut every title for the rest of the
        # session. Reset here, one bad reading costs one zoom level at most
        # (and one header change, attack-inline A7).
        header = current_header()
        if self._title_inputs is not None \
                and (paper, header) != (self._title_inputs[1],
                                        self._title_inputs[4]):
            self._title_scale = 1.0
        inputs = (n, paper, pad, self._title_scale, header)
        if inputs != self._title_inputs \
                or self._title_outline is None \
                or self.outline is not self._title_outline[0] \
                or self.outline_gaps is not self._title_outline[1]:
            self._titles.clear(), self._html.clear()
            self._title_inputs = inputs
            # The outline and its gaps, held: a section moves with either.
            self._title_outline = (self.outline, self.outline_gaps)
        # PhantomSet.update() diffs on (region, content, layout, on_navigate)
        # and only calls add_phantom for a tuple it has not seen, so a
        # delivery that changes one page really does redraw one page.
        # Measured against Sublime's own algorithm (Lib/python33/sublime.py,
        # ST 4200, copied into phantom_probe.py) over a 338-page document:
        # one page whose html actually changed costs exactly 1 add_phantom
        # and 1 erase_phantom_by_id, and a page whose memo was merely dropped
        # and rebuilt identical costs neither. The diff was not the problem;
        # the query that feeds it was, at big page counts (the trusted path
        # below, 2026-11-23).
        #
        # What is left is the O(pages) that is paid whatever the diff then
        # decides: one text_point() per page to build the list, and one
        # query_phantoms() carrying every id, three to five times a second
        # while scrolling. On the Python side alone that is 0.47 ms per call
        # at 338 pages and 1.64 ms at 1000; the API crossings are on top and
        # cannot be measured from the harness, which is the reason to cut
        # them rather than to argue about them. From 2026-09-13 to the fold
        # (2026-11-20) a title phantom beside every page doubled the list (a
        # push that redrew one page measured 0.9 ms at 338 pages, 2.6 at
        # 782 and 3.3 at 1000); the title is now the first row of the
        # page's own phantom, and the list is one per page again. Since the
        # drawn window (2026-12-02) it is one per SLOT: a drawn page, or a
        # spacer for a block of pages, a few hundred whatever the length.
        #
        # Two cuts here, both of which change nothing about what is drawn
        # (the third, the trusted path, follows the html list):
        #
        #  * the text points are cached. They move when the buffer is
        #    rewritten, and view.size() is the one cheap question that
        #    notices -- including the external reload rebuild_buffer() exists
        #    for, which no flag of ours would have seen. And they move when
        #    the host line is spliced, which _splice() shifts in place,
        #    keeping the size in step, so the find panel's keystrokes cost
        #    no text_point() and no push.
        #  * a push whose content list is the same objects as the one already
        #    up is skipped. html() is memoised, so unchanged pages come back
        #    identical; PhantomSet would reach the same verdict after paying
        #    for it. Identity, not equality: comparing 338 phantoms of 200 KB
        #    each costs more than the push it would save. A title that
        #    changed alone -- the outline arriving -- is a new body: the
        #    input check above dropped _html with the titles.
        if not self._points_fresh():
            self._points = [self.view.text_point(i, 0) for i in range(n)]
            self._points_size = self.view.size()
            self._points_generation = self._shared.generation
            self._pushed = None     # the regions moved; nothing is reusable
        # One phantom per SLOT (the drawn window): a drawn page's body -- its
        # header, then the page -- INLINE at its line's start (inline pages,
        # 2026-11-20: the line grows to exactly its content, so the gap is
        # the header alone, rig I1, I2), or one spacer for a whole block at
        # its first line's start. The html is built only for the drawn
        # pages and one memo per spacer: O(|D| x B + n / B), never O(n).
        slots, htmls, spacer_px, forced = self._window_slots(extra, reflow)
        if self._pushed is not None and self._slots == slots \
                and len(self._pushed) == len(htmls) \
                and all(a is b for a, b in zip(self._pushed, htmls)):
            self._publish(slots, spacer_px, forced, pushed=False)
            return
        points = [self._slot_point(slot) for slot in slots]
        # A push in flight: the generation moves before the first add as
        # well as at the end (_publish), so the poll's readings taken while
        # the rows hold old and new phantoms at once are torn on either
        # side of it (the re-review's R2-1).
        self._push_gen += 1
        self._window = (self._push_gen,) + self._window[1:]
        # The trusted path. PhantomSet.update asks the view where EVERY
        # phantom is, and Sublime finds each id by a walk over all the
        # buffer's phantoms from the front: one query of every id is O(m^2),
        # 0.18-0.24 s of each delivery at 20,000 phantoms (rig 2026-11-23,
        # 60-70 % of the push). `_pushed` already answers it (I1 and I2 at
        # `_pushed` in __init__): the phantoms up are the record's, slot for
        # slot, at the cached points. So only the slots whose html changed,
        # or that came or went, are redrawn -- by identity, then by
        # equality, so a memo rebuilt identical draws nothing, as
        # PhantomSet's diff did -- each added, then the old ones erased by
        # id, PhantomSet's order. One query of one id is kept, the last
        # slot's (_last_slot_holds): a drop or a collapse that changed no
        # text takes the full path below, which repairs it as master did.
        # When NO slot is kept (a zoom, a refit, an edge or a title size)
        # the key is erased once and every slot added (the bulk): an erase
        # by id costs its position too, 20,000 of them 1.3 s.
        record = self.page_record()
        if (record is not None and self._pushed is not None and record
                and self._slots is not None
                and len(self._pushed) == len(self._slots) == len(record)
                and self._last_slot_holds(record)):
            old = {}
            for slot, phantom, html in zip(self._slots, record,
                                           self._pushed):
                old[slot] = (phantom, html)
            kept = {}
            for slot, html in zip(slots, htmls):
                up = old.get(slot)
                if up is not None and (up[1] is html or up[1] == html):
                    kept[slot] = up[0]
            gone = [up[0] for slot, up in old.items()
                    if kept.get(slot) is not up[0]]
            # No live view of the buffer (an orphan's): slot by slot.
            bulk = not kept and bool(gone) \
                and self._erase_through_the_buffer()
            try:
                by_slot = dict(kept)
                for slot, html, pt in zip(slots, htmls, points):
                    if slot in kept:
                        continue
                    phantom = sublime.Phantom(sublime.Region(pt, pt), html,
                                              sublime.LAYOUT_INLINE,
                                              self._navigate)
                    phantom.id = self.view.add_phantom(
                        self.ps.key, phantom.region, phantom.content,
                        phantom.layout, phantom.on_navigate)
                    # Into the record as soon as its id exists (I2's rule).
                    record.append(phantom)
                    by_slot[slot] = phantom
                if not bulk:
                    for phantom in gone:
                        if phantom.id is not None:
                            self.view.erase_phantom_by_id(phantom.id)
                # Slot order again, the old ones out: edited in place.
                record[:] = [by_slot[slot] for slot in slots]
            except Exception:
                # The record holds every phantom up; the next push takes
                # the full path (I2).
                self._pushed = None
                raise
            self._pushed, self._slots = htmls, slots
            self._publish(slots, spacer_px, forced)
            return
        phantoms = []
        for html, pt in zip(htmls, points):
            # on_navigate is passed on every rebuild. A bound method compares
            # and hashes equal to itself, so PhantomSet's diff still sees an
            # unchanged phantom and does not redraw a slot that has not
            # changed.
            phantoms.append(sublime.Phantom(sublime.Region(pt, pt), html,
                                            sublime.LAYOUT_INLINE,
                                            self._navigate))
        self.ps.update(phantoms)
        self._pushed, self._slots = htmls, slots
        self._publish(slots, spacer_px, forced)

    def _publish(self, slots, spacer_px, forced, pushed=True):
        """The end of a push: the spacers' heights as up, and the window's
        snapshot for the poll -- the push generation (a new one when
        anything was `pushed`; the push's start moved it too), the blocks
        drawn, the blocks drawn whatever the places -- as one tuple, so the
        async thread never reads half of one push and half of the next."""
        self._spacer_px = spacer_px
        drawn = frozenset(slot[1] // DRAW_BLOCK for slot in slots
                          if slot[0] == "page")
        if pushed:
            self._push_gen += 1
        self._window = (self._push_gen, drawn, forced)

    def page_record(self):
        """The slots' phantoms as the PhantomSet holds them -- slot for
        slot after a push (I2 at `_pushed`) -- or None when this build's
        set has no list `phantoms` (it is not in the API docs): then every
        push takes the full path and close leaves the set alone. The one
        reader of `ps.phantoms` (the self-check reads it through here);
        edited in place, never re-bound, so a set without it raises
        nowhere."""
        record = getattr(self.ps, "phantoms", None)
        return record if type(record) is list else None

    def _slot_point(self, slot):
        """A slot's text point: its page's line start, or its block's first
        line's. The points are fresh (apply_phantoms)."""
        if slot[0] == "page":
            return self._points[slot[1]]
        return self._points[slot[1] * DRAW_BLOCK]

    def _last_slot_holds(self, record):
        """The trusted path's canary: is the last slot's phantom where
        `_points` says? One query of one id (0.05-0.2 ms at 20,000 phantoms,
        0.006-0.03 at 1,321). The LAST slot, because a collapse -- Sublime's
        read with every phantom up -- puts them all at point 0, the first
        slot's own point; a dropped id reads (-1, -1). Only exactly one
        region equal to the point holds: an empty or a short reply does
        not."""
        last = record[-1]
        if last.id is None:
            return False
        point = self._slot_point(self._slots[-1])   # the points are fresh
        regions = self.view.query_phantoms([last.id])
        return len(regions) == 1 \
            and (regions[0].a, regions[0].b) == (point, point)

    # -- the drawn window (DRAW_BLOCK) -------------------------------------

    def drawn(self, page):
        """Does `page` carry its own phantom at the last push? A page of a
        spacer block shows nothing of its own -- a press there acts on a
        page nobody can see (layout_point refuses it). UI thread."""
        return page // DRAW_BLOCK in self._window[1]

    def _bare_pitch_now(self):
        """The pitch of a bare line, as the rows were last read
        (_adopt_geometry), else the view's line_height() as a first
        guess."""
        if self._bare_pitch is not None:
            return self._bare_pitch
        try:
            return float(self.view.line_height())
        except Exception:
            return 0.0

    def _block_span(self, k, offsets, end_y):
        """(first page, end page, top, bottom) of block k in the Layout:
        its pages first..end-1, from its first line's offset to the next
        block's (the last block: the last page's line's end)."""
        n = len(offsets)
        first = k * DRAW_BLOCK
        end = min(n, first + DRAW_BLOCK)
        return first, end, offsets[first], \
            (offsets[end] if end < n else end_y)

    def _spacer_height(self, k, offsets, end_y, pitch, drift=0.0):
        """(H_k, the drift after the block): the block's span from rounded
        boundary to rounded boundary, less its bare lines, plus the
        true-up's residual -- a WHOLE px, since minihtml rounds a fraction
        up (rig F2, 2026-12-02: 1000.4 lays out 1001), and less `drift`,
        what the blocks above already lie off their rounded boundaries.
        Every boundary then sits within half a px of its rounded Layout
        offset, so no rounding accumulates: with whole chrome and pitch
        (F1: a bare line is exactly line_height()) the drift is 0."""
        first, end, top, bottom = self._block_span(k, offsets, end_y)
        start, stop = _round_px(top), _round_px(bottom)
        bare = (end - first - 1) * pitch
        residual = self._residual.get(k, 0.0)
        height = _round_px(stop - (start + drift) - bare + residual)
        # Laid out, it takes `height - residual` (the residual cancels
        # Sublime's own error, _read_residuals).
        return height, start + drift + height - residual + bare - stop

    def _place_ys(self, reflow=False):
        """[(Layout y, viewport height)] of every live place's READER: the
        held anchor while one is held (a reflow's restore is about to put it
        there), and the stored place while the view is no reading (an owed
        landing, a clone's unlaid rows), else reader_position() -- a pending
        restore's target included. A held anchor does not replace the
        reading: one left held by a restore that never came (a dropped
        reload, F8) would hold the window away from the screen. `reflow`:
        the push of a reflow whose anchors it has just kept (invalidate) --
        a place holding one is read by it alone, its pixels being the old
        geometry's (the review's V-5: a stray block drawn and retired).
        Both threads: reads only."""
        layout = self.layout
        ys = []
        for place in self.live_places():
            try:
                vh = max(1.0, float(place.viewport_extent()[1]))
                if place.anchor:
                    ys.append((float(layout.position_from_anchor(
                        *place.anchor)), vh))
                    if reflow:
                        continue
                # The reader read once, for both uses below (#4's R: one
                # reading where one does, the idle-lazy design 3.4).
                reader = place.reader_position()
                if place.last_anchor is not None and not place.reads():
                    y = layout.position_from_anchor(*place.last_anchor)
                else:
                    y = place.to_layout(reader[1])
                ys.append((float(y), vh))
                # And the view's own top, where Sublime's find or a restore
                # left it: never retire the block under a view's top line
                # (rig F4, 2026-12-02: Sublime keeps a view on the line at
                # its top, so a page line turned bare under it moves the
                # view with it -- a swap the other way keeps the pixel, F6).
                here = place.viewport_position()[1]
                if here != reader[1]:
                    ys.append((float(place.to_layout(here)), vh))
            except Exception:
                traceback.print_exc()
        return ys

    def _blocks_around(self, ys, above, below):
        """The blocks meeting [y - above * vh, y + below * vh] for each (y,
        vh) of `ys`."""
        layout = self.layout
        blocks = set()
        for y, vh in ys:
            first, last = layout.visible_range(y - above * vh,
                                               (above + below) * vh)
            if last >= first:
                blocks.update(range(first // DRAW_BLOCK,
                                    last // DRAW_BLOCK + 1))
        return blocks

    def _window_slots(self, extra=(), reflow=False):
        """The drawn set D and the slot list it makes, in slot order:
        (slots, htmls, {spacer block: H}, the blocks drawn whatever the
        places). D is the blocks near every place's reader (_place_ys),
        those drawn already and not past the hysteresis, the host line's
        block, `extra` (a mover's destination, draw_for), and every block
        whose spacer would be shorter than one bare line (an inline phantom
        shorter than its line costs no height, RW-12). The chrome and the
        pitch are read once, here."""
        n = self.n_pages()
        if not n:
            return [], [], {}, frozenset()
        layout = self.layout
        offsets = layout.offsets()
        end_y = layout.lines_end()
        pitch = self._bare_pitch_now()
        ys = self._place_ys(reflow)
        blocks = self._blocks_around(ys, DRAW_ABOVE_VH, DRAW_BELOW_VH)
        blocks |= self._window[1] & self._blocks_around(
            ys, DRAW_KEEP_VH, DRAW_KEEP_VH)
        blocks.update(extra)
        forced = set()
        host = self.host_page
        if host is not None and 0 <= host < n:
            forced.add(host // DRAW_BLOCK)
        slots, htmls, spacer_px = [], [], {}
        drift = 0.0
        for k in range((n + DRAW_BLOCK - 1) // DRAW_BLOCK):
            first = k * DRAW_BLOCK
            end = min(n, first + DRAW_BLOCK)
            height = None
            if k not in blocks and k not in forced:
                height, after = self._spacer_height(k, offsets, end_y, pitch,
                                                    drift)
                if height < pitch:
                    forced.add(k)
                    height = None
                else:
                    drift = after
            if height is None:
                # Drawn: its pages lie at their offsets, the drift with them.
                _first, _end, top, bottom = self._block_span(k, offsets,
                                                             end_y)
                drift += (bottom - top) - (_round_px(bottom) - _round_px(top))
                for i in range(first, end):
                    slots.append(("page", i))
                    htmls.append(self.html(i))
                continue
            slots.append(("spacer", k))
            htmls.append(self._spacer_body(k, height))
            spacer_px[k] = height
        return slots, htmls, spacer_px, frozenset(forced)

    def _spacer_body(self, k, height):
        """Block k's spacer html, `height` px, memoised per block: the
        empty spacer, or its placeholder sheets (SPACER_SHEETS)."""
        key = (height, self._sheets_key() if SPACER_SHEETS else None)
        memo = self._spacer_html.get(k)
        if memo is not None and memo[0] == key:
            return memo[1]
        if SPACER_SHEETS:
            built = self._block_sheets(k, height)
        else:
            built = overlay.spacer(height)
        self._spacer_html[k] = (key, built)
        return built

    def _sheets_key(self):
        """What a composite spacer's sheets are made of besides its height:
        the gap, the placeholder, the pad and the paper's width (the pages'
        sizes follow it)."""
        return (current_header()[0], self.placeholder, self._pad,
                self.layout.width)

    def _block_sheets(self, k, height):
        """Block k's composite spacer, `height` px: each page's gap -- the
        bare header, no title (a title per page cost 8x a page's layout and
        every page's Python, rig F3) -- and its placeholder sheet, at the
        page's size."""
        gap = current_header()[0]
        first = k * DRAW_BLOCK
        return overlay.spacer_sheets(
            height, overlay.header(gap, 0), gap, self.placeholder,
            self.layout.width, self.layout._page_heights()[
                first:first + DRAW_BLOCK], self._pad)

    def draw_for(self, layout_ys, place=None):
        """A mover's destination drawn BEFORE anything converts it or writes
        it (the drawn window): the blocks around each Layout y of
        `layout_ys` join D, and the push runs now, in this callback -- so a
        clone's conversion reads the destination's own rows, and the write
        lands on pages, not on a spacer. Nothing when they are drawn
        already. UI thread."""
        if self._closed or not self.layout or not self.n_pages():
            return
        try:
            if place is None:
                place = self.tab_place
            vh = max(1.0, float(place.viewport_extent()[1]))
        except Exception:
            vh = 1.0
        blocks = self._blocks_around([(float(y), vh) for y in layout_ys
                                      if y is not None],
                                     DRAW_ABOVE_VH, DRAW_BELOW_VH)
        if blocks <= self._window[1] and self._pushed is not None:
            return
        self.apply_phantoms(blocks)

    def window_wanted(self):
        """Does the drawn set need a push: a block near some place's reader
        not drawn, or a drawn one past the hysteresis of every place?
        Asked by sync_wanted on either thread: reads only, against the last
        push's snapshot."""
        if not self.layout or not self.n_pages() or self._pushed is None:
            return False
        _gen, drawn, forced = self._window
        ys = self._place_ys()
        near = self._blocks_around(ys, DRAW_ABOVE_VH, DRAW_BELOW_VH)
        host = self.host_page
        if host is not None:
            near.add(host // DRAW_BLOCK)
        if not near <= drawn:
            return True
        kept = self._blocks_around(ys, DRAW_KEEP_VH, DRAW_KEEP_VH)
        return bool(drawn - kept - forced)

    def _adopt_geometry(self, anchors):
        """The geometry read off the view's own rows, adopted, pushed and
        restored in ONE UI callback, in that order (the drawn window, RW-3,
        RW-5): posted by the poll at every new extent reading, with the
        anchors it read then (each with its count, F5: a move of ours since
        wins at the restore, N2). Everything is read again here, on the UI
        thread, where the rows and the record are one push's.

        Read (_read_rows): the chrome of a drawn run of pages -- the gap
        itself, never the whole extent over the pages (RW-1, RW-2) -- the
        pitch of a bare line in a spacer block (never line_height(): a
        PdfPane tab follows line_padding and the display's rounding there,
        RW-1, CM-7), and the tail after the last page's line. With no
        drawn run to read and no spacer up -- every line a page's -- the
        whole extent over the pages, as before the window (calibrate).

        The true-up (RW-1 (c)): while the whole extent still lies more than
        SETTLED_PX from the Layout's, each spacer's own span is read from
        its rows (two reads each) and its residual -- the px Sublime laid it
        out off its pushed height -- kept, so its next push corrects itself.
        No amplification: each block answers for its own rows only.

        Anything that moves a page's row (the chrome, the pitch, a
        residual) holds the anchors, pushes, and restores. And the font
        tick's window closes here once the Layout takes the extent."""
        self._adopt_posted = False
        if self._closed or not self.layout or not self.view.is_valid() \
                or not self.buffer_is_ours():
            return
        layout = self.layout
        extent = self.view.layout_extent()[1]
        # Nothing pushed (a rewrite whose push is still to come): no rows
        # of ours to read.
        pushed = self._pushed is not None
        chrome, tail, pitch = self._read_rows(extent) if pushed \
            else (None, None, None)
        if chrome is None and not (pushed and self._spacer_px):
            # No spacer up, so no bare line: the extent over the pages is
            # exact (calibrate's formula, the tail spread with it).
            whole = layout._chrome_of(extent)
            if whole is not None:
                chrome, tail = whole, 0.0
        residual = {}
        if pushed and not layout.settled(extent):
            residual = self._read_residuals(
                pitch if pitch is not None else self._bare_pitch_now())
        moved = (chrome is not None
                 and abs(chrome - layout.chrome) > PITCH_EPSILON) \
            or (pitch is not None
                and abs(pitch - self._bare_pitch_now()) > PITCH_EPSILON) \
            or bool(residual)
        if moved:
            for place, count, anchor in anchors:
                place.hold_anchor(anchor, count)
            layout.adopt(chrome, tail)
            if pitch is not None:
                self._bare_pitch = pitch
            self._residual.update(residual)
            self.apply_phantoms()
            self.restore_anchor()
        elif tail is not None:
            layout.adopt(None, tail)
        if self._regeometry_since is not None \
                and layout.settled(self.view.layout_extent()[1]):
            self._regeometry_since = None

    def _read_rows(self, extent):
        """(chrome, tail, pitch) read off the tab's rows now, each None
        where nothing here can be read. UI thread: the spacers and the
        drawn blocks are this push's.

        The chrome: a drawn run of pages whose next line exists, each page's
        row less its picture, the run's mean -- and only while every page
        of it agrees within CHROME_SPREAD (a block Sublime has not laid out
        answers rows of its line height). The pitch: the bare lines of a
        spacer of three pages or more, once its first row is that spacer's
        height. The tail: the extent less the last line's end."""
        layout = self.layout
        n = layout.n_pages()
        heights = layout._page_heights()
        drawn = sorted(self._window[1])
        chrome = None
        for k in drawn:
            first = k * DRAW_BLOCK
            stop = min(n - 1, first + DRAW_BLOCK)
            if stop <= first:
                continue
            tops = [_line_top(self.view, i) for i in range(first, stop + 1)]
            gaps = [tops[j + 1] - tops[j] - heights[first + j]
                    for j in range(stop - first)]
            if max(gaps) - min(gaps) > CHROME_SPREAD:
                continue
            mean = sum(gaps) / float(len(gaps))
            if 0.0 <= mean <= MAX_CHROME:
                chrome = mean
                break
        pitch = None
        for k, height in sorted(self._spacer_px.items()):
            first = k * DRAW_BLOCK
            end = min(n, first + DRAW_BLOCK)
            if end - first < 3:
                continue
            top = _line_top(self.view, first)
            second = _line_top(self.view, first + 1)
            third = _line_top(self.view, first + 2)
            last = _line_top(self.view, end - 1)
            if abs((second - top) - height) > max(SETTLED_PX,
                                                  RESIDUAL_SHARE * height):
                continue
            mean = (last - second) / float(end - first - 2)
            if mean > 0 and abs((third - second) - mean) <= CHROME_SPREAD:
                pitch = mean
                break
        tail = None
        last = n - 1
        if last >= 0:
            k = last // DRAW_BLOCK
            if k in self._window[1]:
                line = (chrome if chrome is not None else layout.chrome) \
                    + heights[last]
            elif k in self._spacer_px and last == k * DRAW_BLOCK:
                line = self._spacer_px[k]
            else:
                line = pitch
            if line is not None:
                # Whatever lies outside the lines' own span: the extra pixel
                # at the end (rig F2: the extent is the sum + 1) and the
                # line_padding_top the buffer's first line starts at (F1).
                after = float(extent) - (_line_top(self.view, last) + line
                                         - _line_top(self.view, 0))
                if -SETTLED_PX <= after <= MAX_TAIL:
                    tail = max(0.0, after)
        return chrome, tail, pitch

    def _read_residuals(self, pitch):
        """{spacer block: residual} where a spacer's rows lie off its
        pushed height by half a px or more from the residual it holds: the
        pushed height and its bare lines, less the span its rows take now.
        A reading past RESIDUAL_SHARE of the height is not this spacer's
        rounding (rows laid out otherwise), and is not taken."""
        n = self.n_pages()
        found = {}
        for k, height in self._spacer_px.items():
            first = k * DRAW_BLOCK
            end = min(n, first + DRAW_BLOCK)
            top = _line_top(self.view, first)
            if end < n:
                bottom = _line_top(self.view, end)
            elif end - first >= 2:
                bottom = _line_top(self.view, end - 1) + pitch
            else:
                continue
            # Pushed `height` (its residual in it), its line took `bottom -
            # top` less its bare lines: Sublime's error is the difference,
            # and the residual that cancels it is its negative -- the same
            # whatever residual this push held (a spacer laid out exactly
            # holds 0).
            residual = height + (end - first - 1) * pitch - (bottom - top)
            if abs(residual) > RESIDUAL_SHARE * max(height, 1.0):
                continue
            if abs(residual - self._residual.get(k, 0.0)) >= 0.5:
                found[k] = residual
        return found

    def _redraw_window(self):
        """The poll's push of the drawn set, on the UI thread: every place
        read again here (the poll's readings are up to a tick old during a
        drag), D computed and pushed (apply_phantoms)."""
        self._redraw_posted = False
        if self._closed or not self.layout or not self.view.is_valid():
            return
        self.apply_phantoms()

    def phantoms_up(self):
        """Has a set of our phantoms been pushed since the buffer was last
        written (apply_phantoms; write_buffer drops the record)?"""
        return self._pushed is not None

    def clones(self):
        """The other live views of this tab's buffer that carry no key: its
        clones (design 2.6). They show this Viewer's pages already, phantoms
        being the buffer's. Live by the windows (R17), never is_valid()."""
        return [other for other in buffer_views(self.view)
                if other.id() != self.view.id()
                and not other.settings().get("pdf_pane_path") and live(other)]

    # A clone keeps Split View's own settings (word_wrap auto, the gutter,
    # line numbers; NO-CLONE2 (x)), and NO-CLONE2 (a) measured its layout
    # taller further down (143 px over 338 pages) while each page's line
    # carried an inline title that could wrap there. Inline pages put each
    # page on its line, the header included, and a clone's row tops were
    # measured equal to the tab's offsets (rig RI-5, the line's TOP, at fonts
    # 11 and 16) -- but its rows are still its own view's (a clone he
    # re-wrapped, Split View's scroll_past_end). So a clone's position is
    # read by the clone's own row tops, never by this tab's Layout.

    def clone_range(self, clone):
        """(first, last) of the pages on screen in `clone`: its viewport's
        top and bottom read by its own rows (from_clone, spacer-aware: a
        y inside a block shown as a spacer maps into the block, not onto
        its first page -- the review's V-2), then visible_range's rule in
        the Layout."""
        n = self.layout.n_pages()
        if n == 0:
            return 0, -1
        top = clone.viewport_position()[1]
        bottom = top + max(0.0, clone.viewport_extent()[1])
        top = self.from_clone(clone, 0.0, top)[1]
        bottom = self.from_clone(clone, 0.0, bottom)[1]
        return self.layout.visible_range(top, max(0.0, bottom - top))

    def from_clone(self, clone, x, y):
        """A layout point of `clone`, in this tab's layout. The page is the
        clone's line whose row top is the last at or above `y`; the place in
        it is read from the next line, where the page's image ends in both
        views, so any rows the clone's line takes and the tab's does not drop
        out. Inline, each line is its page (header and image), and a
        clone's rows were measured at the tab's offsets (RI-5); the mapping
        still holds for a line laid out taller in the clone. The last page
        ends at each view's own extent. A press on a line taller than the
        tab's stays on that line, off the paper, never on the page above.

        Inside a block the clone's rows show as a spacer (the drawn window),
        y maps linearly between the block's first row and the next block's
        (or the extent), onto the block's span in the Layout. Decided by
        the rows alone (_spacer_rows): the poll calls this on the async
        thread, and never asks the push."""
        n = self.layout.n_pages()
        page = _line_at(clone, n, lambda line_top: line_top <= y)
        offsets = self.layout.offsets()
        rows = self._spacer_rows(clone, page // DRAW_BLOCK)
        if rows is not None:
            (top, bottom), (start, end) = rows
            return x, start + (y - top) * (end - start) / (bottom - top)
        if page + 1 < n:
            end_here = _line_top(clone, page + 1)
            end_tab = offsets[page + 1]
        else:
            end_here = clone.layout_extent()[1]
            end_tab = self.layout.total_height()
        return x, max(offsets[page], end_tab - (end_here - y))

    def to_clone(self, clone, y):
        """A layout y of this tab, in `clone`'s layout: from_clone's
        mapping turned round, by the same next-line anchor -- or, in a block
        the clone's rows show as a spacer, by the same linear map."""
        n = self.layout.n_pages()
        page = self.layout.visible_range(y, 0)[0]
        rows = self._spacer_rows(clone, page // DRAW_BLOCK)
        if rows is not None:
            (top, bottom), (start, end) = rows
            return top + (y - start) * (bottom - top) / (end - start)
        if page + 1 < n:
            end_here = _line_top(clone, page + 1)
            end_tab = self.layout.offsets()[page + 1]
        else:
            end_here = clone.layout_extent()[1]
            end_tab = self.layout.total_height()
        return end_here - (end_tab - y)

    def _spacer_rows(self, view, k):
        """((top, bottom) in `view`, (top, bottom) in the Layout) of block
        k when the view's rows show it as a spacer, else None. Read off the
        rows alone: a spacer's first row is the block's span less its bare
        lines, a drawn first row is its first page's span, and the line
        between the two decides (the bare lines at the view's own line
        height). A block of one page reads the same either way, and maps
        the same."""
        layout = self.layout
        n = layout.n_pages()
        first = k * DRAW_BLOCK
        end = min(n, first + DRAW_BLOCK)
        if end - first < 2:
            return None
        offsets = layout.offsets()
        start = offsets[first]
        stop = offsets[end] if end < n else layout.total_height()
        top = _line_top(view, first)
        row = _line_top(view, first + 1) - top
        drawn_row = layout.page_span(first)
        spacer_row = (stop - start) - (end - first - 1) * float(
            view.line_height())
        if spacer_row <= drawn_row or row <= (drawn_row + spacer_row) / 2.0:
            return None
        bottom = _line_top(view, end) if end < n \
            else view.layout_extent()[1]
        if bottom <= top or stop <= start:
            return None
        return (top, bottom), (start, stop)

    def regap(self, header, now):
        """His header changed (regap_all; inline pages S2). A Viewer with
        no Layout, or reading a reload, is left alone: its landing builds
        at the new header. A new GAP moves every page: each live place
        holds where its reader is, read now in the geometry still drawn,
        and the font tick's window opens (no readings, no refit) until
        the adoption (_adopt_geometry) takes the new geometry off the rows
        -- Sublime lays the view out again
        a moment later, keeping the pixel y -- and restores them. No
        chrome is preset: restoring before Sublime has laid out would land
        off (attack-inline A5). Only the title's size: the bodies change,
        no page moves, no window. apply_phantoms' input check drops the
        memos in either case."""
        if self._closed or not self.layout \
                or self.disk[0] == declined.RELOADING:
            return
        drawn = self._title_inputs[4] if self._title_inputs else None
        if drawn == header:
            return
        if drawn is not None and drawn[0] != header[0]:
            for place in self.live_places():
                place.hold_anchor(place.reader_anchor())
            self._regeometry_since = now
            # A new gap: every spacer afresh, no old residual (V-9).
            self._residual.clear()
        self.apply_phantoms()

    def _title_overflowed(self, layout_width):
        """Is the layout wider than the paper ends, past what an inline page
        adds after it itself -- em + 5 (rig RI-4: 11 / 13 / 17 at em 6.05 /
        8.25 / 11.55), read now (a shield edit changes it), and 2 px of
        tolerance (the measured +0.45 to +0.95)? Nothing else of ours draws
        beyond the paper -- the bands are clamped to it -- and a title does
        not wrap, it runs on (the fold's rig, RW).

        Never while a host line is laid (its text widens the layout by the
        host, rig RI-6: tightening for it cut the titles by steps, 1.61 ->
        2.0, per lay and clear), nor while no title is drawn."""
        if not self.layout or not self.n_pages() or self._host is not None:
            return False
        if not self._title_inputs or not self._title_inputs[4][1]:
            return False
        em = self.view.em_width()
        return layout_width > (self.paper_left() + self.layout.page_size(0)[0]
                               + em + 5 + 2)

    def _tighten_titles(self):
        """Cut the titles shorter, after one ran past its page.

        The budget they are cut to is an estimate -- 6.1 px per character,
        measured for Latin words on one machine's font -- and a title that
        runs over widens the layout, which past the viewport is a
        horizontal scrollbar under every page. So poll() compares the
        layout's width with the paper's, and this makes every character
        count for more. overlay.tightened_scale bounds it: a width the
        titles cannot explain stops it rather than cutting them to nothing,
        and says so in the debug log.

        UI thread, scheduled by poll(), which saw the layout too wide. The
        width is read again HERE and decided from, not taken from poll():
        a reading on the async thread can be one taken in the middle of a
        zoom -- two ctrl+wheel notches inside one tick -- and deciding from
        it tightened titles that fitted. A tab closed meanwhile is left
        alone: scheduled from the async thread, this can land after
        close(), which has taken the phantoms down, and putting them back
        would draw pages into a tab whose viewer has let it go.
        """
        if self._closed or not self.view.is_valid():
            return
        layout_width = self.view.layout_extent()[0]
        if not self._title_overflowed(layout_width):
            return
        page_px = self.layout.page_size(0)[0]
        # The title's width: the layout less where the paper starts and
        # the inline page's own extra after it (_title_overflowed).
        title_px = layout_width - self.paper_left() \
            - (self.view.em_width() + 5)
        scale = overlay.tightened_scale(self._title_scale, title_px, page_px)
        if scale is None:
            debug("layout is %d px wider than the paper, and the titles are "
                  "cut as short as they go" % (title_px - page_px))
            return
        debug("a page title ran %d px past its page; each character now "
              "counts %.2f times the measured width"
              % (title_px - page_px, scale))
        self._title_scale = scale
        self.apply_phantoms()

    # -- the scheduler -----------------------------------------------------

    def prefetch(self):
        """Pages to keep ready on each side of the visible range, as far
        as the budget holds them (K2, _next_batch).

        Scaled by the backend's measured cost per page: the 2-page window that
        costs ~80 ms on MuPDF costs nearly half a second on Poppler, and a
        user scrolling fast would spend all of it on pages already passed.
        """
        wanted = tick_setting("prefetch_pages", 2)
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
        if not self.layout or not self.tab_valid():
            return
        # Every view's own range, from its own viewport and its own rows
        # (G-a, N8; Place.read_visible): the last read only. A clone's place
        # is made here the first time the tab's poll reads it. Its menu and
        # the rest of its furniture are y_everywhere's (F-DRESS).
        for clone in self.clones():
            self.place(clone)
        ranges = [place.read_visible() for place in self.live_places()]
        # NOTHING a page's html contains depends on whether it is on screen
        # any more, so there is no memo to drop here. There was: the click
        # targets were built only for visible pages, and the memo made
        # before a scroll survived it, so every page scrolled ONTO kept a
        # target-free phantom -- half a page of dead lines, reported as the
        # feature being broken.
        #
        # The invariant that fixed it outlives the code that needed it, and
        # scroll_probe now guards it from the other side: **anything the
        # html depends on that changes must drop the pages it changed for.**
        # If a band is ever gated on the visible range again, that probe
        # fails and says so.
        prefetch = self.prefetch()
        window = sorted(set().union(*(self.layout.window(f, l, prefetch)
                                      for f, l in ranges)))

        # By the nearest range, the tab's or a clone's (attack v4, F3): a
        # page on screen in either view first, then below a viewport before
        # above it -- scrolling forward is the common case. The text index
        # picks its chunks by the same priority.
        order = sorted(window, key=lambda page: page_priority(page, ranges))
        cap = self.batch_cap()
        budget = budget_bytes()     # a settings read: never under the cond
        if ranges != self._ranges and self.index_state == "building":
            # The screen moved while the index builds: a chunk asked for
            # and not taken yet follows it at once, rather than after the
            # open's passes or a find's XML ahead of it (A4). Posted,
            # because this runs on both threads and the pick reads the
            # search; quiet, because it answers nothing he pressed.
            self._post(self.doc_gen, self._queue_index_chunk,
                       late_line=False)
        with self.cond:
            self.wanted = order
            self._ranges = ranges   # every view's on-screen pages
            self.cap = cap          # read here so the worker never touches
            self._wake = True       # the settings API
            self.budget = budget
            self.cond.notify()
            render_failed = set(self.failed)
        # The scan's order is the render's, every view's pages on screen
        # first: a far clone's pages are scanned as soon as it shows them.
        # Published after self.cond is let go (text_cond comes first). Only
        # where Image can show (pictures_possible: no scan where route() is
        # None, review 2's F3, row 5.12).
        if pictures_possible(self.backend):
            self._offer_scan(order, ranges, render_failed)
        # The drawn window follows Sublime's own moves -- the wheel, the
        # scrollbar, the minimap, Goto Anything -- through here, the poll's
        # every tick: a place whose window is not drawn, or a drawn block
        # past every place's hysteresis, posts ONE push (no timer of its
        # own: the poll's tick and a 0 ms post).
        if not self._redraw_posted and self.window_wanted():
            self._redraw_posted = True
            sublime.set_timeout(self._redraw_window, 0)

    def _offer_scan(self, order, ranges, render_failed):
        """The scan's queue from sync_wanted's order. The worker is woken
        for it on the UI thread's next turn, not now: a load and a reload
        call sync_wanted before they queue the links, the annotations, the
        outline and the index, and a scan job taken in between would be
        killed by the first of them -- a process started for nothing at
        every open and every recompile (C30)."""
        with self.text_cond:
            queue = self._scan
            queue.n_pages = self.n_pages()
            queue.order = list(order)
            queue.on_screen = frozenset(page for first, last in ranges
                                        for page in range(first, last + 1))
            queue.render_failed = frozenset(render_failed)
            waiting = queue.waiting(time.monotonic())
        if waiting:
            # Deferred, as a belt: no page is eligible before its index
            # chunk is delivered (rows 4.24 and test_scan_queue's), so an
            # immediate wake would find nothing at a load or a reload now.
            sublime.set_timeout(self._wake_scan, 0)

    def _wake_scan(self):
        with self.text_cond:
            if self._scan.waiting(time.monotonic()):
                self._text_wake = True
                self.text_cond.notify()

    def _on_screen(self):
        """Every page on screen in any view of the buffer, at the last
        sync_wanted."""
        return {page for first, last in self._ranges
                for page in range(first, last + 1)}

    def _ensure_worker(self):
        if self._closed:
            return
        if self.worker is None:
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()

    def _next_batch(self):
        """Called with self.cond held. The pages to render next, or [].

        A batch is delivered in one piece, so a page the reader is looking at
        does not appear until every page batched with it has been rendered.
        Pages on screen are therefore batched on their own, and the prefetch
        follows in the next call: measured at 4x zoom, the visible page went
        from 1147 ms to 461 ms that way, and the prefetch costs the same
        total either way.

        K2 (see `self.charged`): a window page is asked only if evict would
        keep it were it rendered now, so the budget bounds the prefetch and
        nothing is rendered only to be dropped.
        """
        # Nothing reads unless the state is `claimed` and not paused (0.2):
        # a plain attribute, no stat.
        if not self.reads_open:
            return []
        # Never a page past the document's end: `wanted` can be the last
        # sync_wanted's of an older, longer layout -- the poll writes it
        # through a reload's read, and _reloaded opens the reads before its
        # own sync_wanted. Asked of the new file, every such page came back
        # missing and was said as a failure of the document ("could not
        # render page 8" of 5, the D1b rig).
        n = self.n_pages()
        missing = [p for p in self.wanted
                   if p < n and p not in self.cache and p not in self.failed
                   and p not in self.inflight]
        if not missing:
            return []
        # K2. A page not resident, or in flight, is charged what it cost at
        # the last evict that saw it, or 1 byte if it has none: a
        # never-drawn page's cost is unknown, and an estimate could withhold
        # a page that fits. A resident page is charged its charge. The test
        # is evict's own, so what is asked is what will be kept; without it
        # a page the budget cannot hold was rendered, dropped and asked
        # again at every delivery for the tab's life (S1). `budget` is None
        # until the first sync_wanted.
        if self.budget is not None:
            charges = {p: self._charge(p) for p in self.cache}
            for p in set(missing) | self.inflight:
                charges[p] = self.charged.get(p, 1)
            dropped = set(dropped_for_budget(charges, self._ranges,
                                             self.budget))
            missing = [p for p in missing if p not in dropped]
            if not missing:
                return []
        on_screen = [p for p in missing
                     if any(first <= p <= last for first, last
                            in self._ranges)]
        if on_screen and len(on_screen) < len(missing):
            missing = on_screen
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
                # The version this batch reads (0.2): deliver keeps it only
                # if it is still the version and the file still the claim.
                version = self.version
            if not batch:
                continue

            data, error, reasons, papers = {}, None, {}, {}
            try:
                # This Viewer's readers (R-READ-END): close() ends them.
                with self.readers.reading():
                    if tint is not None:
                        rendered = self.backend.render_tinted(
                            self.path, [p + 1 for p in batch], width,
                            tint[0], tint[1], page_count=self.n_pages(),
                            password=self.password,
                            readable=READABLE in tint[2:])
                    else:
                        rendered = self.backend.render(
                            self.path, [p + 1 for p in batch], width,
                            invert=invert, page_count=self.n_pages(),
                            password=self.password)
                for page, png in rendered.items():
                    data[page - 1] = encode_png(png)
                    # The paper it landed on, read here on the worker:
                    # what its bands are picked by (page_paper).
                    papers[page - 1] = png_paper(png)
                # Why a page did not come back, where the tool said
                # (renderer.Rendered); a plain dict has nothing to add.
                reasons = dict(getattr(rendered, "reasons", None) or {})
            except Exception as e:
                error = str(e)
            # One stat after the read, here on the worker, never on the UI
            # thread (0.2): a LaTeX build rewrites the PDF in place, and a
            # batch that read mid-write renders pages from a document that
            # never existed.
            after = file_state(self.path)
            # Every one of these is bound as a default argument, gen/width/
            # invert included. They are locals of this loop, so a closure over
            # them would read whatever the *next* iteration had already
            # reassigned by the time the UI thread ran the callback -- which
            # is precisely the staleness check in deliver(), and it would pass
            # a render made at the old width or the old inversion as current.
            sublime.set_timeout(
                lambda g=gen, w=width, iv=invert, t=tint, b=batch, d=data,
                e=error, v=version, a=after, r=reasons, p=papers:
                self.deliver(g, w, iv, t, b, d, e, v, a, r, p), 0)
            # Re-check immediately: the batch is out of the picture as far as
            # _next_batch is concerned (it is in `inflight`), so the worker can
            # start the next one without waiting for the delivery to land.
            with self.cond:
                self._wake = True

    def deliver(self, gen, width, invert, tint, batch, data, error,
                version=None, after=None, reasons=None, papers=None):
        # Under the lock so that the worker, which reads these three
        # collections while deciding what to render next, never sees a batch
        # half-retired.
        dropped = None
        with self.cond:
            self.inflight.difference_update(batch)
            # tint is part of the identity of a raster, exactly as width and
            # invert are: a page rendered for the previous colour scheme is
            # as wrong as one rendered at the previous width.
            stale = (gen != self.generation or width != self.width
                     or invert != self.invert or tint != self.tint)
            # And a raster read from another file than the claim is stale
            # too, whatever its width says (0.2): after master's own gates,
            # the version it read must still be the version, and the file
            # after its read the claim. A claim_gen that moved (our save, a
            # reload) is only a re-ask: a render in flight at ctrl+s never
            # caches a raster without the mark just saved (vF5). A file
            # that moved under the same claim_gen pauses reads until poll's
            # tick decides: nothing of the new file is drawn beside the old.
            if not stale and version is not None and version[0]:
                if version != self.version:
                    stale, dropped = True, "claim_gen"
                elif after != version[1]:
                    stale, dropped = True, "moved"
            if not stale:
                # A page past the document's end is no page of it: neither
                # kept nor failed, and never said (the rule beside
                # _next_batch's). Only a page that exists can fail; a batch
                # of none of them says nothing at all, as a stale one.
                n = self.n_pages()
                past_end = [p for p in batch if p >= n]
                if past_end:
                    batch = [p for p in batch if p < n]
                    data = {p: url for p, url in data.items() if p < n}
                    stale = not batch
            # The flash held over the previous build's raster (bare) is
            # drawn with the new one, for its whole time (below).
            # A page that came back without a picture lands on the failed
            # sheet, which shows the flash too.
            flash_held = (not stale and self.flash is not None
                          and self.flash[0] in batch
                          and self.flash[0] in self.previous)
            if not stale:
                self.cache.update(data)
                for page in data:
                    self.charged.pop(page, None)
                    self._html.pop(page, None)
                    self.stale.pop(page, None)
                    self.previous.pop(page, None)
                    # The paper this raster landed on, or, unread, the one
                    # a render of its identity is taken to show: never the
                    # tab's paper now, which a stretched raster of an
                    # earlier appearance does not show (page_paper).
                    self.papers[page] = ((papers or {}).get(page)
                                         or assumed_paper(tint, invert))
                # Do not retry a page that failed: the same call would fail
                # the same way every 120 ms forever. An encrypted document or
                # a page mutool cannot draw lands here.
                lost = [p for p in batch if p not in data]
                self.failed.update(lost)
                # And drop their html with it. `failed` is read by sheet(),
                # which picks a different sheet for these and lets their
                # bands come with it (C6) -- so entering the set is a write
                # to what a page LOOKS like, and every writer of that has to
                # drop the memo. The loop above
                # does it for the pages that arrived; without this the ones
                # that did not would keep the placeholder they were built
                # with until something else cleared the whole memo.
                for page in lost:
                    self._html.pop(page, None)
                    self.stale.pop(page, None)
                    self.previous.pop(page, None)
        if dropped == "moved":
            self._pause()
        elif dropped == "claim_gen":
            # The page left `inflight` and is not cached: asked again.
            self._wake_workers()
        # A closed Viewer writes nothing (C4): its generation alone does not
        # say so, see close().
        if stale or self._closed or not self.view.is_valid():
            return

        if error:
            self.say("pdfpane_err", "PdfPane: could not draw page(s) %s%s" % (
                ", ".join(str(p + 1) for p in batch),
                declined.reason(error)))
            print("PdfPane: render failed for pages %s: %s"
                  % ([p + 1 for p in batch], error))
        elif len(data) < len(batch):
            # The backend returned fewer pages than were asked for and no
            # error: run_bytes turns a timeout or an OSError into an empty
            # result, so this is what a vanished file, a dead tool or a
            # hung render looks like from here. Blank pages and a status bar
            # still reading "Page 1 / 20  100%" is not an acceptable way to
            # say it.
            missing = sorted(p + 1 for p in batch if p not in data)
            if not os.path.exists(self.path):
                message = ("PdfPane: %s is no longer on disk"
                           % os.path.basename(self.path))
                console = message
            else:
                # The status bar says THAT; the console also says WHY, which
                # is what tells "too many separations" from a timeout from a
                # crashed tool -- identical in the status bar. Keys are
                # 1-based, as the backend's were.
                message = _could_not_render(missing)
                console = _could_not_render(missing, reasons)
            self.say("pdfpane_err", message)
            print(console)
        else:
            self.unsay("pdfpane_err")

        if flash_held:
            # Re-armed: the flash's FLASH_MS starts when it can be seen.
            self._arm_flash()
        self.evict()
        self.apply_phantoms()
        self.update_status()
        self.sync_wanted()              # the viewport may have moved meanwhile
        # On the UI thread, which is the only place the session may be read.
        self.sync_text()

    def evict(self):
        budget = budget_bytes()
        ranges = list(self._ranges)
        # Snapshot under the lock: the worker and _drop_rasters both mutate
        # self.cache, and a clear() landing mid-iteration would raise
        # "dictionary changed size during iteration" straight out of a
        # set_timeout callback, losing the delivery -- with the pages already
        # retired from `inflight`, so they would simply never appear.
        #
        # Two passes, because a page's charge is exact only once its memo
        # is built (the html carries its bands and its header), and
        # building the memo of a page about to be dropped copies its URL
        # for nothing (10-20 ms a scan page). The first pass charges a page
        # without a memo its lower bound (_charge); a lower bound can only
        # drop fewer pages, so what it drops goes anyway. The memo of every
        # page it keeps is built -- memoised: the push right after reuses
        # it -- and the second pass decides on exact charges.
        with self.cond:
            resident = self._resident()
        surely_dropped = set(dropped_for_budget(resident, ranges, budget))
        for page in resident:
            if page not in surely_dropped:
                self.html(page)
        with self.cond:
            # What is RETAINED, not what was received, in bytes. A page
            # costs its data: URL twice over -- once in self.cache and once
            # inside the memoised phantom html that quotes it -- so
            # `len(url)` alone understated the real figure by half. And
            # CPython stores the html at two bytes a character whenever its
            # header or a tooltip holds one above U+00FF, which `len` cannot
            # see: sys.getsizeof (_charge) counts what each string holds.
            # The budget is a promise about memory, and it was measuring a
            # different quantity than the one that grows.
            resident = self._resident()
        dropped = dropped_for_budget(resident, ranges, budget)
        with self.cond:
            # Every charge, the dropped pages' too: that is what K2 reads
            # to leave a page the budget cannot hold unrendered.
            self.charged.update(resident)
            self._drop_held_flash(set(dropped) & set(self.previous))
            for page in dropped:
                self.cache.pop(page, None)
                self.previous.pop(page, None)
                self._html.pop(page, None)
            # A stretched raster is only worth its memory while its page is
            # in a view. Scrolled away, the page comes back re-rendered. So
            # is the previous build's.
            for page in [p for p in self.stale
                         if not any(first - 1 <= p <= last + 1
                                    for first, last in ranges)]:
                self.stale.pop(page, None)
                self._html.pop(page, None)
            away = [p for p in self.previous
                    if not any(first - 1 <= p <= last + 1
                               for first, last in ranges)]
            self._drop_held_flash(away)
            for page in away:
                self.previous.pop(page, None)
                self._html.pop(page, None)

    def _resident(self):
        """{page: bytes} of every raster the budget holds: the cache's, and
        the previous build's in its page's slot (a page holds one of the
        two: its delivery retires the previous one). Called with self.cond
        held."""
        resident = {page: self._charge(page) for page in self.cache}
        for page in self.previous:
            resident.setdefault(page, self._charge(page))
        return resident

    def _drop_saved_rasters(self, pages):
        """A save drew marks into these pages: their rasters, memos and
        charges go, so they are asked again. Under the cond, as every
        writer of the cache: the worker iterates it (K2)."""
        with self.cond:
            for page in pages:
                self.cache.pop(page, None)
                self.charged.pop(page, None)
                self._html.pop(page, None)

    def _charge(self, page):
        """The bytes resident `page` retains: its URL and its memo html.
        Without a memo (a delivery not yet evicted, a memo dropped since):
        what it cost at the last evict, never less than its URL twice --
        the html quotes the URL, so that is a lower bound. Called with
        self.cond held; `_html.get` is one atomic read of a dict the UI
        thread writes."""
        url = sys.getsizeof(self.cache.get(page) or self.previous[page])
        html = self._html.get(page)
        if html is not None:
            return url + sys.getsizeof(html)
        return max(2 * url, self.charged.get(page, 0))

    def _retire_previous(self):
        """The previous build's rasters go, each page's memo with them, so
        the next push shows the placeholder there. The caller pushes."""
        self._drop_held_flash(set(self.previous))
        with self.cond:
            for page in list(self.previous):
                self.previous.pop(page, None)
                self._html.pop(page, None)

    def _drop_held_flash(self, pages):
        """A flash held over a previous-build raster (clear_flash arms
        nothing there) goes when its page leaves the previous build by any
        way but a delivery: nothing would ever arm its time. Its timer, if
        one is still pending, then finds no flash. flash_gen is left: the
        timer armed at flash_at is the one."""
        if self.flash is not None and self.flash[0] in pages:
            self.flash = None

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
            self.stale.clear()
            self.previous.clear()
            self._html.clear()
            self.failed.clear()
            self.charged.clear()
            del self.wanted[:]

    # -- search ------------------------------------------------------------

    def _ensure_text_worker(self):
        # A closed viewer never gets a worker back. Without this the
        # is_alive() test below cannot tell "the thread died" from "close()
        # stopped it", so it cleared _text_stopped and started another one.
        if self._closed:
            return
        # is_alive() as well as None: a thread that died takes its queue with
        # it, and `is None` would never notice, leaving every later search
        # waiting forever with no status line.
        if self.text_worker is None or not self.text_worker.is_alive():
            died = self.text_worker is not None
            self._text_stopped = False
            self.text_worker = threading.Thread(target=self._run_text,
                                                daemon=True)
            self.text_worker.start()
            if died:
                # An index chunk it had taken died with it, and while
                # _index_taken says one is in flight nothing queues the
                # next: the index would build for good (A6).
                with self.text_cond:
                    self._index_taken = None
                    # And a scan job it had taken: while the queue says one
                    # runs, none is taken again for the doc_gen (review 2,
                    # F2). Its pages go back, unbooked.
                    self._scan.release(self._scan.running)
                    self._scan_runner = None
                self._queue_index_chunk()

    def _next_text_job(self):
        """Called with text_cond held. Interactive first, then the index.

        The order is the point. An interactive find-next must not queue
        behind a background chunk, and the index must not queue behind the
        prefetch of pages the reader can already see -- with one exception:
        while a delivery is owed, no index chunk is taken (row 4.31, below),
        so an active search's batch of visible pages (_xml_want) may go
        first, bounded by the pages on screen (copy-image review 4, F1).

        Nothing starts unless the state is `claimed` and not paused (0.2):
        the queues keep what they hold until reads resume. An XML job
        carries the queue it came from, so a drop puts it back there.
        """
        if not self.reads_open:
            return None
        if self._xml_solo:
            # One page, and ahead of everything: a walk is parked on the
            # batch these were split out of, and re-batching them here would
            # rebuild the request that just failed.
            pages = self._xml_solo[:1]
            del self._xml_solo[:1]
            self._xml_inflight.update(pages)
            return ("xml", pages, "solo")
        if self._xml_urgent:
            pages = self._xml_urgent[:XML_BATCH]
            del self._xml_urgent[:len(pages)]
            self._xml_inflight.update(pages)
            return ("xml", pages, "urgent")
        if self._links_want:
            self._links_want = False
            return ("links",)
        if self._annots_want:
            self._annots_want = False
            return ("annots", self._annots_gen)
        if self._outline_want:
            self._outline_want = False
            return ("outline", self._outline_gen)
        # Copy > Image's on-screen job: a chunk with a page on screen is
        # scanned as soon as it has eligible pages, ahead of further index
        # chunks -- in practice right after its own index chunk landed
        # (QC, design v4.1 10.1).
        job = self._take_scan(idle=False)
        if job is not None:
            return job
        # No index chunk while any delivery is owed either (design v4.1
        # 10.12, row 4.31): an index chunk's delivery queues the next chunk
        # and wakes the worker before its own count drops, and the chunk
        # taken then would beat the screen job the delivery made eligible.
        # _delivered's finally drops the count and wakes the worker.
        if self._index_want is not None and not self._deliveries_owed:
            lo, hi = self._index_want
            self._index_want = None
            self._index_taken = (lo, hi)
            return ("index", lo, hi)
        if self._xml_want:
            pages = self._xml_want[:XML_BATCH]
            del self._xml_want[:len(pages)]
            self._xml_inflight.update(pages)
            return ("xml", pages, "want")
        # Find All's pages, below the index: not while a chunk is wanted,
        # even one held back by a delivery owed, nor while any delivery is
        # owed -- an index chunk's queues the next chunk -- so a walk's
        # pages, the screen's chunk and then the list is the order
        # (find-all 6.2, F1).
        if self._xml_list and self._index_want is None \
                and not self._deliveries_owed:
            pages = self._xml_list[:XML_BATCH]
            del self._xml_list[:len(pages)]
            self._xml_inflight.update(pages)
            return ("xml", pages, "list")
        # The count (count/design.md): below every other text job, above
        # the idle scan; not while an index chunk is wanted or a delivery
        # owed (as the list's), and every job queued while it reads kills
        # its mutool (_preempt_count).
        if self._count_want and self._index_want is None \
                and not self._deliveries_owed:
            pages = self._count_want
            self._count_want = []
            self._count_inflight.update(pages)
            self._count_runner = R.KillableRunner()
            return ("count", pages, self._count_runner)
        # Last, and only when the index is not building: the idle scan,
        # work most readers never use (C30). Any text job queued while it
        # runs kills it (_preempt_scan).
        if self._index_busy:
            return None
        return self._take_scan(idle=True)

    def _scan_claimed(self):
        """The scan's one start condition (design v4.1 10.3): the
        declined-reload rule's state is `claimed` and reads are not paused
        -- its reads gate. So no scan job starts while the file is being
        written, while the tab reloads, in the declined state or when it is
        gone; the scan wakes at the edge back into `claimed`, where the rule
        wakes both workers. (_next_text_job asks the gate first too; this is
        the scan's own name for it.) Called with text_cond held."""
        return self.reads_open

    def _take_scan(self, idle):
        """Called with text_cond held: a scan job, or None. Never while a
        reload reads the document again, while a text job's delivery is
        owed (its delivery often queues the next job, which would kill this
        one: uV6), or while the file is not claimed (_scan_claimed)."""
        if (self._scan_reading or self._deliveries_owed
                or not self._scan_claimed()):
            return None
        job = self._scan.take(time.monotonic(), idle)
        if job is None:
            return None
        self._scan_runner = R.KillableRunner()
        return ("pictures", job, self._scan_runner)

    def _preempt_scan(self, any_kind=False):
        """Called with text_cond held where a text job is queued: the
        running scan job is killed, so no text job waits for it longer than
        a kill (C30) -- an idle one by any queued job, an on-screen one
        only with `any_kind`: by an interactive find, _drop_text and
        close() (design v4.1 10.1), and the edge out of reads-open
        (_reads_closed). Its pages go back (_book_scan);
        kill_all(0) waits for nothing, here on the thread that queued."""
        self._preempt_count()
        runner, job = self._scan_runner, self._scan.running
        if runner is None or job is None:
            return
        if any_kind or job.kind == pictures.IDLE:
            runner.cancel()
            runner.kill_all(wait=0)

    def _preempt_count(self):
        """Called with text_cond held where a text job is queued: the
        count's read in flight, if any, is killed -- every other job comes
        first -- and its pages are asked again (COUNT_CANCELLED)."""
        runner = self._count_runner
        if runner is not None:
            runner.cancel()
            runner.kill_all(wait=0)

    def _count_cost(self, page):
        probes = self.index_probes.get(page) or ()
        return COUNT_BYTES_PER_PAGE + COUNT_BYTES_PER_CHAR * sum(
            len(probe) for probe in probes)

    def _queue_count(self):
        """UI thread: ask the worker for the count's next read, when none is
        wanted or in flight, and never on a backend that cannot read text.
        Asked for at any time: the worker takes it only while reads are
        open (_next_text_job), and _reads_resumed asks again at the edge
        back into `claimed`."""
        session = self.search
        if session is None or not self.backend.supports_stext:
            self._count_paused = False
            return
        if not self._count_in_front():
            # Only the tab in front counts (his answer, 2026-11-30): a read
            # asked for and not taken yet is withdrawn; one in flight runs to
            # its end and is kept. Everything counted stays in the session;
            # poll asks again (_count_resume) and the count goes on from
            # the first page still to come. The tally that decides the pause
            # runs on the edge into it only, not at every delivery a paused
            # tab gets (the attack's F1).
            with self.text_cond:
                del self._count_want[:]
            if not self._count_paused and session.tally(
                    self.unreadable_pages,
                    self.index_state != "failed").counting:
                self._count_paused = True
            return
        self._count_paused = False
        with self.text_cond:
            if self._count_want or self._count_inflight:
                return
            busy = set(self._xml_urgent) | set(self._xml_want) \
                | set(self._xml_solo) | set(self._xml_list) \
                | self._xml_inflight
        split = [page for page in sorted(self._count_split)
                 if page not in session.counted
                 and page not in session.resolved
                 and page not in session.failed]
        if split:
            pages = split[:1]
        else:
            pages = session.count_batch(self._count_cost, COUNT_XML_BUDGET,
                                        COUNT_MAX_PAGES, busy)
        if not pages:
            return
        with self.text_cond:
            self._count_want = pages
            self._text_wake = True
            self.text_cond.notify()
        self._ensure_text_worker()

    def _count_in_front(self):
        """Is a view of this buffer -- the tab or a clone -- the front sheet
        of the active window? front_view's notion (the password prompt's
        too), at the buffer, as pdfpane._in_front: the status bar, where the
        find line is, shows that view's keys. The keyboard may be anywhere
        in that window (the find field, a panel, the console): the sheet in
        front still owns the bar."""
        front = front_view(sublime.active_window())
        return front is not None and viewer_of(front) is self

    def _count_resume(self):
        """UI thread, from poll: the count goes on if a view of this buffer
        is in front again, and a read not taken yet is withdrawn if none is
        (_queue_count). While paused and still away, only the front test
        runs: the tally that decided the pause is not made again each tick
        (the attacks' F1/F2: 6.9 ms a tick at 20,000 pages, per paused
        tab)."""
        self._count_resume_queued = False
        if self._closed:
            return
        if self._count_paused and not self._count_in_front():
            return
        self._queue_count()

    def _read_counts(self, pages, query, flags, runner):
        """The count's read, on the text worker: {page: matches} from the
        same XML and search_page as _read_hits, without rects or snippets.
        A kill by another job: COUNT_CANCELLED."""
        kwargs = {"runner": runner} if getattr(
            self.backend, "stext_killable", False) else {}
        try:
            raw = self.backend.stext(self.path, [p + 1 for p in pages], "xml",
                                     page_count=self.n_pages(),
                                     password=self.password, **kwargs)
        except R.PrintCancelled:
            return COUNT_CANCELLED
        if runner.cancelled:
            return COUNT_CANCELLED
        if not raw:
            raise R.RendererError("no structured text for pages %s"
                                  % [p + 1 for p in pages])
        try:
            parsed = pdftext.parse_xml(raw, stop=lambda: runner.cancelled)
        except pdftext.Stopped:
            return COUNT_CANCELLED
        numbers = pdftext.page_numbers(raw)
        if len(numbers) != len(parsed):
            raise R.RendererError(
                "structured text for %d page(s) carried %d page number(s)"
                % (len(parsed), len(numbers)))
        out = {}
        for number, page in zip(numbers, parsed):
            pdftext.courtesy()
            if runner.cancelled:
                return COUNT_CANCELLED
            out[number - 1] = len(pdftext.search_page(page, query,
                                                      number - 1, flags))
        return out

    def _deliver_counts(self, pages, payload, error):
        """UI thread: the count's answer for `pages`. Cancelled: nothing
        learned. A batch that failed: its pages one at a time; one page
        that failed: failed for the session, as the walk's read would make
        it (mark_failed). Then the line, while it is the cursor's, and the
        next read."""
        with self.text_cond:
            self._count_inflight.difference_update(pages)
        session = self.search
        if session is None:
            return
        if payload == COUNT_CANCELLED:
            pass
        elif error or payload is None:
            if len(pages) > 1:
                self._count_split.update(pages)
            else:
                for page in pages:
                    session.mark_failed(page)
                    self._count_split.discard(page)
        else:
            for page in pages:
                got = payload.get(page)
                if got is None:
                    session.mark_failed(page)
                else:
                    session.record_count(page, got)
                self._count_split.discard(page)
        self._resay_cursor_line()
        self._queue_count()

    def _resay_cursor_line(self):
        """The current-match line again, with the count as it is now --
        only while the key holds the line _set_cursor last wrote for this
        search (no event or progress line is overwritten)."""
        said = self._cursor_said
        if said is None or said[0] != self.find_status_gen \
                or self.search is None or self.search.cursor is None:
            return
        self._set_cursor(self.search.cursor, said[1])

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
                query, flags = self._text_query, self._text_flags
                # Snippets only while a list reads (find-all 7, F9), as
                # wide as its rows have room for: 0 for none.
                listing_now = self._listing and self._snippet_width
                version = self.version      # what this job reads (0.2)
            if not job:
                continue

            payload, error = None, None
            try:
                # This Viewer's readers (R-READ-END): close() ends them.
                with self.readers.reading():
                    if job[0] == "index":
                        payload = self._read_index(job[1], job[2])
                    elif job[0] == "links":
                        payload = self.backend.links(self.path,
                                                     password=self.password)
                    elif job[0] == "annots":
                        payload = self.backend.annotations(
                            self.path, password=self.password)
                    elif job[0] == "outline":
                        payload = self.backend.outline(
                            self.path, password=self.password)
                    elif job[0] == "pictures":
                        payload = self._read_pictures(job[1], job[2])
                    elif job[0] == "count":
                        payload = self._read_counts(job[1], query, flags,
                                                    job[2])
                    else:
                        payload = self._read_hits(job[1], query, flags,
                                                  listing_now)
            except Exception as e:
                error = str(e) or e.__class__.__name__
            after = file_state(self.path)   # one stat after the read (0.2)

            if job[0] == "count":
                with self.text_cond:
                    if self._count_runner is job[2]:
                        self._count_runner = None
            if job[0] == "pictures":
                # Booked here, under text_cond, before the next take: the
                # queue must know how this job ended before the worker
                # picks again, or the next index chunk would slip between a
                # chunk's screen job and its rest job (10.1). Only its
                # console lines go to the UI thread.
                with self.text_cond:
                    said = self._book_scan(job, payload, error, version,
                                           after)
                    self._text_wake = True
                if said:
                    sublime.set_timeout(
                        lambda g=doc_gen, s=said: self._say_scan(g, s), 0)
                continue
            with self.text_cond:
                self._deliveries_owed += 1
            sublime.set_timeout(
                lambda g=doc_gen, s=search_gen, j=job, p=payload, e=error,
                v=version, a=after:
                    self._delivered(g, s, j, p, e, v, a), 0)
            with self.text_cond:
                self._text_wake = True

    def _delivered(self, doc_gen, search_gen, job, payload, error,
                   version=None, after=None):
        """deliver_text, and then the scan may run: a text job's delivery
        often queues the next one (a chunk the next chunk, a failed batch
        its pages one by one), and a scan job taken before it lands would be
        killed by it -- the gap before a delivery is not idle (C30). A scan
        job has no delivery: it is booked on the worker (_book_scan)."""
        try:
            self.deliver_text(doc_gen, search_gen, job, payload, error,
                              version, after)
        finally:
            with self.text_cond:
                self._deliveries_owed -= 1
                self._text_wake = True
                self.text_cond.notify()

    def _read_pictures(self, job, runner):
        """One scan job, on the text worker: what the backend answered --
        {page: state} or pictures.Stopped -- or the exception it raised, the
        document's own stop. A reader of the declined-reload rule (design
        v4.1 10.3): _run_text takes the version at its start and the file's
        state after it, and _book_scan keeps nothing unless both are still
        the claim."""
        try:
            return self.backend.pictures(
                self.path, [page + 1 for page in job.pages],
                page_count=self.n_pages(), password=self.password,
                runner=runner)
        except Exception as e:
            return e

    def _read_index(self, lo, hi):
        """One chunk of the cheap index. Parsed here, off the UI thread."""
        raw = self.backend.stext(self.path, list(range(lo + 1, hi + 2)),
                                 "json", page_count=self.n_pages(),
                                 password=self.password)
        if not raw:
            raise R.RendererError("no structured text for pages %d-%d"
                                % (lo + 1, hi + 1))
        return pdftext.parse_json(raw)

    def _read_hits(self, pages, query, flags=pdftext.PLAIN, snippets=0):
        """Exact hits and rects for `pages`, in stext units, and with
        `snippets`, a width, each hit's row of text for Find All
        (pdftext.snippet):
        {page: (width_pt, hits, rects, snippets or None)}.

        Matching and rect building happen here rather than on delivery: a
        page of dense text is thousands of character quads, and the UI thread
        already loses 7 ms per tick to rebuilding phantoms. The snippet needs
        the parsed page too, which only this thread ever holds.
        """
        raw = self.backend.stext(self.path, [p + 1 for p in pages], "xml",
                                 page_count=self.n_pages(),
                                 password=self.password)
        if not raw:
            raise R.RendererError("no structured text for pages %s"
                                % [p + 1 for p in pages])
        parsed = pdftext.parse_xml(raw)
        numbers = pdftext.page_numbers(raw)
        if len(numbers) != len(parsed):
            # zip() would silently pair the shorter list and put every page's
            # text on the wrong page. An unreadable batch is honest; a
            # shifted one is a search that answers confidently and wrongly.
            raise R.RendererError(
                "structured text for %d page(s) carried %d page number(s)"
                % (len(parsed), len(numbers)))
        out = {}
        for number, page in zip(numbers, parsed):
            pdftext.courtesy()          # the UI first (pdftext.courtesy)
            index = number - 1
            hits = pdftext.search_page(page, query, index, flags)
            rects = []
            for hit in hits:
                pdftext.courtesy()
                rects.append(pdftext.hit_rects(page, hit))
            out[index] = (page.width, hits, rects,
                          [pdftext.snippet(page, hit, snippets)
                           for hit in hits]
                          if snippets else None)
        return out

    def deliver_text(self, doc_gen, search_gen, job, payload, error,
                     version=None, after=None):
        """UI thread. Everything that touches the session happens here.

        Master's own gates first -- doc_gen, then for each kind its own
        (`_annots_gen`, `search_gen`) -- and then the declined-reload rule's
        (0.2, _text_kept): the version it read, and the file after it."""
        # A closed Viewer writes nothing (C4): doc_gen alone does not say
        # so, see close().
        if doc_gen != self.doc_gen or self._closed \
                or not self.view.is_valid():
            # Whatever was in flight describes a document that is gone. The
            # link pass has to be re-armed or start_links() would decline
            # forever, having already moved off "absent".
            if job[0] == "links":
                self.links_state = "absent"
            elif job[0] == "annots":
                self.annots_state = "absent"
            elif job[0] == "outline" and self.outline_state == "reading":
                # Only a read still waited for: a "ready" outline the
                # landing installed meanwhile stays (A8).
                self.outline_state = "absent"
            return

        # Links carry no query, so the search stamp must not gate them.
        # Gating them meant that starting *or clearing* a search during the
        # pass -- measured at 425 ms for a 338-page document on /mnt/c --
        # threw the links away, left links_state at "reading" so nothing
        # retried, and silently cost the tab every hotspot until a reload.
        if job[0] == "links":
            if self._text_kept(job, version, after):
                self._deliver_links(payload, error)
            return

        # Same reasoning: an annotation belongs to the document, not to a
        # query, so the search stamp must not gate it either. But a read
        # asked for before a later one -- the open's, still in flight when
        # a flush asked again -- describes the file before that flush: it
        # is dropped, and the later read's delivery is the one validated
        # (M3), or it would hide what the flush just booked.
        if job[0] == "annots":
            if job[1] == self._annots_gen \
                    and self._text_kept(job, version, after):
                self._deliver_annots(payload, error, job[1])
            return

        # And an outline belongs to the document too. A read taken before
        # the landing installed the read's own outline is dropped (A8).
        if job[0] == "outline":
            if job[1] == self._outline_gen \
                    and self._text_kept(job, version, after):
                self._deliver_outline(payload, error)
            return

        # Neither does an index chunk: it describes the DOCUMENT, which is
        # what index_probes says in its own comment. Gating it meant that
        # pressing escape while the index was building dropped the chunk in
        # flight, left index_state at "building" so nothing queued the next
        # one, and stalled the index for the life of the tab -- taking
        # inverse search with it, which then answered "reading the text --
        # try again in a moment" forever.
        if job[0] == "index":
            if self._text_kept(job, version, after):
                self._deliver_index(job[1], job[2], payload, error)
            return

        # A query the user has moved on from must not record its hits into
        # the session that replaced it: doc_gen does not change when a new
        # search starts, so it cannot catch this on its own.
        if search_gen != self.search_gen:
            if job[0] == "xml":
                with self.text_cond:
                    self._xml_inflight.difference_update(job[1])
            elif job[0] == "count":
                with self.text_cond:
                    self._count_inflight.difference_update(job[1])
            return

        if job[0] == "count":
            if self._text_kept(job, version, after):
                self._deliver_counts(job[1], payload, error)
            else:
                # Read under a version that is gone: asked again now when
                # reads are open (our own save), else at _reads_resumed.
                with self.text_cond:
                    self._count_inflight.difference_update(job[1])
                if self.reads_open:
                    self._queue_count()
            return

        if self._text_kept(job, version, after):
            self._deliver_hits(job[1], payload, error,
                               urgent=len(job) > 2 and job[2] == "urgent")

    def _text_kept(self, job, version, after):
        """Keep a text job's result: the version it read is still the
        version, and the file after its read the claim (0.2). Otherwise the
        result is thrown away and the job asked again:

          * `claim_gen` moved (our own save) and the state is `claimed`:
            at once, here (v9 0.2, V2) -- links and outline set absent and
            started, the index chunk queued again, XML pages back on the
            queue they came from, each through what wakes the worker;
          * anywhere else -- a file that moved under the same claim_gen,
            which pauses reads, or a drop outside `claimed` -- the kinds go
            into `rearm`, and the chunk and the pages back on their queues
            without a wake: the edge into `claimed` starts and wakes them.
        """
        if version is None or not version[0] or (
                version == self.version and after == version[1]):
            return True
        moved = version == self.version
        if moved:
            self._pause()
        again = not moved and self.disk[0] == declined.CLAIMED \
            and not self.paused
        kind = job[0]
        if kind in ("links", "annots", "outline"):
            setattr(self, kind + "_state", "absent")
            if again:
                {"links": self.start_links, "annots": self.start_annots,
                 "outline": self.start_outline}[kind]()
            else:
                self.rearm.add(kind)
        elif kind == "index":
            with self.text_cond:
                self._index_taken = None
                if not again and self._index_want is None:
                    self._index_want = (job[1], job[2])
            if again:
                self._queue_index_chunk()
        elif kind == "xml":
            origin = {"solo": self._xml_solo, "urgent": self._xml_urgent,
                      "want": self._xml_want, "list": self._xml_list}.get(
                          job[2] if len(job) > 2 else "want")
            with self.text_cond:
                self._xml_inflight.difference_update(job[1])
                for page in job[1]:
                    if page not in origin:
                        origin.append(page)
                if again:
                    self._text_wake = True
                    self.text_cond.notify()
        # A drop is an edge of reading: a list says its state now (0.3).
        self._lists_say()
        return False

    def _deliver_index(self, lo, hi, pages, error):
        with self.text_cond:
            self._index_taken = None
        if error or pages is None:
            # "failed", not "absent". Absent means "rebuild on the next
            # search", and a chunk that fails will fail the same way, so
            # that pair would queue a chunk, fail, re-queue and spin.
            self.index_state = "failed"
            self._index_error = error or "no data"
            self._index_failed_at = (lo, hi)
            print("PdfPane: could not index the text of %s: %s"
                  % (self.path, error or "no data"))
            # The index's own lines (this one and "came back short" below)
            # go on the search's key, but they describe the index, a
            # property of the document: true with or without a search,
            # also for the index built at open or after a reload.
            # Their remedy (triage 094 (a)): a reload re-indexes, every
            # document's (_reloaded's _begin_index), INDEX_AGAIN.
            self._set_search_status(declined.with_remedy(
                "PdfPane: could not index the text", error or "no data",
                INDEX_AGAIN))
            self._abandon_step()
            self._lists_say()
            return
        # parse_json has no page numbers in it, so a short chunk would shift
        # every later page's probes by one and quietly point the search at
        # the wrong pages. mutool is already known to abort a batch mid-way:
        # the raster path falls back to per-page rendering for exactly this.
        if len(pages) != hi - lo + 1:
            self.index_state = "failed"
            self._index_error = ("it came back short for pages %d-%d"
                                 % (lo + 1, hi + 1))
            self._index_failed_at = (lo, hi)
            self._set_search_status(
                "PdfPane: text index came back short for pages %d-%d -- %s"
                % (lo + 1, hi + 1, INDEX_AGAIN))
            self._abandon_step()
            self._lists_say()
            return
        # Retained on the viewer, so a later query -- or a search started
        # after this one was cleared -- can derive its candidates without
        # reading the document again.
        chunk = {}
        # Whether inverse search could run. It no longer decides whether
        # the boxes are KEPT -- only whether pages have to be redrawn with
        # hotspots below.
        hotspots = self.sync_usable()
        for offset, page in enumerate(pages):
            if page.unreadable:
                self.unreadable_pages.add(lo + offset)
            probes = pdftext.probes_of(page)
            chunk[lo + offset] = probes
            if probes:
                self.has_text = True
            # ALWAYS, where this used to be `if hotspots`. The geometry is
            # already parsed and would otherwise be dropped with the rest of
            # the Page object; packed, it costs about a tenth of what the
            # probe strings do, which is what makes keeping it everywhere
            # affordable.
            #
            # It was kept only for SyncTeX documents because inverse search
            # was the only thing that asked. Now `text_near` asks, on every
            # right-click, so a menu can tell text from blank paper -- and
            # gating that on SyncTeX would mean the Copy entries behaved one
            # way on a LaTeX build and another on every other PDF, which is
            # exactly the failure `copy_unit_at` warned about in its own
            # docstring when it declined to use this cache.
            self.line_boxes[lo + offset] = pdftext.span_boxes(page)
        self.index_probes.update(chunk)
        with self.text_cond:
            # The scan of a chunk follows its index chunk (QC, 10.1).
            self._scan.index_delivered(range(lo, hi + 1))
        if hotspots:
            # Every page that gained boxes has to lose its memoised html, not
            # only the visible ones: apply_phantoms() re-pushes the memo of
            # every DRAWN page on the next redraw -- and a page drawn later
            # (the drawn window) is built from its memo then -- so a page
            # indexed while off screen would keep a hotspot-free phantom
            # for the life of the tab and swallow every click on it in
            # silence.
            touched = [p for p in range(lo, hi + 1) if p in self.line_boxes]
            for page in touched:
                self._html.pop(page, None)
            if any(first <= p <= last for p in touched
                   for first, last in self._ranges):
                self.apply_phantoms()
        # The pages this chunk made candidates of the search, if any.
        gained = (self.search.absorb(chunk) if self.search is not None
                  else set())
        self._index_read.add(lo // INDEX_CHUNK)
        if (len(self._index_read)
                >= (self.n_pages() + INDEX_CHUNK - 1) // INDEX_CHUNK):
            self.index_state = "complete"
            if hotspots:
                self._say_sync_ready()
        else:
            self._queue_index_chunk()
        self._resume_step()
        # A page on screen this chunk made a candidate has its band asked
        # for here, as a render's delivery asks (sync_text): after a reload
        # or for a search typed while the index builds, the render of the
        # page on screen can land BEFORE the chunk that proposes it, and no
        # later render comes to ask -- the band stayed away until a scroll
        # rendered a new page or F3 (reload-bands, measured 7/32 palette
        # reloads, 2/16 copy-overs). After the step, so a page the walk has
        # just queued as urgent is not queued twice. A chunk that proposes
        # nothing on screen asks nothing: no wake, no repaint.
        if gained and not gained.isdisjoint(self._on_screen()):
            self.sync_text()

    def _book_scan(self, job, payload, error, version=None, after=None):
        """Called on the text worker with text_cond held, as soon as a scan
        job's run has returned: its end, booked in the queue (design v4.1
        10.1, its table "A stop of a job"; pictures.ScanQueue books each).
        Returns [(page, reason)] to be said once. A job the queue no longer
        runs -- a reload forgot it (M2) -- books nothing.

        * The declined-reload rule's reader (10.3, as master's _text_kept):
          kept only while the `version` the job read under is still the
          version and the file after its read, `after`, still the claim.
          Otherwise it goes back unscanned, neither FAILED nor said (rows
          4.14, 4.20, 4.34): a file that moved under the same claim_gen
          pauses reads until poll's next decide; after our own save
          (claim_gen moved) its pages are asked again at once; outside
          `claimed` they wait for the edge back into it, which wakes the
          worker. A version of claim_gen 0 is no claim at all (a stand-in
          backend): kept, as master keeps it.
        * the document's own stop -- a password, an error the backend
          raised -- fails the job's pages for this doc_gen (W3);
        * an answer keeps every page it answers, each stamped with the
          version it was read under (Z8); a page's own E is FAILED alone;
          the pages after a yield go back with no penalty;
        * a cancel puts them back; the machine's stop makes them wait
          SCAN_RETRY; any other stop of a job of several pages asks them
          again one per job, and of a one-page job fails that page."""
        scan = job[1]
        if self._scan_runner is job[2]:
            self._scan_runner = None
        if self._scan.running is not scan:
            return []
        if version is not None and version[0] and (
                version != self.version or after != version[1]):
            self._scan.release(scan)
            if version == self.version:
                self._pause()
            return []
        found = payload
        if error is not None or isinstance(found, Exception):
            self._scan.release(scan)
            return self._scan.fail(scan.pages, error or str(found)
                                   or found.__class__.__name__)
        if isinstance(found, pictures.Stopped):
            return self._scan.stopped(scan, found.kind, found.reason,
                                      time.monotonic())
        for state in found.values():
            state.version = version
        return self._scan.answered(
            scan, {page - 1: state for page, state in found.items()})

    def _say_scan(self, doc_gen, said):
        """UI thread: a booked job's console lines, unless the document
        changed since."""
        if doc_gen != self.doc_gen:
            return
        for page, reason in said:
            self._scan_said(page, reason)

    def _scan_said(self, page, reason):
        """Once per page per doc_gen: a FAILED page is never asked again
        until a reload, and its line says so (R16, uV7). A crowded page (the
        placement guard, T1) is scanned again after a reload too -- a new
        document, which may hold fewer pictures there -- and its line is
        said once in that doc_gen (design v4.1 10.12, R32; row 4.32)."""
        print(self._scan_failed_line(page, reason))

    def _scan_failed_line(self, page, reason):
        """What a FAILED page's console line says, and a click on it
        (design v4.1 8.16: "FAILED -> its reason")."""
        name = os.path.basename(self.path)
        if reason == "crowded":
            return ("PdfPane: page %d of %s has too many pictures to scan -- "
                    "Copy \u25b8 Image is not offered there" % (page + 1, name))
        return ("PdfPane: page %d of %s could not be scanned for pictures "
                "(%s) -- PdfPane: Reload scans it again"
                % (page + 1, name, reason))

    def _deliver_hits(self, pages, payload, error, urgent=False):
        with self.text_cond:
            self._xml_inflight.difference_update(pages)
        session = self.search
        if session is None:
            return
        # The walk's progress lines below are said only while a walk waits:
        # once it has answered, a list's or the screen's read failing must
        # not overwrite that answer on the shared `pdfpane_find` key (review
        # 6, F3); a list says its unreadable pages in its own status. So a
        # page whose XML first failed in a screen's or a list's read is not
        # named by a later walk that skips it as failed: class 3, declared
        # (review 7, F-C).
        walking = self._pending_step is not None
        if error or payload is None:
            if len(pages) > 1:
                # A batch is up to XML_BATCH=8 pages in one mutool call, and
                # the whole call fails as a unit: an empty answer, a parse
                # error, or the page-number mismatch _read_hits refuses to
                # zip. Any one of those can be the doing of a single page,
                # and condemning the other seven cost them their hits for
                # the life of the tab -- while the status line named only
                # the first of the eight, so the reader was told about a
                # page that was very likely fine. Ask again, one page at a
                # time, and let each answer for itself. A single page that
                # fails on the retry falls through below, where it is marked
                # failed exactly once.
                with self.text_cond:
                    for page in pages:
                        if page not in self._xml_solo:
                            self._xml_solo.append(page)
                    # A split keeps its batch's kind: only an interactive
                    # one's kills the on-screen scan (uV12).
                    self._preempt_scan(any_kind=urgent)
                    self._text_wake = True
                    self.text_cond.notify()
                # No _resume_step: the walk stays parked on the retries,
                # which are now the next jobs the worker will take.
                if walking:
                    self._set_search_status(
                        "PdfPane: pages %d-%d could not be read together -- "
                        "trying them one at a time" % (pages[0] + 1,
                                                       pages[-1] + 1))
                return
            # Requested-but-absent is the same as failed: a page that cannot
            # be read once reads the same way every time, and without this
            # the search waits on it forever.
            fresh = [page for page in pages if page not in session.failed]
            for page in pages:
                session.mark_failed(page)
            if fresh and walking:
                # Only a page not known failed yet: a late second failure of
                # one (queued again while its retry was out) would overwrite
                # a finished answer, or Find All's line on the same key, with
                # "searching the rest" (master's race R1).
                self._set_search_status(
                    "PdfPane: the text of page %d could not be read -- "
                    "searching the rest" % (fresh[0] + 1))
            self._resume_step()
            return
        touched = []
        for page in pages:
            got = payload.get(page)
            if got is None:
                session.mark_failed(page)
                self.text_rects.pop(page, None)
                self._hits_capped.pop(page, None)
                continue
            width_pt, hits, rects, snippets = got
            session.record_page(page, hits)
            if hits:
                self.text_rects[page] = (width_pt, rects)
            else:
                self.text_rects.pop(page, None)
                self._hits_capped.pop(page, None)
            if snippets is not None and hits and self._listing:
                self._list_store[page] = (width_pt, rects, snippets)
            touched.append(page)
        if touched:
            self.repaint_pages(touched)
        self._resume_step()

    def start_outline(self):
        """Read the document's outline once. Cheap and idempotent.

        Through the text worker, like the links and the annotations beside
        it, and for the reasons they are: it is one whole-document read that
        belongs to the DOCUMENT rather than to a gesture. It used to spawn a
        thread and a `mutool run` per invocation -- so opening the outline
        five times read the file five times -- and it passed no password, so
        on an encrypted document it simply failed.
        """
        if self.outline_state != "absent" or not self.layout:
            return
        if not self.backend.supports_outline:
            self.outline_state = "unsupported"
            return
        self.outline_state = "reading"
        self._ensure_text_worker()
        with self.text_cond:
            self._outline_want = True
            self._preempt_scan()
            self._text_wake = True
            self.text_cond.notify()

    def start_links(self):
        """Read the document's link rectangles once. Cheap and idempotent."""
        if self.links_state != "absent" or not self.layout:
            return
        self.links_state = "reading"
        self._ensure_text_worker()
        with self.text_cond:
            self._links_want = True
            self._preempt_scan()
            self._text_wake = True
            self.text_cond.notify()

    def start_annots(self):
        """Read the document's annotations once. Cheap and idempotent.

        PdfPane showed nothing of them until now, on any backend. mutool
        draws them into the page image, so a highlight was visible and its
        note was not, and a sticky note was a small icon that could not be
        opened.
        """
        if self.annots_state != "absent" or not self.layout:
            return
        if not self.backend.supports_annotations:
            # Not a failure, and not worth a message: Poppler renders them
            # and has no dumper, so the page still looks right.
            self.annots_state = "unsupported"
            return
        self.annots_state = "reading"
        self._ensure_text_worker()
        with self.text_cond:
            self._annots_gen = next(_ANNOTS_READS)
            self._annots_want = True
            self._preempt_scan()
            self._text_wake = True
            self.text_cond.notify()

    def _deliver_annots(self, annots, error, gen=None):
        """A read of the file's annotations lands. `gen` is its read
        number (deliver passes job[1]); None means one begun now, later
        than every own write: such a read shows what each of them left."""
        if error or annots is None:
            self.annots_state = "failed"
            print("PdfPane: could not read annotations: %s"
                  % (error or "no data"))
            return
        by_page = {}
        for annot in annots:
            if annot.rects:
                by_page.setdefault(annot.page, []).append(annot)
        self.annots_by_page = by_page
        self.annots_state = "ready"

        def begun_after(written_at):
            # A read begun after an own write (a later read number) shows
            # what that write left; one begun before it cannot (row 1552).
            return gen is None or gen > written_at
        # PdfPane's own unconfirmed writes this read shows are no longer
        # unread: a panel opened later is not told they may be its own.
        self.written_unread = {key: (at, sent) for key, (at, sent)
                               in self.written_unread.items()
                               if not begun_after(at)}
        # An open panel whose own unconfirmed write this read shows was
        # what the panel has: the write is confirmed, and the panel's base
        # is the record now. One that shows anything else keeps its flag,
        # and Enter asks whether its own write could have made the change.
        for panel in self.open_panels.values():
            if panel.own_unconfirmed is None or panel.record is None \
                    or not begun_after(panel.own_unconfirmed):
                continue
            now = self.resolve(panel.key)
            if now is not None and same_mark(panel.record, now) \
                    and unchanged(panel.record, now, panel.contents):
                panel.own_unconfirmed = None
                panel.record = now
        pages = self._validate_marks()
        if by_page:
            debug("annotations: %d on %d page(s)"
                  % (sum(len(v) for v in by_page.values()), len(by_page)))
        if by_page or pages:
            self.repaint_pages(set(by_page) | pages)

    def _validate_marks(self):
        """Every read of the file asks whether what PdfPane holds about it
        still fits (design 14.23.17.18 M3; K2, K4, K6): each pending op on a
        saved mark -- its (page, obj) must name a record that is still the
        one it was made against, every field but the contents, and whose
        contents are still its base -- each pending addition's page, and
        every `undone`, `made` and `booked` entry. What does not fit is
        HIDDEN, never shown on or applied to another mark, and shown again
        when a later read fits it: a read taken while another program
        writes the file in place can miss a mark and cost nothing (K4).
        Only the flush orphans an op. The pages whose marks changed."""
        by_key = {(a.page, a.obj): a for page in self.annots_by_page.values()
                  for a in page if a.obj}
        n = self.n_pages() if self.layout else None
        pages = set()

        def fits(mark):
            if mark.op == "add":
                return n is None or 0 <= mark.annot.page < n
            if not mark.annot.obj:
                return False
            rec = by_key.get((mark.annot.page, mark.annot.obj))
            return (rec is not None and same_record(mark.annot, rec)
                    and savenet.note_text(rec.contents) == (
                        mark.base if mark.base is not None
                        else savenet.note_text(mark.annot.contents)))
        hidden = 0
        for mark in self.pending + self.undone:
            stale = not fits(mark)
            if stale != mark.stale:
                pages.add(mark.annot.page)
            mark.stale = stale
            # A removal or an edit that fits is drawn where this read draws
            # its mark: one restored after a mutool change carried the old
            # tool's rects (R-RECT; a record is matched by its place).
            if not stale and mark.op != "add":
                mark.annot.rects = list(
                    by_key[(mark.annot.page, mark.annot.obj)].rects)
            if stale and any(mark is m for m in self.pending):
                hidden += 1
        self.unfit = set()
        for annot in self.made + list(self.booked.values()):
            rec = by_key.get((annot.page, annot.obj))
            # Its text too: a mark PdfPane wrote whose text in the file is
            # not PdfPane's was changed by another program (U1-1), and its
            # ctrl+z would take THEIR note away.
            if rec is None or not same_record(annot, rec) \
                    or savenet.note_text(rec.contents) \
                    != savenet.note_text(annot.contents):
                self.unfit.add(identity(annot))
            else:
                # Drawn where this read draws it, as a pending op is: a
                # record another mutool booked -- the Windows one's Save As
                # copy (R-SAVEAS-SWITCH) -- carries that tool's rects, off
                # by as far as the CropBox reaches past the MediaBox, and
                # ctrl+z's removal of it is drawn from them (R-RECT).
                annot.rects = list(rec.rects)
        if hidden:
            self._set_sync_status(self._unfit_line(hidden))
        return pages

    def _unfit_line(self, n):
        return ("PdfPane: %d of your change(s) do not fit %s as it reads now "
                "-- hidden; a save tries them against the file and lists any "
                "that no longer fit" % (n, os.path.basename(self.path)))

    def _deliver_outline(self, entries, error):
        if error or entries is None:
            self.outline_state = "failed"
            print("PdfPane: could not read the outline: %s"
                  % (error or "no data"))
            return
        # (entries, gaps) from the walk; a plain list from a backend with no
        # walk of its own (a stand-in) is an outline read clean.
        entries, gaps = entries if isinstance(entries, tuple) \
            else (entries, None)
        if self._install_outline(entries, gaps):
            debug("outline: %d entries" % len(entries))
            # The titles name each page's section. A new outline is a new
            # list, so apply_phantoms drops the title and body memos by
            # itself; it only has to be asked.
            self.apply_phantoms()

    def _install_outline(self, entries, gaps=None):
        """The ONE writer of a read outline (Part 1 P1-2, A8): the open's
        and the reload's landings, and the worker's delivery -- its entries
        and its gaps together (outlines of damaged PDFs, B-3; None: read
        clean, its index built here, once). Equal entries AND gaps keep the
        old objects, so the title memo (keyed on their identities) sees no
        change and nothing is pushed again. State "ready" for every outcome
        (a cycle's too: entries [] and its gaps); a want still queued is
        cleared and the read generation bumped, so a worker read asked for
        before this one is dropped at its delivery. True if it changed."""
        if gaps is None:
            gaps = R.clean_gaps(entries)
        with self.text_cond:
            self._outline_want = False
            self._outline_gen += 1
        self.outline_state = "ready"
        if entries == self.outline and gaps == self.outline_gaps:
            return False
        self.outline, self.outline_gaps = entries, gaps
        return True

    def section_at(self, page):
        """The outline entry naming a 0-based page's section, or None.

        The outline's entries, read in destination order through the
        derived index (OutlineGaps.index, sorted once per installed
        outline): the last entry whose destination is at or before the
        page -- a bisect, so the status line can ask eight times a second.
        None where the walk shows the outline cannot say: at or past a cut,
        inside a hole (outlines of damaged PDFs, B-3). Returns the (depth,
        title, page) tuple as it was read.
        """
        return R.section_of(self.outline, self.outline_gaps, page + 1)

    # -- annotations the reader makes ---------------------------------

    def highlight_at(self, x, y):
        """Highlight the word under a layout point, as a pending mark.

        The word, not the line: someone who points at one word has not
        asked for the row it sits in. Which needs character boxes, and those
        come from the XML text the viewer reads per page and drops -- so one
        page is re-read on a thread. A subprocess on the UI thread would be
        a visible stall on a gesture that is supposed to feel like nothing.
        """
        if not self.layout:
            return
        hit = self.layout.point_pt(x, y, self.paper_left())
        if hit is None:
            return self._set_sync_status("PdfPane: that is not on a page")
        page, x_pt, y_pt = hit
        if not self.backend.supports_annotations:
            return self._set_sync_status(
                "PdfPane: the %s backend cannot write annotations"
                % self.backend.name)
        if self.read_refused(mark=True):
            return
        gen, version = self.doc_gen, self.version
        self._set_sync_status("PdfPane: looking for the word...", hold=True)
        dropped = self._held_line_dropped()

        def work():
            try:
                raw = self.backend.stext(self.path, [page + 1], "xml",
                                         page_count=self.n_pages(),
                                         password=self.password)
                parsed = pdftext.parse_xml(raw) if raw else []
                word = (pdftext.word_at(parsed[0], x_pt, y_pt)
                        if parsed else None)
                error = None
            except Exception as e:
                word, error = None, str(e) or e.__class__.__name__
            after = file_state(self.path)
            self._post(gen, lambda: self.kept_read(
                version, after, "highlighted",
                lambda: self.highlight_at(x, y),
                lambda: self._highlight_done(page, word, error)),
                dropped=dropped)

        threading.Thread(target=work, daemon=True).start()

    def _highlight_done(self, page, word, error):
        # The page's text came back in its own task, after the command had
        # asked the hold: it asks again, as every task that changes the
        # mark list does (X, 14.23.4). Held, the highlight is not made.
        if reading_back(self.view):
            return say_reading_back(self.view)
        if error:
            print("PdfPane: could not read that page's text: %s" % error)
            return self._set_sync_status(
                "PdfPane: could not read that page's text%s"
                % declined.reason(error))
        if word is None:
            return self._set_sync_status(
                "PdfPane: no word there -- a highlight needs text")
        text, rect = word
        if self._already_highlighted(page, rect):
            return self._set_sync_status(
                "PdfPane: that is already highlighted")
        self.add_pending(R.PageAnnotation(
            page, "Highlight", [rect], "", HIGHLIGHT_COLOUR))
        self._set_sync_status(
            "PdfPane: highlighted %s -- ctrl+s to keep it, or "
            "\"Discard unsaved marks\"" % (text if len(text) < 30 else "it"))
        self._names_save(self.pending[-1])

    def copy_unit_at(self, x, y, unit):
        """Put the word or the line under a layout point on the clipboard.

        The same one-page XML fetch `highlight_at` uses, and for the same
        reason: character boxes are needed to tell where a word ends, they
        come from the XML the viewer reads per page and drops, and a
        subprocess on the UI thread is a visible stall on a gesture that
        should feel like nothing. Both units come off ONE fetch -- the
        parsed page carries `lines`, so taking a line costs nothing beyond
        taking a word.

        That also sidesteps `line_boxes`, which holds row geometry and no
        text: it can say whether a press is ON something (see `text_near`,
        which is how the menu gates itself) but never what that something
        says. The words have to be read from the document.
        """
        if not self.layout:
            return
        hit = self.layout.point_pt(x, y, self.paper_left())
        if hit is None:
            return self._set_sync_status("PdfPane: that is not on a page")
        page, x_pt, y_pt = hit
        if not self.backend.supports_stext:
            return self._set_sync_status(
                "PdfPane: the %s backend cannot read a page's text"
                % self.backend.name)
        if self.read_refused():
            return
        gen, version = self.doc_gen, self.version
        self._set_sync_status("PdfPane: reading the text...", hold=True)
        dropped = self._held_line_dropped()

        def work():
            try:
                raw = self.backend.stext(self.path, [page + 1], "xml",
                                         page_count=self.n_pages(),
                                         password=self.password)
                parsed = pdftext.parse_xml(raw) if raw else []
                # One nearest-row rule, four depths of it. `line_at` is
                # not word_at's box widened: it is the same rule without
                # the character step, so it answers on a page whose glyph
                # boxes mupdf could not give -- where word_at falls back to
                # the line anyway. Sentence and paragraph go the other way
                # and rejoin the block the row sits in.
                reader = {"line": pdftext.line_at,
                          "sentence": pdftext.sentence_at,
                          "paragraph": pdftext.paragraph_at}.get(
                              unit, pdftext.word_at)
                found = reader(parsed[0], x_pt, y_pt) if parsed else None
                error = None
            except Exception as e:
                found, error = None, str(e) or e.__class__.__name__
            after = file_state(self.path)
            self._post(gen, lambda: self.kept_read(
                version, after, "copied",
                lambda: self.copy_unit_at(x, y, unit),
                lambda: self._copy_done(unit, found, error)),
                dropped=dropped)

        threading.Thread(target=work, daemon=True).start()

    def copy_picture_at(self, x, y):
        """Copy > Image's press (design v4 4.4-4.5, S8; v4.1 2.4, 10.3,
        10.15): the picture under a layout point, onto the clipboard.

        The press is resolved again here (B6), by the page's state then
        (8.16): not scanned -- it was when the menu opened -- is "the
        document changed since the menu opened"; FAILED says its reason;
        scanned with nothing there, "no image there". The record must be of
        the version shown (Z8). A baseline the route reads with a plain call
        (Windows' sequence number) is read here; macOS's is an osascript run,
        read on the job's worker as its first step (R7). Then the one job's
        slot: whatever job held it is superseded -- its mutool killed -- and
        this one's held line is said on every view of the buffer."""
        if not self.layout:
            return
        hit = self.layout.point_pt(x, y, self.paper_left())
        if hit is None:
            return sublime.status_message(NO_IMAGE_LINE)
        page, x_pt, y_pt = hit
        state = self.pictures.get(page)
        if isinstance(state, pictures.Failed):
            return self._set_sync_status(
                self._scan_failed_line(page, state.reason))
        if state is None or state.version != self.version:
            return self._set_sync_status(GONE_SINCE_MENU_LINE)
        placement = pictures.picture_at(state, x_pt, y_pt)
        if placement is None:
            return sublime.status_message(NO_IMAGE_LINE)
        route = clipboard_route()
        if route is None or not pictures_possible(self.backend):
            return                      # never offered here (10.4)
        if self.read_refused():
            return
        baseline = route.sequence() if route.READ_AT_PRESS else None
        token, runner = _take_copy_slot(self)
        version = self.version
        self._set_sync_status(COPYING_LINE, hold=True)
        held = self.sync_status_gen
        job = (token, runner, route, page, placement, baseline, version,
               held, (x, y))
        # A daemon, as every worker is: nothing waits for a copy at an
        # unload or a supersede (10.15 v3, W5).
        threading.Thread(target=self._copy_paint, args=job, daemon=True,
                         name="PdfPane copy").start()

    def _copy_live(self, token):
        """Is this job still the one job, for a Viewer still open?"""
        return not self._closed and _copy_current(token)

    def _copy_paint(self, token, runner, route, page, placement, baseline,
                    version, held, at):
        """The job's worker, before the clipboard: the baseline where the
        press could not read it, then the paint (Backend.copy_picture),
        then master's one-shot check on the UI thread (kept_read): the
        version and the file as the press saw them, or the paint goes."""
        if not route.READ_AT_PRESS:
            baseline = route.sequence()         # its first step (R7)
        # The job's own token first, so a superseded job is cancelled even
        # when its baseline failed (review 5's F5 note).
        if not self._copy_live(token):
            return self._copy_cancelled(held)
        if isinstance(baseline, clipboard.Result):
            return self._copy_ends(token, held, baseline)
        try:
            copied = self.backend.copy_picture(
                self.path, page + 1, placement, password=self.password,
                runner=runner)
        except R.PrintCancelled:
            return self._copy_cancelled(held)
        except R.PictureChanged:
            return self._copy_ends(token, held, line=PICTURE_CHANGED_LINE)
        except Exception as e:
            print("PdfPane: could not copy the image: %s"
                  % (str(e) or e.__class__.__name__))
            return self._copy_ends(token, held, line=(
                "PdfPane: could not copy the image%s"
                % declined.reason(str(e) or e.__class__.__name__)))
        after = file_state(self.path)

        def check():
            if not self._copy_live(token):
                copied.release()
                return self._copy_cancelled(held)
            outcome = []
            self.kept_read(version, after, "copied",
                           lambda: outcome.append("again"),
                           lambda: outcome.append("keep"))
            if outcome == ["keep"]:
                return threading.Thread(
                    target=self._copy_write,
                    args=(token, route, copied, baseline, held), daemon=True,
                    name="PdfPane copy").start()
            copied.release()
            if outcome == ["again"]:            # our own save: once more
                self.copy_picture_at(*at)
            # else kept_read's honest end said master's one-shot line
        # Before the write: K-8 if this generation stops first (the copy
        # never happened).
        self._copy_ui(check, late=True)

    def _copy_write(self, token, route, copied, baseline, held):
        """The job's worker at the clipboard: the route's write -- never
        stopped, the token asked inside it -- then the folder released and
        the line said. Once the write has begun the clipboard may hold
        something of ours, so a job closed or superseded since says
        nothing, never K-8's "nothing changed" (10.15 v3, R1; 5.23)."""
        try:
            result = route.write(copied.png, copied.pam, baseline,
                                 lambda: self._copy_live(token))
        except Exception as e:
            # Past EmptyClipboard only the PNG may be there: not "nothing
            # changed" (review 5's note); the error is the console's.
            traceback.print_exc()
            result = clipboard.Result(clipboard.Result.FAILED,
                                      detail=clipboard.error_text(e))
        finally:
            copied.release()
        if not self._copy_live(token) or \
                result.kind == clipboard.Result.CANCELLED:
            # Superseded or closed since: nothing said (R1), but the held
            # line comes down (review 9's C1).
            return self._copy_erase(held)
        self._copy_ends(token, held, result, size=copied.size,
                        scaled=copied.scaled, began=True)

    def _copy_ends(self, token, held, result=None, line=None, size=None,
                   scaled=None, began=False):
        """The job's end, said: `line`, or the clipboard's `result` -- its
        detail to the console only (8.10) -- or the copied line with the
        grid the paint reports (2.4, U10). Said on the UI thread; once this
        generation has stopped, a write that began says its own line (an
        effect made), anything else K-8 -- the held line down first either
        way (_copy_ui)."""
        if result is not None and result.detail:
            print("PdfPane: Copy ▸ Image: %s" % result.detail)
        if result is not None and result.kind == clipboard.Result.WRITTEN:
            line = "PdfPane: copied the image (%d x %d px%s)" % (size + (
                ", scaled down from %d x %d" % scaled if scaled else "",))
        elif result is not None:
            line = result.line

        def say():
            if not self._copy_live(token):
                # Superseded or closed since: a write that began says
                # nothing (R1); one that did not comes down quietly.
                return self._copy_erase(held) if began \
                    else self._copy_cancelled(held)
            with _COPY_GUARD:
                if _COPY_SLOT[0] is not None and _COPY_SLOT[0][1] == token:
                    _COPY_SLOT[0] = None
            if line:
                self._set_sync_status(line)
        self._copy_ui(say, late=line if began else True)

    def _copy_cancelled(self, held):
        """A job that ended before its write: its held line comes down
        (_copy_erase), and once this generation has stopped, K-8 beside
        that: nothing was copied (U2, 5.23)."""
        self._copy_erase(held, late=True)

    def _copy_erase(self, held, late=None):
        """The job's held line comes down from every view of the buffer,
        the heir's included, if no line has replaced it (U2), on the UI
        thread. A job that ended inside or after its write says nothing
        else (R1), so it passes no `late`: K-8's "nothing changed" would be
        false for it (review 9's C1)."""
        def erase():
            if self.sync_status_gen == held:
                self._copy_take_down()
        self._copy_ui(erase, late=late)

    def _copy_ui(self, callback, late=None):
        """`callback` on the UI thread: every step of the copy job's that
        runs there goes through here. Once this generation has stopped it
        never runs (host.py), and nothing will take the held line down
        after it -- the next generation's Viewer does not know it -- so in
        its place the held line comes down here, then `late` is said: True,
        K-8 (the copy never happened); a str, the job's own line (it did,
        8.8); None, nothing (R1). A held line never outlives a plugin
        reload, and never stands beside K-8 (review 10's F5)."""
        def stopped():
            self._copy_take_down()
            if isinstance(late, str):
                sublime.say_late(line=late)
            return late is True
        sublime.set_timeout(callback, 0, late_line=stopped)

    def _copy_take_down(self):
        """The held line off every view of the buffer (_copy_views) where
        it still stands: a line of the heir's own stays. Total: it runs in
        a late call too."""
        try:
            views = self._copy_views()
        except Exception:
            traceback.print_exc()
            return
        for view in views:
            try:
                if view.get_status("pdfpane_sync") == COPYING_LINE:
                    view.erase_status("pdfpane_sync")
            except Exception:
                pass

    def _copy_views(self):
        """The views the held line was said on, and every view of the
        buffer still open beside them -- found from the windows by the
        buffer's key, as _erase_through_the_buffer finds them: a closed
        view's buffer is no buffer any more (its buffer_id is 0, measured),
        so a closed tab cannot be asked for its clone (review 9's C2)."""
        views = [place.view for place in self.live_places()]
        views += [other for other in live_views(self._shared_key)
                  if other not in views]
        return [view for view in views if view.is_valid()]

    def copy_page_text(self, page=None):
        """The whole of the page being READ, on the clipboard.

        The page being read rather than the page pressed, so this is valid
        anywhere in the tab -- including the grey space beside the paper,
        where a press resolves to no page at all. That is what keeps the
        Copy submenu from ever opening onto nothing: a parent entry carries
        no command and so cannot hide itself, measured 2026-08-28, and one
        child that is always right is a better answer than a placeholder.
        `page`: a clone's, which reads elsewhere (design 2.6).
        """
        page = self.tab_place.current_page() if page is None else page
        if self.read_refused():
            return
        self._set_sync_status("PdfPane: reading page %d..." % (page + 1), hold=True)
        dropped = self._held_line_dropped()
        gen, version = self.doc_gen, self.version

        def work():
            try:
                got = self.backend.text(self.path, [page + 1],
                                        page_count=self.n_pages(),
                                        password=self.password)
                found = (got.get(page + 1) or "").strip()
                error = None
            except Exception as e:
                found, error = None, str(e) or e.__class__.__name__
            after = file_state(self.path)
            self._post(gen, lambda: self.kept_read(
                version, after, "copied",
                lambda: self.copy_page_text(page),
                lambda: self._copy_done("page", found, error)),
                dropped=dropped)

        threading.Thread(target=work, daemon=True).start()

    def _copy_done(self, unit, found, error):
        if error:
            print("PdfPane: could not read that text: %s" % error)
            return self._set_sync_status(
                "PdfPane: could not read that text%s"
                % declined.reason(error))
        text = found[0] if isinstance(found, tuple) else found
        # What the page reads, whatever the backend did with it: ligatures
        # spelled out, and a standalone accent back on its letter, so the
        # clipboard says "Größe" and not "Gr¨oße". Every Copy unit that
        # reads the PDF comes through here -- a note or a link does not, and
        # is left as its author wrote it -- and the status echo below is
        # built from this same string. See pdftext.for_export.
        text = pdftext.for_export(text) if text else text
        if not text:
            return self._set_sync_status(
                "PdfPane: no text there to copy")
        sublime.set_clipboard(text)
        one_line = " ".join(text.split())
        self._set_sync_status(
            "PdfPane: copied %s"
            % (("“%s”" % one_line) if len(one_line) <= 40
               else "%d characters" % len(text)))

    def disk_allows(self, verb, again=True, rerun=None, mark=False):
        """An explicit action that reads, before it starts (v4 1.1): True
        when it may. In `changed` the native dialog, through the one modal
        helper -- Reload runs reload() only, and the action is not run;
        forward search passes `again` False and its `rerun`, which the
        dialog's Reload keeps in place of anything kept before, to run
        once the reload lands -- and False. In `reloading` and `writing` a
        `rerun` is kept the same way, with no line and no dialog (master's
        on_stale; the latest press only), and False. Otherwise, in
        `writing`, `reloading`, `gone` and paused, its state's line, no
        dialog, and False. will_repeat says whether a refused press was
        kept. A `mark` refused while the tab carries the write-nothing
        warning says that line instead (overwritten_mark_line), no dialog:
        a Reload of page text cannot let it go in."""
        state = self.reading_state()
        if state is None:
            return True
        if mark and self._said_overwritten():
            return False
        if rerun is not None and state in (declined.RELOADING,
                                           declined.WRITING):
            # Forward search keeps master's on_stale (v5 0.2): pressed
            # because the file was just rebuilt, it runs once the reload
            # lands, never refused. The latest press only.
            self._after_reload = [rerun]
            return False
        if state != declined.CHANGED:
            self._set_sync_status(self.state_reply(state))
            return False
        text = declined.action_text(self.path, verb, bool(self.pending),
                                    again)

        def answer(ok):
            if not ok or self._closed \
                    or self.disk[0] != declined.CHANGED:
                return
            # The answer replaces what was kept, never adds to it: no
            # earlier press runs at this Reload (N1).
            self._after_reload = [rerun] if rerun is not None else []
            self.reload()

        pdfpane_modal(self.view.buffer_id(), sublime.ok_cancel_dialog, text,
                      "Reload", reload_ask=True, answer=answer)
        return False

    def will_repeat(self, step):
        """True when `step`, a press disk_allows refused, is kept to run
        once the reload lands."""
        return any(kept is step for kept in self._after_reload)

    def read_refused(self, mark=False):
        """An explicit read's start (v5 0.2): True, and the state's reply
        said, when nothing may read now. The dialog of the declined state
        is the command's (disk_allows); this is its floor. A `mark` says
        the write-nothing warning's line instead, while the tab carries it."""
        state = self.reading_state()
        if state is None:
            return False
        if not (mark and self._said_overwritten()):
            self._set_sync_status(self.state_reply(state))
        return True

    def _said_overwritten(self):
        """A refused mark's line while the tab carries the write-nothing
        warning, on the place's sync line: True if said."""
        line = overwritten_mark_line(self.view)
        if line:
            self._set_sync_status(line)
        return bool(line)

    def state_reply(self, state):
        """What an explicit action says in a state that stops it, with no
        dialog (v4 1.1, v5 0.2): `changed` has its dialog, this its line."""
        if state == "paused":
            return declined.paused_line(self.path)
        if state == declined.WRITING:
            said = self.view.get_status(OVERWRITTEN)
            if said:
                return said
            return self._writing_reply()
        if state == declined.RELOADING:
            return declined.reloading_line(self.path)
        if state == declined.GONE:
            return declined.gone_line(self.path)
        return declined.disk_line(self.path)

    def kept_read(self, version, after, done, again, keep):
        """A one-shot's result on the UI thread (v5 0.2, A5): kept (`keep`)
        when the version it read is still the version and the file after
        its read the claim. A claim_gen that moved -- our own save during
        it -- runs it once more (`again`); a file that moved under the
        same claim_gen pauses reads and ends it honestly, its held line
        replaced: "nothing was `done`"."""
        if not version[0]:
            return keep()               # nothing claimed yet: no document
        if version != self.version:
            return again()
        if after != version[1]:
            self._pause()
            if done == "highlighted" and self._said_overwritten():
                return None
            return self._set_sync_status(
                declined.oneshot_line(self.path, done))
        return keep()

    def _already_highlighted(self, page, rect):
        """Is this word already under a highlight?

        Counting the ones queued but not saved, and NOT counting the ones
        queued for removal -- a reader who has just asked for a highlight
        to go should be able to put it back. Reported from the editor: a
        word could be highlighted twice, which writes two annotations on
        the same quad and looks like one until something removes it.
        """
        middle = ((rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0)

        def covers(annot):
            return (annot.kind == "Highlight"
                    and any(r[0] <= middle[0] <= r[2]
                            and r[1] <= middle[1] <= r[3]
                            for r in annot.rects))

        for annot in self.annots_by_page.get(page) or ():
            if covers(annot) and not self.marked_for_removal(annot):
                return True
        return any(m.op == "add" and not m.stale and m.annot.page == page
                   and covers(m.annot) for m in self.pending)

    def note_at(self, page, x_pt, y_pt, text):
        """Put a new sticky note at a point, as a pending mark."""
        rect = (x_pt, y_pt, x_pt + NOTE_BOX_PT, y_pt + NOTE_BOX_PT)
        self.add_pending(R.PageAnnotation(page, "Text", [rect], text,
                                          HIGHLIGHT_COLOUR))

    def note_annotation(self, annot, text):
        """Set the text of an annotation, on the next save. Says what it did.

        Cases, and only one of them is a write. Text that has not changed
        is nothing at all -- opening the prompt and pressing enter must not
        make the tab modified, which it did until this was reported. Text
        that goes back to what the FILE says cancels the queued edit rather
        than queueing a second one that undoes the first. A mark still
        pending is edited where it sits, having nothing in the document to
        change. Only a saved annotation with genuinely different text gets
        a `note` action -- which mupdf carries out IN PLACE, where a
        removal and an addition would give it a new identity and drop its
        author, its date and the appearance built for it.

        Found by identity, never by `is` (M10): a pending addition by its
        serial; a saved mark's edit by its object number alone (K7), so an
        edit through either page of one object on two amends the one edit.
        Its base is the file record's contents, kept when it is amended
        (M5, K5). A direct dictionary is never changed (M2).
        """
        if text == self.text_of(annot):
            return "unchanged"
        added = self._pending_add(annot)
        if added is not None:
            added.annot.contents = text
            self._save_pending()
            self.repaint_pages({added.annot.page})
            self.update_status()
            return "edited"
        if not annot.obj:
            return "unchanged"
        refused = self.refusal(annot, "note")
        for i, mark in enumerate(self.pending):
            if mark.op != "note" or mark.stale or mark.annot.obj != annot.obj:
                continue
            if savenet.note_text(text) == mark.base:
                # Back to what the document says: there is nothing to
                # write, so the action goes rather than being amended into
                # a no-op that still shows as an edit.
                del self.pending[i]
                self.undone.append(mark)
                self._save_pending()
                if not self.pending and self.view.is_valid():
                    self.view.set_scratch(True)
                self.repaint_pages({annot.page})
                self.update_status()
                return "reverted"
            if refused:
                return "locked"
            mark.text = text
            self._save_pending()
            self.repaint_pages({annot.page})
            self.update_status()
            return "amended"
        if refused:
            return "locked"
        self._push(PendingMark("note", annot, text,
                               base=savenet.note_text(annot.contents)))
        return "queued"

    def remove_annotation(self, annot):
        """Take an annotation away. Returns what it did.

        Two cases and they are not the same act. A mark still PENDING has
        never reached the document, so removing it is dropping the action
        -- nothing is written and nothing needs to be. One already saved is
        in the file, so it gets a removal queued: struck through until a
        save carries it out, and `ctrl+z` can call it off. Its base is the
        file record's contents, not a pending edit's (M5, K5); a direct
        dictionary is never removed (M2).
        """
        added = self._pending_add(annot)
        if added is not None:
            self.pending.remove(added)
            self.undone.append(added)
            self._save_pending()
            if not self.pending and self.view.is_valid():
                self.view.set_scratch(True)
            self.repaint_pages({annot.page})
            self.update_status()
            self._set_sync_status(
                "PdfPane: took the %s back -- it was never saved"
                % annot.kind.lower())
            self.mark_line_gen = self.sync_status_gen
            return "dropped"
        if not annot.obj:
            return "fixed"
        if self.marked_for_removal(annot):
            return "already"
        if self.refusal(annot, "remove"):
            return "locked"
        queued = PendingMark("remove", annot,
                             base=savenet.note_text(annot.contents))
        self._push(queued)
        self._set_sync_status(
            "PdfPane: %s will be removed -- ctrl+s to do it, ctrl+z to "
            "keep it" % annot.kind.lower())
        self.mark_line_gen = self.sync_status_gen
        self._names_save(queued)
        return "queued"

    def _names_save(self, mark):
        """The sync line just said tells him to save `mark`'s op ("ctrl+s
        to do it"): drop_false_save_line takes it down once that op is
        pending no more."""
        self.save_line_gen, self.save_line_mark = self.sync_status_gen, mark

    def drop_false_save_line(self):
        """Take down the line that told him to save an op, once that op is
        no longer pending -- written or orphaned by a flush, undone, or
        discarded -- unless a newer line has replaced it. While the op is
        pending the line is true and stays, whatever else changed (a
        ctrl+z of a later act)."""
        named = self.save_line_mark
        if named is not None and not any(m is named for m in self.pending):
            self.clear_sync_status(self.save_line_gen)

    def add_pending(self, annot):
        """Hold a new annotation until the reader saves.

        Nothing is written here. This package refuses every save it can
        reach and its buffer is not the file; a mark appearing in someone's
        document because they clicked is exactly what that whole apparatus
        exists to prevent. So a new annotation is pending, the tab goes
        modified so the dot appears and closing asks, and `ctrl+s` is what
        commits it. It gets its identity here: a uuid4, which no plugin
        reload, upgrade or restart can issue twice (M1, o1, C-38).
        """
        if not annot.serial:
            annot.serial = uuid.uuid4().hex
        # Into the PDF's own space now, through the page this tool shows
        # him (R-RECT): the place is what the flush writes, whichever
        # mutool writes it.
        ctm = self._page_ctm(annot.page)
        if annot.place is None and ctm:
            annot.place = [R.to_place(r, ctm) for r in annot.rects]
        self._push(PendingMark("add", annot))

    def _page_ctm(self, page):
        """Page `page`'s transform as this tab's mutool gives it
        (PageBox.ctm), or None."""
        boxes = self.layout.boxes if self.layout is not None else ()
        # getattr: a layout of stand-in boxes carries none.
        return (getattr(boxes[page], "ctm", None)
                if 0 <= page < len(boxes) else None)

    def _drawn_here(self, marks):
        """Each addition among `marks` drawn on this tool's page: its rects
        its place through the page's transform (R-RECT). One restored after
        a mutool change was drawn on the other tool's page."""
        for mark in marks:
            ctm = self._page_ctm(mark.annot.page)
            if mark.op == "add" and mark.annot.place is not None and ctm:
                mark.annot.rects = [R.to_page(p, ctm)
                                    for p in mark.annot.place]

    def _push(self, mark):
        """Queue one change and make the tab say so."""
        self.pending.append(mark)
        # A new action ends the redo line, the way it does in every editor.
        del self.undone[:]
        self._save_pending()
        # set_scratch is the switch: is_dirty() is read-only and nothing
        # clears a modified flag, but a view that is not scratch and has
        # been touched shows the dot and prompts on close. Confirmed in the
        # editor before any of this was built.
        if self.view.is_valid():
            self.view.set_scratch(False)
            # A new mark to warn about (0.5).
            self.view.settings().erase("pdf_pane_warned")
        self.repaint_pages({mark.annot.page})
        self.update_status()

    def drop_pending(self):
        """Throw away what has not been saved. The reader asked.

        Onto the redo list (`undone`), not into the bin: "discard
        everything" is the most destructive thing this feature offers, and
        it is one menu click away from "highlight this word". ctrl+y puts
        them back until the next change or save empties that list.
        """
        pages = {m.annot.page for m in self.pending}
        self.undone.extend(reversed(self.pending))
        self.pending = []
        self._save_pending()
        self.drop_false_save_line()     # nothing is left for ctrl+s to do
        if self.view.is_valid():
            self.view.set_scratch(True)
        if pages:
            self.repaint_pages(pages)
        self.update_status()

    def write_copy(self, into, sizes=None):
        """A Save As copy at `into`, the pending marks written into it, and
        the tab left exactly as it was (as a print's copy is): the part of
        a Save As that can fail. Returns write_pending's four (written,
        edits, changed, the run's Flushed) and the marks it wrote: five.
        The bookkeeping is flush_pending's, once the copy is where he asked
        for it, and it books exactly those marks."""
        # A tool gone mid-session refuses before the copy (R-TOOLSAVE (b)).
        if self.pending:
            self._check_tool()
        # The file must be the claim, before the copy and after it (the
        # declined-reload rule, design 2): a Save As never copies another
        # file than the one the tab shows. The caller removes `into`.
        self._check_claim()
        # copy2, for the mtime as well as the bytes: poll() compares
        # against it, and a copy that arrives with an mtime other than the
        # document's would reload the tab against its own write.
        shutil.copy2(self.path, into)
        self._check_claim()
        if sizes is not None:
            # The PDF's size as copied, from PdfPane's own copy (no read of
            # his file): the copy begins with exactly these bytes, which is
            # how a failed Save As tells an untouched PDF (holds_now).
            sizes.append(os.path.getsize(into))
        # copy2 copies the mode too: a read-only PDF gave a read-only
        # copy that mutool could not open, and the mark was never
        # written (attack v3.11 F2). His decision: the copy is writable.
        os.chmod(into, stat.S_IMODE(os.stat(into).st_mode) | stat.S_IWRITE)
        # The marks it writes, as they are now: flush_pending books
        # exactly these, whatever comes between the hooks (14.23.3 (b)).
        marks = list(self.pending)
        if not marks:
            return 0, [], 0, R.Flushed(), marks
        # Which mutool writes it (R-SAVEAS-SWITCH): the tab's, or the
        # Windows one for a tab on a WSL tool.
        writer = copy_writer(self.backend, into)

        def write(backend):
            return write_pending(
                backend, into, self.password, marks,
                (settings().get("annotation_author") or "").strip(),
                settings().get("annotation_edit", "keep"),
                read_pages=self.read_pages(marks))
        try:
            try:
                wrote = write(writer)
            except R.ToolGone:
                if writer is self.backend:
                    raise
                # The Windows mutool went between copy_writer's stat and
                # its launch: the tab's own writes the copy, and no line
                # names a tool that is not the tab's as the tab's.
                print("PdfPane: %s did not start -- writing the copy of %s "
                      "with this tab's mutool instead" % (
                          writer.tools[writer.doc_tool].argv[0],
                          os.path.basename(self.path)))
                writer = self.backend
                wrote = write(writer)
            if writer is self.backend:
                # The write landed: the tab's tool works. The Windows
                # mutool's write is no proof of it (R-TOOLGONE).
                self.tool_works()
            return wrote + (marks,)
        except R.RendererError as e:
            if getattr(e, "save_cause", None) == "repaired":
                # mutool refused the append onto the byte copy of a file
                # it had to repair (EOF 3.1): named by the tab's file, never
                # by PdfPane's temp copy mutool was run on -- and not
                # chained to the error that named it, or the console's
                # traceback would name the temp copy all the same.
                raise R._repaired_file(self.path, copy=True) from None
            raise

    def read_pages(self, marks):
        """{an object the `marks` edit: the pages this tab's read has it
        on} -- one object can sit in two pages' /Annots (M8), and the
        booking takes every entry of it (K7), so the read after the save
        visits each (R2-1 R-A)."""
        edited = {m.annot.obj for m in marks
                  if m.op == "note" and m.annot.obj}
        pages = {}
        for page, annots in self.annots_by_page.items():
            for annot in annots or ():
                if annot.obj in edited:
                    pages.setdefault(annot.obj, set()).add(page)
        return {obj: sorted(found) for obj, found in pages.items()}

    def flush_pending(self, into=None, made=None):
        """Write what is pending into the document, and book what was
        written. Returns how many.

        A plain save calls it from the keyed view's on_pre_save, the one
        hook every save route runs through (measured); a save it cannot
        write is refused there (IX, or the T-child), never let through.

        `into` makes it a SAVE AS onto that path, finished at on_post_save
        (C2): `made` is the copy write_copy finished BEFORE Sublime's write
        (v3.13) -- its temp file, and write_copy's five -- which the caller
        has already put over `into` (C-5, savenet.copy_over): only the
        bookkeeping is left. Without `made`, write_copy makes the copy here.
        The tab then adopts the file he named, which is what Save As means
        for every other file type in the editor.

        Only the marks the copy or the save wrote are booked, as the run's
        fresh read of the file says they are (M4); a failure before that
        raises, leaving the original untouched and the marks pending.
        """
        if not self.pending and into is None:
            self.flushed = (0, 0)
            return 0
        target = into or self.path
        marks = list(self.pending)
        if into and made is not None:
            # A Save As whose copy was finished BEFORE Sublime's own write
            # (v3.13, write_copy) and is over it already (C-5: the caller's
            # one byte copy, then `went_over`): only the bookkeeping below
            # is left.
            written, edits, changed, done, marks = made[1]
        elif into:
            written, edits, changed, done, marks = self.write_copy(into)
        else:
            # The tab's tool first (R-TOOLSAVE (b)): gone, nothing is tried.
            self._check_tool()
            # The one check (design 2): the file just before the write is
            # the claim, else nothing is written and the save net refuses
            # with reason "changed"; W1 checks again inside its hold.
            self._check_claim()
            # R2-1 R-C: the file just before the run, PdfPane's own, never
            # the claim (`expect` is None while claim_gen is 0): what a
            # run that ran out of time without SAVED left is judged
            # against it (after_timeout).
            before = _stat(target)
            try:
                written, edits, changed, done = write_pending(
                    self.backend, target, self.password, marks,
                    (settings().get("annotation_author") or "").strip(),
                    settings().get("annotation_edit", "keep"),
                    expect=self.claim if self.claim_gen else None,
                    read_pages=self.read_pages(marks))
                # The write landed, in place or through W1's script: the
                # tab's tool works (tool_works, F5).
                self.tool_works()
            except R.TimedOut as e:
                e.save_reason = after_timeout(target, before, e)
                if e.save_reason == "may be damaged":
                    # The stopped tier's evidence (EOF 2, E1): the file as
                    # PdfPane's own stopped save left it.
                    self._stopped_at = file_state(target)
                if e.save_reason in ("cannot tell", "may be damaged"):
                    self._unconfirm(marks)
                raise
        self.flushed = (len(done.added) + len(done.changed),
                        len(done.removed))
        if getattr(done, "in_place_fallback", False):
            # W1's copy-in failed (exit 71), and the save went in place,
            # slowly (W-5): said once, and only what is known.
            self._set_sync_status(W1_IN_PLACE)
        # Exactly the marks that were written are booked (14.23.3 (b)): a
        # Save As's are the ones write_copy wrote at its pre; any made since
        # stays pending. And they are booked as the file now says they are,
        # from the run's own fresh read (M4): an edited mark's records
        # replace the read ones, every entry of its object (K7), and its
        # `made` and `booked` records are rebased too, when they held the
        # record the edit was made against and the read-back says what was
        # written (_rebase_held); a written addition goes into `made` -- so
        # ctrl+z reaches it, /UserUnit's 180 x 180 note included -- and into
        # `booked`, under its serial.
        pages = {m.annot.page for m in marks}
        sent = getattr(done, "sent", {"remove": [], "edit": [], "add": []})
        fresh = {}
        for rec in done.records:
            fresh.setdefault(rec.obj, []).append(rec)
            pages.add(rec.page)
        for index, mark in enumerate(sent["edit"]):
            if index in done.changed:
                records = fresh.get(mark.annot.obj, ())
                self._book(records)
                self._rebase_held(mark.annot, records, edits[index][1])
        for index, mark in enumerate(sent["add"]):
            obj = done.added.get(index)
            records = fresh.get(obj, ())
            rec = next((r for r in records if r.page == mark.annot.page),
                       None)
            if rec is not None:
                self._book(records)
                ours = rec
                if savenet.note_text(rec.contents) \
                        != savenet.note_text(mark.annot.contents):
                    # Another program's text after ours (U1-1): booked as
                    # PdfPane wrote it, so every later check sees theirs as
                    # a change -- the panel's Enter, and ctrl+z (unfit).
                    ours = copy.copy(rec)
                    ours.contents = mark.annot.contents
                self.made.append(ours)
                self.booked[mark.annot.serial] = ours
        for index, mark in enumerate(sent["remove"]):
            if index in done.removed:
                key = identity(mark.annot)
                self.made = [a for a in self.made if identity(a) != key]
                self.unconfirmed.discard(key)
                self.annots_by_page[mark.annot.page] = [
                    a for a in self.annots_by_page.get(mark.annot.page, ())
                    if identity(a) != key]
        self._orphan(done)
        wrote = {}
        for index, mark in enumerate(sent["edit"]):
            if index in done.changed:
                wrote[mark.annot.obj] = edits[index][1]
        unread_adds = {}
        for index, mark in enumerate(sent["add"]):
            obj = done.added.get(index)
            if obj and mark.annot.serial not in self.booked:
                unread_adds[mark.annot.serial] = (
                    ("obj", mark.annot.page, obj), mark.annot)
        self._rebase_panels(fresh, wrote, unread_adds)
        if written and self.view.is_valid():
            # Newly written marks: a later change of the file can move them
            # (0.5).
            self.view.settings().erase("pdf_pane_warned")
        self.pending = [m for m in self.pending
                        if not any(m is k for k in marks)]
        # Nothing written can be taken back by a redo: it would append a
        # second copy of a mark the document already has. Deleting one that
        # is already in the file is a different operation and is not built.
        del self.undone[:]
        # The line that told him to save ("ctrl+s to do it") is false now:
        # the op it named went with this flush and is pending no more.
        # Down with it while it is the current line -- a newer one stays:
        # the orphan's (that op, or another, not written), W1's in-place
        # line, any written during the run. A save that never got here
        # (refused, failed, cannot tell) keeps it: it is still true.
        self.drop_false_save_line()
        # THE WRITE IS DONE HERE. Everything below is bookkeeping and
        # repaint, and NONE of it may reach the caller as an exception:
        # on_pre_save reports one as "could not write the annotations into
        # X -- they are still unsaved", in a MODAL, over a document that
        # has them. Reported from the editor 2026-08-29 -- "an error that
        # it could not be saved, even though it actually saved".
        #
        # A failure past this line is a failure to REFRESH, and the two
        # want opposite things from the reader: a failed write means try
        # again, a failed refresh means the file is fine and the view is
        # not. So they are reported apart, and the traceback goes to the
        # console because the failing line is the thing worth having.
        try:
            self._save_pending()
            if self.view.is_valid() and not self.pending:
                self.view.set_scratch(True)
        except Exception:
            self._refresh_failed(target)
        if into:
            # The tab belongs to the copy from here. Everything keyed by
            # path follows: poll()'s mtime, the remembered reading place,
            # the sweep that finds our tabs after a restart. The view's
            # TARGET is put back by _undivert, which was handed this path --
            # its caption is not, which is the set_name below.
            self.set_path(into)
            # The tool-gone line names the tab's file: the new one now.
            say_tool_gone(self)
            if self.view.is_valid():
                self.view.settings().set("pdf_pane_path", into)
                # The TAB'S NAME as well, which is set explicitly when a
                # document is opened and so does not follow a retarget.
                # Without this the tab kept the original's caption after
                # the copy -- and Sublime's own Save As dialog offers that
                # name next time, so a second Save As proposed overwriting
                # the file the reader had just chosen not to write to.
                #
                # AND A RETARGET AFTER IT, which is not decoration.
                # SET_NAME CLEARS FILE_NAME(). Measured directly in the
                # console 2026-08-29, on an ordinary opened file and on a
                # PdfPane tab alike:
                #
                #     before '...nametest.txt'  ''
                #     after  None               'zzz'
                #
                # Found the hard way first: SublimeLinter's
                # on_post_save_async died on open(None) right after a Save
                # As, in the one hook that runs only when a save actually
                # completes. _open_pdf has always done exactly these two in
                # exactly this order (new_file, set_name, retarget), which
                # is why naming a tab has never broken anything anywhere
                # else in the package -- every other set_name in the
                # package is on a view that has no file to lose.
                #
                # Separate try blocks on purpose: a set_name that succeeds
                # and a retarget that does not would leave the tab with no
                # file at all, which is the very state this repairs.
                # K-CAP's one measured exception, with name_tab: this runs
                # at the post, where a caption on a named tab lost no file
                # state (K2: V312-2, RN-2, RX-4).
                try:
                    self.view.set_name(os.path.basename(into))
                except Exception:
                    pass            # a view is a view, but not always ours
                try:
                    self.view.retarget(into)
                except Exception:
                    pass
        try:
            # The file changed, and we are the ones who changed it. Claim
            # the mtime before returning or poll() sees a changed file and
            # reloads the whole document against our own write -- and the
            # identity with it, or a rename after this save is not followed.
            # Its geometry is the same: the stamp follows (C-5').
            self.stat(by_save=True, text_kept=not any(
                m.annot.kind not in TEXT_FREE_KINDS for m in marks))
            self.geometry_stamp = self.claim
            if self._warning_no_eof and R.ends_with_eof(self.path) is True:
                # The no-%%EOF load line stays true until a save leaves
                # %%EOF at the file's end (EOF 1.4); a read that fails now
                # keeps it until the next landing (C-L12).
                self.warning, self._warning_no_eof = "", False
            # The raster is now stale: mutool draws annotations INTO the
            # page image, so the page has to be rendered again to show what
            # was just written. Dropping the raster is what asks for that.
            self._drop_saved_rasters(pages)
            self.annots_state = "absent"
            self.start_annots()
            self.sync_wanted()
            self.apply_phantoms()
            self.update_status()
        except Exception:
            self._refresh_failed(target)
        return written

    def _check_tool(self):
        """At a save's pre, before any write is attempted (R-TOOLSAVE (b),
        R-TOOLGONE (a), V10-N3): tool_present, a stat or a search. False:
        the tool is gone -- the tab says so, and the save is refused (cause
        "tool gone"). True: whatever a launch saw before, it is there now
        (tool_gone cleared, and the launches' record of it, so the next
        failing launch is said again: the review's F3). None (a WSL tool,
        which only a run can tell): the write is tried -- a WSL tool gone
        writes nothing and its run's ToolGone says the same line, and one
        installed again writes, as the line promises ("then save again").
        The coordinator's call (the review's F1), departing from rev 10.1
        N3's letter, which refused it here on a remembered failure."""
        if getattr(self.backend, "supports_annotations", False) is not True:
            return
        present = tool_present(self.backend)
        if present is False:
            gone = gone_tool(self.backend)
            self.note_tool_gone(gone)
            raise R.ToolGone("%s is gone" % gone.argv[0], gone)
        if present:
            self.tool_works()

    #: R-TOOLGONE: the ToolSpec of this tab's tool while it is gone -- found
    #: at a save's pre or by a launch of kind `file` -- else None. Never
    #: persisted, never sticky (V10-N3).
    tool_gone = None

    def note_tool_gone(self, spec):
        """`spec`, this tab's tool, is gone: the bar says so."""
        if spec is None or self._closed:
            return
        self.tool_gone = spec
        say_tool_gone(self)

    def tool_works(self):
        """THE RULE of tool_gone's lifetime (the tool map's step 6, round 3:
        the reviews' F1, F3, F5): any proof that this tab's tool works
        clears it and forgets its launches' record -- a stat that finds it
        present (the save's pre), a launch of it seen to start
        (launch_seen), a save's write that lands by any route (in place,
        W1's `sh` script, a Save As copy). Only a stat that finds it gone,
        a launch of kind `file` and a write's ToolGone set it."""
        forget_launches(self.backend)
        self.clear_tool_gone()

    def clear_tool_gone(self):
        """This tab's tool is there again (a stat, a launch that started):
        the bar's line goes."""
        if self.tool_gone is not None:
            self.tool_gone = None
            say_tool_gone(self)

    def _check_claim(self):
        """Raise ChangedOnDisk unless the file is the claim (design 2). A
        Viewer that has claimed nothing yet has nothing to compare."""
        if self.claim_gen and file_state(self.path) != self.claim:
            raise R.ChangedOnDisk(
                "%s changed on disk since this tab read it"
                % os.path.basename(self.path))

    def _book(self, records):
        """Put records the flush read from the file in place of the ones
        annots_by_page holds for the same (page, obj), or beside them."""
        for rec in records:
            here = [a for a in self.annots_by_page.get(rec.page, ())
                    if a.obj != rec.obj]
            self.annots_by_page[rec.page] = here + [rec]

    def _rebase_held(self, before, records, written):
        """PdfPane's own edit, written: the script found `before` in the
        file and wrote `written` into it. Every `made` entry and `booked`
        value that held that record -- the same object, any page's entry of
        it (M8, K7), and the same record every field but its contents (M3)
        -- is the record the run read back for its own (page, obj) (M4),
        when that read-back says what PdfPane wrote; that also confirms it
        (`unconfirmed` cleared). Another text there is another program's
        write after ours (U1-1); a read-back with no record on this
        entry's page is another program's move: both kept as they were,
        the next read keeps them unfit. Nothing of the object read back (a
        report cut after SAVED whose re-read failed, U1-2): kept, and
        `unconfirmed`. One held as another record was not the file's
        before this write, and stays as it is."""
        after = {(r.page, r.obj): r for r in records}

        def rebased(held):
            if held.obj != before.obj or not same_record(held, before):
                return held
            if not records:                 # nothing of it read back (U1-2)
                self.unconfirmed.add(identity(held))
                return held
            rec = after.get((held.page, held.obj))
            if rec is None:                 # read back on another page (F2)
                return held
            if savenet.note_text(rec.contents) != savenet.note_text(written):
                return held                 # another program's, after ours
            self.unconfirmed.discard(identity(held))    # confirmed (F3)
            return rec
        self.made = [rebased(a) for a in self.made]
        for serial, held in list(self.booked.items()):
            self.booked[serial] = rebased(held)

    def _unconfirm(self, marks):
        """A save that cannot tell whether it wrote `marks` ("cannot tell",
        "may be damaged"; F4): each op it sent is `unsure`, and every `made`
        entry and `booked` value that held an edited or removed mark's
        record is unconfirmed. The flag is on the op, never on the mark: a
        later op of the same mark was never sent."""
        for mark in marks:
            mark.unsure = True
            if mark.op == "note" and mark.annot.obj:
                # An own note write not read back: an open panel on it, and
                # one opened later, may meet its change at Enter.
                key = identity(mark.annot)
                sent = sent_note_text(
                    mark.text,
                    (settings().get("annotation_author") or "").strip(),
                    settings().get("annotation_edit", "keep"))
                self.written_unread[key] = (self._annots_gen, sent)
                for panel in self.open_panels.values():
                    if self._panel_identity(panel) == key:
                        panel.own_unconfirmed = self._annots_gen
                        panel.own_sent = sent
            if mark.op != "add" and mark.annot.obj:
                for held in self.made + list(self.booked.values()):
                    if held.obj == mark.annot.obj \
                            and same_record(held, mark.annot):
                        self.unconfirmed.add(identity(held))
        self._save_pending()            # the mirror carries `unsure` (C-13)

    def _orphan(self, done):
        """The ops the flush's script could not fit to the file (M6): off
        the pending list -- not onto `undone`, a redo would apply them
        again -- one console line each, with its cause and any typed text,
        and the tab's line once. The tab's line names a cause only when
        every op has it: "unsure" ops PdfPane's own earlier save may have
        changed, "locked" ones the file's locks refuse, the rest changed by
        another program (a page gone included); a mix names none."""
        found = orphan_causes(done)
        if not found:
            return
        for line in orphan_lines(found):
            print(line)
        causes = {cause for _mark, cause in found}
        if causes <= {"page", "other"}:
            line = ("PdfPane: %d of your change(s) no longer fit %s (it was "
                    "changed by another program) -- they were not written; "
                    "the console lists them")
        elif causes == {"locked"}:
            # A lock the file set since the read (hidden-marks rev 3b):
            # neither another program's change claimed nor PdfPane's own.
            line = ("PdfPane: %d of your change(s) touch marks locked in %s "
                    "-- they were not written; the console lists them")
        elif causes == {"unsure"}:
            line = ("PdfPane: %d of your change(s) no longer fit %s "
                    "(PdfPane's own earlier save may have changed it) -- they "
                    "were not written; the console lists them")
        else:
            line = ("PdfPane: %d of your change(s) no longer fit %s -- they "
                    "were not written; the console lists them and why")
        self._set_sync_status(line % (len(found),
                                      os.path.basename(self.path)))

    def _panel_identity(self, panel):
        """The identity a note panel is on: its key, or for a serial key
        the identity of the record its addition was booked as."""
        key = panel.key
        if key and key[0] == "serial" and key[1] in self.booked:
            return identity(self.booked[key[1]])
        return key

    def _rebase_panels(self, fresh, wrote=None, unread_adds=None):
        """A flush that wrote the mark an open note panel is on rebases the
        panel on what it wrote (M10, K5): PdfPane's own write -- an "Edited
        by" line, a claimed date -- is never "another program". `wrote` is
        {edited object: the text written}; the rebase takes a read-back
        only when it holds that text (_rebase_held's test): another
        program's, after ours, stays a change. `unread_adds` is {serial:
        (its identity, the mark sent)} for each addition written with
        nothing read back (R-B). A write read back nowhere flags the panel
        (own_unconfirmed); a rebase on what the file says clears it."""
        wrote = wrote or {}
        unread_adds = unread_adds or {}
        for panel in self.open_panels.values():
            key = panel.key
            if key and key[0] == "serial" and key[1] in unread_adds:
                # Written, its number known, nothing read back (R-B): keyed
                # to its number, its base the addition as PdfPane sent it.
                key, sent_annot = unread_adds[key[1]]
                panel.key = key
                panel.record = sent_annot
                panel.own_unconfirmed = self._annots_gen
                panel.own_sent = sent_annot.contents
                self.written_unread[key] = (self._annots_gen,
                                            sent_annot.contents)
                continue
            if key and key[0] == "serial" and key[1] in self.booked:
                # Written now: the record it was booked as, under its serial
                # still -- so Enter judges what is under its number by it.
                panel.record = self.booked[key[1]]
                panel.contents = panel.record.contents
                panel.own_unconfirmed = None
            if key and key[0] == "obj":
                if key[2] in wrote and not any(
                        rec.page == key[1] for rec in fresh.get(key[2], ())):
                    # Written, nothing of it read back (R-B).
                    panel.own_unconfirmed = self._annots_gen
                    panel.own_sent = wrote[key[2]]
                    self.written_unread[key] = (self._annots_gen,
                                                wrote[key[2]])
                for rec in fresh.get(key[2], ()):
                    if rec.page == key[1]:
                        if key[2] in wrote and \
                                savenet.note_text(rec.contents) \
                                != savenet.note_text(wrote[key[2]]):
                            continue            # another program's, after
                        panel.record = rec
                        panel.contents = rec.contents
                        panel.own_unconfirmed = None

    def _refresh_failed(self, target):
        """Say that the WRITE succeeded and the repaint did not.

        Split out so both halves of the tail say the same thing, and so the
        wording stays away from the word the caller uses for a real write
        failure. The reader's document is not at risk here; their view of it
        is stale, and a reload fixes that.
        """
        print("PdfPane: %s was written, but refreshing the tab afterwards "
              "failed -- the document is fine, the view may need a reload"
              % os.path.basename(target))
        traceback.print_exc()

    def undo_mark(self):
        """Take back the last thing the reader did. Returns it, or None.

        Two kinds of last thing, and they read the same way from the
        outside. An uncommitted action is simply dropped. A mark that has
        already been SAVED cannot be dropped -- it is in the document -- so
        undoing one queues its removal, which the next save carries out.
        That is a write, and writes here happen at save time; the mark is
        struck through in the meantime.
        """
        if self.pending:
            mark = self.pending.pop()
            self.undone.append(mark)
            self._save_pending()
            # A highlight's "ctrl+s to keep it" for the one taken back. A
            # redo never takes an op off the pending list: nothing to do
            # there.
            self.drop_false_save_line()
            if not self.pending and self.view.is_valid():
                self.view.set_scratch(True)
            self.repaint_pages({mark.annot.page})
            self.update_status()
            return mark
        if self.made:
            if identity(self.made[-1]) in self.unfit \
                    or identity(self.made[-1]) in self.unconfirmed:
                # The file no longer has it as it was written (M3, K6): its
                # number may name another mark now. Or PdfPane never
                # confirmed what its last save left of it (`unconfirmed`).
                # Refused, kept.
                return STALE
            if self.refusal(self.made[-1], "remove"):
                return LOCKED           # locked by another program since
            annot = self.made.pop()
            self._push(PendingMark("remove", annot,
                                   base=savenet.note_text(annot.contents)))
            # _push cleared the redo line, which is right: this IS a new
            # action. Undoing it again cancels the removal, and the mark
            # goes back to being saved and untouched.
            return self.pending[-1]
        return None

    def redo_mark(self):
        """Put back what undo took. Returns the action, or None."""
        if not self.undone:
            return None
        if self.undone[-1].stale:
            return STALE                # it does not fit the file (M3, K6)
        if self.undone[-1].op in ("note", "remove") and self.refusal(
                self.undone[-1].annot, self.undone[-1].op):
            return LOCKED
        mark = self.undone.pop()
        self.pending.append(mark)
        self._save_pending()
        if self.view.is_valid():
            self.view.set_scratch(False)
            self.view.settings().erase("pdf_pane_warned")   # a new mark
        self.repaint_pages({mark.annot.page})
        self.update_status()
        return mark

    def _save_pending(self):
        """Mirror the pending marks onto the view's settings.

        rebuild_views() re-runs prepare_view() on a plugin reload, which
        builds a new Viewer -- so anything held only here is lost without a
        word. Settings survive that, and a tab handed to a clone
        (hand_over) carries them across.

        And the save net's line follows it here, on the UI thread, in the
        same task as the change: its count moves with every mark made,
        undone, redone or discarded, and an empty mirror -- a flush that
        succeeded, a discard, an undo of the last one -- takes it away.
        """
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        if not self.view.is_valid():
            return
        items = self.pending_items()
        self.view.settings().set("pdf_pane_pending", items)
        if items:
            keep_marked_dirty(self.view)
        refresh_save_status(self.view)

    def pending_items(self):
        """The pending marks as the mirror holds them: plain values, in the
        one form a reload carries them in too (mark_to_item, C-13). A saved
        mark's identity, the record it was read as and the op's base (M1,
        M3, M5) are what the flush names it by; a pending addition's serial
        (M1)."""
        return [mark_to_item(m) for m in self.pending]

    def _load_pending(self):
        """Take them back after a reload, and restore the modified state
        with them: a dot that disappears is a claim that the work is
        saved."""
        if not self.view.is_valid():
            return
        raw = self.view.settings().get("pdf_pane_pending") or []
        restored = []
        old = 0
        # The op a sync line taken at a hand-over names (take_sync_lines).
        named_at = self._save_line_at
        for index, item in enumerate(raw):
            try:
                mark = mark_from_item(item)
            except (KeyError, TypeError, ValueError) as e:
                debug("dropping an unreadable pending annotation: %s" % e)
                continue
            if mark.op == "add":
                # An old item (before this build) has no serial: it gets
                # one, and is an addition as before (M11).
                if not mark.annot.serial:
                    mark.annot.serial = uuid.uuid4().hex
            elif not mark.annot.obj:
                # An old edit or removal names a saved mark by nothing that
                # identifies it (M11): orphaned at load, its text kept in
                # the console. Matching it by its old key -- contents and
                # the first rect -- is the third key that deleted the wrong
                # mark (round 1).
                old += 1
                print("PdfPane: not written (made by an older PdfPane, "
                      "which named marks by their text): %s on page %d%s"
                      % (mark.annot.kind, mark.annot.page + 1,
                         " -- your text: %s" % json.dumps(mark.text or "")
                         if mark.op == "note" else ""))
                continue
            restored.append(mark)
            if index == named_at:
                self.save_line_mark = mark
        if old:
            self._set_sync_status(
                "PdfPane: %d unsaved change(s) from an older PdfPane cannot "
                "be applied -- the console lists them" % old)
        before = {mark.annot.page for mark in self.pending}
        self._drawn_here(restored + self.undone)
        self.pending = restored
        # Their pages' bands are baked into the html, and _loaded runs this
        # after its first push: drop those memos and redraw, as every other
        # writer of `pending` does. Master's activation dropped every memo
        # and hid the missing drop after the first tab switch; since an
        # activation keeps the memo (refresh_placeholder), it would show
        # only with the page's next raster.
        pages = before | {mark.annot.page for mark in restored}
        if pages:
            self.repaint_pages(pages)
        if restored:
            self.view.set_scratch(False)
            debug("restored %d pending annotation(s)" % len(restored))

    def text_of(self, annot):
        """What an annotation says, counting an edit not yet saved.

        Everything that shows an annotation's text has to ask this rather
        than read `contents`: the tooltip, the panel, the prompt that comes
        back prefilled, and the test for whether it has anything to say at
        all. Reported from the editor -- an edited note went on showing the
        old text everywhere until a save, which is the package telling the
        reader their edit did not happen. The edit is found by the mark's
        object number (M10, K7); a hidden one shows nothing (M3).
        """
        if annot.obj:
            for mark in self.pending:
                if mark.op == "note" and not mark.stale \
                        and mark.annot.obj == annot.obj:
                    return mark.text or ""
        return annot.contents or ""

    def marked_for_removal(self, annot):
        key = identity(annot)
        return key is not None and key[0] == "obj" and any(
            m.op == "remove" and not m.stale and identity(m.annot) == key
            for m in self.pending)

    def annot_at(self, page, x_pt, y_pt):
        """The annotation under a point, or None.

        **Including one the reader has just made and not yet saved.** A mark
        that exists only in the pending list is still a mark they can see,
        and leaving it out meant the menu offered to "add a note here" over
        a note that was plainly there, and offered no way to remove it.
        Reported from the editor, 2026-08-27.

        Last wins, as with links: the later of two overlapping ones is the
        more specific, and a note left on top of a highlight is the thing
        the reader is pointing at. Pending marks are searched after the
        saved ones for the same reason -- they are the newer.
        """
        def under(annot):
            for x0, y0, x1, y1 in annot.rects:
                if x0 <= x_pt <= x1 and y0 <= y_pt <= y1:
                    return True
            return False

        found = None
        for annot in self.annots_by_page.get(page) or ():
            if under(annot) and not self.marked_for_removal(annot):
                found = annot
        for mark in self.pending:
            if mark.op == "add" and not mark.stale \
                    and mark.annot.page == page and under(mark.annot):
                found = mark.annot
        return found

    def _pending_add(self, annot):
        """The pending addition that is `annot`, by its serial, or None."""
        if annot is None or not annot.serial:
            return None
        for mark in self.pending:
            if mark.op == "add" and not mark.stale \
                    and mark.annot.serial == annot.serial:
                return mark
        return None

    def is_pending(self, annot):
        """Is this a mark that has not been written yet?"""
        return self._pending_add(annot) is not None

    def refusal(self, annot, op):
        """The line refusing op ("note" or "remove") on `annot`, or None:
        the file's flags as its read gives `annot`'s record now -- ReadOnly
        refuses both, Locked a removal, LockedContents an edit (ISO 32000-1
        Table 165). A pending addition and a direct dictionary are never
        refused here. The save script refuses a lock set since (found())."""
        if annot is None or not annot.obj \
                or self._pending_add(annot) is not None:
            return None
        locks = next((a.locks for a in self.annots_by_page.get(annot.page)
                      or () if a.obj == annot.obj), annot.locks)
        # A Text is a note, never "text": "that text is locked" read as
        # LockedContents over a note whose text may change (spec check 2).
        noun = ("note" if op == "note" or annot.kind == "Text"
                else annot.kind.lower())
        if locks & R.READ_ONLY:
            return ("PdfPane: that %s is read-only in the file -- it cannot "
                    "be changed" % noun)
        if op == "remove" and locks & R.LOCKED:
            return ("PdfPane: that %s is locked in the file -- it cannot be "
                    "removed" % noun)
        if op == "note" and locks & R.LOCKED_CONTENTS:
            return ("PdfPane: that note's text is locked in the file -- it "
                    "cannot be edited")
        return None

    def changeable(self, annot):
        """May the reader edit or remove `annot`: a pending mark, or one in
        the file with an object of its own. A direct dictionary is shown,
        never changed (M2)."""
        return annot is not None and (bool(annot.obj)
                                      or self.is_pending(annot))

    def resolve(self, key):
        """The mark an identity names now (M10), or None: a pending
        addition by its serial, else the record it was booked as when it
        was written; a saved mark's current record. None too for a pending
        addition gone stale (M3), or one marked for removal (K8): nothing to
        edit. A booked record that no longer fits (unfit) is followed to
        what is under its number now, and the note panel's Enter says what
        that is (same_mark, unchanged)."""
        if key is None:
            return None
        if key[0] == "serial":
            for mark in self.pending:
                if mark.op == "add" and mark.annot.serial == key[1]:
                    return None if mark.stale else mark.annot
            rec = self.booked.get(key[1])
            if rec is None:
                return None
            key = identity(rec)
        for annot in self.annots_by_page.get(key[1]) or ():
            if annot.obj == key[2]:
                return None if self.marked_for_removal(annot) else annot
        return None

    def _show_annot(self, annot):
        """Show an annotation's full text, in a panel.

        **Not a popup**: `show_popup` is placed at a TEXT POINT, and this
        buffer is one line per page, so the only anchor it can be given is
        the top of the page -- off screen exactly when the reader is deep in
        a long page, which is how it was reported from the editor.

        **And not a tab**, which was the first fix. A note is transient: you
        glance at it and carry on reading. A tab has to be closed, it takes
        a slot in the tab bar, and reading twenty annotations leaves twenty
        of them. A panel is dismissed with escape, reuses itself by name, and
        holds selectable text like any other view -- which is the one thing
        the tooltip cannot do.
        """
        window = self.view.window() or sublime.active_window()
        if window is None:
            return
        head = "%s annotation, page %d" % (annot.kind, annot.page + 1)
        # The panel has room the tooltip does not, so the byline is spelled
        # out here -- full month and the time of day, which is what tells
        # two remarks from the same reviewer apart.
        byline = _annot_byline_long(annot)
        heading = [head] + ([byline] if byline else [])
        # As long as the longest line above it. It used to be
        # len(kind) + 18, which was shorter than its own heading for every
        # kind and page number -- a rule that stops before the words do
        # reads as a rendering fault.
        heading.append("-" * max(len(line) for line in heading))
        body = "%s\n\n%s\n" % ("\n".join(heading), self.text_of(annot).strip())
        panel = window.create_output_panel(ANNOT_PANEL, unlisted=True)
        panel.set_read_only(False)
        panel.run_command("pdf_pane_replace", {"text": body})
        panel.set_read_only(True)
        # `replace` leaves the selection over what it wrote, so the note
        # arrived looking highlighted -- reported 2026-08-28. This is a
        # reading surface: nothing is selected until the reader selects it.
        panel.sel().clear()
        panel.settings().set("word_wrap", True)
        panel.settings().set("gutter", False)
        window.run_command("show_panel", {"panel": "output." + ANNOT_PANEL})
        self._set_sync_status("PdfPane: %s annotation -- escape to close"
                              % annot.kind)

    def _deliver_links(self, links, error):
        if error or links is None:
            self.links_state = "failed"
            if not self.backend.supports_links:
                # Not a failure: Poppler has no way to report link
                # rectangles, and saying "could not read links" about a
                # backend that never could is noise in the one place a user
                # goes to find out what is wrong.
                return
            print("PdfPane: could not read links: %s" % (error or "no data"))
            return
        by_page = {}
        for link in links:
            by_page.setdefault(link.page, []).append(link)
        self.links_by_page = by_page
        self.links_state = "ready"
        if by_page:
            self.repaint_pages(set(by_page))

    def click(self, x, y, modifiers=None, button=1, action="auto",
              place=None):
        """A press landed on the page, at layout point (x, y).

        The successor to _navigate, and the difference is the whole of M8:
        **identity comes from the coordinates, not from which anchor was
        hit.** An anchor here is a hit area and a cursor affordance and
        carries nothing else, so it no longer has to be one of a grid of 76
        to 103 per page, each encoding an index -- and it no longer has to
        avoid its neighbours, because overlap is resolved by distance in
        Python instead of by emission order in html.

        Coordinates are LAYOUT units, the caller having converted from the
        window (`view.window_to_layout`), because only the caller has a view.
        Everything from here is arithmetic the pure modules already do.

        `action` is for a caller that already knows what the press means --
        a mouse binding, where the gesture IS the instruction and reading
        modifiers off it would be reading the binding back to itself:

            "auto"    dispatch on the modifiers, which is what a press on
                      an anchor does
            "focus"   focus the pane and stop
            "source"  inverse search at this point, whatever is held

        `place`: the place of the view the press landed in, (x, y) already
        in this tab's layout (Place.window_to_layout); the tab's when None.
        It takes the focus, and a link
        moves it, not the tab (design 2.6, G-e).

        A mousemap is the one caller that reaches here without an anchor:
        measured 2026-08-27, button 2 over a phantom does fire a mousemap,
        with coordinates. So a gesture bound there can act on a point the
        page draws nothing for -- no anchor, and therefore no hand.
        """
        modifiers = modifiers or {}
        # Any press on the page means the reader is looking at this tab, and
        # it happens before anything can decline: with no page-sized anchor
        # left, the text is what carries click-to-focus, so a press that
        # turns out to land on nothing must still focus the pane -- or the
        # clone it landed in.
        place = place or self.tab_place
        place.take_focus()
        self._press_focused = True
        if action == "focus":
            return                          # focusing was the whole point
        if self.layout is None:
            return debug("click before the geometry landed")
        hit = self.layout.point_pt(x, y, self.paper_left())
        if hit is None:
            # Not a failure: above the first page, past the last, in the
            # chrome between two, or beside the paper.
            return debug("click at (%.1f, %.1f) landed off the pages"
                         % (x, y))
        page, x_pt, y_pt = hit
        if self.redrawing(page):
            # The previous build's picture: every link and note is the new
            # build's, at a point the reader sees the old one at. Or a
            # spacer's page (the drawn window): nothing of it is on the
            # screen until the poll draws its block.
            return debug("click on page %d, %s" % (
                page + 1, "still the previous build's" if self.bare(page)
                else "not drawn yet"))
        debug("click -> page %d at (%.1f, %.1f) pt%s"
              % (page + 1, x_pt, y_pt,
                 (" " + "+".join(sorted(k for k, v in modifiers.items() if v)))
                 if any(modifiers.values()) else ""))
        if action == "source" or (modifiers.get("ctrl")
                                  and modifiers.get("shift")):
            return self.inverse_search_at(page, x_pt, y_pt)
        # The annotation is asked FIRST, and the order is the whole of the
        # overlap policy. A note sitting on top of a link used to lose both
        # the tooltip and the press to it, so pointing at a comment opened
        # a browser -- reported 2026-08-28. Following a link by accident is
        # the expensive mistake of the two; reading a note by accident
        # costs a panel. Only annotations carrying text get this far, so a
        # bare highlight over linked text still follows the link.
        annot = self.annot_at(page, x_pt, y_pt)
        if annot is not None and self.text_of(annot).strip():
            # ALWAYS, even for a note the hover showed completely. An
            # anchor is where the hand pointer appears, and a hand is a
            # promise that a press will act -- so a note that can be
            # hovered and not pressed is the same over-promise the
            # page-sized focus band used to make, in miniature. The tab is
            # not a repetition either: its text can be selected and copied,
            # which a tooltip's cannot.
            return self._show_annot(annot)
        index = self._link_at(page, x_pt, y_pt)
        if index is not None:
            return self._follow_link(page, index, place)

    def picture_at(self, page, x_pt, y_pt):
        """The picture a press on `page` at (x_pt, y_pt) means, or None:
        none until the page is scanned, none on a FAILED page, none where
        a layer covers the point -- else the topmost placement whose
        clipped shape holds it, text in front or not (pictures.picture_at;
        design v4.1 10.11). The buffer's records, so a clone's press reads
        the same ones as the tab's."""
        return pictures.picture_at(self.pictures.get(page), x_pt, y_pt)

    def _link_at(self, page, x_pt, y_pt):
        """Index of the document's own link under a point, or None.

        No snapping, deliberately, where a text span gets it: a link's
        rectangle is the author's, not ours, and following a link the reader
        pressed *beside* would send them somewhere they did not choose.
        Text has no such cost -- the worst a snapped span does is open the
        source one line off.

        The last link wins where two overlap, which keeps the rule the
        emission order used to express: the more specific rectangle is
        written later.
        """
        found = None
        for i, link in enumerate(self.links_by_page.get(page) or ()):
            x0, y0, x1, y1 = link.box
            if x0 <= x_pt <= x1 and y0 <= y_pt <= y1:
                found = i
        return found

    def text_near(self, page, x_pt, y_pt):
        """Is there text under this point? True, False, or None for unknown.

        A menu has to answer synchronously -- it is drawn on the press --
        and reading a page's text takes a subprocess and a thread. This
        looks at the row geometry the index already keeps, which is enough
        to tell text from blank paper without knowing a single word of it.

        NONE, not False, while a page is still being indexed. The index
        builds in the background, so a page can be on screen before its
        boxes exist; answering False there would hide the Copy entries on a
        freshly opened document and put them back seconds later, which
        looks broken in exactly the way an empty menu does. The caller
        shows the entry and lets the copy itself report an empty answer.
        """
        boxes = self.line_boxes.get(page)
        if boxes is None:
            return None                 # not indexed YET, which is not "no"
        # An empty array is a page that WAS indexed and has no text on it --
        # a scanned page, a full-page figure. `not boxes` treated that as
        # unknown and showed every entry, which is the one case where the
        # answer is most certainly no.
        return pdftext.span_at(boxes, x_pt, y_pt) is not None

    def indexing(self, page):
        """Is `page` waiting for an index that is being built right now?

        The truth behind the menu's "Indexing ..." row (design v4.1 10.10),
        which must be said only while it holds. A page is indexed once it is
        a KEY of line_boxes: a page indexed with no text on it holds an
        empty array, and a falsy test (`inverse_search_at`'s `if boxes`)
        would call every blank or scanned page of a delivered chunk
        "indexing" for as long as the later chunks build. And nothing is
        waited for after a failed index, before one starts, or on a backend
        that reads no structured text, whose index can only fail. Nor while
        the reads gate is closed -- every state of the declined-reload rule
        but `claimed` (`changed`, `writing`, `reloading`, `gone`), and
        paused: nothing reads the file then, so the index does not move,
        and the row would promise what does not come (the coordinator's
        call under his severity rule, 2026-11-13); it is said again once
        reads resume.
        """
        return (self.reads_open
                and self.backend.supports_stext
                and self.index_state == "building"
                and page not in self.line_boxes)

    def scan_coming(self, page):
        """Is `page`'s picture scan still to come, its index in hand? The
        truth behind the menu's "Indexing ... page N: Image follows" (his
        decision of 2026-11-13: to him the scan is indexing too), said only
        while it holds -- the scan's queue's own rule (ScanQueue.eligible,
        take) for the page:
          * Image can show here at all (pictures_possible), and this Viewer
            is open with its reads gate open: no scan runs in `changed`,
            `writing`, `reloading` or `gone`, while paused, or once closed
            (_scan_claimed);
          * the page's index chunk has landed, or the index failed (the
            queue takes every page then); a page still waiting for its
            chunk is indexing()'s;
          * the page is neither scanned nor FAILED (pictures), nor one the
            render failed, which the scan never takes;
          * and its chunk is wanted: a page of it is in some view's window
            (the queue's order), as the pressed page is.
        Read on the UI thread, as indexing() is."""
        if self._closed or not self.reads_open \
                or not pictures_possible(self.backend):
            return False
        if page not in self.line_boxes and self.index_state != "failed":
            return False
        scan = self._scan
        if page in scan.states or page in scan.render_failed:
            return False
        chunk = page // scan.chunk
        return any(wanted // scan.chunk == chunk for wanted in scan.order)

    def inverse_search_at(self, page, x_pt, y_pt):
        """A press at a point in stext units: open the .tex that made it.

        The point is snapped onto the nearest span first, which is what
        closes the gaps a drawn target could never close -- see
        `pdftext.span_at`. A press that snaps onto nothing is blank paper,
        a margin or a figure, and says so rather than asking synctex about
        a coordinate no glyph has.
        """
        if not self.sync_usable():
            if self.has_sidecar():
                # Only the tool stands in the way (the load's probe found it
                # absent): say why, the setting named or the not-installed
                # text, never the document (re-check RC1).
                return self._sync_missing_tool(loud=True)
            return self._set_sync_status(
                "PdfPane: SyncTeX is not available for this document")
        # An explicit action (Call 1): in the declined state it asks, and
        # the new build's sidecar is never asked about the old pages.
        if not self.disk_allows("look up the source"):
            return
        boxes = self.line_boxes.get(page)
        if boxes is None:
            # Not indexed: "yet" only while an index is coming (F5, B1).
            if self.indexing(page) or isinstance(self._reload_hold, tuple):
                return self._set_sync_status(
                    "PdfPane: that page is not indexed yet")
            if self.index_state == "failed" or self._reload_hold == "failed":
                return self._set_sync_status(
                    "PdfPane: the text of this document could not be read, "
                    "so inverse search is unavailable -- reload to try "
                    "again")
            return self._set_sync_status(
                "PdfPane: that page is not indexed -- a search starts the "
                "index")
        # An empty array is a page indexed with no text on it (F5).
        index = pdftext.span_at(boxes, x_pt, y_pt) if boxes else None
        if index is None:
            return self._set_sync_status(
                "PdfPane: no text there -- inverse search needs a line")
        rect = boxes[index * 4:index * 4 + 4]
        box = self.layout.boxes[page]
        sx, sy = synctex.probe_point_at(box, rect, x_pt, y_pt)
        debug("asking synctex about page %d at (%.1f, %.1f) pt "
              "(span %d of %d)" % (page + 1, sx, sy, index, len(boxes) // 4))
        self._set_sync_status("PdfPane: looking up the source...", hold=True)
        threading.Thread(target=self._run_inverse, daemon=True,
                         args=(self.doc_gen, page, sx, sy,
                               self._held_line_dropped())).start()

    def _navigate(self, href):
        """A hotspot was clicked.

        Targets are path segments carrying integers and nothing else: '?' is
        rewritten to '/' in transit, so there is no query string to escape
        into, and a path in the href would split on its own separators. The
        two integers are enough -- inverse search gets the filename back from
        synctex, it never travels in the link.
        """
        # Printed unconditionally, because the only thing worse than a
        # hotspot that does nothing is a hotspot that does nothing quietly:
        # from the outside, "the click never arrived" and "the click arrived
        # and was dropped" look identical, and they have opposite fixes.
        debug("click -> %s" % href)
        if href == CLICK_HREF:
            # The second half of one press: minihtml has already run
            # PdfPanePageClickCommand with the event, and is now calling the
            # callback with the href alone. Measured -- see CLICK_HREF.
            #
            # take_focus() and nothing else, deliberately, and only when the
            # command did not run: it is here for the build where it does
            # not, where it is the difference between a page that focuses
            # and a page that is quietly dead. Anything more would happen
            # twice. When the command did run, it focused the view the press
            # landed in, the tab or a clone of it, which on_navigate cannot
            # tell: a second take_focus() here pulled the keyboard back to
            # the tab after a link in a clone (NO-CLONE2 on b00ccb3, F5).
            debug("...and again through on_navigate, which carries no "
                  "position -- the command above is the one that acted")
            if self._press_focused:
                self._press_focused = False
                return None
            return self._pressed_place().take_focus()
        parts = href.split("/")
        if len(parts) != 3:
            return debug("ignored, not a 3-part target")
        try:
            int(parts[1])                   # the page: an integer too
            index = int(parts[2])
        except ValueError:
            return debug("ignored, not a numeric target")
        # Any press on the page means the reader is looking at this tab.
        self.tab_place.take_focus()
        if parts[0] == "pdfpane:focus":
            return                          # focusing was the whole point
        if parts[0] == "pdfpane:probe":
            bands = self.probe[1] if self.probe else []
            label = bands[index][1] if index < len(bands) else "?"
            message = "PdfPane: CLICK TEST -- pressed %s (%s)" % (
                ("the %s band" % PROBE_COLOURS[index % len(PROBE_COLOURS)])
                if len(bands) <= 4 else "band %d of %d" % (index, len(bands)),
                label)
            print(message)
            return self._set_sync_status(message)
        debug("ignored, unknown target scheme %r" % parts[0])

    def _pressed_place(self):
        """The place a press that only on_navigate saw came from (review
        F3): a hidden tab holds no press (rig fs-links), so with the tab not
        in sight it came from a view of the buffer that is, and with exactly
        one such view that one takes the focus -- inside the selection it is
        part of. Else the tab, as before."""
        if not in_sight(self.view):
            shown = [place for place in self.live_places()
                     if not place.tab and in_sight(place.view)]
            if len(shown) == 1:
                return shown[0]
        return self.tab_place

    def _follow_link(self, page, index, place=None):
        links = self.links_by_page.get(page) or []
        if not (0 <= index < len(links)):
            return
        link = links[index]
        if link.target is not None:
            # The view the press landed in moves, with a back entry there
            # (design 2.6a).
            (place or self.tab_place).goto(link.target + 1)
            return
        # target is None for two very different things: a genuine external
        # URI, and a named destination that resolveLink could not place --
        # a dangling \ref, which every draft has. Handing the second to a
        # browser opens a search for "#nameddest=fig:missing", so only
        # schemes that mean something outside the document get shelled out.
        uri = link.uri or ""
        scheme = uri.split(":", 1)[0].lower() if ":" in uri else ""
        # A line about this press: in the view it came from (F-STATUS).
        place = place or self.tab_place
        if scheme not in ("http", "https", "mailto", "ftp", "ftps"):
            place.set_status(
                "pdfpane_err",
                "PdfPane: that cross-reference does not resolve (%s)"
                % (uri[:60] or "no target"))
            return
        # Ask before following it, by his choice ("Keep the box",
        # 2026-12-01). The link's hover already shows where it goes -- its
        # `title` carries the host (_link_label) -- so the box is not here
        # for want of a preview: it is the one step between a press and a
        # browser opening at an address a document's author chose.
        window = self.view.window() or sublime.active_window()
        if window is not None and not pdfpane_modal(
                self.view.buffer_id(), sublime.ok_cancel_dialog,
                "Open this link?\n\n%s" % uri, "Open"):
            return self._set_sync_status("PdfPane: link not opened")
        import webbrowser
        try:
            webbrowser.open(uri)
        except Exception as e:
            print("PdfPane: could not open %s: %s" % (uri, e))
            place.set_status("pdfpane_err", "PdfPane: could not open %s%s"
                             % (uri, declined.reason(e)))

    # -- SyncTeX -----------------------------------------------------------

    def sync_enabled(self):
        return bool(settings().get("synctex", True))

    @property
    def sync_absent(self):
        """The load's probe found no synctex -- in the probe cache's current
        generation only: after a settings change (forget_synctex) it is
        unknown again, and the next worker lookup probes (v3.15)."""
        return (self.__dict__.get("_sync_absent", False)
                and self.__dict__.get("_sync_absent_gen")
                == synctex_generation(self.path))

    @sync_absent.setter
    def sync_absent(self, value):
        self._sync_absent = bool(value)
        self._sync_absent_gen = synctex_generation(self.path)

    def has_sidecar(self):
        """Does this document have SyncTeX data beside it that PdfPane may
        use -- what decides Find All's link column (find-all 8.2, v3.15,
        L7). Not sync_usable(), which turns False once the load's probe
        found no tool, and would leave neither column nor note."""
        return (self.sync_enabled() and self.backend.supports_stext
                and self.sync_sidecar is not None)

    def tool_absent(self):
        """Is synctex known to be absent: the probe's cache says so, or the
        load's own probe found none (v3.15, L7). Reads the cache only."""
        return self.sync_absent or synctex_known(self.path)[0] == "absent"

    def sync_usable(self):
        """Could inverse search work here at all?

        Four conditions, and the last is what keeps this off for every PDF
        that is not a LaTeX build: there has to be synctex data beside the
        file. The sidecar is looked up once per load rather than per
        repaint -- page_bands runs for every page of every rebuild.
        """
        return (self.sync_enabled() and
                self.backend.supports_stext and
                not self.sync_absent and
                self.sync_sidecar is not None)

    def find_sidecar(self):
        """Remember whether this document has synctex data. Cheap; two stats."""
        self.sync_sidecar = synctex.newest_sidecar(self.path)
        return self.sync_sidecar

    # -- rule R: is the SyncTeX data this build's? (synctex.verdict) -------

    def _shown_build(self):
        """(seq, built_ns, pages, claim) of the build on screen, or None when
        a claim landed while it was read (a torn snapshot is no verdict).
        Plain attribute reads, so any thread may take it."""
        seq = self._build_seq
        layout = self.layout
        pages = len(layout.boxes) if layout is not None else 0
        shown = (seq, self.built_ns, pages or None, self.claim)
        return shown if self._build_seq == seq else None

    def sync_verdict(self, sidecar=None):
        """Rule R's verdict, (stale, said, sure), on the SyncTeX data beside
        this PDF -- `sidecar`, else the one synctex would read -- for the
        build on screen. On a WORKER thread only: it reads the sidecar (once
        per version) and, once per build, the PDF's head and TeX's log.
        Kept as `shown_verdict`, the one thing the UI thread reads of it."""
        shown = self._shown_build()
        sidecar = sidecar or synctex.newest_sidecar(self.path)
        if shown is None or sidecar is None:
            return False, "", False
        seq, built, pages, claim = shown
        found = synctex.verdict(sidecar, pages, built,
                                *self._build_facts_at(shown))
        if seq == self._build_seq:
            self.shown_verdict = (seq, pages, found)
        return found

    def _build_facts_at(self, shown):
        """(mark, receipt) of the build `shown` names: read once, at its
        claim, and kept with it -- our own save (an incremental append, the
        first bytes untouched) keeps them. (None, None) while the file on
        disk is not the claim: each arm that needs them falls through."""
        seq, _built, _pages, claim = shown
        held = self._build_facts
        if held is not None and held[0] == seq:
            return held[1]
        facts = synctex.build_facts(self.path, claim)
        if facts is None:
            return None, None
        if seq == self._build_seq:
            self._build_facts = (seq, facts)
        return facts

    def shown_stale(self):
        """The worker's last verdict on the build on screen, for the UI
        thread (Find All's link scope): stale or not, nothing read. A
        verdict of another build, or none yet, is not stale."""
        held = self.shown_verdict
        layout = self.layout
        pages = len(layout.boxes) if layout is not None else 0
        return bool(held is not None and held[0] == self._build_seq
                    and held[1] == (pages or None) and held[2][0])

    def warm_sync(self):
        """At a load and a reload (UI thread): the worker reads the verdict
        now -- the sidecar's facts, and the build's head mark and receipt
        at its claim, before a later build rewrites the log -- so Find
        All's first list has its link scope and a rebuild in flight is
        judged against facts already cached."""
        if not self.has_sidecar():
            return

        def warm():
            try:
                self.sync_verdict()
            except Exception:
                traceback.print_exc()
        threading.Thread(target=warm, daemon=True).start()

    def _set_sync_status(self, text, hold=False, places=None):
        """Its own status key, so it composes with the page/zoom line.

        AND IT GOES AWAY. Forty-one call sites write this key and exactly
        one of them passes "" -- `_drop_text`, reached only from `reload()`
        -- so *"that is not on a page"* or *"copied 34 characters"* sat in
        the bar until the document was rewritten on disk, which for a PDF
        nobody is building is never. A status line that never clears stops
        being read, which costs the messages that matter.

        The generation stamp is `flash_at`'s, which solves the same problem
        for the SyncTeX band: capture a number before the timeout, compare
        it when the timeout fires, and a later message cancels an earlier
        expiry without any timer bookkeeping.

        `hold` is for the few that describe a STATE rather than an event --
        "reading the text...", a warning that is still true -- which must
        stay until something replaces them.

        `places`: the views an act's line belongs to (Place._set_sync_status:
        the one it came from); by default every view of the buffer, so a
        command run in a clone says its line where he is.

        A retired generation writes none (the plugin-reload review's F1):
        its code that goes on after one of our modals returns, a plugin
        reload nested inside that modal (V9-4), would say its line after
        shutdown's erase (sync_erase_all), and its expiry never runs.
        """
        if sublime.retired or not self.view.is_valid():
            return text
        for place in places if places is not None else self.live_places():
            if text:
                place.set_status("pdfpane_sync", text)
            else:
                place.erase_status("pdfpane_sync")
        self.sync_status_gen += 1
        if text and not hold:
            gen = self.sync_status_gen
            sublime.set_timeout(
                lambda: self.clear_sync_status(gen), SYNC_STATUS_MS)
        return text

    def clear_sync_status(self, gen=None):
        """Take the message down, unless a newer one has replaced it. After
        a hand-over the line on the heir is its Viewer's, under this one's
        stamps (take_sync_lines): this one's clears -- its expiry, its
        Reload's answer -- go on to it, gated by the same generation."""
        if gen is not None and self._sync_heir is not None:
            self._sync_heir.clear_sync_status(gen)
        if gen is not None and gen != self.sync_status_gen:
            return
        # An orphan (its tab closed with no hook, its view gone) still
        # clears its clones' places: the heir it hands on to later takes
        # what stands there (take_sync_lines), and an expiry or a dropped
        # answer lost here would leave the line for good.
        for place in self.live_places():
            if not place.tab or self.view.is_valid():
                place.erase_status("pdfpane_sync")

    def _held_line_dropped(self):
        """For the held line just said ("looking for the word...", "reading
        the text...", "reading page N...", "looking up the source..."):
        what takes it down when its read's answer is dropped (_post's
        `dropped`). It has no expiry, and only that answer ended it: after a
        hand-over the answer comes to the closed Viewer, whose doc_gen moved
        at close, or to an orphan whose view is gone, and the line stood on
        the heir for good. Gated by its generation, so a newer line stays;
        through the hand-over's pass-on (clear_sync_status) it reaches the
        heir."""
        held = self.sync_status_gen
        return lambda: self.clear_sync_status(held)

    def take_sync_lines(self, old):
        """A hand-over (finish_hand_over): the heir's view still shows the
        sync line `old` -- the Viewer that let go of it -- said there, and
        that line is still true or false as it was: "ctrl+s to do it" for an
        op still pending, "reloading" while the read runs. So this Viewer,
        the heir's, carries it on instead of erasing it: it continues
        `old`'s generation and takes the save line's stamp and op, so a
        save, ctrl+z or Discard here that takes that op off the list takes
        the line down (drop_false_save_line) as on a tab with no hand-over,
        and a newer line is never taken down; `old`'s own expiry and its
        Reload's answer (its read runs on, and its answer comes to `old`)
        go on to here (clear_sync_status). The op is found in this Viewer's
        list by its index in the mirror the heir was handed (_give_keys:
        `old`'s list, in order), once _load_pending reads it. Remove's undo
        stamp (`mark_line_gen`) is not taken: the heir has no undo history
        of `old`'s, and undo's clear by it takes down a line still true
        (the review's F3). Only while this Viewer has written no line of
        its own: one it wrote is on the heir already, in its own numbering.
        """
        if self.sync_status_gen != 0:
            return
        self.sync_status_gen = old.sync_status_gen
        self.save_line_gen = old.save_line_gen
        named = old.save_line_mark
        self._save_line_at = next((index for index, mark in enumerate(
            old.pending) if mark is named), None)
        old._sync_heir = self

    def set_find_status(self, text):
        """What the find panel answers, on FIND_STATUS_KEY, and it goes away.

        A keyed status rather than sublime.status_message, because the find
        wiring parks a non-empty selection a tick later and Sublime writes
        "N characters selected" over the transient line -- the same writer
        write_buffer had to be taught about. Its own key, for the reason at
        FIND_STATUS_KEY. Public, unlike _set_sync_status: this is what the
        panel's commands in pdfpane.py are meant to call.
        """
        if not self.view.is_valid():
            return text
        self.say(FIND_STATUS_KEY, text)
        self.find_status_gen += 1
        gen = self.find_status_gen
        sublime.set_timeout(lambda: self.clear_find_status(gen),
                            FIND_STATUS_MS)
        return text

    def clear_find_status(self, gen=None):
        """Take it down, unless something was written on the key since --
        an event line or the search's line, both bump the gen -- or this
        Viewer may no longer write (_live: a closed Viewer's timer must not
        erase the line of the Viewer its view has now). The search's line
        is not said again: the bar shows no find line until the next
        write (stale find line, R2.1)."""
        if gen is not None and gen != self.find_status_gen:
            return
        if self._live():
            self.unsay(FIND_STATUS_KEY)

    def prepare_sync(self, at_load=False):
        """Ask whether synctex is there, for a document that can use it.

        The document has to have synctex data beside it, and `synctex` has
        to be on the machine, which is a subprocess to find out -- so it
        happens on a thread. What it answers decides "SyncTeX ready" (said
        only when the probe found synctex) and marks the tool absent.

        `at_load` is the open (_loaded): it asks once, when the probe's
        cache is "unknown", whatever the index's state. Since 2026-08-29
        the open starts the text index first, for every document, so the
        index_state gate below silently stopped the load from asking at
        all (the rig's tool-trouble run, 9a; restored by the coordinator's
        call). Any other caller (restyle_all) asks only while the index is
        "absent", as before: never a second ask after a failed probe.

        Was `arm_hotspots`, and the name was the misleading part: nothing is
        armed and nothing is drawn. What this readies is the geometry a
        press is resolved against.
        """
        if not self.sync_usable():
            return
        if at_load:
            if synctex_known(self.path)[0] != "unknown":
                return
        elif self.index_state != "absent":
            return
        gen = self.doc_gen

        def probe():
            generation = synctex_generation(self.path)
            state = synctex_probe(self.path)[0]
            self._post(gen, lambda: self._sync_ready(state, generation))

        threading.Thread(target=probe, daemon=True).start()

    def _sync_ready(self, state, generation=None):
        """The load's probe answered: "present" starts the index, "absent"
        marks the tool absent -- for the probe cache's `generation` it was
        asked in; a FAILED probe is neither -- nothing is concluded from
        it, and the next use probes again (v3.15, L3)."""
        if state is True or state is False:     # the old callers' bool
            state = "present" if state else "absent"
        self.sync_absent = state == "absent"
        if generation is not None:
            self._sync_absent_gen = generation
        if state == "present":
            self.start_index()
            # The index may have ended before the probe answered.
            self._say_sync_ready()

    def _say_sync_ready(self):
        """'SyncTeX ready', once per index: nothing about the window says
        this became available, so one line when it actually does -- the
        index complete with text, inverse search usable, and the probe
        having found synctex. A tool the probe found absent, or has not
        answered for yet, is not "ready" (the rig's tool-trouble run, 9a);
        the load asks (prepare_sync), and whichever of the two ends last
        says it."""
        if self._sync_ready_said or self.index_state != "complete" \
                or not self.has_text or not self.sync_usable() \
                or synctex_known(self.path)[0] != "present":
            return
        self._sync_ready_said = True
        self._set_sync_status(
            "PdfPane: SyncTeX ready -- right-click a line and choose "
            "\"Open the source of this line\"")

    def start_index(self):
        """Read the whole document's text in the background.

        Started when a document opens, for all of them. Inverse search
        needs it before the reader clicks, because the click targets are
        phantoms and have to already be on the page; the right-click menu
        needs it to tell text from blank paper; and search no longer waits
        for it. It used to run only where synctex data existed, and the
        menu could not gate itself on the documents it skipped.

        Idempotent -- it declines unless the state is "absent" -- so the
        older callers can still ask without checking.
        """
        if self.index_state != "absent" or not self.layout:
            return
        self._begin_index()
        with self.text_cond:
            self._text_wake = True
            self.text_cond.notify()

    # -- forward search ----------------------------------------------------

    def forward_search(self, tex_path, line, column=1, retry=True,
                       loud=False, tell_source=None):
        """Show where a .tex line was typeset. Called on the UI thread.

        The subprocess is not run here: synctex is fast (2-3 ms on the
        fixture) but it is still a process spawn, and on Windows it is a
        wsl.exe spawn, which is not.

        `tell_source`: the command's teller (forward_press), which puts
        every answer on the view the press came from as well; None for
        every other caller.
        """
        if not self.sync_enabled():
            return self._forward_line(
                "PdfPane: SyncTeX is off -- set \"synctex\" to true to use it",
                tell_source)
        tex_path = os.path.normpath(os.path.abspath(tex_path))
        threading.Thread(target=self._run_forward, daemon=True,
                         args=(self.doc_gen, tex_path, max(1, int(line)),
                               int(column), bool(retry),
                               bool(loud), tell_source)).start()

    def _forward_line(self, text, tell_source=None, console=False):
        """A forward search's answer: the PDF's line as every sync line, and
        the same text on the view the press came from. `console`: the line
        is printed as well -- for the answers no other part prints (not
        part of, not in the data, nothing for: his 'ok, write the console
        line', 2026-11-23), as every failure already prints its own."""
        if console:
            print(text)
        self._set_sync_status(text)
        if tell_source is not None:
            tell_source(text, self)
        return text

    def _run_forward(self, gen, tex_path, line, column, retry, loud=False,
                     tell_source=None):
        # Everything in here can raise: wsl_to_win refuses a path it cannot
        # map, the subprocess can die, the parse can meet anything. An
        # unguarded exception on a worker thread is a console traceback and a
        # keypress that did nothing, which is the worst of both.
        try:
            spec = synctex_tool(self.path)
            if spec is None:
                return self._post(gen, lambda: self._sync_missing_tool(
                    loud, tell_source))
            sidecar = synctex.newest_sidecar(self.path)
            if sidecar is None:
                return self._post(gen, lambda: self._sync_no_data(
                    loud, tell_source))
            stale, said, _sure = self.sync_verdict(sidecar)
            # The `-i` path (design findpdf rev 3.1, 4.4): to_tool first,
            # for R-GUARD, in every case; then today's argument where it
            # already names an Input, else the literal Input rule L matches
            # -- a `\input{../…}` file and a case alias land (X-DOTDOT),
            # where synctex answered "is not part of". The Inputs come from
            # the version cache rule R's verdict just filled.
            tool_tex = to_tool(spec, tex_path, self.path)
            argument = synctex.jump_spelling(
                synctex.sidecar_inputs(sidecar), tex_path, tool_tex,
                sidecar)
            out, error = run_synctex(
                spec, ["view",
                       "-i", synctex.view_argument(line, column, argument),
                       "-o", to_tool(spec, self.path)])
            records = synctex.parse_view(out)
            untagged = synctex.no_tag(out)
        except Exception as e:
            message = declined.said_text(e)
            _console_detail(message)
            return self._post(gen, lambda: self._forward_line(
                "PdfPane: SyncTeX failed%s" % declined.reason(message),
                tell_source))
        # The reload this search was pressed for may have landed while
        # synctex was running. Ask again against the document that is now
        # loaded, once, rather than dropping the keypress in silence.
        again = (lambda: self.forward_search(
            tex_path, line, column, retry=False,
            tell_source=tell_source)) if retry else None
        # The teller last and by position: probes that stand in for
        # _forward_done take its arguments as *args.
        self._post(gen, lambda: self._forward_done(
            tex_path, line, records, untagged, error, stale, said,
            tell_source),
            on_stale=again)

    def _post(self, gen, callback, on_stale=None, late_line=True, *,
              dropped=None):
        """Run `callback` on the UI thread if the document has not moved on.

        `on_stale` is for the one case where "the document reloaded while we
        were asking" is not a reason to drop the answer: a forward search is
        usually pressed *because* the file was just rebuilt, and losing it to
        that race produces nothing at all -- no jump, no error, no status.

        `late_line` False for work that answers nothing he pressed (the
        index's re-pick): K-8's late line would be false for it.

        `dropped`, for work whose held line waits for this answer
        (_held_line_dropped): called instead when the answer is dropped --
        its view gone, or the document moved on with no `on_stale`.
        """
        def guarded():
            # A closed Viewer answers nothing and asks nothing again: its
            # doc_gen moved at close, and on_stale re-ran a forward search
            # on it, a second synctex run for a tab that is gone (the exit
            # sweep's E3). `dropped` still takes its held line down, which
            # after a hand-over stands on the heir (_held_line_dropped).
            if self._closed or not self.view.is_valid():
                if dropped is not None:
                    dropped()
                return
            if gen == self.doc_gen:
                callback()
            elif on_stale is not None:
                on_stale()
            elif dropped is not None:
                dropped()
        # The answer to something he pressed: it says so if it comes after
        # this generation stopped (round-2 F2 (b)).
        sublime.set_timeout(guarded, 0, late_line=late_line)

    # Reported once per tab per reason. A command the user pressed that
    # cannot work deserves more than a status line -- the whole of the first
    # round of "it does nothing" was this message going unread -- but the
    # same message on every keypress would be worse than useless.
    def _sync_cannot(self, key, short, long, loud, tell_source=None):
        self._forward_line(short, tell_source)
        # One "PdfPane:" on the console line: a text that starts with its
        # own "PdfPane ..." gets none added (the rig's tool-trouble run).
        line = long.replace("\n", " ")
        print(line if line.startswith("PdfPane ") else "PdfPane: " + line)
        if loud and key not in self._sync_told:
            self._sync_told.add(key)
            pdfpane_modal(self.view.buffer_id(), sublime.error_message,
                          long)

    def _sync_missing_tool(self, loud=False, tell_source=None):
        """No synctex to run: "not found" only when the probe found none; a
        probe that FAILED says so, and is asked again next time (L3); a set
        synctex_path that does not work says that, never "not found" or
        "set synctex_path" (R3-7)."""
        failure = synctex_failure(self.path)
        if failure is not None and synctex_known(self.path)[0] != "absent":
            _console_detail(failure)
            return self._forward_line(
                "PdfPane: SyncTeX failed%s" % declined.reason(failure),
                tell_source)
        refusal = synctex_refusal(self.path)
        if refusal is not None:
            return self._sync_cannot(
                "tool",
                "PdfPane: %s%s" % (R.tool_trouble([refusal]),
                                   R.SEE_SYNCTEX_STATUS),
                "PdfPane cannot do LaTeX synchronisation: %s\n\nRun "
                "\"PdfPane: SyncTeX status\" for the details."
                % R.trouble_lines([refusal]), loud, tell_source)
        self._sync_cannot(
            "tool",
            "PdfPane: synctex was not found -- install it or set "
            "\"synctex_path\"",
            "PdfPane cannot do LaTeX synchronisation: the `synctex` program "
            "was not found.\n\nIt ships with TeX Live and MiKTeX. If it is "
            "installed somewhere unusual, set \"synctex_path\" in the "
            "PdfPane settings.\n\nRun \"PdfPane: SyncTeX status\" for the "
            "details.", loud, tell_source)

    def _sync_no_data(self, loud=False, tell_source=None):
        base = os.path.splitext(os.path.basename(self.path))[0]
        self._sync_cannot(
            "data",
            "PdfPane: no SyncTeX data beside %s -- rebuild with -synctex=1"
            % os.path.basename(self.path),
            "There is no SyncTeX data for %s.\n\nNeither %s.synctex.gz nor "
            "%s.synctex exists beside it, which means the document was built "
            "without -synctex=1. Add that flag to your build (pdflatex "
            "-synctex=1, or latexmk -synctex=1), rebuild, and try "
            "again.\n\nRun \"PdfPane: SyncTeX status\" for the details."
            % (os.path.basename(self.path), base, base), loud, tell_source)

    def _forward_done(self, tex_path, line, records, untagged, error, stale,
                      said, tell_source=None):
        name = os.path.basename(tex_path)
        # Computed before the branches, not after: a stale sidecar is the
        # commonest cause of "not part of this document" and of an empty
        # result, and telling someone their PDF is the wrong one when the
        # code already knows the synctex file is another build's sends them
        # looking in the wrong place. Rule R's words (synctex.stale_words).
        note = synctex.stale_words(synctex.NOTE, stale, said)
        if error:
            # A failed run (run_synctex's rule, v3.15): never parsed as an
            # answer.
            _console_detail(error)
            return self._forward_line(
                "PdfPane: SyncTeX failed%s" % declined.reason(error),
                tell_source)
        if untagged is not None:
            # The one machine-readable "this file is not part of this
            # document" signal synctex gives, and it arrives on stdout with
            # exit 0 like everything else. These three answers print their
            # line too: nothing else does, and a press he did not watch
            # left no trace once the 6 s line was gone.
            if stale:
                return self._forward_line(
                    "PdfPane: %s is not in the SyncTeX data%s"
                    % (name, note), tell_source, console=True)
            return self._forward_line(
                "PdfPane: %s is not part of %s -- is this the right PDF?"
                % (name, os.path.basename(self.path)), tell_source,
                console=True)
        if not records:
            # `view` snaps to the nearest thing it knows and answers exit 0
            # even for a comment line, so an empty result really does mean
            # the document has nothing for this file at all.
            return self._forward_line(
                "PdfPane: SyncTeX has nothing for %s:%d%s"
                % (name, line, note), tell_source, console=True)
        if not self.layout or not self.n_pages():
            # A tab that exists but has no geometry yet would clamp every
            # page to 1 and announce it, which reads as an answer.
            return self._forward_line(
                NOT_READY["loading"] % os.path.basename(self.path),
                tell_source)
        record = records[0]
        page = max(0, min(record.page - 1, self.n_pages() - 1))
        rect = synctex.record_box(record, self.layout.boxes[page])
        self.tab_place.push_history()
        # The band and the line come with the landing, or not at all
        # (design 3, 2.4): into a view Sublime has not laid out yet they
        # wait for it, and a reload in between drops them -- they would
        # name a page of the document before it.
        gen = self.doc_gen

        def landed():
            if gen != self.doc_gen:
                return
            if rect is not None:
                self.flash_at(page, rect)
            self._forward_line("PdfPane: %s:%d is on page %d%s"
                               % (name, line, page + 1, note), tell_source)
        self.reveal_rect(page, rect, landed)

    def reveal_rect(self, page, rect, then=None):
        """Scroll so a rectangle on a page is in the upper third of the view.

        Two things beyond the obvious, both because a forward search is
        usually the first thing that happens to a tab:

        Into a view Sublime has not laid out yet, the target is parked and
        lands when the layout does (design 3), `then` with it -- the
        forward search's band and line. It used to set the place's anchor
        as well, so that a reflow would not put it back where it was; the
        stored place does that now (Place._note), and a deferred restore
        captured before this move takes it (N2). The anchor it left behind
        was a stale one for the next repair (F8, call 13).

        And on a laid view the position is re-applied on a short timer
        while the viewport is still pinned at the top, because
        set_viewport_position clamps to the document height Sublime knows
        about. Retrying stops the moment it takes, and never fights a
        reader who has scrolled somewhere themselves.

        Across, a page wider than the view scrolls sideways to the band,
        as Sublime's goto does (his answer to RQ6b, 2026-12-08: the reader's
        x had left 206 of a 602 px band in sight): shown_across, the band
        cropped to its page as the overlay draws it. A page the view holds
        keeps the reader's x, so fit width never moves sideways
        (Place.band_landing).

        And its x is the band's, not pixels, until something moves the view
        (Place.band, kept_band): parked, the settle asks shown_across again
        on the layout it finds -- a refit in the wait changed the width
        (RV2); laid, a refit after it (the join's) puts the band back in
        sight across (RV3). y stays the anchor's through both, as before.
        """
        if not self.layout:
            return
        # In the tab: a forward search lands there (X-CLONE-FWD).
        place = self.tab_place
        position = place.band_landing(page, rect,
                                      place.reader_position()[0])
        target = position[1]
        place._scroll_to(position, then)
        place.band = None
        if rect is not None:
            place._restamp((page, rect), position)
        # Not while it is parked: the view is at the top on purpose, and a
        # retry would park again without `then`.
        if place.owed is None and target > 1.0:
            sublime.set_timeout(lambda: self._hold_reveal(target, 0), 60)
        self.sync_wanted()
        self.update_status()

    # Six tries at 60 ms: enough for a tab that is still opening, over
    # before a reader could have scrolled anywhere on purpose.
    REVEAL_TRIES = 6

    def _hold_reveal(self, target, attempt):
        if not self.view.is_valid() or attempt >= self.REVEAL_TRIES:
            return
        # The view itself: did the reveal take? Only the x it sets again is
        # a destination, and that is the reader's (review of step 6, round 3).
        place = self.tab_place
        y = place.viewport_position()[1]
        if abs(y - target) < 2.0:
            return                          # it took
        if y > 1.0:
            return                          # somewhere else on purpose
        # A retry is the landing's own write: the band goes on from it
        # (its y is the very thing that did not take, so the count only).
        band = place.kept_band(moved=False)
        position = (place.reader_position()[0], target)
        place._scroll_to(position)
        place._restamp(band, position)
        sublime.set_timeout(
            lambda: self._hold_reveal(target, attempt + 1), 60)

    def flash_at(self, page, rect):
        """Mark a forward-search target, briefly.

        The page being left is repainted as well as the page being entered.
        Without that, a second forward search within FLASH_MS leaves the
        first band baked into the memoised html of a page nothing will
        repaint again -- self.flash reads None while the stripe is still on
        screen, for the rest of the session.
        """
        stale = self.flash[0] if self.flash is not None else None
        self.flash = (page, rect)
        self.repaint_pages({page} if stale is None else {page, stale})
        self._arm_flash()

    def _arm_flash(self):
        """The flash goes FLASH_MS from now; a timer armed before is void
        (its gen). Armed at flash_at, and again by the delivery that draws
        a flash held over the previous build's raster (bare)."""
        self.flash_gen += 1
        gen = self.flash_gen
        sublime.set_timeout(lambda: self.clear_flash(gen), FLASH_MS)

    def clear_flash(self, gen=None):
        if self.flash is None or (gen is not None and gen != self.flash_gen):
            return
        page = self.flash[0]
        if self.bare(page):
            # Held over the previous build's raster and not seen yet: it
            # stays, and nothing is armed (no timer repeats, his rule).
            # deliver arms its FLASH_MS when the page lands; every other
            # way the page leaves the previous build drops it
            # (_drop_held_flash). A render slower than FLASH_MS lost it
            # (the attacks' F2/F3); a re-arm here ticked for ever on a
            # closed Viewer (the review's F1, F2).
            return
        self.flash = None
        if self.view.is_valid():
            self.repaint_pages([page])

    # -- inverse search ----------------------------------------------------

    def click_test(self, on_a_line=False, crowd=False):
        """Put one large clickable band on the current page and wait.

        Written because "I can see the targets but cannot click them" has
        two very different causes -- the press never reaching minihtml, or
        reaching it and being dropped -- and every measurement of the second
        so far has been made in a scratch view rather than in a PdfPane tab
        on a real document. This is the same construct the line targets use,
        one band, impossible to miss.

        `on_a_line` puts it on the exact rectangle of a real text span
        instead, which is the sharper question: a band in the middle of the
        page and a band on a line differ only in where they are, so if the
        first fires and the second does not, something is covering those
        pixels -- and the only thing PdfPane draws after the line targets is
        the document's own links.

        The probe's bands show on any sheet, the placeholder included (C6),
        so the line this says is true at once. On a page whose raster has
        not landed, the page's own links and notes are not in the phantom
        yet: they join with the raster, so a press made before it tests the
        page without them.
        """
        if not self.layout:
            return
        page = self.tab_place.current_page()
        box = self.layout.boxes[page]
        note = "in the middle of the page"
        rect = (box.w_pt * 0.25, box.h_pt * 0.35,
                box.w_pt * 0.75, box.h_pt * 0.55)
        bands = [(rect, "half the page, the shape that worked")]
        if crowd:
            # Every span a target, exactly as arming does -- but with the
            # probe's href, so a press reports itself instead of running a
            # search. This is the only way to ask "is it the number of
            # them?" in the tab where it matters, and the answer decides
            # whether inverse search has to ship fewer targets per page.
            boxes = self.line_boxes.get(page)
            if not boxes:
                return self._set_sync_status(
                    "PdfPane: no text spans known for page %d yet"
                    % (page + 1))
            bands = [(tuple(boxes[k * 4:k * 4 + 4]), "span %d" % k)
                     for k in range(len(boxes) // 4)]
            note = ("%d bands, one per span -- the same crowd arming puts "
                    "there" % len(bands))
        elif on_a_line:
            boxes = self.line_boxes.get(page)
            # Degraded rather than refused: this is the palette entry, and a
            # reader who runs it wants an answer to "does a press reach the
            # page at all". Falling through to the single band answers that
            # much; refusing answers nothing and reads as the command being
            # broken. It said "no text spans known for page N yet" and drew
            # nothing, and the report was that only the green band appeared.
            if not boxes or len(boxes) // 4 < 3:
                # And start the index, so running it again answers the
                # sharper question. A document with no SyncTeX data indexes
                # lazily -- on its first search -- so an ordinary PDF has no
                # spans at all until something asks for them, which is why
                # this always drew the plain band.
                self.start_index()
                note = ("in the middle of the page -- no text index for "
                        "page %d yet, so this is the plain band. Reading "
                        "the text now; run it again for four bands on real "
                        "lines" % (page + 1))
                on_a_line = False
            else:
                # Four spans spread down the page, so the bands do not overlap
                # and a press can only mean one of them.
                count = len(boxes) // 4
                picks = [self._span_near(boxes, box.h_pt * f)
                         for f in (0.30, 0.45, 0.60)]
                a, b, c = (tuple(boxes[k * 4:k * 4 + 4]) for k in picks)
                bands = [
                    (a, "span %d, exactly as its target would be" % picks[0]),
                    ((b[0], (b[1] + b[3]) / 2.0 - (b[3] - b[1]) * 1.5,
                      b[2], (b[1] + b[3]) / 2.0 + (b[3] - b[1]) * 1.5),
                     "span %d, three times taller" % picks[1]),
                    ((box.w_pt * 0.08, c[1], box.w_pt * 0.92, c[3]),
                     "span %d, same height, full width" % picks[2]),
                    ((box.w_pt * 0.25, box.h_pt * 0.75,
                      box.w_pt * 0.75, box.h_pt * 0.88),
                     "a big band, the control"),
                ]
                note = ("%d bands on real text, of %d spans"
                        % (len(bands), count))
        # The page being left is repainted too, as flash_at does: a probe
        # band left baked into its memo would answer a press with the NEW
        # probe's label (the press handler reads self.probe[1][index] and
        # never the page in the href).
        stale = self.probe[0] if self.probe is not None else None
        self.probe = (page, bands)
        self.repaint_pages({page} if stale is None else {page, stale})
        message = ("PdfPane: page %d now carries %s -- press each one; it "
                   "names itself"
                   % (page + 1, note if on_a_line else
                      "one green band " + note))
        print(message)
        for i, (rect, label) in enumerate(bands[:8]):
            print("  %-8s %s  rect=%s"
                  % (PROBE_COLOURS[i % len(PROBE_COLOURS)]
                     if len(bands) <= 4 else "band %d" % i, label,
                     tuple(round(v, 1) for v in rect)))
        if len(bands) > 8:
            print("  ... and %d more" % (len(bands) - 8))
        self._set_sync_status(message)

    def visible_slice(self, page):
        """(y0, y1) of the part of `page` on screen, in rendered points.

        Everything outside it is a target the reader cannot aim at.
        """
        if not self.layout:
            return None
        offsets = self.layout.offsets()
        w_px, h_px = self.layout.page_size(page)
        if h_px <= 0 or not self.view.is_valid():
            return None
        top = self.tab_place.viewport_position()[1] - offsets[page] \
            - self.layout.chrome
        bottom = top + self.view.viewport_extent()[1]
        scale = self.layout.boxes[page].w_pt / float(w_px)
        return max(0.0, top * scale), max(0.0, bottom * scale)

    @staticmethod
    def _span_near(boxes, y_pt):
        """Index of the span whose middle is nearest `y_pt`."""
        return min(range(len(boxes) // 4),
                   key=lambda k: abs((boxes[k * 4 + 1] +
                                      boxes[k * 4 + 3]) / 2.0 - y_pt))

    def _report_targets(self, what):
        """Say, in the console, what is actually on the visible pages.

        Every round of "I click and nothing happens" has come down to not
        knowing whether the targets were on the page at that moment. This
        prints it at the one moment it matters, from the html the phantom
        was built with -- not from what the code believes it would build.
        """
        if not settings().get("debug", False):
            return
        first, last = self.tab_place.visible
        debug("%s -- pages %d-%d" % (what, first + 1, last + 1))
        for page in range(first, last + 1):
            html = self._html.get(page)
            if html is None:
                debug("  page %d: no phantom built" % (page + 1))
                continue
            count = html.count('<a href="%s"' % CLICK_HREF)
            debug("  page %d: %d anchor(s) in the phantom, %d span(s) "
                  "known, raster %s"
                  % (page + 1, count,
                     len(self.line_boxes.get(page, ())) // 4,
                     "yes" if page in self.cache else "NO"))

    def _lookup_source(self, page, x_pt, y_pt):
        """One `synctex edit` at a point of `page` (0-based), on the
        caller's thread: ("tool",) with no synctex, ("data",) with no
        sidecar, else ("found", hit, path, error, stale, said): rule R's
        verdict, a plain bool and its sentence. Raises what the tool's
        plumbing raises. Inverse search's and Find All's."""
        spec = synctex_tool(self.path)
        if spec is None:
            return ("tool",)
        sidecar = synctex.newest_sidecar(self.path)
        if sidecar is None:
            return ("data",)
        stale, said, _sure = self.sync_verdict(sidecar)
        out, error = run_synctex(
            spec, ["edit", "-o",
                   synctex.edit_argument(page + 1, x_pt, y_pt,
                                         to_tool(spec, self.path))])
        records = synctex.parse_edit(out)
        hit = records[0] if records else None
        path = None
        if hit is not None:
            path = synctex.input_path(from_tool(spec, hit.path, self.path),
                                      self.path)
        return ("found", hit, path, error, stale, said)

    def _run_inverse(self, gen, page, x_pt, y_pt, dropped=None):
        # Guarded for the same reason as _run_forward, and more urgently:
        # from_tool() raises for a source file that lives inside WSL when the
        # distro is unknown, and a click that produces a console traceback
        # and nothing else is indistinguishable from a dead hotspot.
        try:
            found = self._lookup_source(page, x_pt, y_pt)
        except Exception as e:
            message = declined.said_text(e)
            _console_detail(message)
            return self._post(gen, lambda: self._set_sync_status(
                "PdfPane: SyncTeX failed%s" % declined.reason(message)),
                dropped=dropped)
        if found[0] == "tool":
            # A press, as the one refused before the lookup (re-check RC1).
            return self._post(gen, lambda: self._sync_missing_tool(loud=True),
                              dropped=dropped)
        if found[0] == "data":
            return self._post(gen, self._sync_no_data, dropped=dropped)
        _kind, hit, path, error, stale, said = found
        self._post(gen, lambda: self._inverse_done(hit, path, error, stale,
                                                   said), dropped=dropped)

    def _inverse_done(self, hit, path, error, stale=False, said=""):
        if error:
            # A failed run (v3.15): never "could not place that line".
            _console_detail(error)
            return self._set_sync_status(
                "PdfPane: SyncTeX failed%s" % declined.reason(error))
        if hit is None:
            return self._set_sync_status(
                "PdfPane: SyncTeX could not place that line in the source")
        if path is None:
            # The Input: field is the path recorded at build time, and it
            # does not follow a document that moved. Saying which path was
            # meant is more use than opening an empty buffer named after it.
            return self._set_sync_status(
                "PdfPane: %s is not on this machine" % hit.path)
        window = self.view.window() or sublime.active_window()
        if window is None:
            return
        column = hit.column if hit.column > 0 else 1
        # The source takes the .tex's place beside this PDF (review F1).
        open_source(window, path, hit.line, column, self.view.buffer_id())
        # The same warning forward search gives. Without it one direction
        # hedges and the other sounds certain, about the same stale file.
        note = synctex.stale_words(synctex.NOTE, stale, said)
        self._set_sync_status("PdfPane: %s:%d%s"
                              % (os.path.basename(path), hit.line, note))

    def _begin_index(self):
        """Start the text index from nothing: every start goes through
        here, so its gates hold for all of them.

        Not on a backend without structured text: there the first chunk
        can only fail, and "could not index the text" on every Poppler open
        would be a limit of the backend worded as if it were the file's
        (F4, W7). Not during a reload's geometry read: the page count is
        the old one, and a chunk read now gives pages that are gone text
        and "could not be read" notes (F3); `_reloaded` starts it. And not
        after a failed reload: the layout is the old document's, so the
        index stays failed until a reload succeeds (A5).
        """
        if not self.backend.supports_stext:
            return
        if isinstance(self._reload_hold, tuple):        # ("reading", gen)
            return
        if self._reload_hold == "failed":
            self.index_state = "failed"
            return
        self.index_state = "building"
        self._index_read = set()
        self._ensure_text_worker()
        self._queue_index_chunk()

    def _queue_index_chunk(self):
        """Ask the text worker for the next chunk, picked now: the chunk
        a find step waits on, else the chunk on screen, else the nearest
        (layout.next_index_chunk). Nothing while a chunk is taken -- each
        chunk is read once (F2) -- and a request not taken yet is replaced,
        because the newer pick is the better one (A4).

        UI thread: it reads the search and one snapshot of _ranges.
        """
        if self.index_state != "building":
            return
        with self.text_cond:
            if self._index_taken is not None:
                return
        waiting = None
        if self._pending_step is not None and self.search is not None:
            # Computed from the live session, never stored: after a reload
            # its numbering is the new document's (A1), and a step parked
            # on a candidate's XML still waits here (A3).
            waiting = self.search.first_unread(self._pending_step)
        elif self.search is not None:
            # Else a list's frontier (find-all 6.2, U12): F3 never waits on
            # the list's order, and the list waits on its own first page.
            waiting = self._list_frontier()
        chunk = next_index_chunk(self.n_pages(), INDEX_CHUNK,
                                 self._index_read, self._ranges, waiting)
        if chunk is None:
            self.index_state = "complete"
            return
        lo = chunk * INDEX_CHUNK
        hi = min(self.n_pages() - 1, lo + INDEX_CHUNK - 1)
        with self.text_cond:
            if self._index_taken is not None:
                return
            self._index_want = (lo, hi)
            self._preempt_scan()
            self._text_wake = True
            self.text_cond.notify()

    def start_search(self, query, flags=None, page=None, place=None):
        """Begin a new search from `page`, the place's current page when
        None. Returns a message for the status line.

        The find panel passes the page the reader was on before Sublime's
        own find scrolled the view away (Place.remembered_page), and the
        place of the view it searches from: its first step is revealed
        there (2.6b), the tab's when None.

        Nothing loaded, or a backend without structured text: an event
        line on the key (set_find_status), which the find panel shows
        without a transient copy of its own.
        """
        unavailable = self._search_unavailable()
        if unavailable is not None:
            return self.set_find_status(unavailable)
        query = query or ""
        flags = flags or pdftext.PLAIN
        if flags.regex:
            if not query:
                self.clear_search()
                return ""
            # Checked here, once, rather than on every page of a worker
            # thread: a pattern that will not compile is one the reader is
            # still typing, and it has to say so instead of finding nothing.
            try:
                pdftext.compile_query(query, flags)
            except pdftext.BadPattern as e:
                return self._set_search_status(
                    "PdfPane: %s is not a regular expression%s"
                    % (query, declined.reason(e)))
        elif not pdftext.squash(query):
            self.clear_search()
            return ""
        previous = set(self.text_rects)
        # A list still reading stops, its rows kept (find-all 5, C8); the
        # preview band is the old search's.
        self._lists_stop(listing.SEARCH_CHANGED)
        previous |= self._preview_drop()
        session = pdftext.SearchSession(
            query, self.n_pages(),
            (place or self.tab_place).current_page() if page is None
            else page, flags)
        # Whatever has been indexed so far belongs to the document, so the
        # new query starts from it rather than from nothing. This is a
        # substring scan over strings already in memory.
        session.absorb(self.index_probes)
        self.text_rects = {}
        self._hits_capped = {}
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
            self._text_flags = flags
            del self._xml_urgent[:]
            del self._xml_want[:]
            del self._xml_solo[:]
            del self._xml_list[:]
            self._xml_inflight.clear()
            # The old search's count ends here: its read killed, its
            # answer dropped by search_gen.
            del self._count_want[:]
            self._count_inflight.clear()
            self._preempt_count()
        self._count_split = set()
        self._list_store = {}
        if previous:
            self.repaint_pages(previous)
        self._ensure_text_worker()
        if self.index_state in ("absent", "failed"):
            self._begin_index()
        elif self.index_state == "building":
            # The queue was cleared above only of XML, so the index carries
            # on from where it was. A chunk in flight is not asked for
            # again: _queue_index_chunk declines while one is taken.
            self._queue_index_chunk()
        said = self.step_search(1, place)
        self._queue_count()
        return said

    def step_search(self, direction, place=None):
        """`place`: the view that steps, and is scrolled to the hit (2.6b);
        the tab's by default. Kept for a step that waits for text."""
        self._stepping = place
        self._ensure_text_worker()
        return self._drive_search(direction)

    # -- Find All's lists (design find-all v3.5: 0.1-0.4, 5, 6) -----------
    # The driver: each list subscribes with its token and a sink, and is
    # fed rows up to its frontier and its status at every edge. What a
    # list draws is core/matches.py's; what it reads and says is here and
    # in core/listing.py. UI thread only.

    def buffer_id(self):
        """The buffer this document is in: "the same PDF" to a Find All
        list (0.1, ID-3), which a rename, a Save As, a case adopt, a
        hand-over (a clone shares it) and a plugin reload keep. The id of
        its _shared_key (_buffer_key): a view's buffer_id()."""
        return self._shared_key[1]

    def set_path(self, new):
        """The one place the document's path changes: follow_rename, Save
        As (flush_pending's `into`) and own_name's case adopt. Every list
        of this Viewer moves its path (find-all 0.1's path mover, ID-3):
        a label only -- the same PDF is the buffer, and its text is the
        same. An asleep Viewer's held carry moves with it (#6): the next
        load takes it for the same document."""
        self.path = new
        if self.asleep and self.asleep[1] is not None:
            self.asleep[1]["path"] = new
        for sub in list(self._lists.values()):
            if sub.identity.path != new:
                sub.sink.move_identity(path=new)

    def _list_identity(self):
        """What a list opened now reads (0.1): a new value, made here and
        given to a list only at its creation (list_open). Every later
        change is one of the list's movers (List.move_identity)."""
        session = self.search
        claim = self.claim
        return listing.Identity(
            self.buffer_id(), self.path, claim,
            self.built_ns if claim is not None else None,
            self, self.doc_gen, self.search_gen,
            session.query if session is not None else None,
            session.flags if session is not None else None)

    def _search_unavailable(self):
        """Why this tab cannot be searched at all -- nothing loaded, or a
        backend without structured text -- or None. The first two answers
        of start_search and of list_refusal, said in one place."""
        if not self.layout:
            return "PdfPane: nothing loaded"
        if not self.backend.supports_stext:
            return ("PdfPane: the %s backend cannot locate text, so search is "
                    "unavailable" % self.backend.name)
        return None

    def list_refusal(self):
        """Why Find All lists nothing here, the line Find says, or None:
        nothing loaded, no structured text, no search, an index that failed
        before any page. list_open's own test, and asked before a results
        tab is opened, so no tab opens for a list that cannot be (4.5.2)."""
        unavailable = self._search_unavailable()
        if unavailable is not None:
            return unavailable
        session = self.search
        if session is None:
            return "PdfPane: search first, then Find All lists them"
        if self.index_state == "failed" and not session.indexed:
            return "PdfPane: the text of this document could not be read"
        return None

    def list_open(self, token, sink, resume=None):
        """List every match of the live search for `sink` (an object with
        list_rows(rows) and list_status(status)) under `token`, its surface.
        `resume`, (frontier, count, pages), continues a list stopped for a
        reason that is not final from its frontier: its rows before it are
        the caller's (4.5.2, 5). Returns (subscription, ""), or (None, the
        line Find says) when there is nothing to list -- nothing loaded, no
        structured text, no search, an index that failed before any page.

        The same live list asked again is given back as it is: nothing is
        read again (L18). Any other list under `token`, here or in another
        Viewer, gives way: a panel shows one list (0.4). A new list's
        identity is made here and put in its one slot (0.1): `sink` is a
        listing.Holder; a resumed one's moves (mover 7)."""
        refused = self.list_refusal()
        if refused is not None:
            return None, refused
        identity = self._list_identity()
        self._list_takes_search()
        held = self._lists.get(token)
        if held is not None and resume is None and held.sink is sink \
                and held.identity == identity and held.stopped is None:
            self._list_say(held, again=True)
            return held, ""
        list_release(token, listing.REPLACED, keep=self)
        if resume is None:
            sink._set_identity(identity)
        else:
            # Resume (0.1's mover 7, ID-2): the caller found it the same
            # list (List.same), so only what reads moves -- this Viewer, its
            # doc_gen, the session; its claim and its build stay.
            sink.move_identity(viewer=self, doc_gen=self.doc_gen,
                               search_gen=self.search_gen)
        sub = listing.Subscription(token, sink, *(resume or ()))
        self._lists[token] = sub
        self.repaint_pages(self._preview_drop())
        self._list_refresh()
        self._drive_list()
        self._list_say(sub)
        return sub, ""

    def list_close(self, token, cause=None):
        """`token`'s list lets go. A list still reading says it stopped,
        with `cause` (0.4: nothing keeps saying "reading"). A Viewer whose
        lists all let go reads nothing more for them."""
        sub = self._lists.pop(token, None)
        if sub is None:
            return
        if cause is not None and sub.reading:
            sub.stopped = cause
            self._list_say(sub)
        self._list_refresh()

    def list_move(self, token, new_token, sink):
        """`token`'s list goes on under `new_token` with `sink` (the panel's
        `keep in a tab`, 4.5.1): the same subscription, its frontier and
        progress, nothing read again; the preview band follows it. True if
        there was one to move."""
        sub = self._lists.pop(token, None)
        if sub is None:
            return False
        sub.token = new_token
        sub.sink = sink
        self._lists[new_token] = sub
        if self._previewed is not None and self._previewed[0] == token:
            self._previewed = (new_token,) + tuple(self._previewed[1:])
        return True

    def text_idle(self):
        """Has the text worker nothing queued or in flight -- no walk's
        page, no index chunk, no XML for any list? A results tab's
        background source lookups start only then (4.5.6: below
        everything else)."""
        with self.text_cond:
            return not (self._xml_solo or self._xml_urgent or self._xml_want
                        or self._xml_list or self._xml_inflight
                        or self._index_want is not None
                        or self._index_taken is not None
                        or self._pending_step is not None)

    def list_status(self, token):
        """The status `token`'s list was last told, or None."""
        sub = self._lists.get(token)
        return sub.said if sub is not None else None

    def list_subscription(self, token):
        """`token`'s subscription here, or None: what core/matches.py asks
        before it lets go of one or looks a link up."""
        return self._lists.get(token)

    def list_rebind(self, token):
        """Find All asks again for a finished list under a new session of
        the same query and flags, on the same file (0.1's same list): the
        list becomes live on that session, reading nothing, so its preview
        sets the cursor and F3 goes on from it (review 3, 2: U5); the step
        parked before it goes, as in list_open (I18). True if it did. The
        caller has found it the same list (matches.List.same, the only
        caller); a second test here never decided anything (C22, review
        4)."""
        sub = self._lists.get(token)
        session = self.search
        if sub is None or sub.final is None or session is None:
            return False
        self._list_takes_search()
        sub.sink.move_identity(viewer=self, doc_gen=self.doc_gen,
                               search_gen=self.search_gen)
        return True

    def _list_takes_search(self):
        """I18 (F8): a list takes the live search -- list_open (a new list,
        the same live one given back, a resumed one) and list_rebind (a
        finished one made live on a new session) -- so the step parked
        before it goes: Find All's own start_search's, or a reload after it
        scrolls the view to a hit, and, through list_rebind, the next
        delivery lands it, jumping the view to the first match (the rig's
        *Second Find All parked step (9665ba4)*). A step parked on the live
        search (F3, then Find All) goes too. Its progress line goes with it
        (stale find line, F1): the line is derived from the cursor again --
        none for a new session's, the cursor's own line for the live
        search's. Only after the caller found a search to list."""
        if self._pending_step is not None:
            self._pending_step = None
            self._set_cursor(self.search.cursor)

    def list_live(self, token):
        """Is `token`'s list live (0.1): its preview sets the cursor."""
        sub = self._lists.get(token)
        return sub is not None and listing.live(sub.identity, self,
                                                self.claim)

    def list_adopt(self, token, sink, carried):
        """A list a plugin reload carried (C34, C41), subscribed under
        `token` again so its links can be looked up: its rows are the
        caller's, and nothing is read for it. Its identity is the slot
        List.carried rebuilt from the carry; `carried` gives its progress:
        frontier, count, pages, final, stopped. The identity moves to this
        Viewer (0.1's plugin-reload mover) and is never live -- no session
        of this Viewer is the one it read -- and one that was still reading
        stops with RELOADED, which Find All continues from its frontier.
        Rows of another version are told so (CHANGED). Returns the
        subscription, or None."""
        sub = listing.Subscription(token, sink, carried["frontier"],
                                   carried["count"], carried["pages"])
        sub.final = carried.get("final")
        sub.stopped = carried.get("stopped")
        if sink.identity.buffer != self.buffer_id() \
                or not listing.rows_valid(sink.identity, self.claim):
            self._list_gone(sub, listing.CHANGED)
            return None
        # The path too: a rename between the carry and this adoption left
        # the carried list unsubscribed, out of set_path's reach (review 6,
        # F1); the buffer, which was compared, is the same PDF.
        sink.move_identity(viewer=self, doc_gen=self.doc_gen, search_gen=None,
                           path=self.path)
        if sub.reading:
            sub.stopped = listing.RELOADED
        list_release(token, listing.REPLACED, keep=self)
        self._lists[token] = sub
        self._list_refresh()
        self._list_say(sub, again=True)
        return sub

    def _list_reads(self, sub):
        """Does `sub` read the session this Viewer has now?"""
        identity = sub.identity
        return self.search is not None and identity.viewer is self \
            and identity.search_gen == self.search_gen \
            and identity.doc_gen == self.doc_gen

    def _list_refresh(self):
        """After any change to the lists: whether snippets are made, and
        nothing queued or kept for lists that no longer read."""
        self._listing = any(sub.reading for sub in self._lists.values())
        # A list with a link column has 26 characters less for its text
        # (find-all 7, 8.2): its snippets are cut to SNIPPET_LINKED.
        self._snippet_width = pdftext.SNIPPET_LINKED if any(
            getattr(sub.sink, "reserved", False)
            for sub in self._lists.values() if sub.reading) \
            else pdftext.SNIPPET_WIDTH
        if not self._listing:
            self._list_store = {}
            with self.text_cond:
                del self._xml_list[:]

    def _list_frontier(self):
        """The first page a reading list waits on, or None."""
        frontiers = [sub.frontier for sub in self._lists.values()
                     if sub.reading and self._list_reads(sub)]
        return min(frontiers) if frontiers else None

    def _drive_list(self):
        """Feed every reading list the rows up to its frontier, queue the
        XML its frontier needs, and say every status that changed. Called
        from _resume_step, after the walk (F8), and where reads resume."""
        if not self._lists:
            return
        session = self.search
        for sub in list(self._lists.values()):
            if not sub.reading or not self._list_reads(sub):
                continue
            rows = listing.advance(sub, session, self._list_store)
            if rows:
                try:
                    sub.sink.list_rows(rows)
                except Exception:
                    traceback.print_exc()
        self._list_refresh()
        frontier = self._list_frontier()
        if frontier is not None:
            for page in [p for p in self._list_store if p < frontier]:
                # pop, not del: a close on another thread between the list
                # and here rebinds the store (_drop_stores, X-DROP-ASYNC).
                self._list_store.pop(page, None)
            pages = listing.needed(session, frontier, self._list_store,
                                   XML_BATCH)
            added = False
            with self.text_cond:
                queued = set(self._xml_urgent) | set(self._xml_want) \
                    | set(self._xml_solo) | set(self._xml_list) \
                    | self._xml_inflight
                for page in pages:
                    if page not in queued:
                        self._xml_list.append(page)
                        added = True
                if added:
                    self._text_wake = True
                    self.text_cond.notify()
            if added:
                self._ensure_text_worker()
            if self.index_state == "absent":
                self._begin_index()
            elif self.index_state == "building":
                self._queue_index_chunk()
        self._lists_say()

    def _lists_stop(self, cause):
        """Every list still reading stops with `cause`, its rows kept."""
        for sub in list(self._lists.values()):
            if sub.reading:
                sub.stopped = cause
                self._list_say(sub)
        self._list_refresh()

    def _list_facts(self):
        session = self.search
        with self.text_cond:
            # The pages whose XML is being read now (C76): what the list's
            # frontier waits on is not the index while its page is here.
            reading_now = frozenset(self._xml_want) | frozenset(
                self._xml_urgent) | frozenset(self._xml_solo) \
                | frozenset(self._xml_inflight)
        reads = self.reading_state()
        if reads == declined.WRITING and self._writing_tier() == "unread":
            # Find All's waiting line makes no %%EOF claim about bytes
            # PdfPane could not read (EOF 3, the unread tier).
            reads = "unread"
        return listing.Facts(
            self.path, self.n_pages(), reads,
            self.index_state, self._index_error, self.has_text,
            self.unreadable_pages
            | (session.failed if session is not None else set()),
            self._index_failed_at if self.index_state == "failed" else None,
            len(session.indexed) if session is not None else 0, reading_now)

    def _list_say(self, sub, again=False):
        """Say `sub`'s status if it changed (`again`: in any case)."""
        # The session the list reads, also while a reload of its file has
        # moved doc_gen on and not yet claimed it again (the session is
        # kept across a reload): the list is not fed then, but its status
        # stays the reading one, never a stop it did not make.
        identity = sub.identity
        session = self.search if (self.search is not None
                                  and identity.viewer is self
                                  and identity.search_gen == self.search_gen) \
            else None
        facts = self._list_facts()
        status = listing.status(sub, session, facts)
        if status.state == listing.STOPPED and sub.reading \
                and facts.index == "failed":
            # The list reached what the failed index could not read: it
            # reads no more, and no snippet is made for it (review 2, F5).
            # A reload of the file goes on with it (_lists_reclaimed).
            sub.stopped = listing.INDEX_FAILED
            status = listing.status(sub, session, facts)
            self._list_refresh()
        if status == sub.said and not again:
            return
        sub.said = status
        try:
            sub.sink.list_status(status)
        except Exception:
            traceback.print_exc()

    def _lists_say(self):
        """Every list's status, at an edge of reading (0.3)."""
        for sub in list(self._lists.values()):
            self._list_say(sub)

    def _list_gone(self, sub, cause):
        """`sub`'s rows no longer describe an open PDF: told once, and let
        go here. matches re-lists a panel and freezes a tab (Q2)."""
        status = listing.gone_status(sub, cause)
        sub.said = status
        try:
            sub.sink.list_status(status)
        except Exception:
            traceback.print_exc()

    def _lists_reclaimed(self):
        """A reload has claimed a file (his Q2, C35): lists that read this
        same file keep their rows and go on reading from their frontiers
        on the version read again; the others are told it changed."""
        for token, sub in list(self._lists.items()):
            if listing.rows_valid(sub.identity, self.claim):
                if sub.identity.viewer is self:
                    sub.sink.move_identity(doc_gen=self.doc_gen)
                if sub.stopped == listing.INDEX_FAILED:
                    sub.stopped = None      # the index is read again
            else:
                del self._lists[token]
                self._list_gone(sub, listing.CHANGED)
        self._list_refresh()
        self._lists_say()

    def _lists_rebase(self, before):
        """Our own save of his marks claimed the file anew: the text every
        list read is the same, so their rows stay valid."""
        for sub in self._lists.values():
            if sub.identity.claim == before:
                sub.sink.move_identity(claim=self.claim)

    def _lists_changed(self, before):
        """Every list of the claim `before` is told its rows describe the
        version read before (CHANGED), and let go here."""
        for token, sub in list(self._lists.items()):
            if sub.identity.claim == before:
                del self._lists[token]
                self._list_gone(sub, listing.CHANGED)
        self._list_refresh()

    def _list_heir(self):
        """The clone that inherits this document as the Viewer closes:
        keyed by hand_over already, not closed, with no Viewer yet."""
        try:
            for other in live_views(self._shared_key):
                if (other.id() != self.view.id() and other.id() not in CLOSED
                        and other.settings().get("pdf_pane_path") == self.path
                        and for_view(other) is None):
                    return other
        except Exception:
            traceback.print_exc()
        return None

    def _lists_closing(self, gone=listing.CLOSED):
        """The Viewer closes. With an heir (a hand-over), its lists wait for
        the heir's Viewer, a list still reading stopped (C42); without one
        each is told its PDF closed (4.5.4), or `gone`'s cause."""
        if not self._lists:
            return
        subs = list(self._lists.values())
        self._lists = {}
        self._list_refresh()
        if sublime.retired:
            # A plugin reload (review 2, F1): the PDF is not closed, and the
            # next generation carries the lists (C34, C41). A list still
            # reading stops with how to finish it; a finished one is told
            # nothing.
            facts = self._list_facts()
            for sub in subs:
                if sub.reading:
                    sub.stopped = listing.RELOADED
                    sub.said = listing.status(sub, None, facts)
                    try:
                        sub.sink.list_status(sub.said)
                    except Exception:
                        traceback.print_exc()
            return
        if self._list_heir() is not None:
            facts = self._list_facts()
            for sub in subs:
                if sub.reading:
                    sub.stopped = listing.MOVED
                    sub.said = listing.status(sub, None, facts)
                    try:
                        sub.sink.list_status(sub.said)
                    except Exception:
                        traceback.print_exc()
            _LIST_HEIRS[self._shared_key] = (self.path, subs)
            return
        for sub in subs:
            self._list_gone(sub, gone)

    def _lists_unparked(self):
        """The lists a closing original parked for this buffer's heir, taken
        into this Viewer as they are, for _lists_closing to hand on or tell
        the PDF closed: an heir that closes or fails to load before its
        _loaded never adopts them (review 2, F2: they kept their last line
        for good)."""
        parked = _LIST_HEIRS.pop(self._shared_key, None)
        if parked is None:
            return
        for sub in parked[1]:
            self._lists.setdefault(sub.token, sub)

    def _lists_adopt(self):
        """The lists a closing original handed this heir (L22): rows of the
        same file carry over, their identity moved to this Viewer (0.1's
        hand-over mover), not live until Find All; rows of another version
        are told it changed."""
        parked = _LIST_HEIRS.pop(self._shared_key, None)
        if parked is None:
            return
        for sub in parked[1]:
            # Parked by buffer: the same PDF (0.1, ID-3), whatever its path.
            if sub.token not in self._lists \
                    and listing.rows_valid(sub.identity, self.claim):
                sub.sink.move_identity(viewer=self, doc_gen=self.doc_gen,
                                       search_gen=None, path=self.path)
                self._lists[sub.token] = sub
            else:
                self._list_gone(sub, listing.CHANGED)
        self._list_refresh()
        self._lists_say()

    def _preview_drop(self):
        """Drop the list's preview band; the page it was on, to repaint."""
        was, self._previewed = self._previewed, None
        return {was[1]} if was is not None else set()

    def preview_clear(self, token=None):
        """Escape's put-back and a list's end: the preview band goes."""
        if self._previewed is not None and (
                token is None or self._previewed[0] == token):
            self.repaint_pages(self._preview_drop())

    def preview_put_back(self, token, session, cursor):
        """Escape's put-back (4.4): `token`'s preview band goes, and the
        search's cursor is `cursor` again when `session` is still the live
        one -- the session the list's anchor was taken under -- and the find
        line is that cursor's (_set_cursor), or none when it is None."""
        pages = set()
        if self._previewed is not None and self._previewed[0] == token:
            pages |= self._preview_drop()
        if session is not None and session is self.search:
            was = getattr(self, "_cursor_page", None)
            if was is not None:
                pages.add(was)
            self._set_cursor(cursor)
            self._cursor_page = cursor[0] if cursor is not None else None
            if cursor is not None:
                pages.add(cursor[0])
        if pages:
            self.repaint_pages(pages)

    def preview_hit(self, place, token, row):
        """Find All's preview of `row` (a listing.Row) in `place` (4.4):
        the row's own rect marked as the current match (0.2), the view
        scrolled as reveal_hit scrolls, and on a live list the search's
        cursor set, so F3 goes on from it, and the find line said for it
        (_set_cursor: the line follows the list's caret). The hidden line
        does not move and Back is not pushed. Returns the position it
        scrolled to, which tells the list's own scroll from his (0.6
        (b))."""
        was = self._preview_drop()
        self._previewed = (token, row.page, row.width_pt, row.rects)
        pages = was | {row.page}
        if self.list_live(token):
            cursor_page = getattr(self, "_cursor_page", None)
            if cursor_page is not None:
                pages.add(cursor_page)
            self._set_cursor((row.page, row.ordinal))
            self._cursor_page = row.page
        self.repaint_pages(pages)
        if not self.layout:
            return None
        position = self._match_position(place, row.page, row.width_pt,
                                        row.rects)
        place._scroll_to(position)
        return position

    def follow_hit(self, place, token, row, query):
        """Find All's follow of `row` (4.4, without Back, which the list
        pushes): on a live list the walk's own reveal -- cursor, hidden
        line, the status line's "match k of n" (_set_cursor); on any other
        the row's band, the scroll and the list's own line (0.2) as an
        event line, gone after FIND_STATUS_MS, and no cursor. Asks
        nothing, in every reads state (C27), and reads nothing but this: a
        live row whose page the session has not read yet (a list made live
        on a new session, list_rebind) queues that one page as urgent XML,
        which the text worker reads only while reads are open. Returns the
        line."""
        session = self.search
        if self.list_live(token):
            hits = session.resolved.get(row.page)
            if hits and 0 <= row.ordinal < len(hits):
                text = self._set_cursor((row.page, row.ordinal))
                self._stepping = place
                self.reveal_hit(row.page, hits[row.ordinal])
                return text
            # A page this session has not read yet (a finished list made
            # live on a new session, list_rebind): the row's own band, the
            # cursor on it, and the page read now, so F3 goes on from it
            # with the page's later matches known (review 3, 2). The
            # preview sets the cursor and says its line, the unread-page
            # form; this branch only returns it (one write).
            self.preview_hit(place, token, row)
            with self.text_cond:
                if row.page not in self._xml_urgent \
                        and row.page not in self._xml_inflight:
                    self._xml_urgent.append(row.page)
                    self._text_wake = True
                    self.text_cond.notify()
            self._ensure_text_worker()
            return self._cursor_line()
        self.preview_hit(place, token, row)
        return self.set_find_status(listing.follow_line(
            query, row.page, session.query if session is not None else None))

    def source_of_hit(self, token, row, done):
        """The .tex line of `row`'s match, from `synctex edit`, on its own
        thread; `done(answer)` on the UI thread, only while `token`'s list
        is still here and the document the same (0.4: a late answer for a
        list that gave way writes nothing). `answer` is one of (find-all
        8.2, v3.14, v3.15):

          * ("source", path, line, column, stale, said) -- found, with
            rule R's verdict (a plain bool, its plain sentence);
          * ("none", why) -- an ANSWERED run with no record, or a record
            whose .tex is not on this machine: kept;
          * ("failed", reason, detail, cause) -- a failed run, any exception
            in the lookup's plumbing, a failed probe (cause None), or the
            sidecar gone (cause "data"): retried within the list's bound;
          * ("absent",) -- the probe found no synctex: no answer.

        Returns None when asked, else why not: "not listed", "no sidecar",
        "no tool" or "waiting" (reads closed: the sidecar may be the next
        build's). The UI thread reads the probe's cache only (L8): with
        nothing cached yet, the worker probes."""
        if token not in self._lists:
            return "not listed"
        if not self.has_sidecar() or not self.layout:
            return "no sidecar"
        if self.tool_absent():
            return "no tool"
        if not self.reads_open:
            return "waiting"
        rect = row.rects[0]
        box = self.layout.boxes[row.page]
        sx, sy = synctex.probe_point_at(box, rect, (rect[0] + rect[2]) / 2.0,
                                        (rect[1] + rect[3]) / 2.0)
        gen = self.doc_gen

        def answer(result):
            if gen == self.doc_gen and not self._closed \
                    and token in self._lists:
                done(result)

        def run():
            try:
                found = self._lookup_source(row.page, sx, sy)
            except Exception as e:
                found = ("raised", e)
            result = _lookup_answer(found, self.path)
            sublime.set_timeout(lambda: answer(result), 0)

        threading.Thread(target=run, daemon=True).start()
        return None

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
        # Then Find All's lists (find-all 5, F8): F3 while a list reads is
        # answered first, and the list goes on.
        self._drive_list()
        # And the count, last (count/design.md), and the line it is part
        # of: every delivery can move the tally -- a page's hits recorded,
        # a page failed after it was counted -- so the cursor's line follows
        # while the key holds it.
        self._queue_count()
        self._resay_cursor_line()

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
        if self.index_state == "absent":
            # Rebuilt rather than answered from nothing: "no matches" from
            # an empty index would be a lie. During a reload's geometry
            # read it declines and the step waits for _reloaded's start;
            # after a failed reload it says "failed", tested next (B2).
            self._begin_index()
        if self.index_state == "failed":
            self._pending_step = None
            return self._set_search_status(
                "PdfPane: the text of this document could not be read, so "
                "search is unavailable -- reload to try again")
        outcome = session.advance(direction)
        kind = outcome[0]
        if kind == pdftext.HIT:
            page = outcome[1]
            self._pending_step = None
            # advance set the cursor in the model; the Viewer's owner says
            # its line (R2.1), with the step's own skipped-pages note.
            text = self._set_cursor(session.cursor, session.unread_passed)
            self.reveal_hit(page, session.current())
            return text
        if kind == pdftext.NEED:
            self._pending_step = direction
            wanted = session.unresolved_candidates(direction, outcome[1],
                                                   XML_BATCH)
            with self.text_cond:
                for page in wanted:
                    if (page not in self._xml_urgent
                            and page not in self._xml_inflight):
                        self._xml_urgent.append(page)
                self._preempt_scan(any_kind=True)
                self._text_wake = True
                self.text_cond.notify()
            # The step is outstanding: the index reads the walk's next
            # unread page first, also while this XML is read (A3, A4).
            self._queue_index_chunk()
            return self._find_stopped(outcome[1]) or self._set_search_status(
                "PdfPane: searching page %d..." % (outcome[1] + 1))
        if kind == pdftext.PENDING:
            self._pending_step = direction
            self._queue_index_chunk()
            return self._find_stopped(session.first_unread(direction)) \
                or self._set_search_status(
                    "PdfPane: searching, %d/%d pages indexed"
                    % (outcome[1], outcome[2]))
        self._pending_step = None
        # has_text is a property of the document, accumulated as the index
        # arrives. Deriving it from the session's candidates instead would
        # make every unmatched query -- a typo, a word that simply is not
        # there -- claim the PDF has no text layer.
        # Not when pages went unreadable: a document whose every page mutool
        # stopped at has no text either, and "probably scanned" would be a
        # confident wrong answer about it.
        if (self.index_state == "complete" and not self.has_text
                and not self.unreadable_pages):
            return self._set_search_status(
                "PdfPane: this PDF has no text layer (probably scanned), so "
                "it cannot be searched")
        return self._set_search_status("PdfPane: no match for %r"
                                       % session.query
                                       + self._unreadable_note(session))

    def _find_stopped(self, page):
        """A walk that needs pages it cannot read in the declined state says
        where it stopped (v5 0.4, A6); its pages stay queued, and it goes on
        when reads resume. None outside the state. `page` 0-based, or
        None."""
        if self.disk[0] != declined.CHANGED:
            return None
        return self._set_search_status(declined.find_stopped_line(
            self.path, (page if page is not None else 0) + 1,
            self.n_pages()))

    def _unreadable_note(self, session=None):
        """What a search admits to about pages whose text could not be read.

        Bounded, because it shares one status line with the answer: one page
        is named, up to three are listed, and beyond that only the count --
        "imagine we have 20 erroneous pages and get a bible in the status
        bar". Said only where the missing pages could change the answer: a
        "no match", Find All's total, and the find line's count once it is a
        total "on the pages that could be read" (his answer, 2026-11-30) --
        on a hit's line too, since that line now carries the total. Never on
        an "at least ... so far", which is true without it.

        Two kinds, one note: the pages the index could not read
        (unreadable_pages), and the candidates of `session` whose XML could
        not be read (session.failed) -- a parse error, a page count that
        did not pair, mutool's own error or its timeout. Until 2026-11-14
        only the first were named, so a search whose every hit sat on a
        page of the second kind ended on a bare "no match".
        """
        failed = session.failed if session is not None else ()
        return listing.unreadable_note(set(self.unreadable_pages)
                                       | set(failed))

    def _set_cursor(self, cursor, unread_passed=0):
        """The Viewer's one assigner of the search's cursor (stale find
        line, R2.1): it sets `cursor` -- (page, ordinal), or None -- and says
        the line derived from it in the same call, so the bar cannot name a
        match the cursor has left. Inside pdftext the model's own walk
        assigns it too (advance's HIT, forget); the Viewer passes each such
        change through here at once. `unread_passed` is the walk's HIT's
        skipped-pages count, for that step's line only. Returns the line;
        "" and nothing touched with no search."""
        if self.search is None:
            return ""
        self.search.cursor = cursor
        said = self._set_search_status(self._cursor_line(unread_passed))
        self._cursor_said = ((self.find_status_gen, unread_passed)
                             if said else None)
        return said

    def _cursor_line(self, unread_passed=0):
        """The current-match line, derived from the search's cursor and
        writing nothing: "" with no search or no cursor. Named by its page,
        so it is true on every view whatever page each shows ("that page",
        never "this page"); the unread-page form, with no count, for a
        page the session has not read yet, or a read page whose hits do not
        reach the ordinal (follow_hit's own test for an unread row)."""
        session = self.search
        if session is None or session.cursor is None:
            return ""
        page, ordinal = session.cursor
        hits = session.resolved.get(page)
        if not hits or not 0 <= ordinal < len(hits):
            return ("PdfPane: %r -- page %d, match %d on that page"
                    % (session.query, page + 1, ordinal + 1))
        tally = session.tally(self.unreadable_pages,
                              self.index_state != "failed")
        text = "PdfPane: %r -- %s" % (session.query, listing.count_words(
            tally, page, ordinal, len(hits)))
        if tally.partial and tally.total is not None:
            # A total of the pages that could be read (his answer,
            # 2026-11-30): which ones could not.
            text += self._unreadable_note(session)
            if self.index_state == "failed":
                text += listing.unindexed_note(
                    session.n_pages - len(session.indexed))
        rects = self.text_rects.get(page)
        if rects and len(rects[1]) > MAX_HIT_BANDS:
            # Every match is still walked; only the marks are bounded. Saying
            # so is the whole difference between a cap and a page that
            # quietly stopped highlighting -- find-next keeps working, and a
            # reader who counts the yellow bands would otherwise conclude it
            # had not.
            #
            # Derived from the hits and worded as the cap, so it is true
            # whatever the page shows (C6): a page on its way carries no hit
            # band until its raster lands, and this line is not written
            # again when it does. Never from _hits_capped, which only a
            # build of a page carrying its bands writes.
            text += listing.cap_note(MAX_HIT_BANDS, len(hits))
        if unread_passed:
            # A hit beats an incomplete index, but the reader is told it is
            # not the next match in reading order for certain: pages
            # between were not indexed. Past tense, so the line stays true
            # once the index completes (his Q1, (b)). Only the walk's HIT
            # passes it: it describes that step, never a preview or a
            # follow.
            text += ("  (skipped 1 page that was not indexed yet)"
                     if unread_passed == 1 else
                     "  (skipped %d pages that were not indexed yet)"
                     % unread_passed)
        return text

    def _set_search_status(self, text):
        # Set straight onto the view from the UI thread, under its own status
        # key so it composes with update_status()'s page/zoom line rather
        # than fighting it. Nothing on the async thread reads it, which is
        # the point: it is the only thing poll() might have wanted from the
        # search, and it never has to ask. The gen moves with every write,
        # so an older event line's timer cannot take this one down (stale
        # find line, route 8).
        if self.view.is_valid():
            if text:
                self.say(FIND_STATUS_KEY, text)
            else:
                self.unsay(FIND_STATUS_KEY)
        self.find_status_gen += 1
        return text

    def reveal_hit(self, page, hit):
        """Scroll so the hit is on screen, and repaint the pages involved.

        The only place a search scrolls, and the only place the find panel's
        host line moves (docs/PLAN.md, item 1, step 5): a hit on another page
        takes the suffix there. This runs outside Sublime's own find command,
        where moving the decoys does not scroll (step 0, item 8).
        """
        was = getattr(self, "_cursor_page", None)
        self._cursor_page = page
        pages = set(p for p in (was, page) if p is not None)
        # A walk step ends a list's preview (find-all 0.2): the current
        # band is the session's again.
        pages |= self._preview_drop()
        if pages:
            # The current hit is drawn in a different colour from the rest,
            # so both the page being left and the page being entered change.
            # html() is memoised, and without this the highlight would never
            # move off the first match.
            self.repaint_pages(pages)
        if not self.layout:
            return
        # Only a line this view laid: a clone in another window may hold the
        # buffer's one hidden line, with its own decoys, and a hit of this
        # search, delivered late, must not carry them off (review of the
        # clone fix).
        # And only while the place that stepped is the view it was laid
        # for (2.6b).
        place = self._stepping if self._stepping is not None \
            and self._stepping.live() else self.tab_place
        if self.owns_suffix(place.view) and self._host[0] != page:
            self.set_suffix(page, self._host[1])
            if self._host is not None and place.suffix_watcher is not None:
                place.suffix_watcher.moved()
        width_pt, match = None, None
        rects = self.text_rects.get(page)
        if rects and hit is not None:
            width_pt, per_hit = rects
            index = self.search.cursor[1] if self.search.cursor else 0
            if 0 <= index < len(per_hit):
                match = per_hit[index]
        position = self._match_position(place, page, width_pt, match)
        # A pending restore puts back the hit, not the view from before the
        # landing: the reveal is where the reader is now (step 0, item 4).
        # And with none pending the hit is the remembered viewport from now
        # on: the poll reads it at the next tick, and a landing before that
        # tick must put back the hit, not the page the reveal left (found by
        # findui_probe's key-against-landing check). Both are _scroll_to's
        # now -- this was the one caller that did it by hand, and its two
        # lines were the precedent the rest of them were missing.
        place._scroll_to(position)

    def _match_position(self, place, page, width_pt, rects):
        """Where `place` scrolls to show a match: its first rect (stext
        units, on a page `width_pt` wide) a third down the viewport, or the
        page's top without one. reveal_hit's and preview_hit's."""
        y = self.layout.offsets()[page]
        if rects:
            w, _h = self.layout.page_size(page)
            scaled = pdftext.scale_rects(rects, width_pt, w)
            if scaled:
                y += self.layout.chrome + scaled[0][1]
        height = place.viewport_extent()[1]
        # Clamped at the bottom as well as the top: scroll_past_end is off,
        # so the view stops at the layout's height less the viewport's. A
        # target past that is one Sublime never reaches, and a pending
        # restore's check would read it as lost (review of 2026-09-13).
        bottom = place.bottom()
        return (place.reader_position()[0],
                min(max(0.0, place.from_layout(y) - height / 3.0), bottom))

    def clear_search(self):
        pages = set(self.text_rects)
        self._lists_stop(listing.SEARCH_CLEARED)
        pages |= self._preview_drop()
        self.text_rects = {}
        self._hits_capped = {}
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
            self._text_flags = pdftext.PLAIN
            del self._xml_urgent[:]
            del self._xml_want[:]
            del self._xml_solo[:]
            del self._xml_list[:]
            self._xml_inflight.clear()
            # The count ends with its search, as at start_search: its read
            # killed, nothing asked for left to be taken (the attacks' T2
            # and S3: a read ran on 0.8 s, a wanted one was taken after).
            del self._count_want[:]
            self._count_inflight.clear()
            self._preempt_count()
        self._count_split = set()
        self._count_paused = False
        self._list_store = {}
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
        Called after a render's delivery and after an index chunk that
        proposed a page on screen (_deliver_index). A page the walk has
        queued as urgent is not asked again: read twice otherwise.

        Deliberately not called from sync_wanted: that runs on the async
        thread, where reading the session would race every UI-thread
        mutation of it.
        """
        session = self.search
        if session is None or not self.layout:
            return
        pages = [p for p in sorted(self._on_screen())
                 if p in session.candidates and p not in session.resolved
                 and p not in session.failed]
        if not pages:
            return
        with self.text_cond:
            for page in pages:
                if (page not in self._xml_want
                        and page not in self._xml_urgent
                        and page not in self._xml_inflight):
                    self._xml_want.append(page)
            self._preempt_scan()
            self._text_wake = True
            self.text_cond.notify()

    def _capped_hits(self, page, per_hit, width_pt, current):
        """Which hits on `page` get a band, in document order.

        All of them, unless there are more than MAX_HIT_BANDS -- see the
        constant for what an uncapped dense page costs. What is kept is the
        run nearest where the reader is looking, plus the current match
        wherever it is, because the band under the cursor is the one the
        find-next status line is talking about.
        """
        if len(per_hit) <= MAX_HIT_BANDS:
            self._hits_capped.pop(page, None)
            return range(len(per_hit))

        def middle_of(k):
            rects = per_hit[k]
            return (rects[0][1] + rects[0][3]) / 2.0 if rects else 0.0

        if current >= 0:
            middle = middle_of(current)
        else:
            # visible_slice works in the layout's rendered points and these
            # rects are in stext units; the two differ whenever the stext
            # page width does, which is every cropped page. Same uniform
            # ratio scale_rects applies, in the other direction.
            window = self.visible_slice(page)
            box_w = self.layout.boxes[page].w_pt if self.layout else 0.0
            scale = (width_pt / box_w) if box_w else 1.0
            middle = ((window[0] + window[1]) / 2.0 * scale if window
                      else sum(middle_of(k) for k in range(len(per_hit)))
                      / float(len(per_hit)))
        keep = sorted(range(len(per_hit)),
                      key=lambda k: (k != current,
                                     abs(middle_of(k) - middle)))
        keep = keep[:MAX_HIT_BANDS]
        self._hits_capped[page] = (len(keep), len(per_hit))
        # Back into document order: page_bands sorts everything vertically
        # before it emits, but the hrefs it builds are positional, so a
        # scrambled list here would only make that harder to reason about.
        return sorted(keep)

    def page_bands(self, page, width_px, height_px):
        """(bands, hrefs) for a page, in image pixels, already clamped.

        Clamping happens band by band rather than over the whole list so the
        two stay aligned: overlay.clamp_bands drops what does not fit, and a
        dropped band would otherwise shift every later href onto the wrong
        rectangle.

        Which bands a page carries follows its sheet (C6, sheet()): on the
        placeholder only the flash, the click test's bands and the pending
        marks; the hits, Find All's preview band, the annotations' and the
        links' anchors come with the page's raster, stretched raster or
        failed sheet (bands_held). The memo is rebuilt with the sheet,
        because every writer of the sheet drops it.
        """
        bands, hrefs, titles = [], [], []
        pending = []
        held = self.bands_held(page)
        if self.bare(page):
            return bands, hrefs, titles
        palette = self.bands_for(page)

        def add(rect_list, width_pt, src, href, pad=0.5, rank=BAND_RANK_TEX,
                title=None, top=None):
            for rect in rect_list:
                # Area is the tiebreak: where two bands share a top edge the
                # smaller and more specific one is emitted later and takes
                # the press.
                #
                # `top` overrides the sort position without moving the band.
                # One caller needs it, and the reason is in _link_row_top.
                area = abs((rect[2] - rect[0]) * (rect[3] - rect[1]))
                pending.append((rect[1] if top is None else top, rank,
                                -area, rect, width_pt, src, href, pad, title))

        if self.flash is not None and self.flash[0] == page and self.layout:
            add([self.flash[1]], self.layout.boxes[page].w_pt,
                palette["flash"],
                None, rank=BAND_RANK_FLASH)

        if self.probe is not None and self.probe[0] == page and self.layout:
            width_pt = self.layout.boxes[page].w_pt
            probes = self.probe[1]
            for i, (rect, _label) in enumerate(probes):
                # A handful of bands get a colour each; a crowd gets one
                # colour, because 137 rainbow stripes name nothing.
                src = (PROBE_BANDS[i % len(PROBE_BANDS)] if len(probes) <= 4
                       else PROBE_BANDS[0] if i % 10 == 0
                       else BAND_PROBE_FAINT)
                add([rect], width_pt, src,
                    "pdfpane:probe/%d/%d" % (page, i),
                    rank=BAND_RANK_PROBE)

        # Withheld on the placeholder: the hits, the preview band and (below)
        # the annotations and the links. The flash above, the probe and the
        # pending marks are shown on every sheet.
        entry = None if held else self.text_rects.get(page)
        previewed = None if held else self._previewed
        if entry and self.search is not None:
            width_pt, per_hit = entry
            cursor = self.search.cursor
            current = cursor[1] if (cursor and cursor[0] == page) else -1
            shown = self._capped_hits(page, per_hit, width_pt, current)
            for i in shown:
                # A list's preview hides the session's own current band
                # (find-all 0.2): what is marked current is the row's match.
                add(per_hit[i], width_pt,
                    palette["current"]
                    if i == current and previewed is None
                    else palette["all"], None, rank=BAND_RANK_HIT)
        if previewed is not None and previewed[1] == page:
            _token, _page, width_pt, rects = previewed
            add(rects, width_pt, palette["current"], None,
                rank=BAND_RANK_HIT)

        # Annotations. NOT painted -- mutool draws them into the page
        # image already, so a band of ours would double the ink and shift
        # the colour of every highlight in the document. What is missing is
        # not the picture, it is the words: a sticky note renders as a small
        # icon and its text is unreachable, and a highlight someone left a
        # comment on says nothing about the comment.
        #
        # So an annotation gets a transparent hit area and a tooltip, and
        # only if it has something to say. One with no contents is already
        # completely drawn and would gain a hand pointer for nothing.
        # Pending marks -- the reader's own, not yet in the file. These
        # ARE painted, because mutool has not drawn them: they exist only
        # here until a save. And they carry no anchor, so no hand: a title
        # works on a bare <img> (16D), and a press on one does nothing, so
        # promising otherwise would be the over-promise this milestone
        # spent a day removing.
        if self.pending and self.layout:
            width_pt = self.layout.boxes[page].w_pt
            for mark in self.pending:
                if mark.annot.page != page or mark.stale:
                    continue            # a hidden op is shown nowhere (M3)
                if mark.op == "note" and self.marked_for_removal(mark.annot):
                    continue            # removed too: the removal alone (F3)
                # Red only for a mark on its way OUT: an edited note stays
                # (UX #6, his "fix all three", 2026-12-01), so it wears
                # the band of a change still to be saved.
                src = (palette["removing"] if mark.op == "remove"
                       else palette["pending"])
                for rect in mark.annot.rects:
                    add([rect], width_pt, src, None,
                        rank=BAND_RANK_ANNOT, title=_pending_label(mark))

        annots = None if held else self.annots_by_page.get(page)
        if annots and self.layout:
            width_pt = self.layout.boxes[page].w_pt
            for annot in annots:
                text = self.text_of(annot)
                if not text.strip():
                    continue
                # A mark queued for removal is the red band's alone, whose
                # hover says it goes (UX #5, his "fix all three",
                # 2026-12-01): its own anchor carried the note's plain
                # label over it, and a hand annot_at refuses to act on.
                if self.marked_for_removal(annot):
                    continue
                for rect in annot.rects:
                    add([rect], width_pt, BAND_ANNOT, CLICK_HREF,
                        rank=BAND_RANK_ANNOT,
                        title=_annot_label(annot, text))

        links = None if held else self.links_by_page.get(page)
        if links and self.layout:
            width_pt = self.layout.boxes[page].w_pt
            for link in links:
                # The same href as every other anchor: which link was
                # pressed is decided by _link_at, against the point, so a
                # link does not have to be emitted after anything in order
                # to win a press. It is a hit area and a tooltip -- and the
                # tooltip is new. A phantom has no hover, so until now a
                # reader was one press from anywhere the document's author
                # chose, with no way to look first.
                #
                # Order still decides the TOOLTIP, because a title belongs
                # to the element the pointer is over rather than to a point.
                # Two links may overlap each other; nothing else on the page
                # is an anchor at all any more.
                add([link.box], width_pt, BAND_LINK, CLICK_HREF,
                    rank=BAND_RANK_LINK, title=_link_label(link))

        # EVERY band on the page, in one vertical order, whatever kind it is.
        # Rows written out of vertical order do not merely lose their own
        # press: a page carrying an ordered column and a shuffled one
        # answered three presses out of eighty, so a handful of link
        # rectangles in mutool's order could have cost a page of line
        # targets that were themselves perfectly sorted.
        #
        # Rank breaks a tie at the same top edge, and is the overlap policy:
        # a link is emitted after a line target on the same line, so the
        # link takes the press.
        for (_top, _rank, _area, rect, width_pt, src, href, pad,
             title) in sorted(pending, key=lambda entry: entry[:3]):
            for scaled in pdftext.scale_rects([rect], width_pt, width_px,
                                              pad=pad):
                kept = overlay.clamp_bands([scaled + (src,)], width_px,
                                           height_px)
                if kept:
                    bands.append(kept[0])
                    hrefs.append(href)
                    titles.append(title)
        return bands, hrefs, titles

    # -- state changes -----------------------------------------------------

    def invalidate(self, keep_anchor=True, stretch=False):
        """Drop every raster and re-lay out: zoom, resize, invert.

        `stretch` is for a change of SIZE -- a zoom, a refit -- and of
        the page APPEARANCE. The pages in view keep the raster they have,
        drawn at the new size, until their re-render lands: blurred for a
        moment on the way up, never blank. The review of 2026-08-28 found
        every zoom turning the page being read into a flat rectangle for a
        few hundred ms, because this dropped everything. An appearance is
        chosen by looking (the selector's preview), so its pages swap once,
        old look to new (hue rev3, F8). Everything is still dropped for a
        change of the scheme's TINT: there the old pixels are the wrong
        pixels, met unasked -- the previous build's too. A reload does not
        come here: it keeps the pages near sight as the previous build's
        until each new one lands (reload, keep the old pages, his decision
        2026-12-01).

        Safe for the layout by construction: a phantom declares its width
        and height, and the image is drawn to that box -- which is how the
        1x1 placeholder has always filled a whole page.
        """
        if not self.layout:
            return
        if keep_anchor:
            self.keep_anchors()
        if not self.reads_open:
            # Nothing reads (0.4): every drawn page stays, stretched to the
            # new size (his Q4), and keeps its colours through an invert or
            # a scheme change (R6) until the Reload or the put-back.
            kept = self._all_rasters()
            # A tint drops them here too: the read of a recompile closes
            # the reads, and its old colours stood a render (paths F2).
            previous = dict(self.previous) if stretch else {}
        else:
            kept = self._on_screen_rasters() if stretch else {}
            # The previous build's rasters as a stretch keeps any: near
            # sight, still the previous build's. A tint drops them.
            previous = self._on_screen_rasters(self.previous) if stretch \
                else {}
        self._drop_held_flash(set(self.previous) - set(previous))
        self._drop_rasters()
        self.stale = kept
        self.previous = previous
        self.apply_width()
        # The true-up's residuals stay: they are Sublime's own error per
        # spacer, not the old size's (the re-review's R2-2) -- cleared, every
        # tint, scheme, zoom and refit would learn them again, a push more.
        self.apply_phantoms(reflow=keep_anchor)
        self.restore_anchor()
        self.update_status()
        self.sync_wanted()

    def _all_rasters(self):
        """Every page drawn now, a finished raster or a stretched one."""
        with self.cond:
            kept = dict(self.stale)
            kept.update(self.cache)
        return kept

    def _all_sheets(self):
        """Every page showing a picture now: _all_rasters and the previous
        build's."""
        kept = self._all_rasters()
        with self.cond:
            for page, url in self.previous.items():
                kept.setdefault(page, url)
        return kept

    def _on_screen_rasters(self, sheets=None):
        """The rasters of the pages in view and one either side, for a
        stretch -- whatever those pages show NOW: a finished raster, or one
        already stretched by a zoom whose re-render has not landed, so two
        quick presses of ctrl+= keep the picture instead of blanking at the
        second.

        Bounded by the viewport, not by the cache budget. The point is the
        page the reader is looking at; a stretched copy of every resident
        page would double the memory for pages nobody can see.
        """
        kept = {}
        near = {near for page in self._on_screen()
                for near in (page - 1, page, page + 1) if near >= 0}
        sheets = (self.cache, self.stale) if sheets is None else (sheets,)
        with self.cond:
            for page in sorted(near):
                url = next((s[page] for s in sheets if page in s), None)
                if url:
                    kept[page] = url
        return kept

    def keep_anchors(self):
        """Before a reflow: where each view's reader is (Place.keep_anchor),
        so each keeps its content -- a zoom in a far clone keeps the clone's
        page, and the tab's (V2)."""
        for place in self.live_places():
            place.keep_anchor()

    def restore_anchor(self):
        """After a reflow: every view put back on its content."""
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        for place in self.live_places():
            place.restore_anchor()

    def set_zoom(self, zoom):
        # His zoom is a move of his: a forward search's band is not put back
        # across it (only a refit's reflow keeps it, Place.band).
        for place in self.live_places():
            place.band = None
        self.zoom = max(0.1, min(float(zoom), 8.0))
        self.view.settings().set("pdf_pane_zoom", self.zoom)
        self.invalidate(stretch=True)

    def refit(self):
        """A resize: the same pages at a new width, so a stretch like a
        zoom. poll() schedules this rather than a plain invalidate()."""
        self.invalidate(stretch=True)

    @property
    def invert(self):
        """mutool draw -I for the pages: the INVERT appearance."""
        return self.appearance == INVERT

    def reload(self):
        """Re-read the file after it changed on disk, holding position.

        This is the point of the package if you are recompiling LaTeX, so the
        anchor is taken before anything else and the buffer is only rewritten
        when the page count actually changed.
        """
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        if not self.layout:
            return
        # One reload at a time (0.3): a newer change is the next tick's.
        if self.disk[0] == declined.RELOADING:
            return
        # What the warning asks at its end (0.5): the claim before, and the
        # marks a changed file can move or drop.
        self._before_reload = (self.claim, self._marks_to_warn())
        for place in self.live_places():
            place.hold_anchor(place.reader_anchor())
        # Keep the old pages (his decision 2026-12-01): what the pages near
        # sight show now -- finished, stretched or kept from a reload before
        # -- stays on screen as the previous build's, until each new raster
        # lands; _reloaded keeps those whose box the new build keeps. The
        # rest goes, as it always did.
        previous = self._on_screen_rasters(self._all_sheets())
        boxes = {page: self.layout.boxes[page] for page in previous}
        self._drop_rasters()
        self.previous = previous
        self._previous_boxes = boxes
        self._drop_text()
        # Nothing reads until the reload claims, and poll posts nothing.
        self._enter(declined.RELOADING, self.disk[1])
        # No index work until the new geometry: _begin_index declines, and
        # _reloaded starts it on the new layout (F3, A1).
        self._reload_hold = ("reading", self.doc_gen)
        # A find or a count parked before the reload says its window line
        # now, not the old document's count, and is re-driven at the first
        # delivery after it (B3).
        self._resume_step()
        # doc_gen, NOT generation. `generation` is the RASTER stamp, bumped by
        # every zoom, invert, resize refit and restyle -- so a keypress while
        # geometry() was in flight threw the reload away, and poll() had
        # already claimed the new mtime, so nothing retried. The tab then
        # showed the old page count with the new file's rasters squashed into
        # it, silently, until the next recompile. doc_gen moves only for
        # _drop_text and close(), which are the two cases where a reload
        # answer really is worthless -- and _drop_text just bumped it.
        gen = self.doc_gen
        chrome = self.layout.chrome
        # The header the read starts under: a regap skips a reloading
        # Viewer, so a GAP that came during the read is the landing's
        # (_reloaded builds at its height then; a title-only change keeps
        # the calibrated chrome).
        header_then = current_header()
        # The read's count on the bar, as a load's (his decision 2026-11-19),
        # once the rebuild's line is shown (_say_count).
        counted = {}
        if getattr(type(self.backend), "geometry_progress", False):
            counted["progress"] = R.LoadProgress(
                lambda done, total: sublime.set_timeout(
                    lambda: self._say_count(gen, done, total, rebuild=True),
                    0))
        # The rebuild start (round 2): the line at REBUILD_LINE_S into the
        # read, not before -- the same post for every value, 0 included.
        # `ended` is the read's, set the moment geometry() returns or raises.
        ended = []
        sublime.set_timeout(lambda: self._say_rebuild(gen, ended),
                            int(max(0, REBUILD_LINE_S) * 1000))

        def work():
            boxes, warning, error = None, "", None
            entries, no_eof = None, False
            # Just before the read: the claim, and C-5''s stamp (0.1).
            st = _stat(self.path)
            stamp = _state_of(st)
            try:
                boxes, entries = self._read_geometry(counted)
            except R.DamagedDocument as e:
                if e.boxes and e.recoverable:
                    boxes, warning = e.boxes, str(e)
                    no_eof = bool(getattr(e, "no_eof", False))
                    entries = getattr(e, "outline", None)
                else:
                    error = str(e)
            except Exception as e:
                error = declined.said_text(e)
            ended.append(True)
            if boxes and not error and counted:
                # P-1, the rebuild's: the read is done, the layout next --
                # said when the line was shown, or when the landing is
                # predicted to hold the UI (landing_holds; the layout is
                # read here safely: only _reloaded, not posted yet,
                # replaces it).
                pages = len(boxes)
                show = self._count_owner == gen or landing_holds(
                    pages, pages != self.n_pages())
                self._say_final(lambda: self._say_count(
                    gen, pages, pages, rebuild=True, final=True, take=show))
            sublime.set_timeout(
                lambda: self._reloaded(
                    gen, chrome if current_header()[0] == header_then[0]
                    else current_header()[0], boxes, warning, error, stamp,
                    st, outline=entries, no_eof=no_eof), 0)

        threading.Thread(target=work, daemon=True).start()

    def _place_left(self):
        """C-6: the place the generation before this one left on the view
        (carry_out's pdf_pane_anchor), taken and applied. True if one
        was."""
        settings = self.view.settings()
        left = settings.get("pdf_pane_anchor")
        if not left:
            return False
        settings.erase("pdf_pane_anchor")
        place = self.tab_place
        try:
            place.hold_anchor((int(left[0]), float(left[1])))
            place.h_anchor = left[2] if len(left) > 2 else None
        except (TypeError, ValueError, IndexError):
            return False
        place.restore_anchor()
        return True

    def take_carry(self, carry):
        """What the generation before this one held for this tab, taken by
        its next Viewer (C-9', C-13, C-7): its undo and redo, the stale set,
        the unconfirmed set (undo-edit), its search. Each field on its own:
        one that cannot be read is dropped with a line, and the others are
        taken."""
        for field, take in (
                ("undone", lambda items: [mark_from_item(i) for i in items]),
                ("made", lambda items: [annot_from_item(i) for i in items]),
                ("unfit", lambda items: {tuple(i) for i in items}),
                ("unconfirmed", lambda items: {tuple(i) for i in items}),
                ("query", lambda query: query),
                ("flags", lambda flags: pdftext.Flags(*flags)
                 if flags else None)):
            if field not in carry:
                continue
            try:
                value = take(carry[field])
            except Exception as e:
                print("PdfPane: the reload's %s of %s was dropped (%s)"
                      % (field, os.path.basename(self.path), e))
                continue
            setattr(self, {"query": "last_query",
                           "flags": "last_flags"}.get(field, field), value)

    def _reloaded(self, gen, chrome, boxes, warning, error, stamp=None,
                  claim_st=None, outline=None, no_eof=False):
        # P-3: whatever this answer is -- a landing, a failure, one dropped
        # for a stale generation -- the count no longer owns the line, and
        # every place writes its page line afresh at the landing or the next
        # tick (Place.update_status writes only a changed line).
        self._count_owner = None
        for place in self.live_places():
            place._status_line = None
        # PdfPane: Reload's "reloading" is over with any answer -- a
        # landing, a failure, a dropped one -- unless a newer line has
        # replaced it.
        self.clear_sync_status(self.reload_line_gen)
        if gen != self.doc_gen or not self.view.is_valid():
            # A dropped answer is never permanent: poll's next tick decides
            # the file afresh (no `seen`).
            if not self._closed and self.disk[0] == declined.RELOADING:
                self._enter(declined.WRITING, None)
            return
        # The hold ends here, before anything below can raise: a `reading`
        # left behind would park every later find for good (B10).
        self._reload_hold = "failed" if error else None
        self._stopped_at = None         # a landing: the tab reads the file
        boxes_then, self._previous_boxes = self._previous_boxes, {}
        if error:
            # The declined state with its reason (0.3), its line on the
            # state's own key; the claim stays, and this file is not
            # retried by step 5 (failed_at). Every raster was dropped before
            # the read; the pages near sight were kept as the previous
            # build's (reload). A changed file's failure enters `changed`
            # below, which retires them and pushes: those pages go blank.
            # A failure of the very file claimed keeps them, and the reads
            # open again redraw them.
            print("PdfPane: reload of %s failed: %s" % (self.path, error))
            # A forward search kept for this reload is dropped; its .tex is
            # told the line the PDF now holds (C20).
            dropped, self._after_reload = self._after_reload, []
            if stamp is not None and stamp == self.claim:
                # The file the tab claims did not change: master's failed
                # reload, its line, and the state stays claimed -- "changed
                # on disk" would be a lie about it.
                said = declined.again_line(self.path, error)
                self.say("pdfpane_err", said)
                # The renderer arm ends here as at a success (M-10): kept,
                # it read the same file again at every tick, a failure
                # each time. Reload or a file change tries again, as the
                # changed branch's failed_at already rules.
                self._renderer_stale = False
                self._enter(declined.CLAIMED, stamp)
            else:
                self.failed_at, self.failed_why = stamp, error
                # The disk line says this failure and its reason; a line on
                # the error key -- a draw failure, an earlier "could not
                # read again" -- is of the version before, and would stand
                # beside it (triage 029 (b)), as the landing's unsay ends it.
                self.unsay("pdfpane_err")
                self._enter(declined.CHANGED, stamp)
                said = self._disk_line()
            self._tell_dropped(dropped, said)
            # The index is *failed*, not merely empty, and stays so until a
            # reload succeeds (A5). An empty index would answer "no match"
            # for every search -- which the reader would take for an answer
            # about their document rather than about a failed reload -- and
            # rebuilding it would read the old layout's page count from the
            # new file. A find or count parked in the window is re-driven
            # and says the failed line, which is true.
            self.index_state = "failed"
            self._resume_step()
            self._scan_read()
            return
        self.unsay("pdfpane_err")
        self._overwritten_gone()
        self.warning = warning
        self._warning_no_eof = bool(warning) and no_eof

        old_pages = self.n_pages()
        # Keep the calibrated chrome: it is a property of the editor's
        # rendering, not of the document, and re-measuring it costs a frame.
        # And the tail after the last page's line, for the same reason.
        tail = self.layout.tail
        self.layout = Layout(boxes, chrome=chrome)
        self.layout.tail = tail
        # The true-up's residuals are per block of the old document (V-9).
        self._residual.clear()
        self.geometry_stamp = stamp
        # The previous build's rasters stay only on a page the new build
        # still has, at the box they were drawn for: its size, its crop
        # offset and its /Rotate (PageBox equality). A page turned, resized
        # or past the new end goes to the placeholder; a page new in this
        # build was never kept.
        with self.cond:
            for page in list(self.previous):
                if page >= len(boxes) or boxes_then.get(page) != boxes[page]:
                    self.previous.pop(page, None)
                    self._html.pop(page, None)
        if self.search is not None:
            # A session built against the old document walks pages that no
            # longer exist, or never reaches the ones that appeared: after a
            # recompile that shortened the document it parks forever, and
            # after one that lengthened it, it reports "no match" for text
            # that is there.
            self.search.n_pages = self.n_pages()
            self.search.start_page = min(self.search.start_page,
                                         max(0, self.n_pages() - 1))
        self.apply_width()
        # Not only when the page COUNT changed. That was the whole test
        # until 2026-08-26, and it meant a tab whose buffer had been
        # replaced by the document's own bytes -- same page count -- came
        # back from "PdfPane: Reload" with the pages embedded in the PDF
        # source. Reload is the reader's escape hatch; it has to repair the
        # shape, not just the geometry.
        if self.n_pages() != old_pages or not self.buffer_is_ours():
            self.write_buffer()
        # The new outline with the new layout, before the first push and
        # the first update_status: the old one stood through the read, over
        # the old layout it describes, and the bar never lost its section
        # (Part 1 P1-2). None: no outline came with the read, and the worker
        # reads it after the landing (start_outline below), as before.
        if outline is not None:
            self._install_outline(*outline)
        else:
            if self.outline or self.outline_gaps != R.NO_GAPS:
                self.outline, self.outline_gaps = [], R.NO_GAPS
            self.outline_state = "absent"
        self.apply_phantoms()
        self.restore_anchor()
        # The claim is the stat just before the read (0.1), claim_gen
        # bumped: a change during the read is the next tick's.
        before, marks = getattr(self, "_before_reload", (None, False))
        self._renderer_stale = False
        self._claim(claim_st)
        # Find All's lists (his Q2): rows read of this very file carry on,
        # a list still reading from its frontier; rows of another version
        # are told so, and matches re-lists a panel and freezes a tab.
        self._lists_reclaimed()
        self.update_status()
        self.sync_wanted()
        self.start_links()
        self.start_annots()
        self.start_outline()
        # The one warning (0.5), only for a changed file: a reload of the
        # same file says nothing (PdfPane: Reload of it, the renderer arm, a
        # put-back).
        if marks and self.claim != before:
            self._warn()
        # A forward search kept for this reload -- pressed during it or
        # while the build wrote, or a dialog's Reload -- runs now (v4 1.1,
        # master's on_stale).
        after, self._after_reload = self._after_reload, []
        for step in after:
            try:
                step()
            except Exception:
                traceback.print_exc()
        # A recompile is exactly when a document gains synctex data, or loses
        # it because the build stopped passing -synctex=1, so this is looked
        # up again rather than assumed to be what it was at load.
        self.find_sidecar()
        self.warm_sync()
        self.sync_absent = False        # a rebuild can install the tool too
        # _drop_text has just emptied line_boxes, which is what a press
        # is resolved against and what `text_near` gates the right-click
        # menu on. So a reload re-reads the text as the open does, for
        # every document (his Q-R, 2026-11-09: "the naive but correct
        # approach to reload"). It ran only with a search open or SyncTeX
        # usable, and every other PDF came back from a recompile with no
        # index at all, and the text entries were shown over every margin
        # until a search or a reopen read the text again.
        #
        # Not on a backend without structured text: there the index fails
        # on its first chunk, and starting it here would say "could not
        # index the text" after every reload, a limit of the backend worded
        # as if it were the file's. A search cannot start there either.
        # _begin_index declines there, as it does for every start.
        #
        # The document changed, so the old hits describe text that may not
        # be there any more -- and so do the line boxes the click targets
        # and the menu are built from. Rebuild rather than paint stale
        # rectangles.
        self._begin_index()
        self._scan_read()

    def _scan_read(self):
        """The reload has queued what it reads of the document again: the
        scan may follow them. Held from _drop_text to here, because a poll
        in between would offer it before them (C30)."""
        with self.text_cond:
            self._scan_reading = False
            self._text_wake = True
            self.text_cond.notify()

    def _drop_text(self):
        """Forget everything derived from the document's text (a reload).

        doc_gen is what makes the requests already in flight land on the
        floor: without it a chunk read from the previous revision would be
        absorbed as if it described the file now on disk.
        """
        self.doc_gen += 1
        self.links_by_page = {}
        self.links_state = "absent"
        self.annots_by_page = {}
        self.annots_state = "absent"
        # The outline is KEPT (Part 1 P1-2): it stays with the old layout it
        # describes, which is what is on screen through the read, and the
        # landing replaces it -- the bar's section no longer leaves for the
        # whole read and the worker's reads after it.
        self.flash = None
        self._set_sync_status("")
        # The .tex lines this PDF's forward searches wrote go with it.
        forward_drop(self)
        self._forget_text()
        with self.text_cond:
            # And the pictures, all of the scan's queue, and its job: the
            # delivery in flight lands on the old doc_gen and is dropped,
            # so the in-flight set is cleared here (M2).
            self._preempt_scan(any_kind=True)
            self._scan_reading = True       # until _reloaded has queued
            self._scan.forget()

    def _forget_text(self):
        """The text half of _drop_text, which our own save of a mark that
        draws text runs too (_text_changed): the index, the line boxes, the
        search's read pages and its line, Find All's store and the text
        queues. What a read in flight brings back is the version's to judge
        (_text_kept): a reload's lands on the old doc_gen, a save's on the
        old claim, and is asked again."""
        self.index_state = "absent"
        self._index_read = set()
        self.index_probes = {}
        self.unreadable_pages = set()
        self.has_text = False
        self._sync_ready_said = False
        self.line_boxes = {}
        pages = set(self.text_rects)
        self.text_rects = {}
        self._hits_capped = {}
        # _pending_step is KEPT: a step parked before a
        # reload is re-driven at the first delivery after it (B3). Clearing
        # it left its "searching" line up with nothing outstanding.
        # The search's line ends with the version it described (stale find
        # line, route 10): the cursor goes through its owner, and with no
        # search the line is erased all the same. The session keeps the old
        # match's place (D1b), which the next walk starts from. A parked
        # step's line is said again by reload()'s _resume_step, right after.
        self._count_split = set()
        if self.search is not None:
            self.search.forget()
            self._set_cursor(None)
        else:
            self._set_search_status("")
        # Find All's lists keep their rows and frontiers; what was read for
        # them describes the version going (find-all 0.3: a reload's start
        # is an edge, said below).
        self._list_store = {}
        self._index_error = None
        self._index_failed_at = None
        pages |= self._preview_drop()
        with self.text_cond:
            self._index_want = None
            self._index_taken = None
            del self._xml_urgent[:]
            del self._xml_want[:]
            del self._xml_solo[:]
            del self._xml_list[:]
            self._xml_inflight.clear()
            # The count's read too: its answer would land on the old
            # version and be dropped (count design rev 2, 1.3).
            del self._count_want[:]
            self._count_inflight.clear()
            self._preempt_count()
        for page in pages:
            self._html.pop(page, None)
        self._lists_say()

    def _text_changed(self):
        """Our own save of a mark whose appearance may draw text -- a
        FreeText added, removed or edited, a stamp (TEXT_FREE_KINDS): mupdf
        draws a FreeText from its text and the structured text includes it,
        so the index and the pages the search read describe the version
        before the save. They are forgotten and the index is read again, as
        a reload does (_forget_text, _begin_index): without it a new search
        for the new word said "no match" and F3 stopped on a deleted match
        (the count's attack, truth 1b)."""
        # The count needs no call of its own here (the attack's T1): forget()
        # empties `counted` and the candidates, so nothing is left to count
        # until the index comes back, and each of its deliveries asks for the
        # count (_deliver_index -> _resume_step -> _queue_count); the cursor
        # is gone (_set_cursor(None)), so no line stands to be said again.
        self._forget_text()
        self._begin_index()

    # What a reduced backend costs, in the order a reader would miss it.
    # `supports_stext` is the one everything is built on: no structured
    # text means no search index, no word to highlight, no line to snap a
    # SyncTeX click to. A backend without it can draw pages and nothing
    # else.
    POPPLER_LOST = R.POPPLER_LOST
    #: What this tab says of the tool R-AUTO opened it with (R-BOX, R-TEXT;
    #: Windows only), the state when it opened: taken once, at its first
    #: landing (take_notice).
    tool_notice = None
    _notice_taken = False

    @staticmethod
    def _and_list(items):
        """"a, b and c". Joining with ", no " gave "no the outline"."""
        items = list(items)
        if len(items) < 2:
            return "".join(items)
        return "%s and %s" % (", ".join(items[:-1]), items[-1])

    def backend_note(self):
        """The status-bar note for a backend that can only draw, or ().

        Reported from the editor 2026-08-28, opening a document on Poppler:
        *"the context menu shows exactly one entry"*. Which was correct --
        every hidden entry would have refused, and an entry must never
        offer what it will refuse -- but correct and unexplained looks
        exactly like broken. Nothing anywhere named the backend: every
        mention of it was inside a failure message for a feature that is
        not in the menu to fail.

        The name alone would not have helped. *"Who knows Poppler,
        right?"* -- so the bar says what it MEANS, and the name second, for
        the reader who does know and wants to fix it.
        """
        # R-FOUND: a better tool for this PDF's location, after a settings
        # change (the palette's own write included), and the reopen.
        found = found_clause(self)
        found = (found,) if found else ()
        if self.tool_notice is not None:
            # The tool R-AUTO opened it with, per tab, between boxes (R-BOX
            # F8): its own line, master's note included.
            return (self.tool_notice.bar(os.path.basename(self.path)),) \
                + found
        if self.backend.supports_stext:
            return found
        # The setting that kept mutool out, stored when its location's
        # discovery published (R3-5): the poll reads one string, which
        # changes only then.
        note = self.backend.name
        bar_trouble = location_of(self.path).bar_trouble
        if bar_trouble:
            note += "; " + bar_trouble
        return (R.VIEW_ONLY % note,) + found

    def announce_backend(self):
        """Say once, per document, what this backend cannot do."""
        if self.backend.supports_stext:
            return
        said = ("PdfPane: %s is drawn by %s, which can only render pages. No "
                "%s" % (os.path.basename(self.path), self.backend.name,
                        self._and_list(self.POPPLER_LOST)))
        clause = backend_clause(self, lambda backend: backend.supports_stext)
        # Installing mutool cannot help when there is a clause (R3-4): it
        # says what can.
        print(said + (": %s." % clause if clause
                      else ". Install mutool for those."))

    def update_status(self):
        """Every view's status line, each with its own page (Place)."""
        for place in self.live_places():
            place.update_status()

    def status_line(self, page, going_to=None):
        """The status line of a view whose topmost page is `page`: the page,
        the buffer's zoom, its section and the document's mode. None while
        there is no layout. `going_to`: the page a destination owed is
        going to, the view not laid out yet (LAYING_OUT); `page` is then
        the page shown, None when none is (a dash, and no section or
        failed note: they describe what is on screen)."""
        if not self.layout:
            return None
        where = "Page %s / %d" % (NO_PAGE if page is None else page + 1,
                                  self.n_pages())
        if going_to is not None:
            where += " " + LAYING_OUT % (
                "" if page == going_to else GOING_TO % (going_to + 1))
        parts = [where,
                 "%d%%" % round(self.zoom * 100)]
        # Beside the page it is about, because that is what it is about. A
        # failed page draws a different sheet now, which says SOMETHING is
        # wrong; this is the half that says what. Both were missing: the
        # only record of a page the backend could not produce was one
        # console line at the moment it happened, long scrolled away by the
        # time the reader arrives at the page.
        #
        # Moves only when the topmost page does, like everything else here
        # -- status_probe.py holds this line to writing the bar only when
        # it has something new to say.
        if page is not None and page in self.failed:
            parts.append("this page could not be drawn")
        # WHERE the reader is comes first, then what MODE the tab is in.
        # They were interleaved, and "100%  inverted  Selection-Method" reads
        # as though `inverted` belonged to the section rather than to the
        # page -- reported from the editor 2026-08-28. Grouping them is half
        # the fix; the section sign is the other half, because a title is
        # the one part of this line that is the document's words rather than
        # ours, and it needs to look like it.
        #
        # Which section the reader is IN is the one thing a quick panel
        # structurally cannot say: it is modal and one-shot, and this has to
        # be true while they read. A bisect over a list already in document
        # order, on a line that only gets written when it changes.
        section = None if page is None else self.section_at(page)
        if section is not None and section[1].strip():
            parts.append(u"\u00a7 "
                         + overlay.shorten(section[1].strip(), SECTION_COLS))
        if self.appearance == INVERT:
            parts.append("inverted")
        elif self.appearance == SCHEME:
            parts.append("scheme colours")
        elif self.appearance == READABLE:
            parts.append("readable scheme colours")
        elif self.appearance_why:
            parts.append(self.appearance_why)
        parts.extend(self.backend_note())
        if self.warning:
            parts.append(self.warning)
        line = "  ".join(parts)
        # poll() runs eight times a second per tab and this string is the
        # same one nearly every tick -- it only moves when the topmost page,
        # the zoom or the inversion does. status_probe.py measures it: 240
        # polls of a document being read (one page turn every 20 ticks)
        # wrote the bar 240 times and the session settings 240 times, of
        # which 12 said anything new. Place.update_status compares.
        return line

    # -- polling -----------------------------------------------------------

    def _complete_on_disk(self):
        """complete_on_disk of the tab's file (R.ends_with_eof) -- True,
        False, or None when it cannot be read now (the tick then reads it
        again next time, and decides nothing)."""
        return complete_on_disk(self.path)

    def beat(self, live_ids, seen, seen_before):
        """This Viewer's turn in the tick (#4, the idle-lazy design 3.2,
        3.3), from S's reading: `live_ids` the views open, `seen` and
        `seen_before` the buffers in sight now and at the tick before.

        Liveness (J1) for every Viewer, from S, with no call of its own. An
        asleep Viewer whose buffer is in sight is woken (W2). A full poll
        when the buffer is in sight now or was at the previous tick (P1:
        the leaving tick takes the last scroll, the count's withdraw, a
        hookless close of a selected tab), when a laid-out Viewer has a
        place not laid yet (P2: a fresh-open landing waits; AS-9: never a
        Viewer with no layout), or while its regeometry window is open
        (P3: a regap of a hidden tab is settled by the poll's adoption,
        AP-3). Any other laid-out Viewer takes the slow beat; one with no
        layout (loading) liveness only."""
        if self._handing:
            return
        if self.view.id() not in live_ids:
            self._handing = True
            sublime.set_timeout(self._hand_on, 0)
            return
        key = self._shared_key
        if self.asleep:
            if key in seen:
                sublime.set_timeout(lambda: self.wake("in sight"), 0)
            return
        if key in seen or key in seen_before \
                or self._regeometry_since is not None \
                or (self.layout and self._unlaid()):
            self.poll(live_ids)
        elif self.layout:
            self._slow_beat()

    def _unlaid(self):
        """Has this Viewer a place not laid out yet (P2)? No API call."""
        return any(not place.laid for place in list(self.places.values()))

    def _slow_beat(self):
        """A hidden, laid-out Viewer's beat (#4, design 3.3), on the poll's
        own 0.7 s clock (`last_stat`, no timer of its own): the buffer's
        shape, its repair posted as the poll posts it (J3), then the disk
        tick (J10), unchanged. Nothing else: its first full poll at sight
        goes on from the state it was hidden in. Called by beat alone, whose
        S listed the tab's view this tick: a listed view is valid, so no
        is_valid() of its own (C3) -- R's memo answers tab_valid()."""
        now = time.time()
        if now - self.last_stat <= 0.7:
            return
        self._memo = (threading.get_ident(), {})
        try:
            if not self.buffer_is_ours():
                # As the poll's (below): one repair at a time, and the disk
                # tick waits for the buffer -- the next tick asks again.
                if not self._repairing:
                    self._repairing = True
                    sublime.set_timeout(self.ensure_buffer, 0)
                return
            self.last_stat = now
            self._tick_disk()
        finally:
            self._memo = None

    def _memo_now(self):
        """R's memo, for the poll's own thread while a poll or a beat runs;
        None for every other caller, which asks Sublime (design 3.4)."""
        memo = self._memo
        if memo is not None and memo[0] == threading.get_ident():
            return memo[1]
        return None

    def tab_valid(self):
        """The tab's is_valid(), read once per poll (R): a poll that goes on
        read it True at its start."""
        if self._memo_now() is not None:
            return True
        return self.view.is_valid()

    def poll(self, live_ids=None):
        # FIRST, before the is_valid() test below (15g, I2; the attack's F1):
        # a tab closed without a hook (Close Selected Tabs) answers
        # is_valid() False within 100 ms, and that test would close this
        # Viewer with the marks, path and password only it still holds. A
        # view not open in any window hands the document to a survivor of
        # its buffer, on the UI thread (C-59). Its id alone is asked: of
        # S's reading (`live_ids`, the tick's), else of the windows.
        if self._handing:
            return
        if not (self.view.id() in live_ids if live_ids is not None
                else live(self.view)):
            self._handing = True
            sublime.set_timeout(self._hand_on, 0)
            return
        if not self.view.is_valid():
            self.close()
            return
        if not self.layout:
            return
        # One reading per poll (R, design 3.4): the tab's is_valid() and
        # buffer_is_ours() are asked once and reused, by this thread only,
        # for this poll only.
        self._memo = (threading.get_ident(), {})
        try:
            self._poll_laid()
        finally:
            self._memo = None

    def _poll_laid(self):
        """poll()'s body: a live, valid, laid-out Viewer, under R's memo."""
        if (self._count_paused or self._count_want) \
                and not self._count_resume_queued:
            # The front test, each tick, while the count waits or has a read
            # asked for and not taken: no activation has to be heard (a
            # window's return re-activates its find field, not the tab; an
            # image sheet clicked away activates nothing). Leaving withdraws
            # the read not taken; coming back goes on.
            self._count_resume_queued = True
            sublime.set_timeout(self._count_resume, 0)

        # The buffer's shape, before anything reads a measurement off it.
        #
        # This is the tick, not a timer, because the timing is not knowable
        # from here: retargeting the tab back onto its PDF makes Sublime
        # read the file into the buffer somewhere around a second later,
        # with no event to hang a repair on -- so the repair was guessing at
        # delays and missing. Twice a line count, eight times a second, is
        # cheaper than being wrong about when.
        #
        # And it must come BEFORE the adoption below (calibrate's, until the
        # drawn window): a buffer holding the document's own bytes has a
        # layout height with nothing to do with the pages, and feeding that
        # to the adoption poisons the per-page
        # chrome for the rest of the session -- which is what "scrolling
        # through it loads pages into the source" looked like.
        #
        # poll() runs on Sublime's async thread and ensure_buffer() writes
        # to the view, so it is scheduled rather than called, and the flag
        # keeps a slow repair from being queued eight times a second.
        if not self.buffer_is_ours():
            if not self._repairing:
                self._repairing = True
                sublime.set_timeout(self.ensure_buffer, 0)
            # A fresh open's wait over an EMPTY buffer (RIG-5): the bar's
            # first number follows the viewport -- a wheel off page 1's slot
            # says the dash at once, back at the top "Page 1" (build2b's
            # re-check: nothing else rewrote it on a scroll). Written only
            # when it changed (Place.update_status).
            if self.view.size() == 0:
                self.update_status()
            return
        # A clone's Viewer rewrote the buffer -- a repair, a reload -- and
        # Sublime moved this view's phantoms with the old text, all to one
        # point. Pushed again, the reader put back where the last tick saw
        # them (review of the clone fix).
        if self._seen_rewrites != self._shared.rewrites:
            self._seen_rewrites = self._shared.rewrites
            for place in self.live_places():
                # The count before the anchor (F5): a move of ours between
                # the two reads is newer than the anchor, and wins (N2).
                count = place.destinations
                anchor = place.last_anchor
                if anchor is not None:
                    place.hold_anchor(anchor, count)
            sublime.set_timeout(self._follow_rewrite, 0)
            return
        now = time.time()
        places = self.live_places()
        # The font tick (the fold, BS-4). His own size in Packages/User/
        # PdfPane Pages.sublime-settings, edited with PDFs open, makes
        # Sublime lay every view of the syntax out again, and no event says
        # so: the line's height is the one cheap question that notices.
        # Until the adoption (_adopt_geometry) has the new chrome and the
        # new bare pitch, a view's y in the NEW layout would be mapped with
        # the OLD ones -- by the readings below and by the adoption's
        # anchors. If Sublime keeps the top line across
        # the re-layout, that lands about (the line's change x the pages
        # above) off: page 300 at 14 px is ~4,200 px. If it keeps the pixel
        # y, the mixed read happens to be right; which one it does is
        # unmeasured, so the rule does not depend on it. Each live place
        # keeps the anchor the previous tick read -- wholly in the old
        # geometry, at most an eighth of a second old -- with the count of
        # our moves now, so a move of ours inside the window wins at the
        # restore (N2). The first tick only records the height. The height
        # is read again after the extent below: a re-layout landing between
        # the two reads is this tick's font tick too (_font_tick).
        line = self.view.line_height()
        prior = [(place, place.last_anchor, place.last_position,
                  place.destinations) for place in places]
        if line != self._line_height:
            if self._line_height is not None:
                self._font_tick(prior, now)
            self._line_height = line
        # While the window is open no reading is taken, no refit is made,
        # and the adoption (_adopt_geometry) keeps the held anchors.
        regeometry = self._regeometry_since is not None

        # And where the reader is, while the buffer still means something.
        # A repair restores to this: the tick before the clobber is at most
        # an eighth of a second old, and it is the last moment at which the
        # viewport describes pages rather than somebody else's lines. And
        # while a restore is pending, its target is where the reader is, not
        # the host line Sublime's find scrolled to (step 0, item 4). Each
        # view's own, in its own layout. Not inside the font tick's window.
        reading = [] if regeometry else places
        # A clone's reading reads its rows, two to four of them, and a push
        # of the drawn window on the UI thread between two of them makes the
        # mapping straddle a spacer and its pages (the review's V-7): the
        # clones' notes of a tick a push came into are dropped -- the next
        # tick reads again. The tab maps by the Layout, never torn.
        rows_generation = self._window[0]
        notes = []
        for place in reading:
            # Only while the view is a reading of the pages (design 3, 2.1):
            # otherwise the stored place IS where the reader is, and moves
            # of ours write it. And only if no move of ours came during the
            # read (F6): this reading predates it, and would overwrite its
            # note with the place it left.
            moved = place.destinations
            if not place.reads():
                continue
            position = place.reader_position()
            # But not while a landing waits for its handler: Sublime's find
            # has scrolled the view away, and a reading taken now is what
            # the landing's restore would put back (review of 2026-09-13).
            if not place.landing_waits():
                place._noted = (threading.get_ident(), position)
                try:
                    notes.append((place, moved, position,
                                  place.reader_anchor()))
                finally:
                    place._noted = None
        rows_torn = self._window[0] != rows_generation
        for place, moved, position, anchor in notes:
            if rows_torn and not place.tab:
                continue
            if place.destinations == moved:
                place.last_position = position
                place.last_anchor = anchor

        # A width change means a refit. The threshold and the cooldown both
        # matter: an appearing scrollbar moves the width by a few pixels, and
        # re-rasterising on every such twitch can oscillate into a loop. It
        # waits out the font tick's window: a refit's keep_anchors would read
        # mixed, and a width that moved with the font is refit once the
        # window closes, against the settled chrome. The tab's extent, read
        # once for the poll (C2: read_visible and window_wanted share it).
        extent = self.tab_place.viewport_extent()
        if self.last_extent is None:
            self.last_extent = extent
        elif not regeometry and (abs(extent[0] - self.last_extent[0]) > 4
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
            # matches Layout, which then poisons the adoption
            # (_adopt_geometry).
            sublime.set_timeout(self.refit, 0)
            return

        # Layout settled or shifted: the geometry read off the view's own
        # rows, on the UI thread (_adopt_geometry). The poll MEASURES and
        # POSTS (the drawn window, RW-3): a chrome, a bare line's pitch or a
        # spacer's residual adopted here, on the async thread, could land in
        # the middle of a push and build half its spacers on the old one.
        # The extent is read between two looks at the push generation: a
        # push in between makes this reading half one layout and half the
        # next, and it is dropped -- the next tick reads again.
        generation = self._window[0]
        measured = self.view.layout_extent()
        # The font tick's second read (the fold review's C3-1): a re-layout
        # that landed after the height was read above and before this
        # extent was read made this tick's readings mixed, and this extent
        # is already the new layout's. So this tick is the font tick: its
        # readings are dropped, the previous tick's anchors held, and the
        # adoption below takes this extent with them.
        line = self.view.line_height()
        torn = self._window[0] != generation
        if line != self._line_height:
            self._font_tick(prior, now)
            self._line_height = line
            regeometry = True
        if not torn and measured != self.last_layout:
            self.last_layout = measured
            # Each count before its anchor (F5, N2), read now in the
            # geometry the view shows. Inside the font tick's window the
            # anchors held at its start stand: a reading now would be mixed.
            anchors = [] if regeometry else [
                (place, place.destinations, place.reader_anchor())
                for place in places]
            if not self._adopt_posted:
                self._adopt_posted = True
                sublime.set_timeout(
                    lambda: self._adopt_geometry(anchors), 0)
            # And across: a title cut by an estimate that proved short.
            # _tighten_titles reads the width again when it runs.
            if self._title_overflowed(measured[0]):
                sublime.set_timeout(self._tighten_titles, 0)
        # The window closes at the adoption of the first NEW extent reading
        # from the font tick's own on, once the Layout takes it as the
        # whole document (_adopt_geometry) -- or REGEOMETRY_S after the font
        # tick, however the layout went. A reading that did not change is
        # the old layout's, and would close it before the re-layout
        # arrives; the second read above makes the font tick's own extent
        # the new layout's whenever the height already is. The readings
        # resume from the next tick.
        if regeometry and self._regeometry_since is not None \
                and now - self._regeometry_since >= REGEOMETRY_S:
            self._regeometry_since = None

        # Fresh-open landings (design 3, 2.3, 2.6): a place not laid out
        # yet is laid at the first reading that qualifies, and what is owed
        # written then -- on the UI thread, which reads it again. The last
        # exit's clock starts at the first tick that gets here for the
        # place, so slow geometry reads and repair ticks do not count.
        for place in places:
            if place.laid:
                continue
            if place.unlaid_since is None:
                place.unlaid_since = now
            if place._settling:
                continue
            if place.qualifies():
                place._settling = True
                sublime.set_timeout(place.settle, 0)
            elif now - place.unlaid_since >= LAST_EXIT_S:
                place._settling = True
                sublime.set_timeout(
                    lambda place=place: place.settle(expired=True), 0)

        # Poll's tick (the declined-reload rule, 0.3): every 0.7 s, always --
        # with reload_on_change off too, which the declined state needs.
        if now - self.last_stat > 0.7:
            self.last_stat = now
            self._tick_disk()

        self.sync_wanted()
        self.update_status()

    def _tick_disk(self):
        """On the async thread: one stat, and -- only for a file that moved
        since the completeness was last read -- one complete_on_disk (v5
        0.3: in `changed` it is not read again until the file moves). Posts
        decide(now, complete, claim_gen) when the file is not what the state
        was decided on (`seen`), when a reader paused, or for the renderer
        arm. Nothing during a reload. Any change, not only a newer one: a
        PDF replaced by a copy that kept an older mtime (cp -p, rsync -t,
        unzip, Explorer's copy-and-replace) is a different document too.

        WRITING's tiers (EOF 2) read what this tick observes: the first
        stat of a new (mtime_ns, size) stamps `_seen_at`; a file that stays
        as it is past WRITING_QUIET_S posts the quiet (or stopped) line once
        (the quiet edge); a change after that line takes it away (E5 F4). A
        completeness that cannot be read now (None) is no verdict: no
        decide, nothing cached, the unread tier -- the next tick reads
        again."""
        state, seen = self.disk
        if state == declined.RELOADING:
            return
        claim_gen, claim = self.version
        st = _stat(self.path)
        now = _state_of(st)
        # The poll's own observation stamps the time (EOF 2, E2).
        if now != self._observed:
            self._observed, self._seen_at = now, _mono()
            if state == declined.WRITING and self._quiet_said:
                # E5 F4: a held quiet line goes with the quiet it said.
                self._quiet_said = False
                sublime.set_timeout(self._say_disk, 0)
        stale = self._renderer_stale and state == declined.CLAIMED
        if now == seen and not self.paused and not stale:
            # The quiet edge: the tier left "writing" while nothing changed.
            if state == declined.WRITING and not self._quiet_said \
                    and self._writing_tier() != "writing":
                self._quiet_said = True
                sublime.set_timeout(self._say_disk, 0)
                sublime.set_timeout(self._lists_say, 0)
            return
        if now is None:
            complete = False
        elif now == claim:
            # The file the tab read: its completeness is irrelevant, and the
            # renderer arm re-reads its own claimed bytes once (C4).
            complete = True
        else:
            known, complete = self._complete_seen
            if known != now:
                complete = self._complete_on_disk()
                if complete is None:
                    # Unreadable now: no verdict, nothing cached; the next
                    # tick reads again (E4 F1), the unread tier meanwhile.
                    self._unread = now
                    return
                self._unread = None
                self._complete_seen = (now, complete)
        sublime.set_timeout(
            lambda n=now, c=complete, g=claim_gen, s=st:
            self.decide(n, c, g, s), 0)


# ------------------------------------------------------------------- opening

VIEW_SETTINGS = {
    # OURS, and the whole menu. Sublime replaces its own Context menu for a
    # view that names one -- measured 2026-08-28 with a package-local file,
    # which was the open question. It is how Sublime does its widgets. See
    # `PdfPane Context.sublime-menu` for what that buys.
    "context_menu": "PdfPane Context.sublime-menu",
    # What the status bar would otherwise say about a PDF. The buffer is
    # one line per page and the syntax is ours -- both are what makes
    # everything else work, and the lines are a lie when reported: a reader
    # saw "Plain Text  Spaces: 4  Line 1, Column 1" sitting beside our own
    # "Page 3 / 338", claims about a document that has no lines. The
    # syntax's name is now true: "PDF" (below).
    #
    # `show_line_column` IS NOT A BOOLEAN. Sublime documents it in its own
    # Preferences.sublime-settings as "enabled", "compact" or "disabled",
    # and False is none of those -- it fell through to the count, so the bar
    # read "0 selection regions" instead, which is worse than what it
    # replaced: reported from the editor 2026-08-28, and a direct
    # consequence of clearing the selection below to take the caret off the
    # page. The other two really are booleans; Sublime says so in the same
    # file. Read there rather than assumed, this time. But only the line and
    # column go: set on the view, `show_syntax` and `show_indentation` read
    # back False and hide nothing on 4213 or 4215 -- the bar still shows
    # the syntax's name and "Tab Size: 4"; only the global keys hide them
    # (the counter rig, 2026-11-24), and neither does the syntax's own
    # settings layer (2026-11-29), so the syntax is named "PDF", which is
    # what the bar should say (docs/PLAN.md, X-BAR-SYNTAX).
    "show_line_column": "disabled",
    "show_syntax": False,
    "show_indentation": False,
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

PAGE_SYNTAX = "PdfPane Pages.sublime-syntax"
PLAIN_SYNTAX = "Packages/Text/Plain text.tmLanguage"


def page_syntax():
    """The resource path of the syntax a PdfPane tab wears.

    Found rather than spelled out. `Packages/PdfPane/...` is only right when
    the folder happens to be called PdfPane -- it is here, because the repo
    is junctioned in under that name, and it is under Package Control too,
    but a clone with any other folder name would get a syntax that silently
    does not exist. `find_resources` asks Sublime where the file actually
    is, which is the same question with a reliable answer.

    Prefers a copy sitting beside this module when more than one package
    ships the name, and falls back to Plain Text when there is none -- a
    half-installed package should look like it did before this existed, not
    raise.
    """
    try:
        found = sublime.find_resources(PAGE_SYNTAX)
    except Exception:
        return PLAIN_SYNTAX     # a stub is a stub, but not always complete
    if not found:
        return PLAIN_SYNTAX
    ours = "/%s/" % __name__.split(".")[0]
    for path in found:
        if ours in path:
            return path
    return found[0]


# -------------------------------------------------------------- colour scheme
#
# Step 4 of the native find plan (docs/PLAN.md, item 1): every PDF tab wears
# a scheme made from the reader's own (scheme.py) that hides what B' leaves
# on the host line. The reader's colours come from hidden output panels,
# the files go into Packages/User/PdfPane/, and the tab is pointed at them
# by resource path. Box 25 (2026-10-14): the tab wears its own window's
# scheme, a project's included, and follows Select Color Scheme's Enter and
# Esc.
#
# UI thread only, like the host line (step 2). Everything here talks to
# Sublime; the Preferences hook, the timers, prepare_view and each PDF tab's
# own settings callback run there, and on_activated_async and the project
# hooks hand their work over with set_timeout.

SCHEME_PANEL = "pdfpane_scheme"
SCHEME_FOLDER = ("User", "PdfPane")
# The one prefix of every file PdfPane writes, as a resource path:
# _scheme_file builds them from it and _is_pages recognises them by it.
SCHEME_RESOURCES = "/".join(("Packages",) + SCHEME_FOLDER) + "/"
# A new file is listed by find_resources about 470 ms after it is written
# (step 0, item 23), and one applied before that makes Sublime log "Unable
# to find" (item 22). So a new file is looked for every 100 ms for five
# seconds, ten times the measured wait; after that the next restyle looks
# again.
SCHEME_LISTING_MS = 100
SCHEME_LISTING_TRIES = 50
# A reading of the reader's scheme that differs from the last one acted on
# is acted on only when a second reading, this much later, agrees (rule S2,
# _scheme_settles). UI: Select Color Scheme sets Preferences on every entry
# it rests on for 250 ms (Default/ui.py), and each would otherwise leave a
# file and a listing poll behind. Not for lag: on 4213 a style() read is
# fresh once the set that changed it has returned. Its second use: a tab
# gets at most one 0 ms reading (_read_after_own_file) per this long
# (_tab_scheme_changed).
SCHEME_SETTLE_MS = 1000

# Every route by which a window's scheme can change, what wakes PdfPane for
# it, and the probe checks that drive it (tools/harness/scheme_probe.py and
# scheme_follow_probe.py). tests/test_wiring.py holds this list against the
# code, the probes and docs/PLAN.md's route table. None: nothing can drive
# that route offline; it is unmeasured.
SCHEME_ROUTES = (
    ("Preferences changed, the picker's hovers included",
     "preferences_changed", "P20"),
    ("a project opened into a window", "on_load_project_async", "P1"),
    ("the project file saved from a buffer", "on_load_project_async", "P7b"),
    ("set_project_data, window with a project file",
     "on_post_save_project_async", "P7b"),
    ("set_project_data, window without a project file",
     "on_activated_async", "P7e"),
    ("a PDF tab moved to another window", "on_post_move", "P9"),
    ("a restart into a project window", "plugin_loaded", "P17"),
    ("an OS light/dark switch under auto", "on_activated_async", "P19"),
    ("the project file edited outside Sublime", "on_activated_async", None),
    ("a scheme someone else sets on a PDF tab", "_tab_scheme_changed",
     "P23, P30"),
)

_scheme_settled = {}        # window id -> (mode, pairs) last acted on
_scheme_candidate = {}      # window id -> ((mode, pairs), settle gen)
_scheme_gen = 0             # the last settle timer armed
_scheme_fired = 0           # the last settle timer that ran
_hidden_panels = {}         # (window id, name) -> hidden panel
_scheme_checked = set()     # resource paths compared with scheme.text()
_scheme_listed = set()      # resource paths find_resources has listed
_scheme_waiting = set()     # resource paths _await_listing looks for
_scheme_given_up = set()    # resource paths PdfPane could not write, or
                            # Sublime did not list in time
_scheme_said = set()        # paths a console line has been printed for
_scheme_woken = set()       # window ids a project hook's pass is running for
_scheme_worn = {}           # tab id -> {key: value} sync_scheme put on it
_scheme_foreign = {}        # tab id -> the foreign values it last woke for
_scheme_read_lately = set()  # tab ids given a 0 ms reading less than
                             # SCHEME_SETTLE_MS ago
_scheme_setting = None      # the tab id PdfPane is setting scheme keys on;
                            # its watcher does not hear them
SCHEME_WATCH = "pdfpane_scheme"     # the tag of each PDF tab's add_on_change


def hidden_panel(window, name):
    """One of the window's hidden panels, created unlisted on first use and
    never shown: the three the scheme is read through, and the one the find
    panel's wiring asks Sublime's regex engine in (findui.py).

    Kept here once made; `find_output_panel` finds an unlisted panel too
    (4213), so the cache saves a lookup. Panels do not survive a restart,
    listed or unlisted, so each life starts with fresh ones.
    """
    key = (window.id(), name)
    panel = _hidden_panels.get(key)
    if panel is None or not panel.is_valid():
        panel = window.find_output_panel(name) \
            or window.create_output_panel(name, unlisted=True)
        _hidden_panels[key] = panel
    return panel


def is_hidden_panel(view):
    """Is `view` one of the hidden panels above? Nothing the reader did
    happens in one."""
    return any(panel.id() == view.id() for panel in _hidden_panels.values())


def _follow_project(window, panel):
    """Give the reader's panel the window project's scheme keys as its own,
    and take off every one the project does not name. True if it moved.

    An output panel does not inherit a project's settings on 4213, so
    without this a PDF tab never wore its project's scheme (PLAN item 1,
    step 4: a live bug, found 2026-10-10). A key is read back after its
    set: a null the panel will not hold is erased again, so R1 falls back
    to "left out" for it and no reading reports a move for ever.
    """
    wanted = scheme.project_keys(window.project_data())
    own = panel.settings()
    moved = False
    for key in scheme.SCHEME_KEYS:
        before = own.get(key)
        if key in wanted:
            if before != wanted[key]:
                own.set(key, wanted[key])
                if own.get(key) == wanted[key]:
                    moved = True
                else:                       # a null the panel will not hold:
                    own.erase(key)          # R1 falls back to "left out" for it
        else:
            own.erase(key)                  # no-op on a key it does not hold
            moved = moved or own.get(key) != before
    return moved


def reader_colours(window):
    """The reader's scheme in `window`: (mode, pairs, worn, moved), or None
    when it cannot be read. `moved`: the window's project moved the reader's
    panel in this call (_follow_project).

    `pairs` is ((background, foreground),) for a fixed scheme and (light,
    dark) for "auto"; `worn` is the pair a tab in that window shows now.

    Three hidden output panels per window. The first holds the window
    project's scheme keys as its own -- an output panel does not inherit a
    project on 4213 -- so its style() is what a normal tab in that window
    draws, "auto" resolved by the OS. For "auto" the other two are pointed
    at the reader's light and dark schemes and read in the same call. A read
    is fresh once the set has returned (4213); never call this inside a
    settings on_change callback, where an inheriting panel still answers the
    scheme from before the set (PLAN item 1, step 4: 36 of 36). Taking our
    scheme off the tab to read it flickered (item 21).
    """
    first = hidden_panel(window, SCHEME_PANEL)
    moved = _follow_project(window, first)          # before any style()
    worn = scheme.colours(first.style())
    if worn is None:
        return None
    reader = first.settings()
    if reader.get(scheme.COLOR_SCHEME) != "auto":
        return ("fixed", (worn,), worn, moved)
    panels = []
    for which, key in (("light", scheme.LIGHT_COLOR_SCHEME),
                       ("dark", scheme.DARK_COLOR_SCHEME)):
        panel = hidden_panel(window, "%s_%s" % (SCHEME_PANEL, which))
        wanted = reader.get(key)
        if not wanted:
            return None                 # nothing to point the panel at
        if panel.settings().get(scheme.COLOR_SCHEME) != wanted:
            panel.settings().set(scheme.COLOR_SCHEME, wanted)   # not a move
        panels.append(panel)
    pairs = tuple(scheme.colours(panel.style()) for panel in panels)
    return ("auto", pairs, worn, moved) if all(pairs) else None


def sync_scheme(view):
    """Put the generated scheme on a PDF tab, made from the reader's now.
    The pair the tab shows once it wears it; None while it does not.

    One file per colour pair (scheme.file_name), in Packages/User/PdfPane/
    under `sublime.packages_path()`. A fixed scheme sets the tab's
    `color_scheme` to its file; "auto" sets it to "auto" and the tab's
    `light_color_scheme` and `dark_color_scheme` to the two files, so
    Sublime picks by the OS itself (item 21).

    A reading is acted on once it has settled (_scheme_settles), or at once
    in a project hook's pass that moved the window's panel (rule S1a). A
    file's name is its colours, so the tab's settings are the record of
    what it wears: when nothing moved, nothing is written and nothing is
    set. A file Sublime has not listed yet is never applied (item 22) --
    the tab keeps what it has, and _await_listing comes back once it is
    listed. Nothing here deletes a file; a restored session's tabs point at
    them. What is put on the tab is recorded first (_watch_tab), so the
    tab's own settings callback can tell a scheme someone else set on it.

    The pair returned is the reader's own, from the first panel, and is
    what restyle() refreshes the pages from: it is the pair just applied,
    so restyle() never depends on when Sublime applies the set.
    """
    window = view.window()
    if window is None:
        return None
    reading = reader_colours(window)
    if reading is None:
        return None
    mode, pairs, worn, moved = reading
    at_once = moved and window.id() in _scheme_woken        # S1a
    if not _scheme_settles(window.id(), (mode, pairs), at_once):
        return None
    paths = [_scheme_file(*pair) for pair in pairs]
    if None in paths:
        return None
    unlisted = [path for path in paths if not _listed(path)]
    for path in unlisted:
        _await_listing(path)
    if unlisted:
        return None
    if mode == "fixed":
        wanted = {scheme.COLOR_SCHEME: paths[0]}
    else:
        wanted = dict(zip(scheme.SCHEME_KEYS, ["auto"] + paths))
    _watch_tab(view, wanted)
    _put_on_tab(view, wanted)       # our own sets are unheard (_put_on_tab)
    return worn


def _scheme_settles(window_id, key, at_once=False):
    """May this reading, `key` = (mode, pairs), be acted on?

    Rule S1: at once when `at_once` (a project hook's pass in which the
    project moved the window's panel), or when the window has no settled
    reading -- its first in this plugin life, or its first since its last
    PDF tab left it (_forget_empty_windows). Rule S2, every other reading:
    yes when it is the one last acted on in this window, or when it was
    seen before the last settle timer that ran was armed. A reading seen
    for the first time is remembered and the timer armed: about a second
    later restyle_all reads again, and only if that reading agrees is it
    acted on. Whether that timer's pass reached this window does not
    matter: a restored tab that fails to open and closes within the second
    leaves its window with no PDF tab for the pass to find, and the tab
    reopened there must not wait for a timer that has already run.
    """
    if at_once or window_id not in _scheme_settled:
        _scheme_settled[window_id] = key
        _scheme_candidate.pop(window_id, None)
        return True
    if _scheme_settled.get(window_id) == key:
        # Back where it was: a reading seen in between -- a scheme hovered
        # in the picker, then escaped -- is nobody's candidate any more.
        _scheme_candidate.pop(window_id, None)
        return True
    seen = _scheme_candidate.get(window_id)
    if seen is None or seen[0] != key:
        _scheme_candidate[window_id] = (key, _settle_later())
        return False
    if seen[1] > _scheme_fired:
        return False                    # its timer has not run yet
    _scheme_settled[window_id] = key
    del _scheme_candidate[window_id]
    return True


def _settle_later():
    """Arm the settle timer, standing down any armed before; its number."""
    global _scheme_gen
    _scheme_gen += 1
    gen = _scheme_gen
    sublime.set_timeout(lambda: _settle(gen), SCHEME_SETTLE_MS)
    return gen


def _settle(gen):
    global _scheme_fired
    if gen != _scheme_gen:
        return                          # a later reading armed another
    _scheme_fired = gen
    restyle_all()


def _scheme_file(background, foreground):
    """The resource path of the file for one pair, None if it cannot be
    written.

    Written when it is missing, and when it is not what scheme.text()
    makes -- a file an older PdfPane wrote, which is rewritten in place:
    that reloads in about 177 ms, without an error (item 21). Compared once
    a session, which on a restored tab is its first sync (step 6). A file
    that cannot be written is given up on (_scheme_given_up): the pages
    then follow what the tab wears.
    """
    name = scheme.file_name(background, foreground)
    resource = SCHEME_RESOURCES + name
    if resource in _scheme_checked:
        return resource
    folder = os.path.join(sublime.packages_path(), *SCHEME_FOLDER)
    path = os.path.join(folder, name)
    text = scheme.text(background, foreground)
    try:
        with open(path, encoding="utf-8") as f:
            stale = f.read() != text
    except (OSError, ValueError):
        stale = True
    if stale:
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as e:
            _say_once(path, "PdfPane: could not write %s (%s); PDF tabs keep "
                            "the colour scheme they have" % (path, e))
            _scheme_given_up.add(resource)
            return None
    _scheme_checked.add(resource)
    return resource


def _say_once(path, message):
    """A console line about one file, once a session: restyle runs on every
    activation, and a folder that cannot be written would say so each time."""
    if path not in _scheme_said:
        _scheme_said.add(path)
        print(message)


def _listed(resource):
    """Has Sublime's resource index listed this file yet?"""
    if resource not in _scheme_listed \
            and resource in sublime.find_resources(resource.rsplit("/", 1)[1]):
        _scheme_listed.add(resource)
    return resource in _scheme_listed


def _await_listing(resource):
    """Look for a new file until Sublime lists it, then put the schemes on
    every PDF tab. One look at a time per file, and a bounded number. When
    the looks run out the file is given up on (_scheme_given_up), and the
    pages are re-evaluated once: they follow what the tab wears. That pass
    runs while the file is still looked for, so it starts no new poll."""
    if resource in _scheme_waiting:
        return
    _scheme_waiting.add(resource)

    def look(tries):
        if _listed(resource):
            _scheme_waiting.discard(resource)
            restyle_all()
        elif tries > 1:
            sublime.set_timeout(lambda: look(tries - 1), SCHEME_LISTING_MS)
        else:
            _scheme_given_up.add(resource)
            restyle_all()           # the pages follow the tab; no new poll
            _scheme_waiting.discard(resource)
            _say_once(resource,
                      "PdfPane: Sublime has not listed %s after %.0f s; PDF "
                      "tabs keep the colour scheme they have until it does"
                      % (resource,
                         SCHEME_LISTING_MS * SCHEME_LISTING_TRIES / 1000.0))

    sublime.set_timeout(lambda: look(SCHEME_LISTING_TRIES), SCHEME_LISTING_MS)

def restyle_all(only=None, in_sight_only=False):
    """Re-evaluate scheme-dependent render state for every open viewer.

    Called when the settings file changes, because page_appearance decides
    whether a page is rendered through the tinted path at all -- and a
    raster made the other way is as stale as one made at the wrong width.
    `in_sight_only`: the tabs on screen only, the rest re-resolve at their
    activation -- a preview's, an Escape's, a choice's and the settings
    callback's pass (hue rev4, UI A6).
    Also when the COLOUR SCHEME changes, which until 2026-08-28 reached no
    code path in this package at all.

    Three things had to be right before a re-theme could be seen, and only
    the first was:

      * something has to notice. Only `PdfPane.sublime-settings` was
        subscribed; `Preferences.sublime-settings` now is too;
      * the guard has to test the right thing. It asked whether `tint` had
        moved, and `_tint_colours` returns None whenever `invert` is off --
        the shipped default -- so `tint` was None on both sides and the
        guard never fired;
      * something has to reach the SCREEN. `refresh_placeholder` rebuilds
        the placeholder and drops the html memo, and neither pushes a
        phantom, so every page already on screen kept the old colour until
        an unrelated render happened to re-push it.

    So: guard on the placeholder, which is what actually changed, and push.
    `invalidate()` when the tint or the appearance moved, because the
    RASTERS are stale then too; `apply_phantoms()` when only the
    placeholder moved, because the rasters are fine and re-rendering a
    document to recolour the gaps between its pages would be a visible
    stall for nothing.

    A document that gained synctex data since it was opened is picked up
    here too: prepare_sync() is idempotent and declines for a document with
    no synctex data beside it, or a machine with no synctex binary.

    And the tab's generated scheme (step 4 of the native find plan), which
    restyle() keeps right before anything else -- on a tab still loading
    too, so that one is not skipped here.

    `only`, a window id: that window's PDF tabs only (a project hook's
    pass; a project is one window's).
    """
    for viewer in list(VIEWERS.values()):
        if not viewer.view.is_valid():
            continue
        if only is not None:
            # A clone in that window counts (F-SCHEME).
            windows = [view.window() for view in buffer_views(viewer.view)]
            if not any(window is not None and window.id() == only
                       for window in windows):
                continue
        if in_sight_only and not any(in_sight(view)
                                     for view in buffer_views(viewer.view)):
            continue            # it re-resolves at its activation
        viewer.restyle()
        if viewer.layout is not None:
            viewer.prepare_sync()


def _pdf_windows():
    """{window id: window} for every window holding a live PDF tab, or a
    clone of one (F-SCHEME)."""
    found = {}
    for viewer in list(VIEWERS.values()):
        if not viewer.view.is_valid():
            continue
        for view in buffer_views(viewer.view):
            window = view.window()
            if window is not None:
                found.setdefault(window.id(), window)
    return found


def project_changed(window):
    """A project hook's pass (SCHEME_ROUTES): the window's PDF tabs follow
    its project in this call when the project moved the reader's panel
    (rule S1a). UI thread; the three hooks hand it over with set_timeout.
    Only this window: a project is one window's."""
    if window is not None and window.is_valid():
        _scheme_woken.add(window.id())
        try:
            restyle_all(only=window.id())
        finally:
            _scheme_woken.discard(window.id())
    _forget_empty_windows()         # a tab moved away may have emptied one


def _forget_empty_windows():
    """A window with no PDF tab left keeps no reading, so the next tab
    opened or moved into it is a first reading (S1b) rather than a
    candidate against a reading nobody refreshed. Closed windows go too."""
    live = _pdf_windows()
    for window_id in [w for w in _scheme_settled if w not in live]:
        del _scheme_settled[window_id]
    for window_id in [w for w in _scheme_candidate if w not in live]:
        _scheme_candidate.pop(window_id, None)


def _watch_tab(view, wanted):
    """Remember what sync_scheme puts on a PDF tab, and hear every change
    to the tab's settings (_tab_scheme_changed). Subscribed once a life,
    the tag cleared first, so a callback from an earlier life never runs."""
    if view.id() not in _scheme_worn:
        settings = view.settings()
        settings.clear_on_change(SCHEME_WATCH)
        settings.add_on_change(SCHEME_WATCH, lambda: _tab_scheme_changed(view))
    _scheme_worn[view.id()] = dict(wanted)


def _unwatch_tab(view):
    """A PDF tab closes: its record and its foreign value go, and its
    window may now have no PDF tab left (_forget_empty_windows)."""
    _scheme_worn.pop(view.id(), None)
    _scheme_foreign.pop(view.id(), None)
    try:
        view.settings().clear_on_change(SCHEME_WATCH)
    except Exception:
        pass                    # the view is already gone; nothing to clear
    sublime.set_timeout(_forget_empty_windows, 0)   # close may be off the UI thread


def _put_on_tab(view, values):
    """Set PdfPane's own scheme keys on a tab, unheard by its watcher; the
    keys that do not read back (masked from above). The tab's marker is
    left as the watcher will compute it next: forgotten when every key reads
    back, the masked keys' values when some do not."""
    global _scheme_setting
    own = view.settings()
    prior, _scheme_setting = _scheme_setting, view.id()
    try:
        for key, value in values.items():
            if own.get(key) != value:
                own.set(key, value)
    finally:
        _scheme_setting = prior     # a nested set of another tab gives ours back
    masked = [key for key, value in values.items() if own.get(key) != value]
    if masked:
        _scheme_foreign[view.id()] = tuple((key, own.get(key)) for key in masked)
    else:
        _scheme_foreign.pop(view.id(), None)
    return masked


def _is_pages(value):
    """One of PdfPane's own scheme files? A hover in Select Color Scheme
    never sets one (it sets listed names; a .hidden-color-scheme is never
    listed). Its reset_views does: it puts back what the tab wore."""
    return isinstance(value, str) and value.startswith(SCHEME_RESOURCES) \
        and value.endswith(scheme.EXTENSION)


def _wears_own_files(own):
    """Does the tab wear only PdfPane's own scheme files (a fixed one, or
    "auto" over two)?"""
    if own.get(scheme.COLOR_SCHEME) == "auto":
        return all(_is_pages(own.get(key))
                   for key in (scheme.LIGHT_COLOR_SCHEME,
                               scheme.DARK_COLOR_SCHEME))
    return _is_pages(own.get(scheme.COLOR_SCHEME))


def _tab_scheme_changed(view):
    """A PDF tab's settings changed. In a window whose project names
    `color_scheme` (null included), Preferences cannot reach the tab (R1),
    so a scheme anyone else put on it -- the picker's preview, ui.py:141-143
    -- is put back in the same call: there the PDF tab does not preview (his
    F1, 2026-10-12). Elsewhere it previews, as every tab does.

    Where it does not put a scheme back, it wakes a reading once per foreign
    value: at 0 ms, at most once a second per tab, when every foreign value
    is one of PdfPane's own files, through _read_after_own_file (the
    picker's Enter and Esc put back what the tab wore, and no hover sets
    one); else a settle timer later. A 0 ms reading on a hover would
    re-render per hover (box 25, his decisions 2026-10-13); the limit keeps
    a plugin that puts one of PdfPane's files back from a deferred callback
    from looping at 0 ms (2026-10-14).

    Runs inside the set (4213), where `get` is fresh. It reads no style()
    and follows nothing; PdfPane's own sets are unheard (_put_on_tab). A
    page turn costs one lookup and a `get` per key."""
    worn = _scheme_worn.get(view.id())
    if not worn or _scheme_setting == view.id():
        return
    own = view.settings()
    changed = [key for key, value in worn.items() if own.get(key) != value]
    if not changed:
        # Belt-and-braces: every wake-up ends in a read-back that also
        # forgets it (box 25 v3.5, rig attack minor 2).
        _scheme_foreign.pop(view.id(), None)
        return
    window = view.window()
    if window is None or scheme.COLOR_SCHEME not in \
            scheme.project_keys(window.project_data()):
        foreign = tuple((key, own.get(key)) for key in changed)
        if _scheme_foreign.get(view.id()) != foreign:
            _scheme_foreign[view.id()] = foreign
            if all(_is_pages(value) for _, value in foreign) \
                    and view.id() not in _scheme_read_lately:
                # At most one 0 ms reading per tab per SCHEME_SETTLE_MS: a
                # plugin that puts one of PdfPane's files back from a
                # deferred callback meets the settle timer, as in v3.3, not
                # a 0 ms loop.
                tab = view.id()
                _scheme_read_lately.add(tab)
                sublime.set_timeout(lambda: _scheme_read_lately.discard(tab),
                                    SCHEME_SETTLE_MS)
                sublime.set_timeout(lambda: _read_after_own_file(view), 0)
            else:
                _settle_later()
        return
    for key in _put_on_tab(view, {key: worn[key] for key in changed}):
        del worn[key]               # masked from above: not retried on every change
        _say_once(("scheme-mask", view.id()),
                  "PdfPane: a colour scheme above this tab's own wins (%s); "
                  "PdfPane stops putting its own back on it" % key)


def _read_after_own_file(view):
    """The reading 0 ms after someone else put one of PdfPane's own scheme
    files on a tab: Select Color Scheme's reset_views puts back what the tab
    wore when the picker opened. restyle_all, whose restyle() puts the record
    back on a settled reading and otherwise keeps or takes the paper as
    _paper_from_tab_allowed says; the settle timer when no window or no
    reading can be taken now (box 25, design v3.6)."""
    window = view.window() if view.is_valid() else None
    if window is not None and reader_colours(window) is not None:
        restyle_all()
    else:
        _settle_later()


def _paper_from_tab_allowed(view):
    """May restyle() take the pages' paper from the tab's own style() while
    sync_scheme says the tab wears no settled reading? Only when the tab
    wears its record (or has none yet), or wears the fixed reading's own
    file -- Esc after a rest, where Select Color Scheme has put back what
    the tab wore -- or when PdfPane gave up on a file of the window's
    settled reading (it could not be written, or Sublime did not list it in
    time) and the tab wears only PdfPane's own files. Never from a value
    someone else put on the tab: a hover, a console or plugin set, a scheme
    the picker took as a tab's original (box 25, design v3.6 and v3.6.1).
    Every caller of restyle() goes through this: the 0 ms reading, an
    activation, a listing poll, a restyle_all."""
    record = _scheme_worn.get(view.id())
    own = view.settings()
    if not record or all(own.get(key) == value for key, value in record.items()):
        return True
    window = view.window()
    reading = reader_colours(window) if window is not None else None
    if (reading is not None
            and _scheme_settled.get(window.id()) == reading[:2]
            and any(SCHEME_RESOURCES + scheme.file_name(*pair) in _scheme_given_up
                    for pair in reading[1])
            and _wears_own_files(own)):
        return True     # PdfPane gave up on this reading's file: the pages follow the tab
    return (reading is not None and reading[0] == "fixed"
            and own.get(scheme.COLOR_SCHEME)
            == SCHEME_RESOURCES + scheme.file_name(*reading[1][0]))


def _note_readings():
    """The first reading of a Preferences change, taken once its set has
    returned (preferences_changed). It names the candidate that the settle
    timer's pass, a second later, agrees with. It never acts, writes a file
    or sets a tab, so a reading taken too early costs a second, never a
    wrong colour. Its reader_colours call does point and move the hidden
    panels (_follow_project), so a project hook's pass that follows it may
    find nothing moved and take two readings instead. A window with no
    settled reading is left to that pass (S1b)."""
    for window_id, window in _pdf_windows().items():
        if window_id not in _scheme_settled:
            continue
        reading = reader_colours(window)
        if reading is None:
            continue
        key = reading[:2]
        if _scheme_settled.get(window_id) == key:
            _scheme_candidate.pop(window_id, None)      # back where it was
        else:
            _scheme_candidate[window_id] = (key, _scheme_gen)


def preferences_changed():
    """The Preferences hook. It reads, sets and writes nothing: it fires
    inside the set that changed Preferences, where an inheriting panel's
    style() still answers the old scheme (PLAN item 1, step 4: 36 of 36).
    The first of a change's two readings is queued for when the set has
    returned (_note_readings), and the settle timer armed here takes the
    second: the change is acted on about a second later. The picker re-arms
    it on every entry it rests on, so only the one that stays is acted on.
    This arm is what brings a Preferences change in at all."""
    sublime.set_timeout(_note_readings, 0)
    _settle_later()


# NO quiet_view, and the absence is a finding rather than an oversight.
#
# A tab restored from the session shows "0 selection regions" until
# prepare_view runs, because Sublime persists our own `pdf_pane_path` and
# not its display settings -- five of the former in the session file here,
# none of the latter -- and prepare_view waits on renderer discovery. So the
# display half was split out and applied on the plugin_loaded sweep, ahead
# of that wait.
#
# It made the count PERMANENT instead of transient. Measured from the
# editor: "now it appears all the time." The likeliest reading is that the
# sweep runs before Sublime has finished restoring the view's own settings,
# so the early write is clobbered by the restore and the later one lands on
# a view whose state has already been decided -- i.e. the wait was not the
# problem, and moving work in front of it lost a race that was not visible.
#
# Left as it was: the window is a second or two on a restored tab, once.

def prepare_view(view, path):
    """Mark a view as ours and strip the editor furniture off it.

    `pdf_pane` is what the keymap contexts test, and `pdf_pane_path` is what
    survives a restart -- the sweep in plugin_loaded() finds tabs by it.

    retarget() is what makes the tab answer `view.file_name()` with the PDF
    it is showing, so a key binding built on ${file} or ${file_path} -- open
    with the system application, reveal the folder -- works on a PdfPane tab
    the way it works on any other. The buffer holds one line per page, so a
    save would truncate the document: pdfpane.py refuses `save` and
    `prompt_save_as` in our tabs, and that refusal is the price of this line.

    Unconditional since 2026-08-28. It was behind a `report_file_name`
    setting, off by default, from M4b -- when the guards named above were
    written but unproven. They are proven now, and the setting was not
    paying for itself: `_pdf_of` in pdfpane.py answers None for a tab with
    no file name, and it gates the annotation flush, the mark undo and the
    listener-level save refusal. So the shipped default quietly meant that
    annotations could be made and never written, and ctrl+s over a pending
    mark opened a Save As dialog.

    Never a stuck tab (S-4): it gets no Viewer and no retarget.
    """
    if stuck(view):
        return
    seen(view)
    s = view.settings()
    s.set("pdf_pane", True)
    s.set("pdf_pane_path", path)
    for key, value in VIEW_SETTINGS.items():
        s.set(key, value)
    # Y: every view of the buffer saves in place from here on (v3.14.2).
    y_everywhere(view)
    # Scratch unless marks are waiting: a tab that carries them -- a clone
    # handed the document by a closing original (hand_over), a restored tab
    # -- must ask before it closes, and _load_pending only says so once the
    # load is done.
    view.set_scratch(not s.get("pdf_pane_pending"))
    # OURS, not Plain Text. It dimmed the page-number lines until they went
    # empty on 2026-09-13; now it scopes the host line's folded suffix, the
    # text the native find panel searches (set_suffix), so a colour scheme
    # can reach it. `PdfPane Pages.sublime-syntax` carries the rest.
    view.assign_syntax(page_syntax())
    # ONE EMPTY REGION, which is neither of the two obvious answers and is
    # the only one that leaves the status bar alone. Sublime describes the
    # selection there, and all three states were tried in the editor:
    #
    #   restored, non-empty  ->  "279 characters selected", permanently.
    #                            The session restores whatever the reader
    #                            last had over a buffer of page numbers.
    #   cleared, no regions  ->  "0 selection regions", permanently. Zero
    #                            is a count like any other, and
    #                            show_line_column does not govern it.
    #   one empty region     ->  Line and column, which show_line_column
    #                            "disabled" DOES suppress. Nothing.
    #
    # The cost is a caret at page 1's line, which is what clearing the
    # selection was for. Inline, that line IS page 1 (its header and the
    # page), and where the caret draws in a line that tall is the rig's to
    # say (RI-8) -- quieter, either way, than a sentence in a bar shared with
    # every other package, and quieter than either of the alternatives
    # above.
    #
    # NOT permanent, and must not be: the find panel's wiring (findui.py)
    # parks the selection on the hidden line of the search and collapses it
    # again, all the time. This only decides what a tab starts with.
    try:
        view.sel().clear()
        view.sel().add(sublime.Region(0))
    except Exception:
        pass                        # a view is a view, but not always ours
    # A caption the last unload left (the off caption, S-3): the PDF's name
    # again, unless the tab is stuck (S-6).
    give_back_caption(view)
    # Only when the tab names another file. A retarget makes Sublime read the
    # file into the buffer, and a clone handed the document already names
    # it: its buffer holds the marks' modified state, not the PDF's bytes.
    # Never while a save of the buffer is open, which names the tab where
    # Sublime's write is to fail or land (a decoy, REFUSAL) until its post
    # (D-4''); nor on a tab boot.py took off its PDF, whose name boot.py
    # gives back (D-3).
    name = view.file_name()
    if (not name or savenet.names_the_pdf(name, path) == "not") \
            and not saving(view) and not s.get(DETACHED):
        try:
            view.retarget(path)
        except Exception as e:              # an API that grew a guard
            print("PdfPane: could not retarget the tab to %s (%s)"
                  % (path, e))
    # The generated colour scheme (sync_scheme): a new tab wears it from
    # the start, and a restored one -- rebuild_views comes here from
    # plugin_loaded -- is checked against the reader's scheme as it is now.
    sync_scheme(view)


def find_here(window, path):
    """This window's tab showing `path`, or None."""
    for view in window.views():
        shown = view.settings().get("pdf_pane_path")
        # The own-name rule (names_the_pdf, 14.23.17.18 D): a case
        # spelling is this document only where the filesystem says so.
        if shown and savenet.names_the_pdf(path, shown) != "not":
            return view
    return None


def find_view(window, path):
    """The tab already showing `path`: this window's for preference, then
    any other window's.

    This window first, because that is where a command issued in it should
    be answered. Any other window's second, because a second PdfPane tab on
    one document is a second Viewer: its own render worker rasterising the
    same pages, its own whole-document text index, its own poll loop over
    the same file, and both of them writing pdf_pane_page. A forward search
    from a second window is exactly how that used to happen -- window A
    holding the PDF, window B holding the .tex, and nothing here looking
    past window B. twin_probe.py is that arrangement.

    The prototype's mistake is still a mistake, and is why this returns the
    view and makes no promise about focus: calling *this* window's
    focus_view() on a view owned by another one does nothing visible.
    _open_pdf() focuses it through the window that owns it.
    """
    here = None
    if window is not None:
        here = window.id()
        found = find_here(window, path)
        if found is not None:
            return found
    for other in sublime.windows():
        if other.id() == here:
            continue
        found = find_here(other, path)
        if found is not None:
            return found
    return None


def resolve_pdf(window, tex_path, text, override=None, may_stat=None,
                anchor=None):
    """The first existing candidate of the tier that governs a .tex, or
    None (design findpdf rev 3.1, 5.1, X-TIEBREAK). Each tier holds its
    own paths: an explicit `pdf_pane_pdf` (or the command's `pdf`) is the
    only candidate when it is set -- one that points nowhere stops there,
    the sibling never silently takes over (C1); else the output directory
    and root its magic comments declare, the root's directory, and the
    file's own sibling; with neither, the sibling alone. No tab outranks
    the order any more: the tab loop and its per-candidate find_view IPC
    went with A11 (C22), so an open tab of another candidate no longer
    beats what the file declares.

    `anchor`: where a relative `override` is taken from (5.2; the project
    file's folder for a .sublime-project's value, else None, the .tex's).
    `may_stat(candidate)`: False for a candidate in another location, which
    is not looked at -- the answer is then None, since a lower candidate
    would be a PDF the key does not use (M4, the review's F3). None: every
    candidate is looked at.

    The rest of rule P -- the remembered pick, the build that lists the
    file, the list -- is findpdf.decide's, on what a look found.
    """
    if override:
        names = synctex.pdf_candidates(tex_path, override=override,
                                       anchor=anchor)[:1]
    else:
        root, out_dir = synctex.resolve_magic(tex_path, text)
        names = synctex.pdf_candidates(tex_path, root, out_dir)
    for p in names:
        if may_stat is not None and not may_stat(p):
            return None
        if os.path.isfile(p):
            return p
    return None


# ---------------------------------------------------------- reading places
#
# Where each document was last left, keyed by path and kept outside the
# session. `pdf_pane_page` in the view's settings already survives a restart
# with the tab open -- Sublime persists it -- but it dies with the tab, so
# closing a document and opening it again landed on page 1. That is the one
# thing every reader expects a reader to remember.
#
# In the cache directory rather than in User settings, because it is derived
# state and losing it costs a scroll: it must not be something the reader has
# to think about, back up, or find in a settings file next to the ones they
# chose.
PLACES_FILE = "places.json"
# Enough to cover the documents anyone is actually working through; the file
# is read at startup, so it must not grow with every PDF ever opened.
PLACES_MAX = 250

_places = None                          # path -> page, in touch order
_places_dirty = False


# The store both of PdfPane's cache files use: sublime.cache_path()/PdfPane/
# <name>, a tolerant load, a write through a temporary file in the same
# folder and os.replace.

def _cache_file(name):
    return os.path.join(sublime.cache_path(), "PdfPane", name)


#: The damaged cache files already said, (name, mtime_ns, size): one
#: console line per damaged version, not one per read.
_CACHE_SAID = set()


def _cache_load(name):
    """The JSON value in the cache file `name`, or None: no file yet, or one
    we did not write. A damaged file -- not JSON, not UTF-8, nested past the
    parser's recursion limit -- is None too, with one console line, never a
    raise (review 7, F-A: a raise here failed every PDF's open)."""
    path = _cache_file(name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception as e:
        try:
            st = os.stat(path)
            key = (name, st.st_mtime_ns, st.st_size)
        except OSError:
            key = (name, None, None)
        if key not in _CACHE_SAID:
            _CACHE_SAID.add(key)
            print("PdfPane: %s could not be read (%s) -- it is taken as "
                  "empty" % (path, e.__class__.__name__))
        return None


def _cache_write(name, value, unique=False):
    """`value` into the cache file `name`, whole or not at all: a
    half-written file is one json.load rejects, which would lose every
    entry rather than the one being written. `unique`: the temporary file
    is a fresh mkstemp name, so two processes writing at once never share
    one (find-all OS-7); else `<name>.tmp`. Raises OSError."""
    target = _cache_file(name)
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    if unique:
        fd, tmp = tempfile.mkstemp(prefix=name + ".", suffix=".tmp",
                                   dir=folder)
        handle = os.fdopen(fd, "w", encoding="utf-8")
    else:
        tmp = target + ".tmp"
        handle = open(tmp, "w", encoding="utf-8")
    try:
        with handle:
            json.dump(value, handle)
        os.replace(tmp, target)
    except BaseException:
        if unique:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


def places():
    """The path -> page map, read once."""
    global _places
    if _places is None:
        _places = {}
        loaded = _cache_load(PLACES_FILE)
        if isinstance(loaded, dict):
            for key, page in loaded.items():
                if isinstance(key, str) and isinstance(page, int):
                    _places[key] = page
    return _places


def remember_page(path, page):
    """Note that `path` was last read at `page` (1-based). Not written yet."""
    global _places_dirty
    try:
        key = os.path.normcase(os.path.abspath(path))
    except (OSError, ValueError):
        return
    known = places()
    if known.get(key) == page and key == next(reversed(known), None):
        # Same page, and already the most recent entry: nothing to record and
        # nothing to reorder. This runs on the status-line tick.
        return
    known.pop(key, None)                # reinsert, so the order is touch order
    known[key] = page
    while len(known) > PLACES_MAX:
        del known[next(iter(known))]
    _places_dirty = True


def remembered_page(path):
    """The page `path` was last read at, or 0."""
    try:
        key = os.path.normcase(os.path.abspath(path))
    except (OSError, ValueError):
        return 0
    return places().get(key, 0)


#: What else is written with the places (findpdf's touches of the PDFs
#: chosen for a .tex, rule S: batched with save_places). Filled at import
#: by the modules that own them.
PLACES_HOOKS = []


def save_places():
    """Write the map out, if anything changed. Cheap enough to call often.
    The hooks' batches (PLACES_HOOKS) are written with it."""
    global _places_dirty
    for hook in list(PLACES_HOOKS):
        try:
            hook()
        except Exception:
            traceback.print_exc()
    if not _places_dirty or _places is None:
        return
    _places_dirty = False
    try:
        _cache_write(PLACES_FILE, _places)
    except OSError as e:
        print("PdfPane: could not save reading positions (%s)" % e)


# ------------------------------------------------- own saves (find-all 0.7)
#
# Which file states are PdfPane's own saves, and the build's time each was
# a save of: `built_ns` lives in a Viewer and in its tab's pdf_pane_built,
# and a tab that is closed takes both with it. Opened again, the PDF's date
# is our save's, not a build's -- this record says so. One record per
# document (the same path, or the same file by its non-zero dev and ino),
# in the order of saves, 250 documents; written only by our own save's
# claim, synchronously, re-read before each write; read without writing.
# Two Sublime processes sharing one cache folder (an elevated and a normal
# one on Windows) whose read-and-write of this file overlap can lose one's
# record: there is no lock file. Class 3, declared (review 7, F-B): such a
# loss is the lost record's cost -- that PDF's next reopen reads its date.
OWN_SAVES_FILE = "own-saves.json"
OWN_SAVES_MAX = PLACES_MAX


def own_saves():
    """The records as they are on disk now (never a copy kept here)."""
    return savenet.own_save_records(_cache_load(OWN_SAVES_FILE))


def record_own_save(path, st, built_ns):
    """Our own save of `path` left the file `st` describes; its build is
    `built_ns`. Upserted into the file as it is on disk now, and on disk
    before this returns. A failure -- an unwritable cache, a full disk,
    anything -- says one console line and never raises: it is inside our
    save's claim (review 7, F-A). Not a lock: two processes overlapping
    here can lose one's record (F-B, class 3)."""
    try:
        record = savenet.own_save_record(os.path.abspath(path), st, built_ns)
        records = savenet.own_save_upsert(own_saves(), record,
                                          OWN_SAVES_MAX)
        _cache_write(OWN_SAVES_FILE, records, unique=True)
    except Exception as e:
        print("PdfPane: could not record the save of %s (%s)"
              % (os.path.basename(path), e))


def own_save_build(st):
    """The build's time our own save of the file `st` describes recorded,
    or None."""
    if st is None:
        return None
    return savenet.own_save_build(own_saves(), st)


def build_time(path, viewer=None):
    """When the PDF at `path` was built, mtime_ns, or None for "its mtime"
    (find-all 0.7): the one answer rule R's age arm takes. The first
    of: the open Viewer's built_ns (`viewer`, else the one find_view finds
    by the one-document rule); the own-saves record the file now matches.
    A record is this machine's (Q7, his answer: a PDF marked elsewhere stays
    a gap)."""
    if viewer is None and path:
        viewer = _open_viewer(path)
    if viewer is not None and viewer.built_ns is not None:
        return viewer.built_ns
    return own_save_build(_stat(path)) if path else None


def _open_viewer(path):
    """The open Viewer of the PDF at `path` by the one-document rule
    (find_view), or None."""
    try:
        view = find_view(None, path)
        return viewer_of(view) if view is not None else None
    except Exception:
        traceback.print_exc()
        return None


def sync_verdict(path, viewer=None):
    """Rule R's verdict, (stale, said, sure), on the SyncTeX data beside the
    PDF at `path`, on a WORKER thread (the SyncTeX check's): the open
    Viewer's (`viewer`, else the one find_view finds) for the build on its
    screen; with none, from the files alone -- the build's time as
    build_time answers it (our own save's record, else the PDF's mtime),
    the page count unknown, so the pages arm is skipped."""
    sidecar = synctex.newest_sidecar(path) if path else None
    if sidecar is None:
        return False, "", False
    if viewer is None:
        viewer = _open_viewer(path)
    if viewer is not None and viewer.built_ns is not None:
        # The sidecar beside `path`, the name the check resolved: the
        # Viewer's own spelling of the file may differ (F5).
        return viewer.sync_verdict(sidecar)
    st = _stat(path)
    built = build_time(path, viewer)
    if built is None and st is not None:
        built = st.st_mtime_ns
    facts = synctex.build_facts(path, _state_of(st)) or (None, None)
    return synctex.verdict(sidecar, None, built, *facts)


def open_pdf(window, path, transient=False, on_ready=None, password=None,
             add_to_selection=False):
    """Open `path` in a PdfPane tab, or focus the tab already showing it.

    Callable from any thread: every view operation is marshalled onto the UI
    thread. `add_to_selection`: a new tab joins the active group's
    selection (new_file's ADD_TO_SELECTION) instead of collapsing it to the
    PDF, and a tab already showing it, hidden in its group, joins one
    selected sheet (focus_keeping_selection's join_one) -- Find All's
    reopen of a closed PDF (find-all v3.18, 4.5.4, R5) and forward search
    (openinpdf rev 3, 4.1); off for every other caller.
    """
    sublime.set_timeout(
        lambda: _open_pdf(window, path, transient, on_ready, password,
                          add_to_selection), 0)


#: This generation's own package object (PdfPane.core), captured at import.
_package = sys.modules[__package__]


def _prompt_password():
    """pdfpane.py's prompt_password(window, path, view), which hands a kept
    tab found locked to the in-place ask (asked while it is in front, and
    the answer opens THAT tab) -- or None while pdfpane.py is not loaded.

    Looked up at every call and never kept here. viewer.py cannot import it
    -- pdfpane imports viewer -- and a locked document reaches its failure
    here, not there. Until 2026-10-17 pdfpane.py assigned it into this
    module at its import instead, and Sublime's loader then re-ran this
    module's top level when every module was top level, so the prompt
    below never asked after a start (rig F-HOOK, 4213). Nothing in core/ is
    re-run in place now (boot.py imports the generation whole), and
    tools/harness/boot_probe.py's `start` row asks through the real loader.

    Through this generation's own package object, never through
    sys.modules, nor a call-time `from . import`, which resolves the package
    there: a staged generation may stand in sys.modules, or none while
    PdfPane is off (judge J-1), and a late call of a stopped generation
    must not reach the next one's pdfpane.
    """
    return getattr(getattr(_package, "pdfpane", None), "prompt_password",
                   None)


def _refusal():
    """pdfpane.py's REFUSAL, its one definition (D-6'), through this
    generation's own package object as _prompt_password is; None while
    pdfpane.py is not loaded."""
    listener = getattr(getattr(_package, "pdfpane", None), "PdfPaneListener",
                       None)
    return getattr(listener, "REFUSAL", None)


def say_own_line(view):
    """L (pwfocus): a found tab without a loaded Viewer -- locked, kept for
    another reason, or still loading -- says its OWN line, its pdfpane_err
    or else its pdfpane status, rather than a composed one (#9, A3-2, A3-3).
    True if it had one. On the bar as a copy only where its key is unseen
    (post_unless_shown); a "checking" line copied so is remembered, for the
    check's end to follow it (end_checking_copy)."""
    key = "pdfpane_err" if view.get_status("pdfpane_err") else "pdfpane"
    line = view.get_status(key)
    if line and post_unless_shown(key, line) \
            and line in checking_lines(view):
        _CHECKING_COPIED[view.id()] = sublime.last_posted()
    return bool(line)


#: N2 (review 2 of the decisions batch): the tabs whose "checking" line was
#: posted as a transient copy where its key is unseen (a clone, a .tex in
#: front), each with the post as host.last_posted() recorded it. Nothing
#: else would follow it, so it stood its 4-5 s beside the verdict's
#: prompt: end_checking_copy posts the verdict's line after it.
_CHECKING_COPIED = {}

def checking_lines(view):
    """The tab's two "checking" lines: his typed password's check
    (say_checking) and an explicit ask's probe (say_probing)."""
    path = view.settings().get("pdf_pane_path") or ""
    return (checking_line(path), probing_line(path))


def end_checking_copy(view):
    """N2: a check of `view` has ended (pdfpane._result, _let_go). Where its
    "checking" line was posted as a copy, the tab's line now follows it --
    copied where its key is unseen, as the copy was -- or, with the key in
    sight or no line left, the copy is cleared ('' ends a status message),
    by matches.clear's rule (N5): only while the copy is still the last
    message this generation posted, and under host.STATUS_STANDS_S old --
    a newer line of PdfPane's, or a copy already gone, is left alone.
    Nothing when no copy was posted."""
    copy = _CHECKING_COPIED.pop(view.id(), None)
    if copy is None:
        return
    line = None
    if view.is_valid():
        key = "pdfpane_err" if view.get_status("pdfpane_err") else "pdfpane"
        line = view.get_status(key)
    if line and post_unless_shown(key, line):
        return
    if sublime.last_posted() is copy \
            and time.monotonic() - copy[1] < sublime.STATUS_STANDS_S:
        sublime.status_message("")


def heal_checking(view):
    """N1 (review 2, class 1): a keyed tab that a new generation finds
    saying "checking" -- an explicit ask's probe or his typed password's
    check of the generation before. That check died with it (its verdict
    never comes: the probe ends on SystemExit, a retired generation's timers
    do not run), so the line would stand until his next Reload. The tab is
    locked, and says so (say_locked). rebuild_views runs it on every view
    before anything else, the kept tab's branch included."""
    path = view.settings().get("pdf_pane_path")
    if path and view.get_status("pdfpane_err") in checking_lines(view):
        say_locked(view, path)


def post_unless_shown(key, line):
    """`line`, a view's own line on `key`, as a transient copy -- unless the
    bar shows it on its key already (072, his "fix it", 2026-12-01; the one
    owner rule of findui._post_if_key_unseen). Sublime's bar shows the
    front view's keys, so with a view carrying this line in front the key
    says it: a copy doubled it for 4-5 s, and outlived it, as "checking the
    password..." did beside the "needs a password" that came back. A clone
    carries no key of a tab without a Viewer, and a .tex in front none of
    the PDF's: there it is posted. True if it was."""
    front = front_view(sublime.active_window())
    if front is None or front.get_status(key) != line:
        sublime.status_message(line)
        return True
    return False


# What a press that needs the document says on a PdfPane tab with no loaded
# document when no line of the tab's own says more (L-1): reader_state's
# states, in the words printing uses without its print verbs. One home:
# say_missing and the forward search's no-layout line read it too.
NOT_READY = {
    "loading": "PdfPane: %s is still loading -- try again",
    "missing": "PdfPane: %s is not there right now -- PdfPane: Reload when "
               "it is back",
    "no renderer": "PdfPane: no renderer yet -- see \"PdfPane: "
                   "Self-check\"",
    "not open": "PdfPane: %s is not open in this tab -- PdfPane: Reload "
                "tries again",
}


def say_not_ready(view):
    """L-1: a press that needs the document, on a PdfPane tab -- or a clone
    of one -- with no loaded document. A load in progress (a Viewer, no
    layout yet) says its "loading x.pdf...", before any older failure line
    still on the tab; else the TAB's own line (say_own_line: written at the
    evidence, naming the remedy -- "needs a password"), else reader_state's
    line from
    NOT_READY, for a tab no line has reached yet (startup before discovery,
    a tick before rebuild_views). Never "still loading" on a tab that will
    not load until he acts."""
    tab = tab_of(view)
    # W4 (#6): an asleep tab wakes first, so its "loading" line is true.
    wake_buffer(tab, "a find press")
    name = os.path.basename(tab.settings().get("pdf_pane_path")
                            or tab.file_name() or "")
    # A load in progress first (review F1): its Viewer's "loading x.pdf..."
    # is true NOW. Since batch 2 item 2 (rule 2-a) the load's start erases
    # the failure before it -- an unlock, a Reload, the missing file back --
    # so pdfpane_err is empty then; the order stays as a belt, for a line
    # said on the tab during the load.
    loading = for_view(tab)
    if loading is not None and loading.layout is None:
        line = tab.get_status("pdfpane")
        if line:
            post_unless_shown("pdfpane", line)
        else:
            sublime.status_message(NOT_READY["loading"] % name)
        return
    if say_own_line(tab):
        return
    line = NOT_READY.get(reader_state(tab), NOT_READY["loading"])
    sublime.status_message(line % name if "%s" in line else line)


def _open_pdf(window, path, transient, on_ready, password=None,
              add_to_selection=False, keep=None):
    """`keep`: R-REOPEN's carry (carry_of), the keys and the marks of the
    tab it closed. With it the open always makes its own tab and returns
    it (rev 10.1 §1.2 step 6): it never takes the existing-tab branch (a
    closed tab its window still lists is never returned, K7); the keys go
    on the new view before prepare_view, then keep_dirty, so the tab is
    keyed, carries the marks and reads dirty from its first instant (K1);
    a missing file or no tool for the location makes the tab too and keeps
    it with its line (K3, K4); and its load's failure handler is _kept,
    never _open_failed: a reopened tab is never closed by its load. A
    location still being looked up defers the open with `keep` (not
    reachable while close()'s callback is synchronous, NO-LONE)."""
    if sublime.retired:
        return made_late(path)
    path = os.path.abspath(path)
    if keep is not None:
        return _open_kept(window, path, transient, on_ready, password,
                          add_to_selection, keep)
    existing = find_view(window, path)
    # Through the window that owns the view, which is not always this one.
    home = existing.window() if existing is not None else None
    if home is not None:
        # W3 (#6, the idle-lazy design 4.3): an asleep tab of the document
        # wakes BEFORE the focus, so its activation meets it loading, or
        # laid out (a carried wake).
        wake_buffer(existing, "opened", by_him=True)
        # A tab hidden behind his selection joins it (084); a reopen's
        # joins one selected sheet too, as its new tab would (R5, F5).
        focus_keeping_selection(home, existing, join_one=add_to_selection)
        held = for_view(existing)
        if (held is None or held.layout is None) \
                and say_own_line(existing):
            pass                # L: not loaded -- its own line says what
        elif window is None or home.id() != window.id():
            # Already open elsewhere, so that tab answers rather than a
            # second copy of everything behind it. Deliberately not
            # bring_to_front(): the arrangement this happens in is .tex in
            # one window and the PDF in another, side by side, and a forward
            # search there has to move the other window's page WITHOUT
            # taking the keyboard away from the one being typed in --
            # PdfPaneForwardSearchCommand's keep_focus defaults to true and
            # restores the view, not the window, so a raise here would leave
            # the next keystroke in the wrong place. The status line is the
            # report, as it is for the "no such file" case just below.
            sublime.status_message(
                "PdfPane: %s is already open in another window -- using that "
                "tab rather than opening it twice"
                % os.path.basename(path))
        if on_ready:
            if held is not None and not held.layout \
                    and not getattr(held, "_closed", False):
                # Still loading -- just woken, or a load in progress (W3,
                # AS-11): the open's ending waits for the landing, never
                # "still loading -- try again".
                held.after_landing(on_ready)
            else:
                on_ready()
        return

    # Its location's tool (R-READERS): looked up at this first need.
    back = backend_for(path)
    if back is None:
        if answered_for(path):
            report_no_backend(path)
            return
        with_backend_for(path, lambda: _open_pdf(
            window, path, transient, on_ready, password, add_to_selection))
        return

    if not os.path.isfile(path):
        sublime.status_message("PdfPane: no such file: %s" % path)
        return

    view = _new_tab(window, path, transient, add_to_selection)
    prepare_view(view, path)
    viewer = Viewer(view, path, back, password=password)
    VIEWERS[view.id()] = viewer
    # Sublime never read this buffer from the PDF (new_file + retarget), so
    # it records no state that matches it. Before F1 that state would box
    # the first refused save's put-back and a hot-exit restart, so the tab
    # was read once here. Under F1 the buffer's reload_file_on_change is
    # False (prepare_view's y_everywhere), and with it the put-back and the
    # restart are measured quiet (rig 'F1 arms (2911739)' R-1): read_back
    # starts nothing -- no bytes in the tab, no repair (X-RELOAD-FREEZE's
    # T3). It stays for a buffer someone set back to true (the belt).
    read_back(view)
    _tried.add(view.id())
    viewer.start(on_ready=on_ready,
                 on_error=lambda message: _open_failed(view, path, message))


def _new_tab(window, path, transient, add_to_selection):
    """A PdfPane open's new tab, named after the PDF: new_file and
    set_name (K-CAP), nothing keyed yet."""
    view = window.new_file(
        flags=(sublime.TRANSIENT if transient else 0)
        | (sublime.ADD_TO_SELECTION if add_to_selection else 0))
    view.set_name(os.path.basename(path))
    return view


def hold_place(windows):
    """The hold of a swap of one view for a new tab (the take-over design
    2.5; R-REOPEN's step 1): per window, its active view and every group's
    selected sheets, read before anything moves -- an open collapses them
    (P5b-sel). [(window, active, sheets)]."""
    held = []
    for each in windows:
        sheets = [sheet for group_at in range(each.num_groups())
                  for sheet in each.selected_sheets_in_group(group_at)]
        held.append((each, each.active_view(), sheets))
    return held


def put_in_place(window, new, group, index, held, old_id, old_sheet_id,
                 gone_ids=(), gone_sheet_ids=()):
    """The restore of a swap (2.5; R-REOPEN's step 7): `new` at the old
    view's group and index; each held window's selection with the old sheet
    replaced by the new one and the closed ones left out; the keyboard on
    `new` where the old view (or a closed one) had it, else back on the view
    that had it. The window to bring to the front because a closed view had
    its keyboard, or None."""
    window.set_view_index(new, group, index)
    front = None
    for each, active, sheets in held:
        keep = [new.sheet() if old_sheet_id is not None
                and sheet.id() == old_sheet_id else sheet
                for sheet in sheets if sheet.id() not in gone_sheet_ids]
        if keep:
            each.select_sheets(keep)
        if active is None:
            continue
        if active.id() == old_id or active.id() in gone_ids:
            # The new tab stands in for the old view; a held view that was
            # closed gives way to it, and its window comes to the front.
            window.focus_view(new)
            if active.id() in gone_ids:
                front = window
        elif live(active):
            each.focus_view(active)
    return front


def _open_kept(window, path, transient, on_ready, password,
               add_to_selection, keep):
    """_open_pdf with R-REOPEN's `keep` (its docstring): the new view."""
    back = backend_for(path)
    if back is None and not answered_for(path):
        with_backend_for(path, lambda: _open_pdf(
            window, path, transient, on_ready, password, add_to_selection,
            keep=keep))
        return None
    view = _new_tab(window, path, transient, add_to_selection)
    s = view.settings()
    for key, value in keep.items():
        s.set(key, value)
    prepare_view(view, path)
    keep_dirty(view)
    if back is None:
        # No tool for its location now (K4's backstop): kept with the words.
        _tried.add(view.id())
        _kept(view, path, error_for(path)
              or "no PDF renderer for %s" % os.path.basename(path))
        return view
    if not os.path.isfile(path):
        # Gone since the gate (K3's backstop): kept, with its marks.
        _tried.add(view.id())
        _kept(view, path, NOT_READY["missing"] % os.path.basename(path))
        say_missing(view, path)         # its line is attach's, the true one
        return view
    viewer = Viewer(view, path, back, password=password)
    VIEWERS[view.id()] = viewer
    read_back(view)
    _tried.add(view.id())
    viewer.start(on_ready=on_ready,
                 on_error=lambda message: _kept(view, path, message))
    return view


# Q-ACT (his answer yes): a kept tab retries when he activates it, if its
# file is not locked, has changed since the last failure, and is complete.
# `_locked`: the views last found to need a password. Written at its
# evidence (pwfocus E): say_locked, at _kept's locked load BEFORE any ask (so
# the activation Cancel hands back already sees it, RC-K9(c)) and at a
# "needs a password" verdict. Cleared at its evidence, never by the answer
# itself: a successful _loaded, _kept's other failure, say_missing.
# `_failed_at`: the (mtime_ns, size) the last failed attempt saw, or None
# for a file that was not there.
_locked = set()
_failed_at = {}


def file_state(path):
    """(mtime_ns, size) of `path`, or None when it is not there."""
    return _state_of(_stat(path))


def after_timeout(path, before, error):
    """What an in-place save's run that ran out of time without SAVED left
    (R2-1 R-C), against `before`, os.stat of the file just before the run
    -- its save line's reason. Only mutool's own SAVED says an append is
    ours (attack 3: another program's incremental save in the gap passes
    every file-side test), so without it nothing is guessed:

      * "timed out": the file as it was -- (mtime_ns, size), and the
        device and inode where both stats have them (9p reads 0): nothing
        was written. Also W1's every timeout (`nothing_written`);
      * "gone": the file is not there;
      * "cannot tell": anything else, ending with %%EOF -- our append whose
        SAVED was lost, another writer's, only its date moved -- or that
        cannot be read to tell (on Windows another program can hold it
        exclusively right after the kill);
      * "may be damaged": changed, and read not ending with %%EOF -- an
        append cut short."""
    if getattr(error, "nothing_written", False):
        return "timed out"
    now = _stat(path)
    if now is None:
        return "gone"
    if before is not None and _state_of(now) == _state_of(before) and all(
            a == b for a, b in ((before.st_dev, now.st_dev),
                                (before.st_ino, now.st_ino)) if a and b):
        return "timed out"
    return ("may be damaged" if R.ends_with_eof(path) is False
            else "cannot tell")


def _mono():
    """WRITING's tiers' clock (EOF 2): monotonic -- a row moves it."""
    return time.monotonic()


def _stat(path):
    """os.stat of `path`, or None when it is not there."""
    try:
        return os.stat(path)
    except (OSError, ValueError, TypeError):
        return None


def _state_of(st):
    """A stat's (mtime_ns, size): file_state's form, the claim's."""
    return None if st is None else (st.st_mtime_ns, st.st_size)


def job_refusal(viewer, version, did, again, now=None):
    """Export's and Print's compare on their own thread, before they write
    the PNG or print (v5 0.2, A8): like with like, the file's (mtime_ns,
    size) -- `now`, else a stat here -- against the claim of the `version`
    the job started with. None to go on; else its line: "was saved" when
    the claim moved by our own save to the file there now, "changed on
    disk" for anything else."""
    if not version[0]:
        return None                     # nothing claimed: nothing compared
    if now is None:
        now = file_state(viewer.path)
    if now == version[1]:
        return None
    current = viewer.version
    if current[0] != version[0] and viewer.claim_by_save \
            and now == current[1]:
        return declined.job_saved_line(viewer.path, did, again)
    return declined.job_moved_line(viewer.path, did)


def retry_wanted(view):
    """Q-ACT's test, safe off the UI thread: a kept tab (keyed, no Viewer,
    in _tried), not locked, whose file has changed since the last failure
    and is complete by the poll's own rule. No timer (D5): it is asked only
    when he activates the tab, the moment Sublime checks a tab's file. Never
    for a stuck tab (S-4)."""
    if stuck(view):
        return False
    # `view` is the tab: a clone's activation asks for its tab (T-wrong-4).
    if not view.is_valid() or viewer_of(view) is not None:
        return False
    path = view.settings().get("pdf_pane_path")
    if not path or view.id() not in _tried or view.id() in _locked:
        return False
    state = file_state(path)
    if state is None or state == _failed_at.get(view.id(), ()):
        return False
    # Complete by the strict end rule; None (unreadable now) is not.
    return complete_on_disk(path) is True


def retry_on_activation(view):
    """on_activated_async's half: test here, reopen on the UI thread, where
    the test is made again (the tab may have changed in between). A stuck
    tab is never reopened; its lines' keep tests run (ST-1)."""
    if stuck_keep_on_activation(view):
        return
    if retry_wanted(view):
        sublime.set_timeout(lambda: reopen(view) if retry_wanted(view)
                            else None, 0)


# The views PdfPane has tried to give a Viewer: attach, at its entry and
# for its early returns too (E-2), and _open_pdf (W15). An on_load on a
# keyed view with no Viewer is a project's tab arriving when the view is
# not here (rule 2a: attach it), and a kept tab when it is (rule 2b: K0
# only; a kept tab is retried by Reload and by K7's activation, never by a
# load). Lost at a plugin reload, which rebuild_views refills.
_tried = set()


def loaded_keyed(view, take=None):
    """The save net's synchronous on_load for a keyed view with no Viewer:
    native opening v2.1's rules 2a and 2b, shipped with the save net (Q5).
    `take(view, path, keys=...)`: pdfpane.take_over, for a keyed tab whose
    buffer Sublime read from the PDF itself (the take-over design 2.4)."""
    if not view.settings().get("pdf_pane_path") or for_view(view) is not None:
        return
    judge_restored(view)
    keep_dirty(view)
    if view.id() not in _tried:
        # A keyed tab Sublime read -- a restart's tab still reading at
        # rebuild_views, a project's -- is restored, never an open of his:
        # its landing owes the find panel's half (findui.viewer_ready).
        path = view.settings().get("pdf_pane_path")
        if take is not None and read_from_file(view) \
                and not view.is_dirty() and len(buffer_views(view)) == 1 \
                and not stuck(view) and not saving(view):
            # The PDF's bytes, clean and alone (2.4, F5): PdfPane's own tab
            # in its place with its keys, not page lines written over the
            # bytes. A stuck tab (S-4: the carry drops SAVE_OPEN) or one
            # being saved stays in place; a tab with marks never gets here
            # (keep_dirty made it KEPT_TEXT), nor a kept one (_tried).
            new = take(view, path, keys=carry_of(view, None))
            if new is not None:
                view = new
                keep_dirty(view)
            # A refused close (no route measured): attached in place.
        if sys.platform == "win32" and not answered_for(path) \
                and _sleeps(view):
            # On Windows a tab that sleeps starts no lookup (the tool map's
            # W8): it sleeps now, and its wake meets its location. Off
            # Windows it waits for this system's answer, as it always did
            # (the re-review's F5 note).
            attach(view, on_error=_open_failed, restored=True)
            return
        with_backend_for(path, lambda: attach(view, on_error=_open_failed,
                                              restored=True)
                         if view.is_valid() else None)


def _open_failed(view, path, message, unlockable=True, closer=None):
    """Closes the tab whose document would not open -- one this module
    created a moment ago, or a restored tab -- unless it holds a mark
    (K2) or its document is locked: then it is kept, and a locked one is
    asked for its password in place while it is in front (S3 = B; pwfocus),
    the same tab opening. `closer(view, path)` closes it instead, where
    Sublime's view of the file should come back (pdfpane.to_sublime)."""
    held = VIEWERS.get(view.id())
    asks = (unlockable and held is not None and held.locked
            and _prompt_password() is not None)
    if view.is_valid() and (asks or not may_close(view)):
        return _kept(view, path, message, unlockable)
    VIEWERS.pop(view.id(), None)
    _unwatch_tab(view)
    if view.is_valid():
        view.set_scratch(True)
        if closer is not None:
            closer(view, path)
        else:
            view.close()
    sublime.status_message(
        own_line(message, os.path.basename(path))
        or "PdfPane: could not open %s -- see the console"
        % os.path.basename(path))
    print("PdfPane: could not open %s\n  %s" % (path, message))


def rebuild_views():
    """Re-attach a Viewer to every PdfPane tab that has lost one.

    Viewer state lives in this module's VIEWERS dict while the tab itself is a
    persisted scratch buffer, so both a Sublime restart and a Package Control
    auto-upgrade (which reloads the plugin and empties the dict) leave a tab
    showing nothing but its empty page lines, with no way to get the pages
    back. This
    runs at plugin_loaded, after discovery. A missing file or a missing
    renderer never closes a tab: both are transient on the platforms this
    package targets --
    a PDF on a network share or removable drive not mounted yet, a wsl.exe
    that is updating, slow or behind a VPN -- and the answer to "I could not
    check right now" must not be to throw away session state the reader did
    not ask to lose. The tab says what is wrong and stays; "PdfPane: Reload"
    picks it up once the file or the renderer is back. A document that is
    there and fails to open goes to _open_failed, which keeps a tab with
    marks and asks a locked one for its password in place (save net K2).

    A save line whose status is not shown is the last session's (statuses
    do not survive a restart, RC-K3): its reason goes. A shown one is this
    process's, and stays (C13 = B).

    After a reload (SUB+): a tab whose save began under the generation
    before is stuck, says so, and gets no Viewer (S-6, S-4, at attach); a
    tab that generation kept -- tried, and carried with no Viewer, its file
    missing or locked -- is not retried across a vouched reload (C-9), its
    K0 kept; every other tab is attached, and its Viewer takes what the
    reload carried for it (attach, C-9').
    """
    for window in sublime.windows():
        for view in window.views():
            heal_checking(view)             # N1: no check survives a reload
            if view.settings().get("pdf_pane_path") and stuck(view):
                # A save of it began under a generation that is gone: it
                # says so (S-6), and attach, below, leaves it alone (S-4).
                say_stuck(view)
            if view.settings().get("pdf_pane_path") and view.is_loading():
                # Its on_load attaches it (rule 2a, loaded_keyed), after the
                # judge has read what Sublime restored (M3).
                continue
            if view.settings().get("pdf_pane_path") and saving(view):
                # A save of its buffer is open (a restored tab saved while
                # the renderer was being found): it stays where the pre put
                # it until the post (D-4''), whose last one attaches it, as
                # recorded here (D-4''').
                SAVES[view.buffer_id()].skipped.append(view.id())
                continue
            if view.id() in _tried_before and view.id() not in _viewed_before:
                # A tab kept before a vouched reload (C-9): its file was not
                # there, or it is locked. Not retried, not asked again; his
                # activation or PdfPane: Reload does that (Q-ACT). Its K0
                # still holds. The test reads the attempts the reload
                # carried, not this generation's own: a tab tried meanwhile
                # ("no renderer yet" before discovery answered) is the one
                # this rebuild is for. A view that had a Viewer in the
                # generation before is no kept tab, whatever its carry
                # (review F1).
                keep_dirty(view)
                continue
            _rebuild_one(view)


def _rebuild_one(view):
    """rebuild_views' work for one view, and the post's for a view it
    passed by while its buffer was saving (D-4''').

    The tool map (W8): each tab waits on its own location -- inline when
    that has answered, as always -- and one that will sleep neither waits
    nor starts a lookup (attach tests the sleep first)."""
    path = view.settings().get("pdf_pane_path")
    if path and view.id() not in VIEWERS:
        if not view.get_status(SAVE_STATUS):
            clear_save_status(view)
        keep_dirty(view)
    if path and not answered_for(path) and not _sleeps(view):
        with_backend_for(path, lambda: _rebuild_waited(view))
        return
    attach(view, on_error=_open_failed, restored=True)


def _rebuild_waited(view):
    """_rebuild_one's deferred half, at its location's answer: rebuild_views'
    checks made again now, for a save may have opened meanwhile -- the tab
    then stays where the pre put it, recorded for the buffer's last post
    (D-4''), which attaches it (D-4'''), never given a Viewer inside the
    gap (the review's F3); and a tab closed meanwhile (CLOSED, live: R17)
    gets none."""
    if view.id() in CLOSED or not live(view):
        return
    if view.settings().get("pdf_pane_path"):
        if view.is_loading():
            return                  # its on_load attaches it (rule 2a)
        if saving(view):
            skipped = SAVES[view.buffer_id()].skipped
            if view.id() not in skipped:
                skipped.append(view.id())
            return
    attach(view, on_error=_open_failed, restored=True)


KEPT_TEXT = "\n"


def keep_dirty(view):
    """THE INVARIANT (save net K0): a keyed tab holding unwritten marks
    reads dirty.

    A loaded tab keeps it by its own repair (ensure_buffer after the
    put-back's re-read). A tab with no loaded Viewer has none, so the
    routes that can leave it clean call this: on_post_save before the
    put-back, a synchronous on_load (Revert, Reopen with Encoding, a
    re-read: P3, RC-K7c), _kept and rebuild_views. Not scratch, and one
    change Sublime counts -- with read-only lifted around it, as
    write_buffer does, for a PdfPane buffer is read-only (rig F-RO). It
    also puts the empty line back over the PDF's bytes a re-read left."""
    if not view.is_valid() or not view.settings().get("pdf_pane_path"):
        return
    viewer = for_view(view)
    if viewer is not None and viewer.layout is not None:
        return
    if not unwritten(view):
        return
    view.set_scratch(False)
    # ONLY A CLEAN BUFFER IS EDITED. A dirty one already says what K0 says,
    # and its text may be the page lines a Viewer is about to take back --
    # a module re-run's hand-over, whose old picture is anchored to them
    # (re-run attack S1). So K0 never blanks a buffer it does not have to.
    if view.is_dirty():
        return
    same = view.size() == len(KEPT_TEXT) and \
        view.substr(sublime.Region(0, view.size())) == KEPT_TEXT
    was = view.is_read_only()
    view.set_read_only(False)
    try:
        if same:
            # The same text again may not count as a change: make one.
            view.run_command("pdf_pane_replace", {"text": ""})
        view.run_command("pdf_pane_replace", {"text": KEPT_TEXT})
    finally:
        view.set_read_only(was)


def reopen(view):
    """PdfPane: Reload on a keyed tab with no Viewer: attach it again,
    keeping the tab whatever the load says."""
    with_backend_for(view.settings().get("pdf_pane_path"),
                     lambda: attach(view, on_error=_kept)
                     if view.is_valid() else None)


def may_close(view):
    """May PdfPane close this tab without asking? Only with no mark left
    unwritten."""
    return unwritten(view) == 0


def say_locked(view, path):
    """E (pwfocus): a load or a probe found `path` needs a password -- the
    tab is locked, and says so. The one writer of that state with
    say_missing and _kept's other failure, each at its evidence."""
    _locked.add(view.id())
    view.set_status("pdfpane_err", "PdfPane: %s needs a password -- "
                    "PdfPane: Reload asks for it" % os.path.basename(path))


def checking_line(path):
    """2b-1: the tab's line while his typed password is being checked."""
    return ("PdfPane: checking the password for %s..."
            % os.path.basename(path))


def probing_line(path):
    """F1 (072): the tab's line while an explicit ask's probe runs."""
    return "PdfPane: checking %s..." % os.path.basename(path)


def say_probing(view, path):
    """F1 (the decisions review, 2026-12-01; 072's "fix it"): his explicit
    Reload or Open of a locked tab has started its probe -- the tab says so
    on its own line, the key say_locked writes, as say_checking does for
    his typed password. A transient "checking x.pdf" stood 4-5 s beside the
    "needs a password" the verdict brought. Its one end is pdfpane._unprobe
    (and the verdict's own line)."""
    view.set_status("pdfpane_err", probing_line(path))


def say_checking(view, path):
    """2b-1: his answer to the in-place prompt is being checked (a geometry
    probe with it, seconds on a big PDF): the tab says so on its own line,
    the key say_locked writes, so the stale "needs a password" is not what
    a press or the bar reads meanwhile. Its one end is pdfpane._checked."""
    view.set_status("pdfpane_err", checking_line(path))


def say_missing(view, path):
    """attach's missing-file branch, and a declined prompt's stat (#3): the
    PDF is not there, the tab says so, and it is not locked any more --
    Q-ACT reopens it once the file is back (A1-7)."""
    _failed_at[view.id()] = file_state(path)
    _locked.discard(view.id())
    message = NOT_READY["missing"] % os.path.basename(path)
    print("%s (%s)" % (message, path))
    view.set_status("pdfpane_err", message)


def attach(view, password=None, unlockable=True, on_error=None,
           restored=False, sleep=True, on_ready=None):
    """Give a keyed tab with no Viewer its Viewer back. The Viewer, or None.

    rebuild_views' loop body, the clone's half of hand_over, Reload on a
    kept tab (reopen), a project's tab arriving (loaded_keyed) and the
    answer to the in-place password prompt: each has a tab that carries
    `pdf_pane_path` and nothing behind it. A file or a renderer that is
    not there yet is said on the tab, which stays. Every call counts as an
    attempt (_tried), an early return's included.
    `on_error(view, path, message, unlockable)` answers a load that fails:
    _open_failed for rebuild_views and a project's tab, which closes a tab
    only when it holds no mark and is not locked; _kept for a heir, a
    Reload and the password's answer, which never closes it.

    `restored`: rebuild_views' tab or a keyed tab Sublime read
    (loaded_keyed) -- a restart's, a plugin reload's, a project's: its
    landing owes the find panel's half (findui.viewer_ready).

    SUB+: a stuck tab is left alone, and its carry dropped (S-4); a stopped
    generation makes nothing (G-1''). The carry the generation before this
    one handed over for this view, for the same document only, is taken by
    its Viewer (C-9', C-10): its undo, its search, its password across a
    vouched reload, and its boxes, which lay it out with no file read
    (C-5').

    #6 (the idle-lazy design 4.1): a `restored` tab that no view of its
    buffer shows and that holds no unwritten marks sleeps until it is seen
    (_sleep): made and registered, nothing started, its carry held.
    `sleep` False is the wake's own attach (Viewer.wake). `on_ready`: the
    load's landing's, as start() takes it.
    """
    if stuck(view):
        # S-4: a stuck tab is left alone, and its carry goes (its marks are
        # in its mirror).
        _carried.pop(view.id(), None)
        return None
    if sublime.retired:
        return made_late(view.settings().get("pdf_pane_path"))
    path = view.settings().get("pdf_pane_path")
    if not path or view.id() in VIEWERS:
        return None
    # Every attempt counts, an early return's too: a tab restored with its
    # PDF missing (E2) is kept by definition (kept-attack-v37 2).
    _tried.add(view.id())
    if _drawn_already(view):
        print("PdfPane: %s has a live Viewer of its buffer already -- not "
              "making a second" % os.path.basename(path))
        return None
    # A rename restored without a save (R38's finding, 14.23.17.18 L): the
    # tab named after the file it was renamed to, its key the gone name.
    # Followed by follow_rename's one rule, never by a name alone.
    name = view.file_name()
    if not os.path.isfile(path) and name and name != path \
            and os.path.isfile(name) and follow_rename(view, name):
        path = name
        name_tab(view, path)            # its caption too, as a save's
    if not os.path.isfile(path):
        say_missing(view, path)
        # Kept with no Viewer: an heir's "ctrl+s to do it" is false now.
        kept_lines_gone(view)
        # An heir with its file gone gets no Viewer: the lists its original
        # parked for it are told the PDF is missing, not left parked with
        # their last line for good (review 4) -- nor told "closed" while
        # its tab is open (E10K).
        _lists_parked_gone(_buffer_key(view), listing.MISSING)
        return None
    # Its location's tool (R-READERS). A restored tab that will sleep is
    # tested before its location's answer: it neither waits nor starts a
    # lookup (the tool map's W8, R12); its wake meets the location.
    back = backend_for(path)
    if back is None and not (restored and sleep and not answered_for(path)
                             and _sleeps(view)):
        message = ("PdfPane: no renderer yet for %s -- see the "
                   "console" % os.path.basename(path))
        print("%s (%s)" % (message, path))
        if error_for(path):
            # Its location answered with none: the console says why (a
            # network share's own answer included; the review's F8).
            print(error_for(path))
        view.set_status("pdfpane_err", message)
        return None
    prepare_view(view, path)
    # What the generation before this one held for this tab (C-9'), only
    # for the same document (C-10).
    carry = _carried.pop(view.id(), None)
    if carry is not None and carry.get("path") != path:
        carry = None
    if restored and sleep and _sleeps(view):
        return _sleep(view, path, on_error or _open_failed, carry)
    if password is None and carry is not None:
        password = carry.get("password")
    viewer = Viewer(view, path, back, password=password)
    # rebuild_views' tab (a restart's, a plugin reload's): its landing owes
    # the find panel's half (findui.viewer_ready).
    viewer.restored = restored
    if carry is not None:
        viewer.take_carry(carry)
    VIEWERS[view.id()] = viewer
    on_error = on_error or _open_failed
    viewer.start(on_ready=on_ready,
                 on_error=lambda message, v=view, p=path:
                 on_error(v, p, message, unlockable), carried=carry)
    return viewer


class _Unanswered:
    """The backend of an asleep Viewer whose location has not been looked
    up (the tool map: a restored tab that sleeps neither waits nor starts a
    lookup, W8): it can do nothing, so nothing is offered on it, until its
    wake attaches the location's tool."""
    name = "none yet"
    mode = "native"
    tools = {}
    supports_outline = supports_invert = supports_stext = False
    supports_tint = supports_pictures = supports_links = False
    supports_annotations = False
    speed_factor = 1.0


UNANSWERED = _Unanswered()


def _sleeps(view):
    """Does this restored tab sleep (#6, the idle-lazy design 4.1)? Only
    when no view of its buffer is in sight, and it holds no unwritten marks
    (AS-2: an asleep marked tab would refuse every Save All -- Sublime's
    save-all before each build too -- with a box, so it loads at restore,
    and the save net never meets an asleep Viewer)."""
    if unwritten(view):
        return False
    return not any(in_sight(other) for other in buffer_views(view))


def _sleep(view, path, on_error, carry):
    """attach's sleep (#6, the idle-lazy design 4.1, 4.2): the Viewer made
    and registered, nothing started -- no read, no worker, no subprocess,
    no disk watch, no poll beyond S's liveness -- and `asleep` holding
    attach's `on_error` and the carry, untaken. The record a rename is
    followed by is read now (follow_rename, AS-1). A buffer Sublime read
    from the file (read_from_file: the PDF's bytes, AS-6) is emptied by the
    writer a load uses, read-only lifted around it; the tab is scratch
    (prepare_view: no marks), so it stays clean. The tick is started (AS-5):
    S is what wakes a tab shown without an activation (W2)."""
    # Its location's tool, or none yet while its location is not looked up:
    # the wake attaches with the answer (R-ASLEEP), and meanwhile the asleep
    # Viewer offers nothing (a menu's test reads its backend).
    viewer = Viewer(view, path, backend_for(path) or UNANSWERED)
    viewer.restored = True
    viewer._stored_identity = savenet.identity_of_text(
        view.settings().get("pdf_pane_identity"))
    viewer.asleep = (on_error, carry)
    VIEWERS[view.id()] = viewer
    name = os.path.basename(path)
    if read_from_file(view):
        was = view.is_read_only()
        view.set_read_only(False)
        try:
            view.run_command("pdf_pane_replace", {"text": ""})
        finally:
            view.set_read_only(was)
        print("PdfPane: %s sleeps until seen (its file's bytes taken out)"
              % name)
    else:
        print("PdfPane: %s sleeps until seen" % name)
    ensure_ticking()
    return viewer


def sleeping(viewer):
    """Is `viewer` (a Viewer, or None) asleep (#6)?"""
    return bool(getattr(viewer, "asleep", None))


def asleep_of(view):
    """The asleep Viewer of `view`'s buffer (#6), or None. No call to
    Sublime while no Viewer sleeps."""
    asleep = [viewer for viewer in list(VIEWERS.values()) if sleeping(viewer)]
    if not asleep or view is None:
        return None
    key = _buffer_key(view)
    return next((viewer for viewer in asleep if viewer._shared_key == key),
                None)


def wake_buffer(view, why, by_him=False):
    """Wake the asleep Viewer of `view`'s buffer, if one sleeps (#6:
    W1, W3, W4). The new Viewer, or None."""
    viewer = asleep_of(view)
    return viewer.wake(why, by_him) if viewer is not None else None


def own_line(message, name):
    """A failed open's line in PdfPane's own words when its error is one
    (a `said` text of one line: review S-2; its `brief` when it has one,
    the console printing the whole), else None."""
    text = (declined.bar_said(message) if message else "").strip()
    if getattr(message, "said", False) and text and "\n" not in text:
        return "PdfPane: could not open %s -- %s" % (name, text)
    return None


def kept_lines_gone(view, closed=None):
    """A tab kept with no Viewer behind it (_kept, attach's missing
    branch): its sync line goes from every view of its buffer (the
    plugin-reload review's F3). A heir took on the line of the Viewer that
    let go (take_sync_lines) -- Remove's "ctrl+s to do it", the
    highlight's "ctrl+s to keep it" -- and with no Viewer ctrl+s writes
    nothing there; the kept line beside it says why. sync_erase_all's rule:
    Copy ▸ Image's held line stays, its job's late call takes it down.
    `closed`, the Viewer the keep closed: its generation steps, so a clear
    passed on through it (the old Viewer's expiry, a dropped held answer)
    never matches again and never takes a newer line -- the next Viewer's,
    after a Reload."""
    if closed is not None:
        closed.sync_status_gen += 1
    _erase_sync_lines(buffer_views(view))


def _kept(view, path, message, unlockable=True):
    """A load failed on a tab PdfPane keeps -- a heir, a restored or
    project tab with marks, a Reload, a locked document asked in place:
    keep the tab, its keys and its marks, and say why. Never closes it.
    A locked one goes to the in-place ask, once per `unlockable` (the
    answer's own attach passes False), which asks only while it is in
    front."""
    viewer = VIEWERS.pop(view.id(), None)
    if viewer is not None:
        # The lists parked for it, when it is an heir: its tab stays open,
        # so they say the PDF could not be opened, never "closed" (E10K).
        viewer.close(gone=listing.UNOPENED)
    name = os.path.basename(path)
    _failed_at[view.id()] = file_state(path)
    if view.is_valid():
        kept_lines_gone(view, viewer)
        locked = viewer is not None and viewer.locked
        if locked:
            say_locked(view, path)      # before the prompt (finding 1)
        else:
            # Another failure: not locked any more (A1-7), so Q-ACT may
            # retry it once its file changes.
            _locked.discard(view.id())
            # PdfPane's own sentence carries its own remedy (review S-2:
            # "map it to a drive letter, or copy the PDF somewhere local"),
            # where "Reload tries again" cannot help.
            view.set_status("pdfpane_err", own_line(message, name) or (
                "PdfPane: could not open %s -- see the console; "
                "PdfPane: Reload tries again") % name)
        # A save refused while it loaded said "save again in a moment",
        # which is not true any more: it is not open now.
        if save_reason(view)[0] == "loading":
            set_save_status(view, "not open", name)
        else:
            refresh_save_status(view)   # its remedy now has no Viewer (A-4)
        keep_dirty(view)
        window = view.window()
        prompt_password = _prompt_password()
        if (locked and unlockable and prompt_password is not None
                and window is not None):
            print("PdfPane: %s needs a password (%s)" % (path, message))
            prompt_password(window, path, view)
            return
    print("PdfPane: could not open %s\n  %s" % (path, message))


# ------------------------------------------------------------- the save net
# docs/PLAN.md, "The save net, stage 1". What pdfpane.py's save hooks and
# its ctrl+s ask of a tab, and the status line they leave on it.

# The keyed status a refusal, a failed write or a save that could not try
# the marks leaves. The view setting `pdf_pane_save_reason` says what it is
# for, as [reason, name]: the cause the last save attempt found, and the
# file it found it at -- the PDF, or a Save As's target, whose cause is the
# target's (review F3). "" names the PDF (pdf_pane_path).
SAVE_STATUS = "pdfpane_save"

# The write-nothing warning (batch 1 item 1, D-3): a save PdfPane did not
# direct wrote the tab's page text over the document. Its own key, which
# sorts before every "pdfpane*" key, so the bar shows it first; on every
# view of the buffer, and copied to a clone's place when it is made. It
# goes only when the file is a complete PDF again (Viewer._overwritten_gone).
OVERWRITTEN = "pdf_overwritten"


def say_overwritten(view, line):
    """The warning's short line on every view of `view`'s buffer."""
    for other in buffer_views(view):
        other.set_status(OVERWRITTEN, line)


#: The Save As shape's pointer to its kept copy, on the warning's bar line
#: and a refused mark's (review1 R2-2).
KEPT_COPY_SAID = "your annotated copy is kept (see the console)"


def overwritten_gone(view, path):
    """The warning goes from every view of `view`'s buffer when it stops
    being true: `path` ends with %%EOF again, read now (complete_on_disk,
    the strict end rule of EOF 1.1, only while `view` carries the line;
    None is not complete). Viewer._overwritten_gone's, and a refused
    mark's. Its own try."""
    try:
        if not view.get_status(OVERWRITTEN) or not complete_on_disk(path):
            return
        for other in buffer_views(view):
            other.erase_status(OVERWRITTEN)
    except Exception:
        traceback.print_exc()


# What a clone takes from the original closing on it, besides the keys and
# the marks.
_HANDED = ("pdf_pane_page", "pdf_pane_zoom",
           "pdf_pane_identity", "pdf_pane_built", "pdf_pane_saveas_copy",
           "pdf_pane_saveas_kept", "pdf_pane_warned")


def buffer_views(view):
    """Every view of `view`'s buffer, `view` among them.

    View.buffer() and Buffer.views() are build 4081, below the floor; a
    probe's fake with no buffer() is alone on its buffer."""
    buffer = getattr(view, "buffer", None)
    views = buffer().views() if buffer is not None else []
    return views or [view]


def on_windows():
    """Is this Windows, where IX's hold exists and Y is set (14.23.17.14)?
    A function, so the Linux suite can say yes (check-2 F14)."""
    return sublime.platform() == "windows"


def y_everywhere(view):
    """Y (v3.14.2, Fix 2): `atomic_save: false` on every view of a buffer
    PdfPane keys, so Sublime writes it in place -- false on one view of two
    still replaced the file (R5 (iii)), and set inside on_pre_save it is too
    late for that save (R5 (ii)). The buffer is asked, not the view: a
    restored Split View clone carries no pdf_pane_path (R28, 14.23.17.3).
    Windows only (14.23.17.14): elsewhere IX does not exist, and Y would
    bring only a hard link's write-through. True if the buffer is keyed.

    And `pdf_pane_view` on each of them, on every platform: the context
    every PdfPane key binding reads, so a Split View clone takes the keys as
    the tab does (design 2.6b, V5: its one writer). It runs at
    prepare_view, at a clone's activation and on_clone, at the y_sweep of
    plugin_loaded and at an heir's attach, so a restored clone and a clone
    of a kept or locked tab carry it too; with no loaded tab their commands
    say the tab's own line.

    And PdfPane's view furniture, VIEW_SETTINGS -- the menu, no gutter, no
    line numbers, no status-bar items, no scroll past end, no word wrap --
    on each (F-DRESS): Split View copies none of it (measured at C6's
    landing), so a clone showed the pages with a gutter and line numbers,
    and its own rows. Once per view, while it lacks pdf_pane_view, which is
    set after it: this runs at every activation, and View > Word Wrap or a
    gutter he turns on in a PdfPane tab stays his (PT1), as at master,
    where prepare_view dressed the tab once. No scratch, no syntax, no key:
    a clone stays a clone (S2).

    And F1 (his "ok", 2026-11-20): `reload_file_on_change: false`, on every
    call and on every platform -- not under the once-per-view guard, and
    not beside atomic_save's Windows-only write -- so that Sublime never
    re-reads the PDF's bytes into a PdfPane tab and never boxes "changed on
    disk" for it: PdfPane's own ask decides (Q2 as of 2026-11-20). The
    setting is the BUFFER's (measured, rig 'F1 arms (2911739)': set or
    erased through one view, every view reads it), so one write would do;
    every view is written, harmlessly. It is never erased (an erase through
    any view takes it off the whole buffer: R-2, R-5)."""
    views = buffer_views(view)
    if not any(other.settings().get("pdf_pane_path") for other in views):
        return False
    for other in views:
        try:
            own = other.settings()
            own.set("reload_file_on_change", False)
            if own.get("pdf_pane_view") is not True:
                for key, value in VIEW_SETTINGS.items():
                    if own.get(key) != value:
                        own.set(key, value)
                own.set("pdf_pane_view", True)
        except Exception:
            pass                    # a view is a view, but not always ours
    if not on_windows():
        return True
    for other in views:
        try:
            # The view's own layer, whatever his reads now: a later change
            # of his setting does not reach a view that sets its own.
            other.settings().set("atomic_save", False)
        except Exception:
            pass                    # a view is a view, but not always ours
    return True


def y_sweep():
    """plugin_loaded, before rebuild_views: Y on every view of every keyed
    buffer -- a session written before this build, a view made while
    PdfPane was disabled or being upgraded (14.23.16.2)."""
    for window in sublime.windows():
        for view in window.views():
            y_everywhere(view)


def writes_in_place(view):
    """Does Sublime write this buffer in place: every view of it reads
    atomic_save false, from whichever layer (R5: false on one view of two
    still replaced the file, 3/3 each; a project's layer counts, R5 (iv)).

    IX's precondition (v3.14, 14.23.16.2; build step 9a). An atomic save of
    a held read-only PDF fails at its move, skips W, and leaves Sublime's
    .sublXXXX.tmp beside the PDF (P14's refuted arm, 16/16), so a refusal
    takes the T-child unless this holds."""
    return all(other.settings().get("atomic_save") is False
               for other in buffer_views(view))


# ------------------------------------------- Sublime's own decision (v3.10)
# The views this plugin host has already met. Kept on Sublime's own
# sublime_plugin module, which lives as long as the plugin host does: a
# module reload of PdfPane (Package Control, a .py save) resets PdfPane's
# globals but not this, so a reload is never taken for a restore. A new
# plugin host -- a Sublime start -- starts it empty.
def _views_seen():
    return sublime_plugin.__dict__.setdefault("_pdfpane_views_seen", set())


def seen(view):
    _views_seen().add(view.id())


def judge_all():
    """Read Sublime's decision for every tab there is (judge_restored): at
    plugin_loaded, before anything of PdfPane's touches a buffer and before
    discovery makes rebuild_views wait. A tab still loading waits for its
    on_load (loaded_keyed)."""
    for window in sublime.windows():
        for view in window.views():
            judge_restored(view)


def judge_restored(view):
    """The first time this plugin host meets a keyed tab, read the decision
    Sublime made for it: restored DIRTY, hot exit kept its unsaved state, and
    the list is live; restored CLEAN with a list, Sublime dropped the unsaved
    state after his answer (Ja wrote the marks, Nein discarded them), and the
    list is stale: dropped whole, the tab scratch. A keyed tab with marks never
    reads clean while it is open (keep_marked_dirty, K0), so nothing else
    leaves a clean tab with a list. True if it dropped one.

    "Clean" is Sublime's own two signs of a buffer it read from the file
    itself (rig v39rig, every clean restore): not is_dirty(), AND text that
    does not begin as PdfPane's does (read_from_file). So a buffer PdfPane
    has written is never judged, whatever ran first: a live tab of an older
    PdfPane met by this module's first load keeps its list."""
    if view.id() in _views_seen():
        return False
    if view.is_loading():
        # Not read yet: neither sign is Sublime's restore. Judged at its
        # on_load (loaded_keyed), not seen until then (M3).
        return False
    seen(view)
    s = view.settings()
    if not s.get("pdf_pane_path") or not s.get("pdf_pane_pending"):
        return False
    if view.is_dirty() or not read_from_file(view):
        return False
    s.erase("pdf_pane_pending")
    clear_save_status(view)
    view.set_scratch(True)
    print("PdfPane: %s came back without its unsaved state (Sublime asked "
          "and dropped it), so its old list of marks is not brought back"
          % os.path.basename(s.get("pdf_pane_path") or ""))
    return True


def read_from_file(view):
    """True if the buffer begins as no buffer PdfPane wrote ever does, so
    Sublime read it from the file (the PDF's bytes, "%PDF-..."). PdfPane's
    own text begins with a newline (the page lines, KEPT_TEXT), with the
    space of native find's decoy line on the first page line, or is
    empty (one page, or the blank)."""
    if view.size() == 0:
        return False
    return view.substr(sublime.Region(0, 1)) not in ("\n", " ")


def keep_marked_dirty(view):
    """K0 for every keyed tab, a loaded one included: while it holds marks
    it reads dirty, so no snapshot Sublime takes can hold it clean with a
    list. A tab that already reads dirty is left alone; a clean one (just
    after a save, before the put-back's repair) gets one change Sublime
    counts, which leaves its text as it was (pdf_pane_touch)."""
    if not view.is_valid() or not unwritten(view):
        return
    if reading_back(view):
        # A save of the buffer is open, or (dormant under F1, a buffer set
        # back to true) a read-back is in flight: K0 runs once the save is
        # over (X, v3.14), or where the read's bytes are taken out
        # (read_back_done). Before F1 this kept a buffer dirty only while
        # Sublime's state for it was the PDF's (box-diag bd-e, G5); G5 is
        # ABANDONED under F1 -- the buffer's reload_file_on_change False is
        # the single guard against "changed on disk", measured quiet over a
        # never-read, a decoy's and an old file's state (rig 'F1 arms').
        return
    view.set_scratch(False)
    if view.is_dirty():
        return
    viewer = for_view(view)
    # Our own edit: the find panel's landing ignores what it raises (L2).
    guard = viewer.busy() if viewer is not None else contextlib.nullcontext()
    was = view.is_read_only()
    view.set_read_only(False)
    try:
        with guard:
            view.run_command("pdf_pane_touch")
    finally:
        view.set_read_only(was)


# -- save net v3.12: the buffer's file state is the PDF's (box-diag) ------
#
# Sublime shows "changed on disk" when a retarget points a DIRTY buffer at a
# file whose state differs from the one Sublime recorded for the buffer: the
# decoy's after a completed save, none that matches on a buffer Sublime never
# read from its file (PdfPane's tabs are new_file + retarget). Over a CLEAN
# buffer the same retarget is a silent reload (box-diag bd-c, bd-d1, base).
# So PdfPane made a buffer dirty only while Sublime's state for it was the
# PDF's: Sublime read the PDF back into the CLEAN buffer at the tab's birth
# and after every completed save, and no mark was made while that read was in
# flight.
#
# F1 (his "ok", 2026-11-20): that guarantee (G5) is ABANDONED. Every PdfPane
# buffer carries reload_file_on_change False (y_everywhere, never erased),
# and with it Sublime neither re-reads nor boxes over a stale state -- the
# put-back, the restart, IX's held refusal, the give back: measured quiet,
# with controls (rig 'F1 arms (2911739)'). The machinery below is dormant
# while the setting holds (read_back's gate) and serves a buffer someone set
# back to true until the next y_everywhere.
#
# v3.13: THE READ ENDS WHERE ITS BYTES ARE TAKEN OUT, not at an event. A
# PdfPane tab is read-only, and Sublime reads a read-only view without any
# event except on the buffer's FIRST read (on_load): a Revert, or Sublime's
# own re-read after the put-back, raises no on_load, on_revert, on_reload or
# on_modified, yet the bytes land (diag312, 3/3 each). So v3.12's end at
# on_load came once, at the birth, and never again. What every read does
# leave is the PDF's bytes in the buffer, and write_buffer is the one place
# that writes the page lines over them, whoever calls it: the load, on_load,
# on_activated, the poll's repair. The read is over when that write finds
# them there -- measured against what PdfPane last wrote, not the layout
# installed now (VI', v3.14) -- or, for the birth read, at its on_load. No
# timer decides it: the poll only sets how soon PdfPane looks.
# buffer id -> the PDF's identity when its read-back was issued (or None
# when the stat failed): a read-back ends only over that file (15a).
_reading = {}

# X and G' (v3.14): A SAVE HOLDS THE TAB'S MARKS FROM ITS FIRST HOOK. One
# record per buffer of its open saves, from the keyed view's on_pre_save to
# the buffer's last on_post_save, kept by pdfpane's save hooks: buffer id ->
# its record. While a buffer has one, its marks are held, X's "saved"
# phase: File > Save, Save All and a build run the input queued meanwhile
# after Sublime's write and before on_post_save, while the tab is still
# diverted (A1, 27/27), and a mark made there would be touched dirty over
# the decoy's state. The read-back after a completed save is the second
# phase, kept apart (_reading): a read landing inside a later save's gap
# ends only the read-back, never that save's hold (C9).
SAVES = {}


def read_back(view):
    """Have Sublime read the file this clean tab is named after into its
    buffer, so the state it records for the buffer is the file's. It ends
    where write_buffer takes the read's bytes out (read_back_done). Only for
    a tab with a Viewer: nothing else writes the page lines, and only a
    Viewer can make a mark. True if one started.

    DORMANT under F1 (2026-11-20): while the buffer's reload_file_on_change
    is False -- y_everywhere's, never erased -- it starts nothing. The one
    gate, here, for every caller (_undivert, _finish_save_as, the Save As
    failures' put-backs, _attach_skipped, the birth read, read_back_done's
    re-issue). It reads the buffer's actual value: a buffer someone set back
    to true gets today's read-back until the next y_everywhere (the belt)."""
    name = view.file_name() if view.is_valid() else None
    if not name or not os.path.isfile(name) or view.is_dirty():
        return False
    if not view.settings().get("reload_file_on_change", True):
        return False
    if for_view(view) is None:
        return False
    # The file Sublime is about to read, as it is now: the read-back ends
    # only over this file (R16 (a), 15a; read_back_done).
    _reading[view.buffer_id()] = _identity_now(name)
    view.run_command("revert")
    return True


def _identity_now(path):
    """The file at `path` as savenet.identity knows it, or None."""
    try:
        return savenet.identity(os.stat(path))
    except OSError:
        return None


def read_back_in_flight(view):
    """Is a read-back's read not yet taken out of this tab's buffer: the
    read-back's record alone, while the tab has a Viewer."""
    return (view.is_valid() and view.buffer_id() in _reading
            and for_view(view) is not None)


def saving(view):
    """Is a save of this tab's buffer open: X's "saved" phase."""
    return view.is_valid() and view.buffer_id() in SAVES


def reading_back(view):
    """Are this tab's marks held: a save of its buffer is open, or a
    read-back is in flight. The read-back only while the tab has a Viewer:
    only a Viewer's write_buffer ends one, and only a Viewer makes marks,
    so a tab that lost its Viewer mid-read (its load failed, it is kept)
    holds nothing back, and K0 never waits on a read nothing can end. A
    save's record ends at the buffer's last on_post_save, which every pre
    has (R1)."""
    return saving(view) or read_back_in_flight(view)



# SUB+ (S-1, S-2): a save open across a reload. A buffer's record of an
# open save (SAVES) belongs to the generation that made it, and no record
# crosses to the next one, so a save whose post comes after a reload can
# never reach a live record. Its views carry a MARK in Sublime's own state,
# which outlives every generation as pdf_pane_pending does: [process,
# generation], set when the record is made and erased when it is finished.
# At an unload the dying generation adds the RESTING NAME, from its own
# ledger, to the mark of every save still open (A''': _leave_open_saves):
# [process, generation, name]. A mark of this process and another
# generation is a dead one's: the buffer is STUCK, its save never to be
# finished, and its own saves are refused (S-5). A mark of another process
# (a restart: a new plugin host) is no mark at all, and so is any value not
# of the mark's form; both are erased where they are read. boot.py reads
# the marks too, with no core; the names below are its, pinned equal.
SAVE_OPEN = "pdf_pane_save_open"
#: The process token's attribute on Sublime's own sublime_plugin module,
#: which lives as long as the plugin host does (as _views_seen).
PROCESS_TOKEN = "_pdfpane_process"
#: A tab the unload left named where it was, under the off or the stuck
#: caption (S-3, S-9): the next load or prepare_view gives its caption back.
CAPTION_MARK = "pdf_pane_caption"
#: A tab the unload took off its PDF: the name boot.py gives back (D-1').
DETACHED = "pdf_pane_detached"
#: The key of every Viewer's PhantomSet: the pages (one inline phantom a
#: page). boot.py holds the same name, pinned equal by
#: tests/test_wiring.py: its detach erases the pages before Plain Text.
PHANTOM_KEY = "pdfpane"
#: (C) C-7: a Save As open at an unload leaves its finished copy in TEMP,
#: and its views this: [process, generation, copy path, target]. Read only
#: while the buffer's mark is of the same process and generation (S-6's
#: line), erased with the mark; a clone heir takes it (_HANDED).
SAVE_AS_COPY = "pdf_pane_saveas_copy"


#: Set on Sublime's own sublime_plugin module at each generation's start,
#: so it lives as long as the plugin host does: a start that finds it is a
#: reload of the package in a running Sublime, never a restart (find-all
#: 4.5.4; review 8: a reload whose hand-over was dropped is no restart).
STARTED = "_pdfpane_started"


def started_before():
    """Has a generation of PdfPane started in this plugin host before this
    one? Asked once a start, by matches.carry_in, which marks it."""
    seen = STARTED in sublime_plugin.__dict__
    sublime_plugin.__dict__[STARTED] = True
    return seen


def process_token():
    """This plugin host's token, made at its first use (never at an
    import: an import that fails is discarded, L-8)."""
    return sublime_plugin.__dict__.setdefault(PROCESS_TOKEN,
                                              uuid.uuid4().hex)


def save_mark(view):
    """The view's open-save mark if it is one of this process, else None:
    two or three str. Anything else in the setting is no mark, and goes on
    the spot."""
    settings = view.settings()
    mark = settings.get(SAVE_OPEN)
    if mark is None:
        return None
    if type(mark) is list and len(mark) in (2, 3) \
            and all(type(part) is str for part in mark) \
            and mark[0] == process_token():
        return mark
    settings.erase(SAVE_OPEN)
    settings.erase(SAVE_AS_COPY)
    return None


def mark_save_open(view):
    """S-1: the buffer's record of an open save is made -- every view of
    it that carries no mark of this process gets this generation's. A view
    marked by a dead generation keeps that mark: the buffer stays stuck."""
    mine = [process_token(), sublime.GENERATION]
    for other in buffer_views(view):
        if save_mark(other) is None:
            other.settings().set(SAVE_OPEN, mine)


def erase_save_mark(view):
    """S-1: the record is finished -- its own mark leaves every view of the
    buffer, and no other."""
    mine = [process_token(), sublime.GENERATION]
    for other in buffer_views(view):
        mark = save_mark(other)
        if mark is not None and mark[:2] == mine:
            other.settings().erase(SAVE_OPEN)
            other.settings().erase(SAVE_AS_COPY)


def stuck(view):
    """S-2: a view of this buffer carries a mark of this process and of
    another generation -- a save that began before a reload, whose post can
    never reach a live record."""
    return any(mark is not None and mark[1] != sublime.GENERATION
               for mark in map(save_mark, buffer_views(view)))


def rest_mark(view, name):
    """A''': this dying generation's mark, with the resting name its own
    ledger gives the save, on every view of the buffer."""
    mark = [process_token(), sublime.GENERATION, name]
    for other in buffer_views(view):
        other.settings().set(SAVE_OPEN, mark)


def rest_save_as_copy(view, copy, target):
    """C-7: a Save As open at this unload -- its copy kept in TEMP, the
    target its line names -- on every view of the buffer, beside the mark
    rest_mark writes."""
    note = [process_token(), sublime.GENERATION, copy, target]
    for other in buffer_views(view):
        other.settings().set(SAVE_AS_COPY, note)


def save_as_copy(view):
    """C-7: (copy, target) of the Save As whose generation's mark this
    stuck buffer carries, or None. A note is read only when its process and
    generation are the mark's: an older note, or one with no mark, is not
    read."""
    marks = [mark for mark in map(save_mark, buffer_views(view))
             if mark is not None]
    for other in buffer_views(view):
        note = other.settings().get(SAVE_AS_COPY)
        if type(note) is list and len(note) == 4 \
                and all(type(part) is str for part in note) \
                and any(note[:2] == mark[:2] for mark in marks):
            return note[2], note[3]
    return None


def resting_name(view):
    """S-5 (A'''): where a stuck tab rests between its refused saves -- the
    name its dead generation wrote into the mark at its unload, exactly as
    written; None for a mark of two items (that write raised, or never ran),
    which rests at REFUSAL."""
    for other in buffer_views(view):
        mark = save_mark(other)
        if mark is not None and mark[1] != sublime.GENERATION \
                and len(mark) == 3:
            return mark[2]
    return None


def resting_place(view):
    """Where a stuck tab rests: its mark's resting name, if REFUSAL or a
    decoy; a held PDF's name only while holds() says so; else REFUSAL."""
    refusal = _refusal()
    name = resting_name(view)
    try:
        if name is None or savenet.names_the_refusal(name):
            return refusal
        if savenet.names_a_decoy(name) or savenet.holds(name):
            return name
    except Exception:
        traceback.print_exc()
    return refusal


def _rests_held(view):
    """Does a stuck tab rest at a PDF a hold still holds (a dying
    generation's, leaked until Sublime exits)? holds() asked of exactly the
    mark's resting name, as resting_place asks."""
    try:
        name = resting_name(view)
        return bool(name) and not savenet.names_the_refusal(name) \
            and not savenet.names_a_decoy(name) and savenet.holds(name)
    except Exception:
        traceback.print_exc()
        return False


def say_stuck(view):
    """S-6 (K-CAP): a stuck tab says what to do, by its unwritten marks, in
    its status line. No caption -- a tab with a file name never gets one
    from PdfPane (on 4213 a set_name there can lose Sublime's file state)
    -- and no retarget: it rests where its dead save left it, and its next
    refused save's post puts any other name back. On every view of the
    buffer, each on its own. The line, also returned. First, ST-1 (batch
    5 (1)): every other line of the dead generation goes (stuck_clear)."""
    stuck_clear(view)
    keyed = next((other for other in buffer_views(view)
                  if other.settings().get("pdf_pane_path")), view)
    name = os.path.basename(keyed.settings().get("pdf_pane_path") or "")
    marks = unwritten(keyed)
    kept = save_as_copy(view)
    if kept is not None:
        # C-7: a Save As interrupted by the reload -- its copy holds the PDF
        # with every mark, so the one true line names it (and replaces the
        # restart advice: the copy, not a restart, is how they are saved).
        line = ("PdfPane: a Save As of %s was interrupted; your annotated PDF "
                "is in %s. Close this tab without saving, copy that file over "
                "%s, then reopen it" % (name, kept[0], kept[1]))
        if bar_text(line, kept[0]) != line:
            print(line)                 # the console keeps the full path
    elif marks:
        line = ("PdfPane: %s was being saved when PdfPane reloaded -- "
                "restart Sublime to save its %d mark(s); with hot exit on, "
                "they come back after the restart" % (name, marks))
    elif _rests_held(view):
        # Batch 3 (d), the attack's class 1: the dead generation's hold on
        # the PDF lives until Sublime exits (S-3, K-2), so reopening the
        # PDF would meet it ("open in another program" -- PdfPane's own);
        # restart is the one true remedy, whatever the mark count.
        line = ("PdfPane: %s was being saved when PdfPane reloaded -- "
                "restart Sublime: that save still holds %s until then"
                % (name, name))
    else:
        line = ("PdfPane: %s was being saved when PdfPane reloaded -- close "
                "this tab and open the PDF again" % name)
    bar = bar_text(line, kept[0]) if kept is not None else line
    for other in buffer_views(view):
        try:
            other.set_status("pdfpane_err", bar)
        except Exception:
            traceback.print_exc()
    return line


#: C-6: the tab's Save As line, and the copy its last Save As kept, for as
#: long as the file is there (PdfPaneListener._save_as_carry).
SAVE_AS_KEY = "pdfpane_saveas"
SAVE_AS_KEPT = "pdf_pane_saveas_kept"

#: ST-1: the keys a stuck tab's bar loses whatever they say -- the page
#: line (nothing renders), a past act's line ("ctrl+s to keep it" cannot be
#: done), the find panel's answers (no search exists).
STUCK_ERASED = ("pdfpane", "pdfpane_sync", FIND_STATUS_KEY)


def erase_disk_line(view):
    """The disk line and the setting its ask keymap reads (A-1, ST-1)."""
    view.erase_status(declined.DISK_STATUS)
    view.settings().erase("pdf_pane_disk_changed")


def kept_copy(view):
    """The copy the tab's last Save As kept (SAVE_AS_KEPT), if the file is
    still there; else None, and the pointer goes."""
    try:
        kept = view.settings().get(SAVE_AS_KEPT)
        if kept and os.path.exists(kept):
            return kept
        view.settings().erase(SAVE_AS_KEPT)
    except Exception:
        traceback.print_exc()
    return None


def stuck_clear(view):
    """ST-1 (batch 5 (1), design.md and its attack): becoming stuck ends
    every line but the ones about the file or a kept copy, on every view
    of the buffer (a clone included) -- no Viewer of the new generation
    ever exists on a stuck tab (S-4), so none of their erasers runs, and
    the dead generation's own timers write nothing (G-7). Erased: the page
    line, the sync line, the find answers, the disk line and its setting,
    the save line and its reason (its remedy cannot run; S-6 names the
    one). Kept while true: the Save As pointer and the write-nothing
    warning (stuck_keep). Idempotent: say_stuck runs it at every refused
    stuck save, and the keep tests are read again each time."""
    try:
        for other in buffer_views(view):
            for key in STUCK_ERASED:
                other.erase_status(key)
            erase_disk_line(other)
        clear_save_status(view)
        stuck_keep(view, say=True)
    except Exception:
        traceback.print_exc()


def stuck_keep(view, say=False):
    """ST-1's two keep tests, at every say_stuck and when he activates the
    stuck tab:
      * The Save As line (SAVE_AS_KEY), on the views that carry it: while
        the copy a Save As kept is still there, the bare pointer to it --
        never the old line, whose remedies ("Save As again", "copy that
        file over X") a stuck tab cannot perform -- and "from an earlier
        Save As", never "the last": S-6 names any newer copy. When S-6
        names a C-7 copy (a Save As interrupted by the reload), the line
        goes: that copy is the newest, and the older one may lack marks
        made since. A copy gone: the line goes. `say` (say_stuck) writes
        the pointer; an activation only erases.
      * The write-nothing warning (OVERWRITTEN): it goes once the PDF is a
        complete file again (overwritten_gone), as a Viewer's decide would
        take it."""
    views = buffer_views(view)
    copy = None
    if save_as_copy(view) is None:
        copy = next((kept for kept in map(kept_copy, views) if kept), None)
    line = ("PdfPane: your annotated PDF from an earlier Save As is still "
            "kept in %s" % copy) if copy else None
    bar = bar_text(line, copy) if line else None
    rewritten = False
    for other in views:
        said = other.get_status(SAVE_AS_KEY)
        if not said:
            continue
        if bar is None:
            other.erase_status(SAVE_AS_KEY)
        elif say and said != bar:
            other.set_status(SAVE_AS_KEY, bar)
            rewritten = True
    if rewritten and bar != line:
        print(line)                     # the console keeps the full path
    keyed = next((other for other in views
                  if other.settings().get("pdf_pane_path")), view)
    path = keyed.settings().get("pdf_pane_path")
    if path:
        overwritten_gone(keyed, path)


def stuck_keep_on_activation(view):
    """ST-1's keep tests when he looks at a stuck tab (the attack's class
    3: nothing else re-tests them until the next refused stuck save). On
    the UI thread; True if the tab is stuck."""
    if not stuck(view):
        return False
    sublime.set_timeout(lambda: stuck(view) and stuck_keep(view), 0)
    return True


def caption_if_nameless(view, text):
    """K-CAP, his rule: PdfPane sets a tab's caption only while the tab has
    no file name -- in practice after a retarget(""), or on a new_file view
    before its first retarget. On 4213 a set_name on a named view can clear
    file_name() and, inside a save, lose the file state Sublime recorded,
    which ends in a "changed on disk" box (sitting 2). A name that cannot
    be read counts as named. True if it set the caption. boot.py holds a
    copy, pinned equal."""
    try:
        if view.file_name() is not None:
            return False
    except Exception:
        return False
    view.set_name(text)
    return True


def give_back_caption(view):
    """S-6's end: a tab left under the off caption shows its PDF's name
    again -- never while it is stuck. Through caption_if_nameless: on a
    named view it only erases the caption mark (K-CAP)."""
    settings = view.settings()
    path = settings.get("pdf_pane_path")
    if not settings.get(CAPTION_MARK) or not path or stuck(view):
        return
    caption_if_nameless(view, os.path.basename(path))
    settings.erase(CAPTION_MARK)


def read_landed(view):
    """Has a read-back's read put its bytes in this buffer: text PdfPane did
    not write, not empty (a PDF never reads as nothing; a buffer not read
    yet may be empty), and Sublime done loading it. Asked by write_buffer
    before it writes. The read-back's record alone: a save open meanwhile
    keeps its own hold (C9)."""
    viewer = for_view(view)
    return (read_back_in_flight(view) and viewer.layout is not None
            and not view.is_loading() and view.size() > 0
            and not viewer.buffer_was_written())


def say_reading_back(view, again="mark again"):
    """A mark asked for while its tab is saved or read back waits for it
    (ms for an ordinary PDF): made in a save's gap it would be touched dirty
    over the decoy's state; during the read, it would make the buffer dirty
    over a state that is not the PDF's yet, or leave it clean over a mark.
    The line names the phase, and `again` what to do then: a note's commit
    is "press Enter again" in its reopened panel (14.23.4). The PDF named
    from the tab: a clone carries no pdf_pane_path (2.6c)."""
    tab = tab_of(view)
    line = overwritten_mark_line(tab)
    if line:
        return sublime.status_message(line)
    sublime.status_message(
        "PdfPane: %s is being %s -- %s in a moment"
        % (os.path.basename(tab.settings().get("pdf_pane_path") or ""),
           "saved" if saving(tab) else "read back", again))


def overwritten_mark_line(view):
    """What a refused mark says while `view`'s tab carries the write-nothing
    warning (OVERWRITTEN; his decision 2026-11-18): the file is page text,
    so no mark can go into it until the PDF is back, and neither the
    read-back's "mark again in a moment" nor the disk check's "a build may
    still be writing it" is true then (the rig's 'F2 box' run: the hold
    ends only when the file is replaced). None without the warning: the
    usual refusals. The warning is read true first (review1 R2-1): a file
    that is a complete PDF again -- rebuilt since the last poll -- loses
    it here, and the usual refusal or dialog speaks. After a Save As (1-F)
    the line points at the kept copy, as the bar's does (R2-2)."""
    tab = tab_of(view)
    path = tab.settings().get("pdf_pane_path") or ""
    overwritten_gone(tab, path)
    said = tab.get_status(OVERWRITTEN)
    if not said:
        return None
    return ("PdfPane: %s was overwritten -- a mark needs the PDF back%s"
            % (os.path.basename(path),
               "; " + KEPT_COPY_SAID if KEPT_COPY_SAID in said
               else " (rebuild it or restore a backup)"))


def read_back_done(view):
    """write_buffer has just taken a read-back's bytes out, or the read's
    on_load came (the birth's: v3.14): Sublime read the file, so its state
    for the buffer is the file's. K0 now, which may make the tab dirty
    without a box -- or, inside a later save's gap, waits for that save's
    end (C9). True if it ended; a second call finds none.

    Only over the file its read began on (R16 (a), 15a): if the PDF's
    identity changed since the read-back was issued, Sublime's recorded
    state is the file that was there then, and its watcher would reload
    the buffer -- with "changed on disk" over a mark made now. So the read
    is issued again at once, recording the new file, and the hold stays
    (X): no timer, the read-back ends at the first read over an unchanged
    file."""
    if view.buffer_id() not in _reading:
        return False
    recorded = _reading.pop(view.buffer_id())
    name = view.file_name() if view.is_valid() else None
    if name and _identity_now(name) != recorded and read_back(view):
        return False
    keep_dirty(view)
    keep_marked_dirty(view)
    relay_host(view)
    return True


def relay_host(view):
    """X is over for this buffer (C1, round 3): the find panel's decoys a
    save's keyed pre took away are laid again by the wiring of the view
    that laid them -- with the panel up and a query, a tick later; else the
    next act lays them. Asked at a read-back's end and at the finish of a
    save no read-back follows; inside a later save's gap, that save's end
    asks instead."""
    if reading_back(view):
        return
    for other in buffer_views(view):
        viewer = for_view(other)
        if viewer is not None:
            viewer._relay_if_mine()


def read_back_closed(view):
    """`view` closes: the buffer's read-back goes with its LAST view (C-30).
    A clone left open keeps it, and VI ends it where the heir's write_buffer
    takes the bytes out, so the heir's marks wait for the read."""
    others = [other for other in buffer_views(view)
              if other.id() != view.id() and other.is_valid()]
    if not others:
        _reading.pop(view.buffer_id(), None)


def unwritten(view):
    """How many marks this tab holds that are not in the file: the larger
    of the Viewer's pending list and the view's mirror of it. A tab with
    no Viewer, or one still loading, holds them in the mirror only."""
    viewer = for_view(view)
    held = len(viewer.pending) if viewer is not None else 0
    return max(held, len(view.settings().get("pdf_pane_pending") or []))


def save_reason(view):
    """(reason, name) of the save status on this tab, or (None, "")."""
    value = view.settings().get("pdf_pane_save_reason")
    if isinstance(value, list) and len(value) in (2, 4):
        return value[0], value[1]
    return None, ""


def temp_named():
    """P-1 (batch 4): does the bar name a kept copy in the TEMP folder as
    %TEMP%\\<leaf>? On Windows, where %TEMP% opens as typed in Explorer's
    address bar, Win+R and cmd -- so the line stays an instruction that
    works, about 35 characters shorter. A function, so the suite can say
    yes."""
    return sublime.platform() == "windows"


def bar_text(line, *paths):
    """`line` as the bar says it: each of `paths` that is a file in the
    folder %TEMP% names -- the TEMP variable itself, what %TEMP% expands
    to when typed; not tempfile.gettempdir(), which takes TMPDIR first and
    TMP when TEMP is unset -- named %TEMP%\\<leaf>, on Windows
    (temp_named); the console keeps the full path. With TEMP unset,
    %TEMP% does not expand, so nothing is shortened. Anything else as
    is."""
    if not line or not temp_named():
        return line
    try:
        temp = os.environ.get("TEMP")
        if not temp:
            return line
        temp = os.path.normcase(os.path.abspath(temp))
        for path in paths:
            if path and os.path.normcase(os.path.dirname(path)) == temp:
                line = line.replace(path,
                                    "%TEMP%\\" + os.path.basename(path))
    except Exception:
        traceback.print_exc()
    return line


def save_kept(view):
    """A "copy kept" record's (copy, holds) (batch 3, F-1), else (None,
    None)."""
    value = view.settings().get("pdf_pane_save_reason")
    if isinstance(value, list) and len(value) == 4:
        return value[2], value[3]
    return None, None


def refresh_save_status(view):
    """The line follows the marks and what holds them: rewritten with the
    keyed tab's count and its views' state, and gone at none.

    Every change to what the line says happens on the UI thread, and each
    of those places calls this or writes the line itself: _save_pending,
    the mirror's one writer, which every mark operation goes through;
    _loaded, _kept and finish_hand_over, where a Viewer comes or goes. No
    poll writes it (K3), so nothing on another thread can write a count
    the UI thread has just changed."""
    _resay_tool_gone(view)
    reason, at = save_reason(view)
    if reason is None:
        return
    if not unwritten(view):
        return clear_save_status(view)
    # The file the cause was found at, kept by its path: a Save As's
    # target's cause is never said of the PDF (review F3), not even of a
    # target with the PDF's file name in another folder (round 2, N2).
    copy, holds = save_kept(view)
    if at:
        return set_save_status(view, reason, os.path.basename(at), at=at,
                               copy=copy, holds=holds)
    path = view.settings().get("pdf_pane_path") or ""
    set_save_status(view, reason, os.path.basename(path), copy=copy,
                    holds=holds)


def _loaded_viewer(view):
    """Is `view` drawn by a loaded Viewer: its own, or a clone's tab's
    (T-wrong-5: a clone is a view of the tab, and Reload works there)."""
    viewer = viewer_of(view)
    return viewer is not None and viewer.layout is not None


def set_save_status(view, reason, name, at=None, copy=None, holds=None):
    """Say on every view of the buffer why a save did not write the marks.
    Returns `view`'s line.

    `at` is the path of the file the cause was found at when that is not
    the PDF -- a Save As's target -- and is kept for the refresh; without
    it, the line is the PDF's, which a refresh names as it is called then.
    A target with the PDF's file name is named with its folder.

    `copy` and `holds` are a "copy kept" line's (batch 3, F-1): the kept
    copy's path and what the named file holds, kept with the record for
    the refresh as `at` is.

    `view` is the keyed tab, and the count is its own (twins are B6). The
    words are each view's: the keyed tab with no loaded Viewer is "this
    tab", and an unkeyed clone of it reads "its other tab"; while no view
    of the buffer has a loaded Viewer, the remedy goes through PdfPane:
    Reload. It stays until no mark is left unwritten, and is rewritten
    whenever what it says changes (refresh_save_status)."""
    n = unwritten(view)
    views = buffer_views(view)
    opened = any(_loaded_viewer(other) for other in views)
    # Kept only for another file than the PDF, by its path, so a refresh
    # after a rename names the PDF as it is called now.
    pdf = view.settings().get("pdf_pane_path") or ""
    elsewhere = at if at and at != pdf else ""
    if elsewhere and os.path.basename(elsewhere) == os.path.basename(pdf):
        # A target with the PDF's own file name (a backup copy elsewhere):
        # named with its folder, so the line never reads as the PDF's
        # (review round 2, N2).
        name = "%s (in %s)" % (os.path.basename(elsewhere),
                               os.path.dirname(elsewhere))
    line = None
    for other in views:
        here = (bool(other.settings().get("pdf_pane_path"))
                and not _loaded_viewer(other))
        text = savenet.status_line(reason, n, name, here=here, opened=opened,
                                   target=bool(elsewhere),
                                   copy=bar_text(copy, copy), holds=holds)
        other.set_status(SAVE_STATUS, text)
        other.settings().set("pdf_pane_save_reason", [reason, elsewhere] + (
            [copy, holds] if copy else []))
        if other.id() == view.id():
            line = text
    _resay_writing(view)
    return line


def _resay_writing(view):
    """The stopped tier's held line follows the save line (EOF 2): held
    only while the save line does not itself say "may be damaged" (C6), so
    a Discard, a ctrl+z or a second ctrl+s brings it at once. The Viewer is
    found by viewer_of, so a clone's save line reaches its tab (clone pin
    C); only in WRITING."""
    viewer = viewer_of(view)
    if viewer is not None and viewer.disk[0] == declined.WRITING:
        viewer._say_disk()


def clear_save_status(view):
    for other in buffer_views(view):
        other.erase_status(SAVE_STATUS)
        other.settings().erase("pdf_pane_save_reason")
    _resay_writing(view)


def _built_of_text(value):
    """A build's time as `pdf_pane_built` keeps it, decimal digits
    (savenet.identity_text's rule: past 2**53), or as the carry keeps it,
    an int, read back; None for anything else."""
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def own_name(view, name, path):
    """The spelling this tab is its PDF by, when its file name `name` names
    the document `path` (its pdf_pane_path; savenet.names_the_pdf), else
    None.

    A "same file" answer is a spelling the filesystem confirmed (a
    case-only rename by Sublime in a folder that ignores case): it is
    ADOPTED once, into viewer.path and pdf_pane_path, outside an open save
    record, so the next call is "exact" and no folder is listed per
    keystroke -- _undo_instead asks on every on_text_command (round 3, N3).
    "folded" (neither spelling exists, or a folder would not list) never
    adopts: nothing said the two are one file (C-51)."""
    answer = savenet.names_the_pdf(name, path)
    if answer == "not":
        return None
    if answer == "same file" and not saving(view):
        viewer = for_view(view)
        if viewer is not None:
            viewer.set_path(name)
        view.settings().set("pdf_pane_path", name)
        return name
    return path


def name_tab(view, path):
    """Name the tab after `path`: its caption, then its file. A rename the
    tab followed left the old caption on it, and a set_name that changes
    the caption can clear file_name() -- on 4200, and on 4213 too (SG
    R-12) -- so the retarget comes after it. K-CAP's one measured exception,
    with the Save As adopt: this runs at the post (the save's put-back) or
    outside any save (attach's follow of a rename), where a caption on a
    named tab lost no file state (K2: V312-2 63/63, RN-2, RX-4 12/12), and
    the caption is load-bearing: an explicit caption does not follow a
    retarget, so without it the tab keeps the old name.
    The save's put-back and attach's follow of a rename both end here, so
    the tab never names a file that is not there."""
    name = os.path.basename(path)
    try:
        if view.name() != name:
            view.set_name(name)
    except Exception:
        pass                # a view is a view, but not always ours
    try:
        view.retarget(path)
    except Exception as e:
        print("PdfPane: could not put %s back on this tab (%s)" % (name, e))


def follow_rename(view, new):
    """The document was renamed under its tab: follow it to `new`. True if
    it did.

    Only when the old path is gone and the file at `new` is the document
    itself -- the identity stat() last recorded: the Viewer's, or with no
    Viewer -- attach after a restart -- the one the session kept in
    `pdf_pane_identity` (14.23.17.18 L). Anything else is not a rename: a
    Save As, a different file, a tab with nothing recorded. The marks stay
    pending and go into the file at its new name."""
    viewer = for_view(view)
    if viewer is not None:
        # An asleep Viewer (#6) has read nothing: the session's record,
        # read at its sleep (AS-1).
        recorded = viewer.identity or getattr(viewer, "_stored_identity",
                                              None)
        old = viewer.path
    else:
        recorded = savenet.identity_of_text(
            view.settings().get("pdf_pane_identity"))
        old = view.settings().get("pdf_pane_path")
    if recorded is None or not old or os.path.exists(old):
        return False
    try:
        st = os.stat(new)
    except OSError:
        return False
    if not savenet.same_file(recorded, st):
        return False
    print("PdfPane: %s was renamed to %s -- this tab follows it"
          % (os.path.basename(old), os.path.basename(new)))
    view.settings().set("pdf_pane_path", new)
    if viewer is not None:
        # The path moves and nothing is claimed (the declined-reload rule,
        # v4 0.4): the file is the one recorded, and a declined tab's line
        # names it as it is called now.
        viewer.set_path(new)
        viewer._say_disk()
    else:
        view.settings().set("pdf_pane_identity",
                            savenet.identity_text(savenet.identity(st)))
    return True


#: The annotation kinds whose appearance draws no text into the page's
#: structured text, so a save that writes, removes or edits only these
#: leaves every Find All list's rows true (review 2, F3). Any other kind --
#: a FreeText, a stamp, a widget, one we do not know -- may change the text.
TEXT_FREE_KINDS = frozenset((
    "Highlight", "Underline", "StrikeOut", "Squiggly", "Text", "Ink",
    "Square", "Circle", "Line", "Polygon", "PolyLine", "Popup", "Link"))

#: Find All's lists a closing original handed its clone, by buffer key:
#: (path, [listing.Subscription]), taken by the heir's Viewer as it loads
#: (Viewer._lists_adopt, L22).
_LIST_HEIRS = {}


def lists_parked_closed(view):
    """The lists parked in _LIST_HEIRS for `view`'s buffer, told the PDF
    closed and let go: no Viewer of the buffer will adopt them."""
    _lists_parked_gone(_buffer_key(view), listing.CLOSED)


def lists_parked_buffer_closed(buffer_id):
    """on_close_buffer: buffer `buffer_id`'s last view is gone, on every
    route that closes it -- Close Selected Tabs too, which fires no
    on_pre_close and no on_close (closesel rig, 4215 + 4213, E10-CS) -- so
    no Viewer of it can come: lists still parked for its heir are told the
    PDF closed. On a route that fired on_close, lists_parked_last_close
    told them there and nothing is left parked: a no-op."""
    _lists_parked_gone(("buffer", buffer_id), listing.CLOSED)


def _lists_parked_gone(key, cause):
    """The lists parked under `key`, told `cause` (listing.gone_status)
    and let go."""
    parked = _LIST_HEIRS.pop(key, None)
    if parked is None:
        return
    for sub in parked[1]:
        sub.said = listing.gone_status(sub, cause)
        try:
            sub.sink.list_status(sub.said)
        except Exception:
            traceback.print_exc()


def lists_parked_last_close(view):
    """on_close: `view` was its buffer's last open view, and lists are
    still parked for an heir that never got a Viewer (no renderer yet, a
    stuck tab): no view is left to adopt them, so they are told the PDF
    closed -- a tab freezes as at the PDF's close (exit-close E10). While
    another view of the buffer is open, a Viewer can still come to it (a
    Reload, discovery's rebuild_views, the hand-over at its own close), so
    they stay parked. A route with no on_close (Close Selected Tabs) is
    lists_parked_buffer_closed's, at on_close_buffer (E10-CS)."""
    key = _buffer_key(view)
    if key not in _LIST_HEIRS:
        return
    if any(other.id() != view.id() and other.id() not in CLOSED
           for other in live_views(key)):
        return
    lists_parked_closed(view)


def list_release(token, cause, keep=None, sink=None):
    """`token`'s list, in any Viewer but `keep` or waiting for an heir,
    gives way to another (0.4): a list still reading says `cause`. With
    `sink`, only the subscriptions that feed it: a list that ends lets go
    of its own, wherever they are, and of no newer list's (review 3, 5)."""
    def ours(sub):
        return sub.token == token and (sink is None or sub.sink is sink)
    for viewer in list(VIEWERS.values()):
        if viewer is not keep and token in viewer._lists \
                and ours(viewer._lists[token]):
            viewer.list_close(token, cause)
    for key, (path, subs) in list(_LIST_HEIRS.items()):
        kept = [sub for sub in subs if not ours(sub)]
        if len(kept) != len(subs):
            _LIST_HEIRS[key] = (path, kept)


def hand_over(view):
    """A PdfPane tab is closing: hand the document to a clone of it.

    A Split View clone shares the tab's buffer, so it is what a reader who
    closed the original with Don't Save is left holding -- and without the
    keys it is an ordinary file tab over the page lines, whose save writes
    them over the PDF. So the clone gets the keys, the reading place and
    the marks now, inside on_pre_close, and its Viewer at once, in the same
    on_pre_close (finish_hand_over, 15f): on_pre_close fires only for a
    close that goes ahead, and 4213's closed view still answers is_valid()
    afterwards, so no later test could tell (R17). The heir, or None.

    A view already closed in the same act (its on_close seen: CLOSED) is
    never the heir, though it still answers is_valid() -- a window close
    or Close Other Tabs closing the clone first (15f's F1)."""
    settings = view.settings()
    path = settings.get("pdf_pane_path")
    if not path:
        return None
    # Only an UNKEYED view: a keyed twin has its own Viewer, its own marks
    # and its own mirror, and handing it ours would overwrite them.
    heirs = [other for other in buffer_views(view)
             if other.id() != view.id() and other.is_valid()
             and other.id() not in CLOSED
             and not other.settings().get("pdf_pane_path")]
    if not heirs:
        return None
    heir = heirs[0]
    try:
        _give_keys(heir, path, settings, for_view(view))
    except Exception as e:
        print("PdfPane: could not hand %s to its clone (%s)"
              % (os.path.basename(path), e))
        return None
    return heir


def _give_keys(heir, path, settings, viewer):
    """The keys a view takes over a document: `pdf_pane`, `pdf_pane_path`,
    the reading place and the identity from `settings` (the view it takes
    them from, or None), and the marks -- the Viewer's mirror while it is
    loaded, else the list in `settings`. hand_over's core, and adopt's."""
    keys = heir.settings()
    keys.set("pdf_pane", True)
    keys.set("pdf_pane_path", path)
    # A save open across a reload marks every view of its buffer (S-1); an
    # heir made since takes the mark, and the buffer stays stuck. Its own
    # page it keeps: the view he is left with stays where it was (v4.1).
    for key in _HANDED + (SAVE_OPEN,):
        value = settings.get(key) if settings is not None else None
        if key == "pdf_pane_page" and keys.get(key) is not None:
            continue
        if value is not None:
            keys.set(key, value)
    if viewer is not None and viewer.layout is not None:
        keys.set("pdf_pane_pending", viewer.pending_items())
    else:
        keys.set("pdf_pane_pending", list(
            (settings.get("pdf_pane_pending") if settings is not None
             else None) or []))


class _Keys(dict):
    """A view's settings as _give_keys writes them, kept as a dict."""

    def settings(self):
        return self

    def set(self, key, value):
        self[key] = value


def carry_of(view, viewer):
    """What R-REOPEN carries from the keyed tab `view` to the tab it opens
    (rev 10.1 §1.1, K5): exactly what _give_keys hands a clone -- the keys,
    _HANDED, the marks (the Viewer's mirror while it is loaded) -- minus
    SAVE_OPEN, for a new buffer has no open save and a carried mark would
    make it stuck at the next plugin reload (N4); plus the place, computed
    (`point_left`, the setting being absent on a loaded tab: copied, the tab
    would land at its page's top), and the save reason unless the tab's
    tool was it (TOOL_REASONS, N1). One list with _give_keys', so the two
    cannot drift."""
    keys = _Keys()
    _give_keys(keys, view.settings().get("pdf_pane_path"), view.settings(),
               viewer)
    keys.pop(SAVE_OPEN, None)
    if viewer is not None and viewer.layout is not None and viewer.n_pages():
        keys["pdf_pane_anchor"] = viewer.tab_place.point_left()
    reason = view.settings().get("pdf_pane_save_reason")
    if isinstance(reason, list) and reason \
            and reason[0] not in TOOL_REASONS:
        keys["pdf_pane_save_reason"] = list(reason)
    return dict(keys)


def fresh_state(viewer):
    """The file's state as an explicit action meets it NOW (rev 10.1 §1.1,
    K2, K3), _show_record's order: a stat, and where it is not the claim
    (and the tab is not `changed` already) the tick's verdict on it --
    `complete` False for a file that is gone, as the poll passes it, so a
    delete with no tick since is `gone`, never `claimed`. Then the caller
    reads reading_state() or disk_allows()."""
    now = file_state(viewer.path)
    if now != viewer.claim and viewer.disk[0] != declined.CHANGED:
        viewer.decide(now, complete_on_disk(viewer.path)
                      if now is not None else False, viewer.claim_gen)


def finish_hand_over(heir, password, place=None):
    """The hand-over's end, inside the original's on_pre_close after its
    Viewer let go (15f; design 14.23.17.19 H): the heir's Viewer, and its
    line. No tick and no "the original stayed" branch -- on_pre_close fires
    only for a close that goes ahead. A window close that takes both views
    attaches the heir, and the heir's own on_pre_close in the same close
    closes that Viewer again (declared: F6). `place`: the heir's own place
    in the Viewer that let go (taken_place), so the view he keeps keeps its
    history (V7).

    The tool map (W4, RL8): inline when the heir's location has answered,
    as always -- the original was loaded, so it has -- else whole, with its
    place and sync lines, once it has; that deferred run first re-checks
    the heir is still open (CLOSED, live: 4213's is_valid() answers True
    for a closed view, R17)."""

    def finish():
        if heir.id() in CLOSED or not live(heir):
            return
        viewer = attach(heir, password, on_error=_kept)
        if viewer is not None and place is not None:
            viewer.tab_place.take(place)
            # And the sync line the Viewer that let go said on it (F1 of
            # the bar-line review): its expiry and its stamps go on here.
            viewer.take_sync_lines(place.viewer)
        # The heir's line was written while it was a clone ("its other
        # tab"); it is the tab now (kept-attack-v36 4).
        refresh_save_status(heir)
    when_answered(heir.settings().get("pdf_pane_path"), finish)


# The ids of views whose on_close has come: 4213 answers is_valid() True for
# a closed view, with its settings, so this is what tells (15f's F1).
CLOSED = set()


# ------------------------------------- the declined-reload rule's own asks
# Design 1.3-1.5 (changed-on-disk/design.md, v9 amended): every refused save
# of his in the declined state asks with the native dialog, after its last
# on_post_save, one record per refused save; only the refused saves our own
# ask causes are dropped, read from the call stacks at their pre (1.5 (a),
# (b)); an ask waits for an event and never stacks (Call 3). The state is
# the UI thread's, module-wide (declined.Asks, declined.Deactivations).

ASKS = declined.Asks()
DEACTIVATIONS = declined.Deactivations()
#: The pending records, mirrored on the buffer's views, so a plugin reload
#: does not lose them (V9-4): the next generation takes them at
#: plugin_loaded, and _loaded erases the setting (rule 7).
ASK_PENDING = "pdf_pane_ask_pending"
#: The async thread's id, from PdfPane's own *_async handlers: where (b)
#: looks for a focus-lost saver at a pre.
_ASYNC = [None]
#: `u_owed` (Call 20), by buffer id: the view whose save was classed ours,
#: came from a loud saver (no `quiet`) and was refused -- set at the
#: buffer's last post, so Sublime shows U for it. The buffer's next
#: on_deactivated is U taking the focus: ours, and it consumes this; that
#: view's on_activated before any deactivation clears it (no U came), and
#: so does a save of the buffer that goes through (u_owed_at_post).
U_OWED = {}
#: Call 21: the views a modal of ours held save_on_focus_lost false on, by
#: id, and their deactivations while held, tagged ours when they came in
#: the modal: a view is restored once none ours is left unanswered by our
#: on_deactivated_async, at the next sync event after the modal's return.
SOFL_VIEWS = {}
SOFL_DEACTIVATIONS = declined.Deactivations()


def pdfpane_modal(about_buffer, fn, *args, **kwargs):
    """EVERY PdfPane modal goes through here (1.5, V9-3; pinned): the
    Reload asks, ctrl+s's ask, the explicit actions' asks, Discard, "Open
    this link?" and the SyncTeX error box. `fn(*args)` is the dialog;
    `answer` (a keyword), if given, is called with its result inside the
    same extent; `reload_ask` says it is a Reload ask, under which a save of
    its buffer is absorbed (Call 15).

    Its frame is the marker: a pre or an on_deactivated whose own stack
    holds a frame of this name, in this module, is in one of our modals,
    and the local `about_buffer` says which buffer (declined.in_our_modal).
    Found by name, never by code object, so a modal that outlived a plugin
    reload is still recognised (V9-4). Nothing global marks it: the marker
    is the frame, and the `finally` releases, so a raise anywhere in the
    path -- the dialog, the answer's complete_on_disk or reload() -- cannot
    leave a modal out (V8-5). The return of the call is a release event
    (F5)."""
    answer = kwargs.pop("answer", None)
    reload_ask = kwargs.pop("reload_ask", False)
    ASKS.enter(about_buffer, reload_ask)
    try:
        hold_focus_lost(about_buffer)
        result = fn(*args, **kwargs)
        if answer is not None:
            return answer(result)
        return result
    finally:
        ASKS.leave()
        try:
            release_asks()
        except Exception:
            traceback.print_exc()
        # A box held back by this modal (R-BOX F10).
        retry_boxes()
        if _UNLOADED[0] and not ASKS.modal_out():
            _restore_after_unload()


# ---------------------------------------------- R-BOX: the information boxes
#
# The tool map's design rev 10.1, build-order step 5 (R-BOX as rev 7, the
# boxes' texts rev 8 §4 with rev 9's remedies; renderer's R-TEXT section): a
# tab R-AUTO opened with the other side's mutool (a1, a2) or with Poppler
# (b, b') says so once, in an OK-only box (his "the small window on error";
# no Cancel, nothing waits on it), on Windows only. Once per (location,
# tool) ever, kept in the cache folder (never his settings); a box whose
# verdicts hold a failed place once per session, never noted. Between
# boxes the tab's bar says it (Viewer.backend_note).

#: The note file in sublime.cache_path()'s PdfPane folder: the keys of the
#: boxes shown (R-BOX's note).
NOTICES_FILE = "notices.json"
#: The noted keys (json text of each), loaded at the first need; this
#: session's authority -- a failed write never loses one here (F9).
_NOTED = []
#: The keys of this session's never-noted boxes (b', R-AUTO's failed row).
_SAID_THIS_SESSION = set()
#: The Viewers whose box waits for its moment, in landing order.
_BOX_PENDING = []
#: The note's write failures said, one console line each (F9).
_NOTE_SAID = set()


def take_notice(viewer):
    """`viewer`'s ToolNotice (renderer's R-TEXT), taken once, at its first
    landing: from its location's published verdicts, when that answer is
    the tool it opened with (a tab keeps its tool; a location that answered
    anew since says nothing about it). None off Windows (renderer's
    tool_notice) and for a tool of the PDF's own side."""
    if viewer._notice_taken:
        return viewer.tool_notice
    viewer._notice_taken = True
    if not _same_tool(backend_for(viewer.path), viewer.backend):
        return None
    state = location_of(viewer.path)
    verdicts = state.verdicts
    home = R.WINDOWS if state.key == R.NATIVE else state.name
    if state.key == R.NATIVE and R.on_share(viewer.path):
        verdicts = R.share_verdicts(verdicts)
    notice = R.tool_notice(home, viewer.backend, verdicts)
    if notice is not None:
        notice.tool_path = _note_path(notice.tool)
    viewer.tool_notice = notice
    return notice


def _main_tool(backend):
    tools = getattr(backend, "tools", None) or {}
    return tools.get("mutool") or tools.get("pdftoppm")


def _same_tool(published, mine):
    """Is the location's published backend the one this tab opened with --
    the same binary (R-FOUND's compare: its argv, as the lookup gave it,
    and its version)? Never two argvs of different runs compared by
    shape alone."""
    if published is None or mine is None:
        return False
    if published is mine:
        return True
    a, b = _main_tool(published), _main_tool(mine)
    return (getattr(published, "name", None) == getattr(mine, "name", None)
            and a is not None and b is not None
            and list(a.argv) == list(b.argv) and a.version == b.version)


# ------------------------------------- R-FOUND (rev 9, rev 10.1): the clause
#
# At each status refresh the bar compares the location's published answer
# with the tab's own tool, as master derives the view-only note: by binary
# -- (distribution, resolved path, version) -- never by argv, so an argv
# with or without `-d` is the same binary. Where they differ the clause
# says the location's tool and the reopen; equal, none, so it clears
# itself. A published "no tool", an asleep tab: none (K4).


def _binary_of(spec):
    """(name, distribution, resolved path, version) of a ToolSpec: a WSL
    tool's path inside its distribution, a native absolute path as it is,
    a bare name where the spawn finds it now (native_where; kept on the
    spec, so a tick asks once)."""
    if spec.mode == "wsl":
        path = spec.argv[-1]
        distro = (getattr(spec, "distro", None) or "").casefold() or None
    else:
        exe = spec.argv[0]
        path = spec.__dict__.get("_where")
        if path is None:
            path = os.path.dirname(exe) and exe or native_where(exe) or exe
            spec.__dict__["_where"] = path
        path = os.path.normcase(path)
        distro = None
    return spec.name, distro, path, spec.version


def same_binary(published, mine):
    """Is the location's published backend the binary this tab runs
    (R-FOUND's compare, R11)? The same backend kind and main tool by
    _binary_of, a distribution compared only where both name one."""
    if published is None or mine is None:
        return published is mine
    if published is mine:
        return True
    if getattr(published, "name", None) != getattr(mine, "name", None):
        return False
    a, b = _main_tool(published), _main_tool(mine)
    if a is None or b is None:
        return a is b
    a, b = _binary_of(a), _binary_of(b)
    return (a[0] == b[0] and a[2] == b[2] and a[3] == b[3]
            and (a[1] is None or b[1] is None or a[1] == b[1]))


def _version_number(version):
    """"1.23.10" out of "mutool 1.23.10", or the whole text."""
    found = re.search(r"\d+(?:\.\d+)+", version or "")
    return found.group(0) if found else (version or "")


def tool_label(backend, path):
    """How a line names a location's tool: "Debian's mutool (1.23.10)",
    "the Windows mutool (1.28.5)"; Poppler as "Poppler (view only)"; off
    Windows "mutool (1.28.5)"."""
    if getattr(backend, "supports_annotations", True) is not True:
        return "Poppler (view only)"
    spec = _main_tool(backend)
    if spec is None:
        return getattr(backend, "name", "")
    if spec.mode == "wsl":
        place = getattr(spec, "distro", None) or R.DEFAULT_DISTRO
    elif sys.platform == "win32":
        place = R.WINDOWS
    else:
        place = None
    said = R._tool_of(place, spec.name) if place else spec.name
    number = _version_number(spec.version)
    return "%s (%s)" % (said, number) if number else said


def reopen_refused_now(viewer):
    """The words of a reopen refusal a tab carries whatever he does next
    (R-REOPEN's gate rows that need no stat and no dialog): a keyed twin,
    a side-bar preview; else ''. R-FOUND says them in place of the
    command."""
    view = viewer.view
    name = os.path.basename(viewer.path)
    try:
        if any(other.id() != view.id()
               and other.settings().get("pdf_pane_path")
               for other in buffer_views(view)):
            return TWIN_REFUSAL % name
        if semi_transient(view):
            return PREVIEW_REFUSAL % name
    except Exception:
        traceback.print_exc()
    return ""


def semi_transient(view):
    """Is `view` a side-bar preview (a semi-transient sheet)?"""
    sheet = view.sheet()
    test = getattr(sheet, "is_semi_transient", None)
    return bool(test is not None and test())


def view_only_for_marks(published, view):
    """Would a reopen of `view` onto `published` leave its unwritten marks
    unwritable -- a backend that cannot write annotations (Poppler) for a
    tab that holds some? Such a tab is never offered or counted (the
    coordinator's call on the review's F2; K4 refused only "no tool"); a
    tab with none may be, the tool named."""
    return (getattr(published, "supports_annotations", True) is not True
            and unwritten(view) > 0)


#: R-REOPEN's refusal lines that R-FOUND also says (rev 9's table).
TWIN_REFUSAL = "%s has two PdfPane tabs -- close one first"
PREVIEW_REFUSAL = "open %s as a tab first"


def found_clause(viewer):
    """R-FOUND's bar clause for `viewer`, or '': the location's published
    tool, when it is not the binary this tab runs, and the reopen -- or
    the refusal that holds the tab from it (reopen_refused_now). "set now"
    for a tool a setting names, "found now" for a search's. None for a
    published "no tool" (K4) and for an asleep tab."""
    if sleeping(viewer) or viewer.backend is None:
        return ""
    published = backend_for(viewer.path)
    if published is None or same_binary(published, viewer.backend):
        return ""
    if view_only_for_marks(published, viewer.view):
        return ""
    spec = _main_tool(published)
    how = "set" if getattr(spec, "setting", None) else "found"
    refused = reopen_refused_now(viewer)
    return "%s is %s now -- %s" % (tool_label(published, viewer.path), how,
                                   refused or REOPEN_COMMAND)


# ----------------------------- the palette's choices (PdfPane: Choose the
# tools…, the tool map's step 6: rev 6 §4.5-4.6, rev 4 §4.5, R-VALUE,
# R-NAME, R-VALID). The command itself is pdfpane.py's; what a row means,
# where a path goes and how it is checked are here.


def place_phrase(key, place):
    """The PDFs a location's row is about: "Debian's PDFs", "Windows
    PDFs"; off Windows "these PDFs"."""
    if key != R.NATIVE:
        return "%s's PDFs" % place
    return "Windows PDFs" if sys.platform == "win32" else "these PDFs"


def search_phrase(key, place, tool):
    """Where a cleared entry's place looks for `tool`."""
    if key != R.NATIVE:
        return "%s's PATH" % place
    if sys.platform == "win32":
        return "the PATH Sublime started with"
    return "the PATH"


def tool_entry(key, place, tool):
    """(how a line names the setting, its value now) of `tool` for the
    location `key`: `<tool>_path` for this system's side, the map's entry
    for a WSL distribution (named as the map has it, else as the PDF's path
    spells it)."""
    if key == R.NATIVE:
        value = settings().get("%s_path" % tool)
        return "%s_path" % tool, value.strip() if isinstance(value, str) \
            else ""
    setting = MAP_SETTINGS[tool]
    written, value = wsl_map(setting).get(key, (place, ""))
    return "%s' %s entry" % (setting, written), value


def cross_tool_to_pin(path):
    """The palette's "Use ..." row (rev 6 §4.5): the other side's mutool
    R-AUTO opens this location's PDFs with now, pinned as a written value
    -- (how the row names it, the value to write) -- or None: no entry set
    and the location's published mutool runs on the other side. No
    spawn."""
    if sys.platform != "win32":
        return None
    key, place = R.location(path)
    if tool_entry(key, place, "mutool")[1]:
        return None
    published = backend_for(path)
    spec = (getattr(published, "tools", None) or {}).get("mutool")
    if spec is None:
        return None
    if key != R.NATIVE and spec.mode == "native":
        exe = spec.argv[0]
        exe = exe if ntpath.dirname(exe) else native_where(exe)
        return ("the Windows mutool", exe) if exe else None
    if key == R.NATIVE and spec.mode == "wsl" and getattr(spec, "distro",
                                                          None):
        unc = "\\\\wsl.localhost\\%s%s" % (spec.distro,
                                          spec.argv[-1].replace("/", "\\"))
        return "%s's mutool" % spec.distro, unc
    return None


def pick_value(key, place, tool, text, typed):
    r"""(the value to write, None) for a path he picked or typed for the
    location `key`, or (None, why it is refused). Quotes are stripped. For
    a PDF inside WSL's X: `/R` and `\\wsl.localhost\X\R` are written as
    `/R`; another distribution's path is refused (R-VALUE); a typed path
    must be one of those two (rev 6's T43, rev 4 §4.5), a Browse… pick of
    a Windows program is the cross-side choice, written as it is. For a
    Windows PDF: a Windows path, or a WSL path naming its distribution
    (`/R` alone names none, R-VALUE). Off Windows: a full path."""
    text = (text or "").strip().strip('"').strip("'").strip()
    if not text:
        return None, "give the full path of %s" % tool
    if sys.platform != "win32":
        if not text.startswith("/"):
            return None, "give the full path of %s, starting with /" % tool
        return text, None
    unc = R._wsl_unc(text)
    if key != R.NATIVE:
        if unc is not None:
            if unc.group(1).casefold() != key:
                return None, ("%s is inside WSL's %s, which cannot read %s's "
                              "files" % (text, unc.group(1), place))
            return R._unc_rest(unc), None
        if text.startswith("/"):
            return text, None
        if typed:
            return None, ("give the path inside %s, starting with /"
                          % place)
        return text, None
    if unc is None and R.is_wsl_override(text):
        return None, ("%s is a path inside WSL that names no distribution: "
                      "give it as \\\\wsl.localhost\\<distribution>%s"
                      % (text, text.replace("/", "\\")))
    return text, None


def dialog_file_types(key, tool):
    """Browse…'s file types: programs for this system's side on Windows; a
    Linux tool has no extension (rev 6 §4.6)."""
    if key == R.NATIVE and sys.platform == "win32":
        return [("Programs", ["exe"])]
    return []


def dialog_folder(key, place, tool):
    r"""Where Browse… starts: the entry's own folder when one is set, else
    the place's usual one -- `\\wsl.localhost\X\usr\bin` for X,
    `C:\Program Files` for Windows; off Windows the dialog's own."""
    value = tool_entry(key, place, tool)[1]
    if key != R.NATIVE:
        if value.startswith("/"):
            folder = value.rsplit("/", 1)[0]
            return "\\\\wsl.localhost\\%s%s" % (place,
                                               folder.replace("/", "\\"))
        if value:
            return ntpath.dirname(value)
        return "\\\\wsl.localhost\\%s\\usr\\bin" % place
    if sys.platform != "win32":
        return os.path.dirname(value) if value.startswith("/") else None
    if value and ntpath.dirname(value):
        return ntpath.dirname(value)
    return os.environ.get("ProgramFiles") or "C:\\Program Files"


def panel_caption(key, place, tool):
    """The typed path's caption (rev 4 §4.5)."""
    if key != R.NATIVE:
        return "%s inside %s:" % (tool, place)
    if sys.platform == "win32":
        return "%s.exe for Windows PDFs:" % tool
    return "%s:" % tool


def _entry_path(key, place, tool, value):
    """A palette value as the lookup reads it: a ToolPath naming the
    setting (and the map's entry) it will be written to."""
    if key == R.NATIVE:
        return R.ToolPath(value, "%s_path" % tool)
    written = wsl_map(MAP_SETTINGS[tool]).get(key, (place, ""))[0]
    return R.ToolPath(value, MAP_SETTINGS[tool], entry=written)


def probe_tool_entry(key, place, tool, value):
    """A palette value checked as the location's lookup would check it
    (R-VERDICT), on a worker -- it spawns: (verdict, words), FOUND,
    ENTRY_WRONG with why, or FAILED with WSL's or the run's words. mutool
    gets its JavaScript check too (renderer._attempt), synctex its version
    (find_tool)."""
    path = _entry_path(key, place, tool, value)
    distro = place if key != R.NATIVE else None
    if tool == "mutool":
        _backend, verdict, words, _about, _value = R._attempt(
            R.MuPdfBackend, list(R._MUPDF_TOOLS), {"mutool": path}, [],
            distro)
        return verdict, words
    report, trouble = [], []
    spec = R.find_tool(tool, path, report=report, quiet=False,
                       trouble=trouble, distro=distro)
    if spec is not None:
        return R.FOUND, ""
    if trouble:
        entry = trouble[0]
        return (R._entry_verdict(entry, report, distro is not None),
                R._without_prefix(entry[R.ENTRY_LINE]))
    return R.ENTRY_WRONG, "it does not answer as %s" % tool


def write_tool_choice(path, tool, value):
    """The palette's choice written into the setting R-VALUE reads for the
    location of `path`, through save_settings_safely: `<tool>_path` for
    this system's side, the map's entry for a WSL distribution -- under the
    key that names it already (casefold, R-NAME; the first of two, X-MAP-
    CASE), else as the PDF's path spells it; "" clears it (an entry goes
    from its map). A map that is not an object is never written over
    (R-VALID). (what was set, the save's words or None, a refusal or
    None)."""
    key, place = R.location(path)
    label, _was = tool_entry(key, place, tool)
    if key == R.NATIVE:
        settings().set("%s_path" % tool, value)
    else:
        setting = MAP_SETTINGS[tool]
        current = settings().get(setting)
        if current not in (None, "") and not isinstance(current, dict):
            return None, None, ("%s is not an object in your settings, so "
                                "PdfPane does not write over it -- fix it in "
                                "Preferences: PdfPane Settings" % setting)
        entries = dict(current or {})
        name = next((written for written in entries
                     if written.casefold() == key), place)
        if value:
            entries[name] = value
        else:
            entries.pop(name, None)
        settings().set(setting, entries)
    unsaved = save_settings_safely()
    where = place_phrase(key, place)
    if value:
        said = "%s for %s is set to %s (%s)" % (tool, where, value, label)
    else:
        said = "%s is cleared, so %s for %s is searched on %s" % (
            label, tool, where, search_phrase(key, place, tool))
    return said, unsaved, None


def _note_path(spec):
    """The executable a note keys a box by (R-BOX's SA6-6): a WSL tool's
    distribution and path (its `-d` included), a native absolute path as
    it is, a bare name as the PATH Sublime started with resolves it --
    so a moved exe or a PATH tool that changed shows one box again."""
    argv = list(getattr(spec, "argv", None) or [""])
    if getattr(spec, "mode", None) == "wsl":
        return "%s:%s" % (getattr(spec, "distro", None) or "", argv[-1])
    if os.path.isabs(argv[0]):
        return argv[0]
    try:
        return shutil.which(argv[0]) or argv[0]
    except Exception:
        return argv[0]


def _noted():
    """The noted keys, read from the note file at the first need."""
    if not _NOTED:
        keys = set()
        loaded = _cache_load(NOTICES_FILE)
        if isinstance(loaded, list):
            keys.update(json.dumps(key) for key in loaded
                        if isinstance(key, list))
        _NOTED.append(keys)
    return _NOTED[0]


def box_said(notice):
    """Has this box been shown: noted ever, or this session for one never
    noted?"""
    key = json.dumps(notice.key)
    return key in (_noted() if notice.noted else _SAID_THIS_SESSION)


def _note(notice):
    """Note a box as shown, before it shows (B7'': a plugin reload with it
    up does not show it again): this session's set, and for a noted kind
    the note file, merged with what another process wrote since. A failed
    write says one console line and never raises (F9)."""
    key = json.dumps(notice.key)
    if not notice.noted:
        _SAID_THIS_SESSION.add(key)
        return
    keys = _noted()
    keys.add(key)
    try:
        on_disk = _cache_load(NOTICES_FILE)
        if isinstance(on_disk, list):
            keys.update(json.dumps(each) for each in on_disk
                        if isinstance(each, list))
        _cache_write(NOTICES_FILE, [json.loads(each) for each in
                                    sorted(keys)], unique=True)
    except Exception as e:
        said = clipboard.error_text(e)
        if said not in _NOTE_SAID:
            _NOTE_SAID.add(said)
            print("PdfPane: %s could not be written (%s) -- a box PdfPane "
                  "showed may show once more after a restart"
                  % (_cache_file(NOTICES_FILE), said))


def want_box(viewer):
    """R-BOX's hook, at every landing (Viewer._loaded, F5): a tab whose
    notice has not been shown waits for its moment, one tick later."""
    notice = take_notice(viewer)
    if notice is None or box_said(notice):
        return
    if viewer not in _BOX_PENDING:
        _BOX_PENDING.append(viewer)
    sublime.set_timeout(consider_boxes, 0)


def retry_boxes():
    """A retry while a box is pending (R-BOX): an activation, a modal's
    release (F10) and the tick (F11) post one look, on the UI thread."""
    if _BOX_PENDING:
        sublime.set_timeout(consider_boxes, 0)


def consider_boxes():
    """Show a pending box if its moment has come (R-BOX's conditions), on
    the UI thread: the tab still open on the tool it opened with (a
    location that answered with another since -- his palette pick, a
    settings edit -- drops it, F8), its box not shown meanwhile (another
    tab of the location and tool covers it), no PdfPane modal out, a view
    of its buffer the active sheet of the active window (a clone counts,
    F11), and Sublime the foreground application (F7). One box at a time;
    the rest wait for their own tab's moment."""
    if not _BOX_PENDING or ASKS.modal_out() or _in_a_modal():
        return
    for viewer in list(_BOX_PENDING):
        notice = viewer.tool_notice
        if (notice is None or getattr(viewer, "_closed", False)
                or VIEWERS.get(viewer.view.id()) is not viewer
                or not viewer.view.is_valid() or box_said(notice)
                or not _same_tool(backend_for(viewer.path),
                                  viewer.backend)):
            _BOX_PENDING.remove(viewer)
            continue
        front = front_view(sublime.active_window())
        if front is None or front.buffer_id() != viewer.view.buffer_id():
            continue
        if not sublime_in_front():
            return
        _BOX_PENDING.remove(viewer)
        _note(notice)
        pdfpane_modal(viewer.view.buffer_id(), sublime.message_dialog,
                      notice.box(os.path.basename(viewer.path)))
        return


#: (ctypes, user32) for the foreground test, loaded once (clipboard's rule:
#: private WinDLLs, never ctypes.windll); the seam a row stands in for.
_USER32 = []
#: Sublime's process id: the plugin host's parent (OPEN-B2r), read once.
_SUBLIME_PID = []
_FOREGROUND_SAID = []


def _load_user32():
    import ctypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    user32.GetWindowThreadProcessId.restype = ctypes.c_uint32
    return ctypes, user32


def sublime_in_front():
    """Is Sublime the foreground application (R-BOX F7)? The foreground
    window's process, through GetWindowThreadProcessId's out-parameter (its
    return value is a thread id), against the plugin host's parent. When
    it cannot be read, True: a box in front of another program is the
    declared X-BOX-BEHIND, a box never shown would leave his note unsaid."""
    try:
        if not _USER32:
            _USER32.append(_load_user32())
        ctypes, user32 = _USER32[0]
        if not _SUBLIME_PID:
            _SUBLIME_PID.append(os.getppid())
        pid = ctypes.c_uint32()
        user32.GetWindowThreadProcessId(user32.GetForegroundWindow(),
                                        ctypes.byref(pid))
        return pid.value == _SUBLIME_PID[0]
    except Exception as e:
        if not _FOREGROUND_SAID:
            _FOREGROUND_SAID.append(e)
            print("PdfPane: which program is in front could not be read "
                  "(%s) -- a box may show behind it" % clipboard.error_text(e))
        return True


def hold_focus_lost(about_buffer):
    """Call 21, just before our modal's dialog: save_on_focus_lost false on
    every view of its buffer and on the window's active view, the one the
    box deactivates, so Default's handlers for our box's deactivations save
    nothing. Each view's own state is kept first (declined.SOFL_HELD), once:
    a view already held keeps what it kept. Only while the modal's buffer
    is declined (`changed`, where the rule asks): a modal on a claimed tab
    -- Discard, a link, the SyncTeX box -- writes nothing, as master (the
    lead's call, review3 F2). Never raises."""
    try:
        _tab, viewer = _buffer_tab(about_buffer)
        if viewer is None or viewer.disk[0] != declined.CHANGED:
            return
        views = _buffer_live_views(about_buffer)
        window = sublime.active_window()
        active = window.active_view() if window is not None else None
        if active is not None and not active.settings().get("is_widget") \
                and all(view.id() != active.id() for view in views):
            views.append(active)
    except Exception:
        traceback.print_exc()
        return
    for view in views:
        try:
            own = view.settings()
            if own.get(declined.SOFL_HELD) is None:
                value = own.get(declined.SOFL)
                own.erase(declined.SOFL)
                own.set(declined.SOFL_HELD,
                        declined.sofl_kept(value, own.get(declined.SOFL)))
            own.set(declined.SOFL, False)
            SOFL_VIEWS[view.id()] = view
        except Exception:
            traceback.print_exc()


def restore_focus_lost():
    """Call 21's restore, at a sync event: no modal of ours out, and every
    deactivation a held view had in it answered by our own
    on_deactivated_async -- by then each listener's handler for them has
    run, in either listener order."""
    if not SOFL_VIEWS or ASKS.modal_out() or _in_a_modal():
        return
    for view_id, view in list(SOFL_VIEWS.items()):
        if SOFL_DEACTIVATIONS.ours_left(view_id):
            continue
        _restore_held(view)


def _restore_held(view):
    SOFL_VIEWS.pop(view.id(), None)
    SOFL_DEACTIVATIONS.drop(view.id())
    try:
        declined.sofl_restore(view.settings())
    except Exception:
        traceback.print_exc()


def restore_held_at_load():
    """plugin_loaded: every view a generation before left held is put back
    from what it kept, so a crash or a reload cannot leave it off. A reload
    while that generation's box is still up (its pdfpane_modal frame on
    this stack, V9-4) puts nothing back under it: the views are this
    generation's to restore at the first sync event after that modal's
    return and the answer of the deactivation its box made (review3 F5)."""
    try:
        under_old_box = _in_a_modal()
        window = sublime.active_window()
        active = window.active_view() if window is not None else None
        for window in sublime.windows():
            for view in window.views(include_transient=True):
                if view.settings().get(declined.SOFL_HELD) is None:
                    continue
                if not under_old_box:
                    declined.sofl_restore(view.settings())
                    continue
                SOFL_VIEWS[view.id()] = view
                kept = view.settings().get(declined.SOFL_HELD)
                if isinstance(kept, list) and SOFL_TAKEN not in kept[2:]:
                    view.settings().set(declined.SOFL_HELD,
                                        list(kept[:2]) + [SOFL_TAKEN])
                if active is not None and view.id() == active.id():
                    # The old box deactivated it (M1), and that
                    # deactivation's async handlers have not run under the
                    # box: this generation answers it after the return.
                    SOFL_DEACTIVATIONS.push(view.id(), True)
    except Exception:
        traceback.print_exc()


#: plugin_unloaded came while a box of ours was up (E4): what it held is put
#: back at that box's return.
_UNLOADED = [False]
#: A held view's kept state carries this when a newer generation took it
#: over under an old box (restore_held_at_load): the old one leaves it be.
SOFL_TAKEN = "taken"


def restore_held_at_unload():
    """plugin_unloaded (review4 E4): PdfPane disabled, or reloaded, puts
    back every held view from what it kept, so none is left at false with
    no PdfPane to restore it. Under a box of ours still up (its
    pdfpane_modal frame on this stack) nothing is put back under it: at
    that modal's return, as at load (Call 21). Never raises."""
    try:
        if _in_a_modal():
            _UNLOADED[0] = True
            return
        _restore_every_held(False)
    except Exception:
        traceback.print_exc()


def _restore_after_unload():
    """A modal of an unloaded generation returns: every held view is put
    back, except those a newer generation's plugin_loaded took over under
    this box (marked so on the view, SOFL_TAKEN; never found through
    sys.modules), which it restores itself after the drain."""
    try:
        _UNLOADED[0] = False
        _restore_every_held(True)
    except Exception:
        traceback.print_exc()


def _restore_every_held(but_taken):
    """Every view of every window that keeps a held state, put back from
    it -- `but_taken`: except one a newer generation took over."""
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            kept = view.settings().get(declined.SOFL_HELD)
            if but_taken and isinstance(kept, list) \
                    and SOFL_TAKEN in kept[2:]:
                continue
            if declined.sofl_restore(view.settings()):
                SOFL_VIEWS.pop(view.id(), None)
                SOFL_DEACTIVATIONS.drop(view.id())


def _in_a_modal():
    """Is a pdfpane_modal frame, of this generation or one before, on this
    stack (the marker, by name)?"""
    frame = sys._getframe(1)
    try:
        return declined.in_our_modal(frame) is not None
    finally:
        del frame


def note_async_thread():
    """Called from PdfPane's own *_async handlers: the thread (b) reads."""
    _ASYNC[0] = threading.get_ident()


def deactivated(view):
    """on_deactivated: the view's deactivation goes into its FIFO, tagged
    ours when it came in one of our modals (the marker on this stack), and
    `focus` lets go of it -- to `widget` inside a panel or overlay command
    (Call 19). PdfPane's views only; no widget (V8-6). A deactivation while
    a save of the buffer is open makes that save's record focus-lost
    (Sublime's own focus-loss save, its pre ~4 ms before it: Call 18)."""
    restore_focus_lost()
    try:
        widget = bool(view.settings().get("is_widget"))
    except Exception:
        widget = False
    ASKS.deactivated(view.id(), widget)
    if view.id() in SOFL_VIEWS:
        try:
            frame = sys._getframe(1)
            try:
                in_modal = declined.in_our_modal(frame) is not None
            finally:
                del frame
            SOFL_DEACTIVATIONS.push(view.id(), in_modal)
        except Exception:
            traceback.print_exc()
    try:
        gap = SAVES.get(view.buffer_id())
        if gap is not None:
            gap.deactivated = True
    except Exception:
        traceback.print_exc()
    try:
        own = view.settings()
        if not own.get("pdf_pane_view") or own.get("is_widget"):
            return
        frame = sys._getframe(1)
        try:
            ours = declined.in_our_modal(frame) is not None
        finally:
            del frame
        # U after a loud saver's save we dropped: ours (Call 20).
        if U_OWED.pop(view.buffer_id(), None) is not None:
            ours = True
        DEACTIVATIONS.push(view.id(), ours)
    except Exception:
        traceback.print_exc()


def deactivated_async(view):
    """PdfPane's own on_deactivated_async: the view's oldest deactivation
    is answered (popped), and kept as the one popped last (1.5 b)."""
    note_async_thread()
    try:
        DEACTIVATIONS.pop(view.id())
        SOFL_DEACTIVATIONS.pop(view.id())
    except Exception:
        traceback.print_exc()


def activated(view):
    """on_activated: `focus` -- a real view, or `widget` for an overlay's
    or a panel's input (1.5) -- and a release event."""
    restore_focus_lost()
    try:
        widget = bool(view.settings().get("is_widget"))
    except Exception:
        widget = False
    ASKS.activated(view.id(), widget)
    try:
        if U_OWED.get(view.buffer_id()) == view.id():
            del U_OWED[view.buffer_id()]        # no U came (Call 20)
    except Exception:
        traceback.print_exc()
    release_asks()
    # A box waiting for its tab in front (R-BOX): posted, never inside
    # on_activated.
    retry_boxes()


def view_closed(view):
    """on_close: the view's FIFO goes (V8-6), and its `u_owed`; a view
    held by Call 21 is put back."""
    DEACTIVATIONS.drop(view.id())
    if view.id() in SOFL_VIEWS:
        _restore_held(view)
    try:
        if U_OWED.get(view.buffer_id()) == view.id():
            del U_OWED[view.buffer_id()]
    except Exception:
        traceback.print_exc()


def owe_u(view):
    """A save classed ours came from a loud saver and was refused: Sublime
    shows U for it, and U's deactivation is ours (Call 20)."""
    U_OWED[view.buffer_id()] = view.id()


def u_owed_at_post(buffer_id, owe_view_id, refused):
    """A save's last post (Call 20): a refused save whose pre was ours from
    a loud saver owes U (`owe_view_id`, that pre's view); a save that went
    through leaves none, whatever an earlier one owed (review3 F1). Never
    raises."""
    try:
        if not refused:
            U_OWED.pop(buffer_id, None)
        elif owe_view_id is not None:
            U_OWED[buffer_id] = owe_view_id
    except Exception:
        traceback.print_exc()


def close_hook(window, command):
    """A close command's hook opens its window's close scope (1.5). The
    ask's code only: the save net's refusal never reads it."""
    restore_focus_lost()
    if window is not None:
        ASKS.close_hook(window.id(), command)


def close_post(window, command):
    """Its post hook ends it, a release event (F3)."""
    restore_focus_lost()
    if window is not None and ASKS.close_post(window.id(), command):
        release_asks()


def window_closing(window):
    """on_pre_close_window ends a scope whose post hook never comes (F8)."""
    if window is not None:
        ASKS.window_closing(window.id())


def save_cause(view, ours_class):
    """Is this pre of `view` one our own ask caused (1.5)? True only for:

      (a) the pre is in one of our modals (the marker on its own stack),
          the save's buffer is that modal's `about_buffer`, and the view's
          save_on_focus_lost is on -- Sublime's focus-loss save as our box
          takes or gives back the focus (V9-1: another buffer's save, or
          the setting off, is his);
      (b) the async thread is in a View.run_command('save') of a view of
          this buffer, below a listener's on_deactivated_async, and the
          deactivation it answers -- the one PdfPane popped last when its
          handler has already run in this dispatch, else the FIFO's head
          (V9-2) -- came in one of our modals.

    Everything else is his: Default's save of his own tab or app switch
    (Q11), a save of his while our box is up that (a) does not cover, and
    whatever a read here cannot tell. `ours_class` is PdfPane's listener.
    Never raises; no frame is kept."""
    try:
        frame = sys._getframe(1)
        try:
            marker = declined.in_our_modal(frame)
        finally:
            del frame
        if marker is not None:
            # The view's own setting, not our modal's hold (Call 21).
            return (marker[1] == view.buffer_id()
                    and declined.sofl_value(view.settings()) is True)
        found = _saver_frame(view)
        if found is None:
            return False
        saving, saver, _args = found
        after = declined.saver_after_ours(
            saver, getattr(sublime_plugin, "all_callbacks", {}).get(
                "on_deactivated_async"), ours_class,
            getattr(sublime_plugin, "ViewEventListener", None))
        return declined.answered_tag(DEACTIVATIONS, saving.id(),
                                     after) is True
    except Exception:
        traceback.print_exc()
        return False


def _saver_frame(view):
    """(the saving View, the listener, the save's args) when the async
    thread is in a View.run_command('save') of a view of `view`'s buffer
    below a listener's on_deactivated_async (1.5 b); else None."""
    ident = _ASYNC[0]
    if ident is None:
        return None
    frames = sys._current_frames()
    top = frames.get(ident)
    del frames
    try:
        found = declined.focus_lost_save(
            top, sublime.View, _listener_classes())
    finally:
        del top
    if found is None or found[0].buffer_id() != view.buffer_id():
        return None
    return found


def save_saver(view):
    """Which saver this pre of `view` came from (1.5, Calls 18, 20):
    "quiet" for a focus-lost saver whose run_command('save', args) has
    args['quiet'] true (Default's), "loud" for one without it, None for no
    saver frame. Never raises; no frame is kept."""
    try:
        found = _saver_frame(view)
        if found is None:
            return None
        args = found[2]
        return "quiet" if isinstance(args, dict) and args.get("quiet") \
            else "loud"
    except Exception:
        traceback.print_exc()
        return None


def _listener_classes():
    return tuple(cls for cls in (
        getattr(sublime_plugin, "EventListener", None),
        getattr(sublime_plugin, "ViewEventListener", None))
        if isinstance(cls, type))


def _buffer_live_views(buffer_id):
    """The views of `buffer_id` some window lists, none closed (V8-8)."""
    return [view for window in sublime.windows()
            for view in window.views(include_transient=True)
            if view.buffer_id() == buffer_id and view.id() not in CLOSED]


def _record_tab(record):
    """(the keyed view of the record's buffer, its Viewer), or (None,
    None) when the buffer has no live view, or none with a Viewer."""
    return _buffer_tab(record.buffer_id)


def _buffer_tab(buffer_id):
    """(the keyed view of `buffer_id`, its Viewer), or (None, None)."""
    views = _buffer_live_views(buffer_id)
    keyed = [view for view in views if view.settings().get("pdf_pane_path")]
    for view in keyed + views:
        viewer = viewer_of(view)
        if viewer is not None and not viewer._closed:
            return viewer.view, viewer
    return None, None


def _record_window(record):
    views = _buffer_live_views(record.buffer_id)
    window = views[0].window() if views else None
    return window.id() if window is not None else None


def _save_open(record):
    return record.buffer_id in SAVES


def _record_asleep(record):
    """Does the record's tab sleep (#6)? Then a release passes it by: it
    waits, where it stands, for the wake (AS-8; the review's V-3)."""
    return sleeping(_record_tab(record)[1])


def _mirror(buffer_id):
    """The buffer's pending record on its views, or none (V9-4)."""
    record = ASKS.pending.get(buffer_id)
    for view in _buffer_live_views(buffer_id):
        try:
            if record is None:
                view.settings().erase(ASK_PENDING)
            else:
                view.settings().set(ASK_PENDING,
                                    declined.record_items(record))
        except Exception:
            traceback.print_exc()


def post_refused(view, ours, save_as, lost=False):
    """A refused save's last on_post_save, its reason `changed` (1.3): one
    record, (view id, buffer id, claim_gen, kind, lost), handed to the
    callback directly -- no shared slot (V10) -- unless our own ask caused
    it (`ours`, 1.5), which drops it. `lost`: a focus-lost record, which
    waits while a widget has the focus (Call 18). Once per refused save:
    the post asks only at the buffer's last post (Call 1)."""
    if ours:
        return
    viewer = viewer_of(view)
    record = declined.Record(
        view.id(), view.buffer_id(),
        viewer.claim_gen if viewer is not None else -1,
        "save as" if save_as else "save", bool(lost))
    sublime.set_timeout(lambda r=record: ask_reload_after_save(r), 0)


def release_asks():
    """A release event (1.5): the oldest pending record whose guards hold,
    posted to its callback, which asks the guards again. None while one of
    our modals is out: two of ours never stack."""
    record = ASKS.release(_record_window, _save_open, _record_asleep)
    if record is None:
        return
    _mirror(record.buffer_id)
    sublime.set_timeout(lambda r=record: ask_reload_after_save(r), 0)


def take_pending_asks(views):
    """plugin_loaded, with a hand-over (a plugin reload): the records the
    generation before mirrored, pending here, released at this
    generation's first release event (V9-4). `views` is the hand-over's
    tabs, read only for whether one came. And `focus`, from the window in
    front, until the first activation says otherwise."""
    try:
        window = sublime.active_window()
        view = window.active_view() if window is not None else None
        if view is not None:
            ASKS.activated(view.id(),
                           bool(view.settings().get("is_widget")))
    except Exception:
        traceback.print_exc()
    if views is None:
        return
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            record = declined.record_of_items(
                view.settings().get(ASK_PENDING))
            if record is not None and record.buffer_id == view.buffer_id():
                ASKS.pending.setdefault(record.buffer_id, record)


def ask_reload_after_save(record):
    """The ask after a refused save (1.3), posted from its last post or a
    release, never from a pre or a command hook (pinned). Its guards come
    before its modal:

      * the buffer still has a live view, the tab or a clone (V8-8), with a
        Viewer;
      * `claim_gen` is still the record's (W7);
      * the tab is `changed`, or -- one stat, for a pre-write refusal that
        came before poll's tick -- the file is not the claim, and then
        decide runs first; shown only in `changed` after it (W6);
      * the buffer still has unwritten marks (V9-3);

    then 1.5: absorbed under a Reload ask of its buffer, pending while
    `focus` is None, a close scope is open in its window, one of our modals
    is out or a save of the buffer is open; shown otherwise, as
    ok_cancel_dialog(text, "Reload"), whose answer asks the guards again
    (V4)."""
    tab, viewer = _record_tab(record)
    if sleeping(viewer):
        return _keep_record(record)
    if viewer is None or record.claim_gen != viewer.claim_gen:
        return _drop_record(record)
    if viewer.disk[0] != declined.CHANGED:
        now = file_state(viewer.path)
        if now == viewer.claim:
            return _drop_record(record)
        viewer.decide(now, complete_on_disk(viewer.path), viewer.claim_gen)
        if viewer.disk[0] != declined.CHANGED \
                or record.claim_gen != viewer.claim_gen:
            return _drop_record(record)
    marks = unwritten(tab)
    if not marks and record.kind != "save as":
        # No ask about marks just discarded (V9-3); a Save As's text needs
        # none: its copy was not made either way.
        return _drop_record(record)
    placed = ASKS.place(record, _record_window(record), _save_open(record))
    _mirror(record.buffer_id)
    if placed == declined.PENDING:
        return release_asks()
    if placed != declined.SHOWN:
        return None
    text = declined.refused_text(viewer.path, bool(marks),
                                 record.kind == "save as")
    return pdfpane_modal(record.buffer_id, sublime.ok_cancel_dialog, text,
                         "Reload", reload_ask=True,
                         answer=lambda ok: _answered(record, ok))


def _keep_record(record):
    """AS-8 (#6): a record whose Viewer is asleep stays pending, for its
    tab's wake -- its claim_gen is not read yet. A release never takes one
    (_record_asleep); this keeps the one a save's post asks about."""
    ASKS.pending.setdefault(record.buffer_id, record)
    _mirror(record.buffer_id)


def _drop_record(record):
    """A record its guards drop: nothing is shown, and the next pending one
    may be."""
    if ASKS.pending.get(record.buffer_id) == record:
        ASKS.drop_buffer(record.buffer_id)
    _mirror(record.buffer_id)
    release_asks()


def _answered(record, ok):
    """The ask's answer, before Reload runs (V4): the dialog is ownerless,
    the window stays enabled and the async thread is frozen while it is
    up, so the same guards again, and completeness: a tab closed, a state
    `claimed` (a put-back, a palette Reload) or `reloading`, or a claim_gen
    that moved does nothing; otherwise the file is read (complete_on_disk,
    EOF 1.2):

      * None (cannot be read now): unreadable_line, no reload, no decide;
      * False (does not end with %%EOF): decide(now, False) -- CHANGED
        becomes WRITING, and that state's reply is said, unless the file
        is exactly the claim again (the put-back: CLAIMED, no line); no
        reload, and from then on the poll's tiers;
      * True: reload()."""
    if not ok:
        return
    tab, viewer = _record_tab(record)
    if sleeping(viewer):
        return _keep_record(record)
    if viewer is None or record.claim_gen != viewer.claim_gen \
            or viewer.disk[0] != declined.CHANGED:
        return
    ends = complete_on_disk(viewer.path)
    if ends is None:
        viewer.tab_place._set_sync_status(
            declined.unreadable_line(viewer.path))
        return
    if not ends:
        viewer.decide(file_state(viewer.path), False, viewer.claim_gen)
        if viewer.disk[0] != declined.CLAIMED:
            viewer.tab_place._set_sync_status(
                viewer.state_reply(viewer.disk[0]))
        return
    viewer.reload()


# ------------------------------------------- a buffer whose keyed view went
# Design 14.23.17.19 I (15g): Close Selected Tabs closes a PdfPane tab with
# NO on_pre_close and NO on_close (CLOSE-SELECTED pilot on 437ae58), so no
# hand-over runs, and a Split View clone is left unkeyed over the page
# lines, its save writing them over the PDF. The closed view answers
# is_valid() False within 100 ms and its settings read empty by +215 ms
# (the pilot's samples, the attack's F1). I1: every save of such a buffer is
# recognised at its pre, and the saving view adopted on the spot; I2: the
# survivor is adopted at its first event, or the orphan's next poll.

def live(view):
    """Is `view` open: listed in some window's views, its transient preview
    included (C-57). Asked by the view's id alone, so a closed view's
    unreadable buffer and settings are never touched; never is_valid(),
    which 4213 answers True for a view closed by ctrl+w (R17)."""
    vid = view.id()
    for window in sublime.windows():
        for other in window.views(include_transient=True):
            if other.id() == vid:
                return True
    return False


def live_views(key):
    """Every view open in a window whose buffer is `key` (_buffer_key):
    found from the windows, so a Viewer whose own view is closed can find
    its buffer's survivors without asking that view anything."""
    return [other for window in sublime.windows()
            for other in window.views(include_transient=True)
            if _buffer_key(other) == key]


def tab_of(view):
    """The tab of `view`'s buffer: `view` itself when it carries the key,
    else the live keyed view of its buffer (a clone's tab), else `view`."""
    if view.settings().get("pdf_pane_path"):
        return view
    return live_keyed(view) or view


def live_keyed(view):
    """A live view of `view`'s buffer carrying `pdf_pane_path`, or None."""
    for other in live_views(_buffer_key(view)):
        if other.settings().get("pdf_pane_path"):
            return other
    return None


def orphan_of(view):
    """The Viewer of `view`'s buffer whose own view is not live -- its tab
    closed without a hook, its marks, path and password held -- or None.
    It lives until its next poll hands it over (Viewer._hand_on)."""
    key = _buffer_key(view)
    for viewer in list(VIEWERS.values()):
        if viewer._shared_key == key and viewer.view.id() != view.id() \
                and not live(viewer.view):
            return viewer
    return None


def ours_by_content(view):
    """I1's third route, which needs no PdfPane state (a plugin reload empties
    VIEWERS; a kept tab has no Viewer): the view is read-only (C-58); its
    buffer holds the page lines -- all whitespace apart from at most one
    line, the find's host line -- or the PDF's own bytes, a first line
    beginning %PDF (a re-read nothing took out: F5); and its name is a
    PDF's (savenet.is_pdf_file: the extension, or a header). Each test only
    if the one before held: a user's text buffer is not read-only."""
    if not view.is_read_only():
        return False
    first = view.find(r"\S", 0)
    if first is not None and first.begin() >= 0:
        second = view.find(r"\S", view.line(first.begin()).end())
        if second is not None and second.begin() >= 0 \
                and not _pdf_bytes_in(view):
            return False
    return savenet.is_pdf_file(view.file_name())


def _pdf_bytes_in(view):
    """Does the buffer begin as a PDF's bytes do: its first line, past a
    byte order mark and blanks, beginning %PDF."""
    head = view.substr(sublime.Region(0, min(view.size(), savenet.PDF_HEAD)))
    first = head.split("\n", 1)[0].lstrip("\ufeff \t\r\x00")
    return first.upper().startswith("%PDF")


def adopt_survivor(view):
    """I2 at an event of `view` -- its on_activated, its first text command:
    an unkeyed view of a buffer an orphan Viewer holds, or of page lines
    over a PDF, with no live keyed view, is adopted (adopt re-tests the
    last). The cheap tests first, since this runs for every command: a view
    of an ordinary buffer pays a scan of VIEWERS and is_read_only(). A view
    being read is not one yet: at its open or in a reopen it reads loading,
    dirty, read-only and empty (NO-HEX (f)), which ours_by_content would
    pass, and the activation comes before its on_load (P2). A real survivor
    is adopted at its next event, or by the orphan's poll. True if adopted;
    a raise is printed, and the event goes on."""
    try:
        if view is None or stuck(view):
            return False                # S-4: a stuck tab is left alone
        if view.settings().get("pdf_pane_path"):
            return False
        if view.is_loading():
            return False
        if orphan_of(view) is None and not ours_by_content(view):
            return False
        return adopt(view) is not None
    except Exception:
        traceback.print_exc()
        return False


def pdfpane_buffer(view):
    """I1: is `view`'s buffer PdfPane's, and by which route -- "keyed" (a
    live keyed view of it: the saving view itself if it is keyed, since a
    view that gets its own on_pre_save is open), "orphan" (a Viewer of it
    whose view is not live) or "content" (ours_by_content); None for any
    other buffer."""
    if view.settings().get("pdf_pane_path") or live_keyed(view) is not None:
        return "keyed"
    if orphan_of(view) is not None:
        return "orphan"
    if ours_by_content(view):
        return "content"
    return None


def adoptable(view, closing=()):
    """May a load of `view` empty it (design 2.1, N5)? It is no PdfPane
    buffer's by the save guard's own test, nothing else shows the buffer, and
    nothing in it is unsaved. Never blank a shared or dirty buffer, nor a
    scratch one: it never reads dirty, whatever another plugin typed in it.
    `closing`: ids of views just closed, which the buffer may still list in this
    tick (R17; rig k5-f)."""
    others = [other for other in buffer_views(view)
              if other.id() != view.id() and other.id() not in closing]
    return (pdfpane_buffer(view) is None and not others
            and not view.is_dirty() and not view.is_scratch())


def plain_view(window, name, closing=()):
    """The clean Sublime view of the PDF `name` in `window` that the entry may
    take over (design 2.4), or None, and then the entry opens as today. Not a
    transient preview: window.views() does not offer one up. Not discovered yet
    is not "no renderer" (RT2-1): the first use of a session adopts too.
    `closing`: what drop_preview_clones has just closed."""
    for view in window.views():
        shown = view.file_name()
        if view.id() not in closing and shown \
                and shown.lower().endswith(".pdf") \
                and savenet.names_the_pdf(shown, name) != "not" \
                and not view.settings().get("pdf_pane_path") \
                and for_view(view) is None and adoptable(view, closing) \
                and not view.is_loading() and os.path.isfile(name) \
                and not no_renderer_for(name) \
                and find_view(window, name) is None:
            return view
    return None


def preview_clone(view):
    """Is `view` Sublime's own preview of a buffer another view keeps: unkeyed,
    semi-transient, while a view that is not semi-transient stays (NO-RCLICK
    (f)), gone at the next click? A Split View clone is a tab, and is not; with
    both semi-transient nothing is discounted."""
    sheet = view.sheet()
    if sheet is None or not sheet.is_semi_transient() \
            or view.settings().get("pdf_pane_path"):
        return False
    for other in buffer_views(view):
        kept = other.sheet()
        if other.id() != view.id() and kept is not None \
                and not kept.is_semi_transient():
            return True
    return False


def alone_on_buffer(view):
    """Does nothing show `view`'s buffer but it, Sublime's own previews apart?"""
    return all(other.id() == view.id() or preview_clone(other)
               for other in buffer_views(view))


def viewing_here(window, name):
    """The views in `window` of the file `name`, which PdfPane has not keyed."""
    found = []
    for view in window.views():
        shown = view.file_name()
        if shown and savenet.names_the_pdf(shown, name) != "not" \
                and not view.settings().get("pdf_pane_path"):
            found.append(view)
    return found


def drop_preview_clones(window, name):
    """A right click with the PDF in another group makes a clone first (NO-RCLICK
    (f)): closed here, so it does not count as another view. A clean buffer only:
    closing one view of a dirty one asks (NO-TWIN (b)). The ids it closed: the
    buffer may still list them in this tick, so plain_view is told."""
    closed = []
    for view in window.views():
        shown = view.file_name()
        if shown and savenet.names_the_pdf(shown, name) != "not" \
                and preview_clone(view) and not view.is_dirty():
            closed.append(view.id())
            view.close()
    return closed




def adopt(view, orphan=None, attach_now=True):
    """I2: `view`, of a PdfPane buffer with no live keyed view, takes the
    document over. Re-tested here, on the UI thread, when it runs: a view
    keyed already, or a buffer with a live keyed view, is not adopted (F9),
    so no two views take one orphan's marks. Keyed by hand_over's core
    (_give_keys) from the orphan Viewer -- its marks, path and password --
    else from a closed keyed view of the buffer whose settings can still be
    read (a kept tab, which has no Viewer: F4), else from the PDF at its own
    name with no marks. Then seen, so judge_restored keeps its list; the
    orphan closed, which ends its workers; and its own Viewer and its line
    (finish_hand_over), unless `attach_now` is False: a save's pre adopts
    and that save's post attaches (C-60). (the password,) if adopted, else
    None."""
    if stuck(view):
        return None                     # S-4: a stuck tab is left alone
    if sublime.retired:
        return made_late(view.file_name())
    if view.settings().get("pdf_pane_path") or live_keyed(view) is not None:
        return None
    orphan = orphan or orphan_of(view)
    place = None
    if orphan is not None:
        path, password = orphan.path, orphan.held_password()
        # The survivor's own place, before the orphan closes (W4): it keeps
        # its Back.
        place = orphan.taken_place(view)
        _give_keys(view, path, orphan.view.settings(), orphan)
    else:
        password = None
        closed = [other for other in buffer_views(view)
                  if other.id() != view.id()
                  and other.settings().get("pdf_pane_path")]
        if closed:
            path = closed[0].settings().get("pdf_pane_path")
            _give_keys(view, path, closed[0].settings(), None)
        else:
            path = view.file_name()
            _give_keys(view, path, None, None)
    seen(view)
    y_everywhere(view)
    if orphan is not None:
        orphan.close()
    print("PdfPane: %s is open in this tab now" % os.path.basename(path))
    if attach_now:
        finish_hand_over(view, password, place)
    return (password, place)


def made_late(path):
    """G-1'': a maker of a stopped generation makes nothing, and says so
    -- the belt under host.py, which stops its callbacks: only a direct call
    still gets this far. None, as a maker that made nothing."""
    sublime.say_late(os.path.basename(path or "") or None)
    return None


def shutdown():
    """Stop this generation: clear every phantom and stop every worker.
    Called at plugin_unloaded, which is also what runs immediately before an
    upgrade replaces us, and at a start that raised (round-2 F4).

    First the find prompts let go of the window's input view: their own
    Escape never runs once this generation is retired, and a mark left on
    that one view would eat the next panel's Enter (round-2 F1). Then the
    generation is retired (host.retired, G-1''): from here no timer, worker
    delivery or panel answer of it runs its code -- so the lines whose
    clears are its timers and answers go here too: the forward lines, then,
    once the Viewers are closed, the sync lines (sync_erase_all)."""
    findui = getattr(_package, "findui", None)
    if findui is not None:
        findui.release_all()
    sublime.retired = True
    # The forward lines still standing on .tex views: their clears never
    # run once retired.
    try:
        forward_erase_all()
    except Exception:
        traceback.print_exc()
    for viewer in list(VIEWERS.values()):
        try:
            viewer.close()
        except Exception as e:
            print("PdfPane: shutdown:", e)
    VIEWERS.clear()
    # The sync lines still standing: as the forward lines, their clears
    # never run once retired.
    try:
        sync_erase_all()
    except Exception:
        traceback.print_exc()
    save_places()


def sync_erase_all():
    """At the generation's stop (shutdown): the sync line goes from every
    view of every window, whichever Viewer said it, or none (a line a
    closed Viewer wrote late onto a view no Viewer holds: the f1-handover
    review's F3; savenet row 1596). What would take it down -- its expiry,
    its read's answer, the save, ctrl+z or Discard that takes its op off
    the list -- is this generation's and never runs once retired, and the
    next generation's Viewers hold none of its stamps (the hand-over
    review's F5). A line still true goes too: "ctrl+s to do it" for an op that
    crosses the reload, which the new Viewer does not say again (PLAN, "A
    sync line goes with the generation that said it"). Copy ▸ Image's held
    line stays: its job runs on, and its late call takes it down
    (_copy_ui)."""
    _erase_sync_lines(view for window in sublime.windows()
                      for view in window.views(include_transient=True))


def _erase_sync_lines(views):
    """The sync line off each of `views`, but Copy ▸ Image's held line
    (sync_erase_all, kept_lines_gone)."""
    for view in views:
        try:
            if view.get_status("pdfpane_sync") != COPYING_LINE:
                view.erase_status("pdfpane_sync")
        except Exception:
            traceback.print_exc()


# ------------------------------------------------------ the reload's hand-over

#: The carry's plain types (SUB+ C-11'): nothing of a generation's own
#: classes may cross into the next one, which has its own. By EXACT type: a
#: subclass of one of these -- pdftext.Flags is a namedtuple, a tuple of this
#: generation's class -- is not plain (an isinstance test lets it through).
_PLAIN = (type(None), bool, int, float, str, bytes)


def _require_plain(value, where):
    """`value`, if it is plain data all the way down; else TypeError."""
    kind = type(value)
    if kind in _PLAIN:
        return value
    if kind in (list, tuple):
        for item in value:
            _require_plain(item, where)
        return value
    if kind is dict:
        for key, item in value.items():
            _require_plain(key, where)
            _require_plain(item, where)
        return value
    raise TypeError("PdfPane: %s carries a %s" % (where, kind.__name__))


#: The hand-over's form (C-8): its key set, a tab's carry's and a mark's
#: plain fields are pinned against this number (tests/test_wiring.py), so a
#: change of shape without a bump fails there. A load that finds another
#: number drops the hand-over with one line (boot.py): the password is asked
#: and the undo is lost, as at a restart.
HANDOFF_FORMAT = 6
#: renderer.py as this generation imported it, (mtime_ns, size): what read
#: the boxes a reload carries, and what discovered its backend (C-5', C-3').
RENDERER_STAMP = file_state(R.__file__)

#: What the generation before this one held, per view id (carry_in): taken
#: by whichever maker builds that view's Viewer, for the same document only
#: (attach; C-9', C-10), and dropped at the view's close (drop_carry).
_carried = {}

#: Per field, what reads it off a Viewer as plain data: each tab's carry
#: (C-1, C-5', C-7, C-13). One field that cannot be read is left out with a
#: line, and the others still cross (M2': one raise lost all of them).
_CARRY = (
    ("path", lambda v: v.path),
    ("undone", lambda v: [mark_to_item(m) for m in v.undone]),
    ("made", lambda v: [annot_to_item(a) for a in v.made]),
    ("unfit", lambda v: [list(i) for i in v.unfit if i is not None]),
    # What PdfPane never confirmed of its last save (undo-edit, U1-2, F4):
    # ctrl+z claims nothing about those marks after a reload either.
    ("unconfirmed", lambda v: [list(i) for i in v.unconfirmed
                               if i is not None]),
    # Each box with its transform last (PageBox's sixth argument, R-RECT).
    ("boxes", lambda v: [list(b.as_tuple()) + [list(b.ctm) if b.ctm else None]
                         for b in v.layout.boxes]
     if v.layout is not None else None),
    ("stamp", lambda v: v.geometry_stamp),
    # The claim, its counter and the state's name (the declined-reload
    # rule, v5 0.1, A4): a declined tab stays declined across a reload.
    ("claim", lambda v: list(v.claim) if v.claim is not None else None),
    ("claim_gen", lambda v: v.claim_gen),
    ("disk", lambda v: v.disk[0]),
    # The build's time (find-all 0.1, ID-1).
    ("built", lambda v: v.built_ns),
    ("password_needed", lambda v: v.password is not None),
    # The renderer that read the boxes: this one, unless its arm still
    # waits -- the boxes are a renderer's before it, which a carry stamped
    # current would hide from the next generation, and a second hand-over
    # before the re-read dropped the arm (triage 029 (c)). None is never a
    # stamp, so the next generation arms again.
    ("renderer", lambda v: None if v._renderer_stale else RENDERER_STAMP),
    # The load's warning (a repaired or no-%%EOF reading, EOF 1.4) crosses
    # a plugin reload: the carried start reads no geometry to say it again.
    ("warning", lambda v: v.warning),
    ("no_eof", lambda v: v._warning_no_eof),
    ("query", lambda v: v.search.query if v.search is not None
     else v.last_query),
    ("flags", lambda v: list(v.search.flags) if v.search is not None
     else list(v.last_flags) if v.last_flags else None),
)
#: Carried only across a vouched reload, never held while PdfPane is off
#: (his S-7 answer, 2026-10-18).
_CARRY_VOUCHED = (
    ("password", lambda v: v.password),
)


def carry_out(vouched=False):
    """Every tab's carry, per view id: plain data only, field by field. The
    place goes on the view itself (pdf_pane_anchor), where the next
    Viewer's _loaded takes it (C-6). The password only when `vouched`. What
    this generation was handed and never used -- its maker never ran: no
    renderer yet, a missing file, a start that raised -- goes on to the
    next one unchanged, but for its password when not vouched."""
    out = {}
    for view_id, carry in _carried.items():
        carry = dict(carry)
        if not vouched:
            carry.pop("password", None)
        out[view_id] = carry
    for view_id, viewer in list(VIEWERS.items()):
        if sleeping(viewer):
            # #6 (4.4): an asleep Viewer read nothing -- the carry it holds
            # goes on unchanged, its password only when vouched.
            held = viewer.asleep[1]
            if held is not None:
                held = dict(held)
                if not vouched:
                    held.pop("password", None)
                out[view_id] = held
            continue
        carry = out[view_id] = {}
        for field, read in _CARRY + (_CARRY_VOUCHED if vouched else ()):
            try:
                carry[field] = _require_plain(read(viewer), field)
            except Exception as e:
                print("PdfPane: the reload could not carry %s of %s (%s)"
                      % (field, viewer.path, e))
        try:
            if viewer.layout is not None and viewer.view.is_valid():
                viewer.view.settings().set("pdf_pane_anchor", _require_plain(
                    viewer.tab_place.point_left(), "the place"))
        except Exception as e:
            print("PdfPane: the reload could not keep the place of %s (%s)"
                  % (viewer.path, e))
    return out


def carry_in(views):
    """carry_out's tabs, for this generation's makers."""
    _carried.clear()
    _carried.update(views or {})


def drop_passwords():
    """L-7''' (3), review F9: a start that failed shows its tabs as off,
    so the carry it was handed holds no password any more."""
    for carry in _carried.values():
        carry.pop("password", None)


def drop_carry(view):
    """A view closed: its carry, if it was never taken, goes (C-10)."""
    _carried.pop(view.id(), None)


def _open_view_ids():
    return {view.id() for window in sublime.windows()
            for view in window.views(include_transient=True)}


def carry_kept():
    """C-2': the kept-tab state, for the views still open: _tried and
    _locked as sorted lists, _failed_at as a dict (sets are not plain)."""
    open_now = _open_view_ids()
    return {"tried": sorted(_tried & open_now),
            "viewed": sorted(set(VIEWERS) & open_now),
            "locked": sorted(_locked & open_now),
            "failed_at": {view_id: list(state) if state is not None
                          else None for view_id, state in _failed_at.items()
                          if view_id in open_now}}


#: The views the generation before this one had tried, and those that had a
#: Viewer there, as a vouched reload carried them (C-9): a view tried and
#: never viewed is a kept tab, and rebuild_views does not retry it.
_tried_before = set()
_viewed_before = set()


def take_kept(carry):
    if not carry:
        return
    _tried_before.update(carry.get("tried", ()))
    _viewed_before.update(carry.get("viewed", ()))
    _tried.update(carry.get("tried", ()))
    _locked.update(carry.get("locked", ()))
    _failed_at.update({view_id: tuple(state) if state is not None else None
                       for view_id, state in carry.get("failed_at", {})
                       .items()})


def carry_reading():
    """C-14: the read-backs in flight, buffer id -> the identity of the
    file each began on. Only across a vouched reload: no retarget happens
    then, so the read still lands and the next Viewer's write_buffer ends
    it; after a detach, a record nothing ends would hold the marks."""
    return {buffer_id: list(ident) if ident is not None else None
            for buffer_id, ident in _reading.items()}


def take_reading(carry):
    _reading.update({buffer_id: tuple(ident) if ident is not None else None
                     for buffer_id, ident in (carry or {}).items()})


def carry_closed():
    """C-15: the views whose on_close came, across every unload: a close
    that a reload lands inside must never name a closed view the heir."""
    return sorted(CLOSED)


def take_closed(carry):
    CLOSED.update(carry or ())


def carry_backend():
    """C-3': the renderer each location's discovery found, for a vouched
    reload; the next generation keeps them only if its renderer.py is the
    one that found them (take_backend). A location that found none is not
    carried: the next generation looks again."""
    places = []
    for state in all_locations():
        if state.backend is None or state.run_key is None:
            continue
        share = None
        if state.share is not None:
            share = [R.backend_to_plain(state.share[0])
                     if state.share[0] is not None else None, state.share[1]]
        # "run_key" is the latest discovery's, as before, so the next
        # generation re-discovers on exactly today's triggers (F15); the
        # published run's own key, its trouble, its verdicts and its time
        # go beside it (R3-3, the tool map's "the carry").
        places.append({"key": state.key, "name": state.name,
                       "backend": R.backend_to_plain(state.backend),
                       "run_key": _plain_key(state.run_key),
                       "published_key": _plain_key(state.published_key),
                       "trouble": [list(entry) for entry in state.trouble],
                       "verdicts": [list(v) for v in state.verdicts],
                       "share": share,
                       "cross_distro": state.cross_distro,
                       "looked_at": state.looked_at})
    if not places:
        return None
    return {"locations": places, "renderer": RENDERER_STAMP}


def _plain_key(key):
    """A discovery key as the carry's plain lists, or None: the preference,
    then each part's pairs (or None)."""
    if key is None:
        return None
    return [key[0]] + [None if part is None else [list(pair) for pair in part]
                       for part in key[1:]]


def _key_of(plain):
    """The discovery key a carry's plain lists name, or None."""
    if plain is None:
        return None
    return (plain[0],) + tuple(
        None if part is None else tuple(tuple(pair) for pair in part)
        for part in plain[1:])


def take_backend(carry):
    """Publish each carried location's backend as discovery would, made of
    this generation's renderer classes; no discovery, no usable() (it was
    found usable). Not when renderer.py changed since: then discovery
    runs."""
    if not carry or RENDERER_STAMP is None \
            or carry.get("renderer") != RENDERER_STAMP:
        return
    for place in carry.get("locations") or ():
        try:
            found = R.backend_from_plain(place["backend"])
            key = _key_of(place["run_key"])
            published = _key_of(place.get("published_key"))
            trouble = [tuple(entry) for entry in place.get("trouble") or ()]
            share = place.get("share")
            if share is not None:
                share = (R.backend_from_plain(share[0])
                         if share[0] is not None else None, share[1])
            resolution = R.Resolution(
                found, None, trouble,
                [tuple(v) for v in place.get("verdicts") or ()], share,
                place.get("cross_distro"))
        except Exception as e:
            print("PdfPane: the reload's renderer was dropped (%s)" % e)
            continue
        state = location_named(place["key"], place.get("name"))
        with _discovery_lock:
            state.started = True
            state.run_key = key
            state.cross_distro = place.get("cross_distro")
        # As discovery would publish it, with no stale check: a carry inside
        # a discovery's window is published as before (F15, C21).
        _publish_for(state, found, None, trouble, published,
                     place.get("looked_at"), resolution=resolution)

