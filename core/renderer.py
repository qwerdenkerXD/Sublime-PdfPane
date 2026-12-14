"""Rasterising backends for PdfPane.

Two backends, one interface: MuPDF (`mutool`) and Poppler (`pdftoppm` /
`pdfinfo` / `pdftotext`). Both are driven over stdout only -- no temp
directory, no output-path translation, no stale PNGs on disk.

Nothing here imports `sublime`. The module is pure Python plus subprocess so
that it can be exercised headlessly.

Measured on the reference machine (WSL2, mutool 1.23.10, poppler 24.02.0,
338-page pstricks-doc.pdf on the WSL filesystem, fit-width 800 px, pages
50-70 so the cheap title and contents pages do not flatter anyone):

                        geometry, 338p    1 page    20 pages    marginal
    MuPDF                     20 ms        40 ms      556 ms      27 ms
    Poppler                   32 ms       167 ms     3000 ms     149 ms
    Poppler / MuPDF           1.6x         4.2x        5.4x       5.5x

POPPLER IS ~5.4x SLOWER PER PAGE. The viewer must scale its prefetch window
and batch cap by Backend.speed_factor instead of tuning on MuPDF alone --
the same 20-page prefetch that costs half a second on MuPDF costs three
seconds here.

Geometry is one call for the whole document either way, so it is effectively
free -- unless the PDF lives on /mnt/c, where the 9p mount alone pushes both
backends past 350 ms and every render gains ~200 ms. That, plus the ~130 ms
`wsl.exe -e` adds to each spawn, is why every call in this file is batched.
"""

import atexit
import base64
import bisect
import collections
import hashlib
import json
import math
import ntpath
import os
import platform
import posixpath
import re
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

try:
    from . import layout            # inside the package
    from . import pdftext
    from . import pictures
    from . import printout
    from . import savenet
except ImportError:
    import layout                   # the headless suite imports us bare
    import pdftext
    import pictures
    import printout
    import savenet

CREATE_NO_WINDOW = 0x08000000


class RendererError(Exception):
    """Anything that stops us producing pixels."""


class Said(RendererError):
    """A failure in PdfPane's own words, written for the status bar -- the
    cause and the remedy -- not a tool's text (batch 3 review S-2):
    declined.reason passes it whole, whatever its length (one line), and a
    kept tab's line carries it. `said` marks it, and survives str() through
    declined.said_text. `brief`, when set, is the bar's form of a sentence
    too long for it (his "shorter line" 2026-11-24; the repaired file's):
    the bar shows it, the console the whole sentence (str); it survives
    said_text too."""
    said = True
    brief = None


class PasswordRequired(RendererError):
    """The document is encrypted and we have no password."""


class PictureChanged(RendererError):
    """Copy > Image's record no longer names a picture of the document
    (design v3 3.1, B1, V10): the copy's run found no image z on the page,
    one of another size, one placed elsewhere, or one clipped away. The job
    says the document changed; nothing is copied."""


class WrongPassword(PasswordRequired):
    """A password was supplied and the document refused it.

    A subclass so that anything already catching PasswordRequired keeps
    working, because neither tool can tell the two apart for us: `mutool
    draw` prints `cannot authenticate password` and pdfinfo `Incorrect
    password` whether or not -p/-upw was given (measured against an aes-128
    fixture built with `mutool clean -E aes-128 -U secret -O owner`). The
    only side that knows is ours -- we passed one and it still refused.
    """


class ChangedOnDisk(RendererError):
    """The PDF is not the file the tab read (the declined-reload rule,
    design 2): a save's check found it changed just before writing, or
    inside W1's hold, or around a Save As's copy. Nothing was written; the
    save net refuses with reason "changed"."""


class ViewOnly(RendererError):
    """A write of marks asked of a backend that cannot write them (Poppler
    draws pages only; R-POPSAVE, attack6 SA6-4). Nothing was written.
    `save_cause` is the save net's "tool", read by attribute
    (pdfpane._failed_cause), never by `isinstance`, which a module reload
    breaks."""
    save_cause = "tool"


class ToolGone(RendererError):
    """The tab's own tool is no longer there (R-TOOLSAVE (b)): `mutool_path`
    pinned to a versioned folder an upgrade removed, or a PATH mutool
    uninstalled, mid-session. Raised at a save's pre, before any write is
    attempted (Viewer._check_tool). `tool` is the ToolSpec that is gone;
    `save_cause` the save net's "tool gone", read by attribute."""
    save_cause = "tool gone"

    def __init__(self, message, tool=None):
        RendererError.__init__(self, message)
        self.tool = tool


class NoRoom(RendererError):
    """W1's working copy found no room in WSL's temp folder (X-W1-TMPFULL):
    mutool's save of the copy failed with ENOSPC (exit 73). Nothing was
    written to the file. `save_cause` is the save net's "noroom wsl", read
    by attribute (pdfpane._failed_cause), never by `isinstance`, which a
    module reload breaks."""
    save_cause = "noroom wsl"


class NoRoomTemp(RendererError):
    """A Save As copy's whole write (WS-9) found no room: mutool's save to
    `full` said "No space left on device" after its WHOLE line. Nothing
    was written at the target. `save_cause` is the save net's "noroom",
    read by attribute; in WSL's scratch it sends the copy to the slow
    write instead (WS-4)."""
    save_cause = "noroom"


class ScratchUnavailable(RendererError):
    """WSL's temp folder could not take a Save As's whole write (WS-4, his
    "Do the slow write", F10): no folder could be made there, or the copy
    into it failed. Nothing of the Save As is left there."""


class TimedOut(RendererError):
    """A save's run ran out of time without SAVED (R2-1 R-E): in place,
    its grace included, or W1's. `nothing_written`: W1's, whose tail only
    Python appends, after every check -- by construction nothing was
    written. Of an in-place run, only flush_pending can say more: it
    judges the file against its own pre-run state."""

    def __init__(self, message, nothing_written=False):
        RendererError.__init__(self, message)
        self.nothing_written = nothing_written


class DamagedDocument(RendererError):
    """The document's structure cannot be trusted.

    `boxes` carries whatever geometry a repairing backend managed to produce
    and `recoverable` says whether it looked self-consistent, so a caller can
    offer "open anyway" instead of only a dead end. mutool silently repairs a
    truncated file and reports a plausible page count, so the failure has to
    be raised loudly here or it never surfaces at all.

    `repaired`: mutool had to repair the file to read it (EOF 1.4) -- every
    incremental save onto it is then refused (RepairedFile). `no_eof`: not
    repaired, but the file does not end with %%EOF (ends_with_eof): the
    warning a later save that leaves %%EOF at its end clears.
    """

    def __init__(self, message, boxes=None, recoverable=False,
                 no_eof=False, repaired=False):
        RendererError.__init__(self, message)
        self.boxes = boxes
        self.recoverable = recoverable
        self.no_eof = no_eof
        self.repaired = repaired


class RepairedFile(Said):
    """mutool refused an incremental save because it had to repair the
    file to read it (EOF 3.1): its stderr says "Can't do incremental writes
    on a repaired file", and nothing was written. `save_cause` is read by
    attribute (pdfpane._failed_cause), and the bar's line is the short F15
    one -- mutool's sentence is this error's text, on the console."""
    save_cause = "repaired"


class ToolSpec:
    """One discovered executable and how to invoke it."""

    def __init__(self, name, argv, mode, version, setting=None):
        self.name = name
        self.argv = argv          # e.g. ['wsl.exe', '-d', 'Debian', '-e',
        #                           'mutool']
        self.mode = mode          # 'native' | 'wsl'
        self.version = version
        # The path setting it was found by ("mutool_path", "wsl_mutool_paths'
        # Debian entry"), or None for a search: where the tab's tool came
        # from, which a gone tool's line words its remedy by (R-TOOLSAVE, the
        # review's F-A1).
        self.setting = setting

    @property
    def distro(self):
        """The WSL distribution the tool runs in, read from its argv's `-d`
        -- the only record of it (the tool map's R-VALUE), so no carry can
        drop it -- or None: a native tool, or a WSL argv without `-d` (a
        harness's stand-in)."""
        return argv_distro(self.argv) if self.mode == "wsl" else None

    def __repr__(self):
        return "ToolSpec(%r, %r, %r, %r)" % (
            self.name, self.argv, self.mode, self.version)


def wsl_argv(distro, *rest):
    """`wsl.exe -d <distro> -e <rest...>`: every WSL argv names its
    distribution (the tool map, R-VALUE), so nothing runs in whichever
    distribution WSL's default happens to be."""
    return ["wsl.exe", "-d", distro, "-e"] + list(rest)


def argv_distro(argv):
    """The distribution a wsl_argv names, or None."""
    argv = list(argv or ())
    if len(argv) > 3 and argv[1] == "-d" and argv[3] == "-e":
        return argv[2]
    return None


class PageLink:
    """One clickable rectangle on a page.

    The box is in the same coordinate space as the structured text -- PDF
    points with /Rotate applied, y down from the top -- which was checked
    against the fixtures rather than assumed: on page 1 of the DVI manual
    every link box lands exactly on the words it marks ("PostScript",
    "MetaPost", "annotations"). So the one scale factor that places a search
    highlight places a hotspot too.

    `page` is the 0-based page the link is *on*. `target` is the 0-based page
    it goes to, or None for an external URI.

    `spot` is where on the target page it goes (precise jumps, design rev
    2.1 §6.3): (x, y) in the page's rendered space -- the box's own space --
    either part None where the destination names none, or None. `internal`:
    the link names a place in THIS document (the read's one isInternal rule,
    _DEST_JS), so a None target is a cross-reference that does not resolve,
    not an address elsewhere. Stand-ins pass it explicitly.
    """

    __slots__ = ("page", "box", "target", "uri", "spot", "internal")

    def __init__(self, page, box, target, uri, spot=None, internal=False):
        self.page = page
        self.box = box              # (x0, y0, x1, y1)
        self.target = target        # 0-based page, or None
        self.uri = uri
        self.spot = spot            # (x, y) on the target page, or None
        self.internal = bool(internal)

    def is_external(self):
        return self.target is None

    def __repr__(self):
        return "PageLink(p%d, %r, target=%r, uri=%r)" % (
            self.page, self.box, self.target, self.uri)


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# The annotation flags PdfPane honours (ISO 32000-1 Table 165): ReadOnly
# (64) refuses every change, Locked (128) a removal (and an edit keeps the
# author), LockedContents (512) an edit of the text.
READ_ONLY, LOCKED, LOCKED_CONTENTS = 64, 128, 512
LOCKS = READ_ONLY | LOCKED | LOCKED_CONTENTS


class PageAnnotation:
    """One annotation already in a document.

    `rects` is a LIST, because a text-markup annotation has one rectangle
    per line of text it covers: a highlight running over three lines is
    three rects, not one box with the margins swallowed.

    They are in the same space as the structured text and the link boxes --
    PDF points, /Rotate applied, y down from the top -- but that is true of
    the quads and the rect, and **not** of `getBounds()`. Measured
    2026-08-27 on `synctex/rotated.pdf` (CropBox inset into A4, /Rotate 90):
    a highlight written at the stext box of its first line read back with
    `getQuadPoints()` exactly, and with `getBounds()` at
    `[118.7, 32.6, 196.7, 195.0]` for a quad union of
    `[152.7, 41.6, 162.7, 186.0]`. On an unrotated page the two agree to
    within mupdf's own padding, so a reader who reached for the uniform
    accessor -- `getBounds()` answers for every kind, where `getRect()`
    throws on a Highlight -- would see it work everywhere but on rotated
    pages, which is the shape of every bug this package keeps writing rules
    about.

    `colour` is (r, g, b) in 0..1, or None where the annotation has none.

    `author` is the /T entry -- the name of whoever made the mark -- and
    `when` its /M modification date as an ISO 8601 string, or "" for either
    where the file does not say. Both are read but never written: PdfPane
    does not sign the marks it makes, because a reader annotating their own
    document has nobody to tell apart, and inventing a name for them would
    put a stranger's word into their file.

    `obj` is its PDF object number, its identity in the file (design
    14.23.17.18 M1): `getObject().asIndirect()` of the entry
    `getAnnotations()` gives, never its position in /Annots. 0 for an
    annotation that is a direct dictionary, which is no identity (M2), and
    for one not yet in a file. `record` is what readMark printed for the
    fields a script validates it by -- (colour, author, date) as strings --
    or None for one not read from a file (M3). `serial` is a pending
    mark's identity until it is written (uuid4().hex, given by the Viewer;
    M1), or None.

    `place` is its rects in the PDF's own space, one per rect, untransformed
    (R-RECT): for a mark read from a file, the /Rect or each quad as the
    file has them; for one the reader makes, his rects taken back through
    the page's transform when he makes it (Viewer.add_pending). `rects`
    are this mutool's page, for drawing only: two mutools give them
    differently. `place` is what a record is matched by
    (viewer.same_record, the flush's fits()) and what an addition is
    written from. None for a mark from before places, or with no
    transform to take it back through.
    """

    __slots__ = ("page", "kind", "rects", "contents", "colour",
                 "author", "when", "obj", "record", "serial", "locks",
                 "place")

    def __init__(self, page, kind, rects, contents="", colour=None,
                 author="", when="", obj=0, record=None, serial=None,
                 locks=0, place=None):
        self.page = page            # 0-based
        self.kind = kind            # "Highlight", "Text", "Square", ...
        self.rects = list(rects)    # [(x0, y0, x1, y1), ...]
        self.contents = contents
        self.colour = colour
        self.author = author        # /T, or ""
        self.when = when            # /M as ISO 8601, or ""
        self.obj = obj              # its object number, 0 for none
        self.record = record        # readMark's (colour, author, date)
        self.serial = serial        # a pending mark's identity, or None
        self.locks = locks          # /F & LOCKS as read: 0 for none
        self.place = place          # readMark's places, or None

    def byline(self):
        """"R. Marginal, 20 Aug 2024", or as much of it as the file says.

        Empty when it says neither, so a caller can put it in a heading
        without testing three things first.
        """
        day = ""
        if self.when:
            try:
                y, m, d = (int(self.when[0:4]), int(self.when[5:7]),
                           int(self.when[8:10]))
                day = "%d %s %d" % (d, _MONTHS[m - 1], y)
            except (ValueError, IndexError):
                day = ""
        return ", ".join(part for part in (self.author, day) if part)

    def box(self):
        """The enclosing rectangle, computed here rather than read from
        mupdf -- see the note above about getBounds()."""
        if not self.rects:
            return None
        return (min(r[0] for r in self.rects), min(r[1] for r in self.rects),
                max(r[2] for r in self.rects), max(r[3] for r in self.rects))

    def __repr__(self):
        return "PageAnnotation(p%d, %s, %d rect(s), %r)" % (
            self.page, self.kind, len(self.rects), self.contents[:40])


class PageBox:
    """The geometry of one page.

    w_pt/h_pt are the *rendered* box in PDF points with /Rotate already
    applied -- i.e. exactly what `mutool draw` and `pdftoppm -cropbox`
    rasterise, so a fit-width scale computed from them is exact.

    ox_pt/oy_pt place that box inside the MediaBox: the offset, in points,
    from the MediaBox's top-left corner to the rendered box's top-left
    corner, before rotation. SyncTeX coordinates are MediaBox-relative and
    measured from the top left, so M4 needs this to land on the right spot in
    a document whose CropBox is inset (a trimmed journal preprint, say).
    Measured: skipping the offset puts a forward-search band 200 px out on a
    modestly cropped A4 page -- still on the page, which is the failure mode
    that looks like a rounding error rather than a bug.

    rot is /Rotate, needed for the same reason and only for the same reason:
    the rasteriser has already applied it, but synctex has not, so a record
    has to be rotated into the rendered box's space before it means anything.

    ctm is the page's transform as the mutool that read it gives it
    (page.getTransform(): PDF space to this page, y down), or None where
    the backend gave none. A mark the reader makes on the page goes into
    the PDF's own space through it (R-RECT: to_place). Not part of the
    box's equality: two mutools give one page different transforms where
    its CropBox reaches past its MediaBox (MEASURED), and their boxes then
    differ in size anyway.
    """

    def __init__(self, w_pt, h_pt, ox_pt=0.0, oy_pt=0.0, rot=0, ctm=None):
        self.w_pt = float(w_pt)
        self.h_pt = float(h_pt)
        self.ox_pt = float(ox_pt)
        self.oy_pt = float(oy_pt)
        self.rot = int(rot) % 360
        self.ctm = tuple(float(v) for v in ctm) if ctm else None

    def __eq__(self, other):
        return (isinstance(other, PageBox) and
                self.as_tuple() == other.as_tuple())

    def as_tuple(self):
        return (self.w_pt, self.h_pt, self.ox_pt, self.oy_pt, self.rot)

    def __repr__(self):
        return "PageBox(%g, %g, %g, %g, rot=%d)" % self.as_tuple()


def to_page(box, ctm):
    """Box (x0, y0, x1, y1) through transform `ctm` (a, b, c, d, e, f), its
    four corners: the page's box of it, normalized."""
    a, b, c, d, e, f = ctm
    corners = [(box[0], box[1]), (box[2], box[1]), (box[0], box[3]),
               (box[2], box[3])]
    xs = [a * x + c * y + e for x, y in corners]
    ys = [b * x + d * y + f for x, y in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def to_place(rect, ctm):
    """A rect on the page back into the PDF's own space: through the inverse
    of `ctm` (to_page's), normalized."""
    a, b, c, d, e, f = ctm
    det = a * d - b * c
    inverse = (d / det, -b / det, -c / det, a / det,
               (c * f - d * e) / det, (b * e - a * f) / det)
    return to_page(rect, inverse)


# ------------------------------------------------------------- subprocesses

def _rmtree(path):
    """Remove a temp directory without ever raising into a render."""
    try:
        for name in os.listdir(path):
            try:
                os.unlink(os.path.join(path, name))
            except OSError:
                pass
        os.rmdir(path)
    except OSError:
        pass


# --------------------------------------------------- mutool's own folder
#
# mutool reads its scripts from files (_run_js) and the tint pass writes its
# pages to files (render_tinted). Each call used to make its own in the temp
# folder and remove it in a `finally` -- which never runs when the process
# ends with the call in flight: a daemon worker still in mutool when Python
# exits (a probe's links or geometry job), a killed run, a plugin host that
# goes down with its Sublime. Each such end left a pdfpane-*.js or a
# pdfpane-tint-* folder behind for good.
#
# So they live in one folder per process, and the process holds the OS lock
# on a file in it for as long as it lives (printout.hold_lock: the OS lets go
# when a process dies, crashed or not). Who makes a folder first sweeps the
# temp folder of every other one whose lock nobody holds. Its own goes when
# it stops: at a plugin reload or disable (release_scratch, from boot's
# plugin_unloaded); at Sublime's exit (release_scratch again, from
# PdfPaneListener.on_exit, because the plugin host runs no atexit -- 4215,
# Windows, a normal exit; rig 'Scratch at exit', 2026-11-21); in a plain
# Python process such as a test or a probe, at its exit (atexit,
# _drop_scratch). A hard end leaves it for the next sweep. Only our own
# names go, never through a link, and a folder holding anything else stays
# whole. Which process wrote a file, never how old it is, decides.

SCRATCH_PREFIX = "pdfpane-mutool-"
SCRATCH_LOCK = "owner.lock"
SCRIPT_PREFIX = "script-"
TINT_PREFIX = "tint-"
# One folder per job of the picture scan, its one record file in it (W5).
SCAN_PREFIX = "scan-"
# One folder per Copy > Image job (copy-image 10.15, G6): at most its PNG,
# its PAM and the Linux clipboard tool's error output, by these names.
COPY_PREFIX = "copy-"
COPY_PNG, COPY_PAM, COPY_ERR = "image.png", "image.pam", "tool.err"
# tempfile's names: a prefix, eight of its characters, a suffix.
_RANDOM = r"[a-z0-9_]{8}"
_SCRATCH_NAME = re.compile(r"^%s%s$" % (re.escape(SCRATCH_PREFIX), _RANDOM))
_SCRIPT_NAME = re.compile(r"^%s%s\.(js|sh)$" % (re.escape(SCRIPT_PREFIX),
                                                 _RANDOM))
_TINT_NAME = re.compile(r"^%s%s$" % (re.escape(TINT_PREFIX), _RANDOM))
_TINT_PAGE = re.compile(r"^p\d+\.png$")          # _TINT_JS's saveAsPNG
_SCAN_NAME = re.compile(r"^%s%s$" % (re.escape(SCAN_PREFIX), _RANDOM))
_SCAN_FILE = re.compile(r"^%s$" % re.escape(pictures.JOB_RECORD))
_COPY_NAME = re.compile(r"^%s%s$" % (re.escape(COPY_PREFIX), _RANDOM))
_COPY_FILE = re.compile(r"^(%s)$" % "|".join(
    re.escape(name) for name in (COPY_PNG, COPY_PAM, COPY_ERR)))
# A folder of ours, by its name, and the only files it may hold.
_PAGE_FOLDERS = ((_TINT_NAME, _TINT_PAGE), (_SCAN_NAME, _SCAN_FILE),
                 (_COPY_NAME, _COPY_FILE))

_scratch_guard = threading.Lock()       # over the two below
_scratch = None         # (folder, its held lock file) once made
# Set at this module's stop (release_scratch: an unload, or Sublime's exit
# through on_exit) or at a plain Python process's exit (_drop_scratch). No
# folder is made after it.
_exiting = False


def scratch_folder():
    """This process's folder for what mutool reads and writes."""
    with _scratch_guard:
        return _scratch_held()


def _in_scratch(make):
    """make(folder) -> a new file or folder in scratch_folder(), made under
    the guard, so that none is made in a folder the exit is removing."""
    with _scratch_guard:
        return make(_scratch_held())


def _scratch_held():
    """scratch_folder() with the guard held.

    Made on first use, after sweeping the temp folder of the dead ones --
    and made anew should its lock file no longer be the one we hold (the
    folder went, or something removed the file). Raises OSError when no
    folder can be made, as the temp file it replaces would have.

    After the exit's cleanup it raises SystemExit: a daemon worker still
    running then would make a folder nobody removes, and the interpreter
    stops it wherever it is -- so it ends here instead, as threading ends
    a thread on SystemExit: silently.
    """
    global _scratch
    if _exiting:
        raise SystemExit("PdfPane: the process is exiting")
    if _scratch is not None and _holds(*_scratch):
        return _scratch[0]
    tmp = tempfile.gettempdir()
    sweep_scratch(tmp)
    folder, held = _hold_scratch(tmp)
    atexit.register(_drop_scratch, folder, held)
    _scratch = (folder, held)
    return folder


def _holds(folder, held):
    """Is the lock file at `folder`'s lock path still the one `held` is?"""
    try:
        here, mine = (os.stat(os.path.join(folder, SCRATCH_LOCK)),
                      os.fstat(held.fileno()))
    except (OSError, ValueError):       # ValueError: `held` was closed
        return False
    return (here.st_dev, here.st_ino) == (mine.st_dev, mine.st_ino)


def _hold_scratch(tmp):
    """(folder, held lock file): a new folder in `tmp` and its lock. A sweep
    may take a folder in the moment between its making and its lock -- it
    reads as a dead one's -- so the lock is checked to be the file at its
    path, as printout.hold_instance does, and the folder made anew if not."""
    for _attempt in range(5):
        folder = tempfile.mkdtemp(prefix=SCRATCH_PREFIX, dir=tmp)
        try:
            held = printout.hold_lock(os.path.join(folder, SCRATCH_LOCK))
        except OSError:
            continue
        if _holds(folder, held):
            return folder, held
        held.close()
    raise OSError("PdfPane could not make a folder of its own in %s" % tmp)


def _drop_scratch(folder, held):
    """At a plain Python process's exit (atexit). The plugin host runs no
    atexit (4215, Windows, a normal exit; rig 'Scratch at exit', 2026-11-21);
    there release_scratch does this, at an unload or in on_exit: let go of
    `folder` and remove it, and make no new one. A worker still in mutool
    loses its script, which on POSIX it has open or never needs.

    The held lock goes into the sweep as its take: the owner never lets go
    and takes its own lock again. On POSIX a fork copies every open file
    into the child until it execs, and a flock belongs to what the copies
    share -- so while any thread of this process is starting a process,
    the lock stays held through that child, and a second take is refused
    (the daemon-worker test's flake, measured 2026-11-23: the folder kept
    its owner.lock, or that and the script in flight)."""
    global _exiting
    with _scratch_guard:
        _exiting = True
        _sweep_one(folder, held)


def release_scratch():
    """SUB+ G-5, at the stop of this generation, and at Sublime's exit
    (pdfpane.at_exit): what the exit's cleanup does, now. This generation
    makes no folder after it (its late workers end in _scratch_held, as at
    an exit), its lock goes, and its folder with it unless something there
    is still in use (Windows) -- the next generation's first use sweeps that
    one, now that no lock holds it. atexit's hook has nothing left to do, so
    it goes too. A print job in flight was cancelled before this: by
    printing's plugin_unloaded, or at the exit by printing.at_exit."""
    global _exiting
    atexit.unregister(_drop_scratch)
    with _scratch_guard:
        _exiting = True
        mine = _scratch
    if mine is not None:
        _drop_scratch(*mine)


def sweep_scratch(tmp):
    """Remove every scratch folder in `tmp` whose owner is gone -- one no
    process holds the lock of. Lists `tmp` once, without recursion; never
    raises."""
    try:
        names = os.listdir(tmp)
    except OSError:
        return
    for name in names:
        if _SCRATCH_NAME.match(name):
            _sweep_one(os.path.join(tmp, name))


def _sweep_one(folder, own=None, nt=None):
    """Remove `folder` if no live process holds it, holding its lock while
    it empties it, so two sweeps never work on one folder. True when it
    went; anything not ours inside keeps the whole folder.

    `own`: this process's held lock on its own `folder` (_drop_scratch).
    It is this sweep's take, so the lock is never let go and taken again;
    it is closed here whatever happens. Should it no longer be the file at
    the lock's path, it is closed first and the sweep is an ordinary one.
    `nt` overrides the platform, for the tests."""
    lock = os.path.join(folder, SCRATCH_LOCK)
    windows = os.name == "nt" if nt is None else nt
    held = None
    if own is not None:
        if _holds(folder, own):
            held = own
        else:
            own.close()
    try:
        if not printout.real_dir(os.lstat(folder)):
            return False
        entries = os.listdir(folder)
        if held is None and SCRATCH_LOCK in entries:
            if not stat.S_ISREG(os.lstat(lock).st_mode):
                return False
            try:
                held = printout.hold_lock(lock, create=False, nt=nt)
            except OSError:
                return False            # its process is alive
        plan = []
        for entry in entries:
            if entry == SCRATCH_LOCK:
                continue
            ours = _ours(os.path.join(folder, entry), entry)
            if ours is None:
                return False
            if ours is not _VANISHED:
                plan.append(ours)
        for path, pages in plan:
            if pages is None:
                _unlink_gone(path)
                continue
            for page in pages:
                _unlink_gone(os.path.join(path, page))
            _rmdir_gone(path)
        # The lock file last, by printout's own order. On POSIX it is
        # unlinked while still held, as remove_dead_lock does, and never
        # let go and taken again: a fork in flight anywhere in this process
        # holds a copy of `held` until its child execs, and would refuse
        # that second take (_drop_scratch).
        if held is not None and not windows:
            os.unlink(lock)
    except OSError:
        return False
    finally:
        if held is not None:
            held.close()
    # Windows keeps let-go-then-unlink: an open file cannot be unlinked
    # there, and there is no fork to hold a copy (reasoned, not measured);
    # a no means another sweep has it, which finishes the folder.
    if held is not None and windows and \
            not printout.remove_dead_lock(lock, nt=nt):
        return False
    try:
        os.rmdir(folder)
    except OSError:
        return False
    return True


# _ours' answer for an entry gone since the folder was listed.
_VANISHED = (None, None)


def _ours(path, entry):
    """(path, None) for a script of ours, (path, [its pages]) for a tint or
    scan folder of ours holding only its pages, None for anything else -- a
    link, a name we never write, a folder with a stranger in it.

    _VANISHED for an entry gone between the listing and its lstat: a worker
    of the owner removing its script-*.js as its call ends (_run_js), or a
    whole scan-* folder as its picture-scan job ends (_rmtree; both seen
    at the top level in the amplified runs). Nothing is left of it to keep
    the folder for, so it counts as
    ours, with nothing to remove; read as a stranger, it kept the folder
    and its owner.lock (class 3, 2026-12-09). The same for a page folder a
    worker's _rmtree removes before its listing, and for a page gone before
    its lstat: left out of the pages, never removed (a name made again at
    that path is not ours to take)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return _VANISHED
    except OSError:
        return None
    if _SCRIPT_NAME.match(entry) and stat.S_ISREG(st.st_mode):
        return path, None
    kinds = [page_name for folder_name, page_name in _PAGE_FOLDERS
             if folder_name.match(entry)]
    if not (kinds and printout.real_dir(st)):
        return None
    try:
        listed = os.listdir(path)
    except FileNotFoundError:
        return _VANISHED
    except OSError:
        return None
    pages = []
    for page in listed:
        try:
            page_st = os.lstat(os.path.join(path, page))
        except FileNotFoundError:
            continue                    # gone since the listing
        except OSError:
            return None
        if not (kinds[0].match(page) and stat.S_ISREG(page_st.st_mode)):
            return None
        pages.append(page)
    return path, pages


def _unlink_gone(path):
    """Unlink `path`; one already gone counts as removed."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _rmdir_gone(path):
    """Remove the folder `path`; one already gone (a worker's _rmtree came
    first) counts as removed."""
    try:
        os.rmdir(path)
    except FileNotFoundError:
        pass


def _hidden():
    """startupinfo/creationflags that keep a console window from flashing.

    Only meaningful on Windows; Popen rejects non-default values elsewhere.
    """
    if sys.platform != "win32":
        return None, 0
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0                                  # SW_HIDE
    return si, CREATE_NO_WINDOW


# What the flush spec's literal keeps escaped (apply_annotations).
_LITERAL_ESCAPES = re.compile("[\u2028\u2029\ud800-\udfff]")


def _spec_literal(spec):
    """A script's spec as a JS expression in its own source: every character
    as itself, not an argument (review F2; the comment at _FLUSH_JS's `var
    ops`). Escaped still: U+2028 and U+2029, which MuJS's JSON.parse
    refuses raw, and a lone surrogate, which UTF-8 cannot carry (a paired
    one is never a surrogate in a Python str) -- each as ASCII JSON spelled
    it. As one STRING literal that JSON.parse reads: an object literal
    compiles to bytecode per element, and MuJS's jump addresses overflowed
    past 505 marks in one flush (review round 2, N1; MEASURED)."""
    inner = _LITERAL_ESCAPES.sub(
        lambda m: "\\u%04x" % ord(m.group()),
        json.dumps(spec, ensure_ascii=False))
    return "JSON.parse(%s)" % json.dumps(inner, ensure_ascii=False)


def _decode(blob):
    """Bytes -> str, tolerating wsl.exe's UTF-16 error output, with every
    "\r\n" read as "\n".

    wsl.exe writes its own diagnostics ("no installed distributions") as
    UTF-16LE while the guest's output is UTF-8. Getting this wrong turns an
    actionable message into mojibake in the console.

    A Windows mutool.exe ends its lines "\r\n" (1.28.5, measured on the dev
    rig 2026-11-25), and an anchored "^PRINT 1$" never matched before the
    "\r": every native print failed. Every reader of a tool's text gets it
    through here, so this is the one place line endings are made "\n". A
    lone "\r" is left alone: no tool ends a line with one, so it is text.
    """
    if not blob:
        return ""
    if b"\x00" in blob[:64]:
        try:
            text = blob.decode("utf-16-le").replace("\x00", "")
            return text.replace("\r\n", "\n")
        except UnicodeDecodeError:
            pass
    return blob.decode("utf-8", "replace").replace("\r\n", "\n")


def timed_out(err):
    """Did this stderr come from run_bytes giving up on the clock?"""
    return bool(err) and err.startswith("TIMED OUT")


def _timeout_said(timeout, argv):
    """The stderr a run gives back when it gave up on the clock; timed_out
    reads it, and run_ending turns it into "timed out after 120s"."""
    return "TIMED OUT after %gs: %s" % (timeout, argv[0])


def _stopped_said(argv):
    """The stderr of a reader PdfPane ended (R-READ-END, run_bytes)."""
    return "STOPPED: PdfPane ended %s: its tab closed, or Sublime exits" % (
        argv[0])


# A line that says nothing about why THIS page failed: a warning, whoever
# prints it ("warning: ICC support is not available" is on every mutool run,
# poppler writes "Syntax Warning (1234): ..."), and mutool's closing
# "error: cannot draw 'x.pdf'", which names the file, not the cause -- the
# cause is the line before it.
_NOT_A_REASON_RE = re.compile(
    r"^[\w ]*warning\b[^:]*:|^error: cannot draw '", re.I)


# What run_bytes returns when the tool never started: rc -1 and the OSError
# as "FileNotFoundError: ...". That -1 is not SIGHUP, and the text is not the
# tool's -- it is the whole story of the run.
_LAUNCH_FAILED_RE = re.compile(r"^\w*Error: ")

# Between the lines of ONE reason. Not "; ", which the console line already
# uses between page groups ("page 3: ...; page 4: ...").
REASON_SEP = " | "


def run_ending(rc, err, wsl=False):
    """How a run ended, as a reason, from rc and run_bytes' own words only.

    "timed out after 120s", the launch failure run_bytes reports, "killed by
    signal 9", "exited with status 1", a native Windows exit status as
    status_ending words it ("ended with status 0xC0000005, a crash") -- or
    None for a clean exit. Never a line the tool wrote: this is what may be
    said about a page the tool did not mention, where its stderr may be
    about another page.

    `wsl`: the tool ran through wsl.exe, whose status cannot be read as a
    signal (see failure_reason), so any non-zero rc is only a status, in
    decimal: a Windows status there is wsl.exe's own (X-WSL-STATUS).
    """
    if timed_out(err):
        return err.split(":", 1)[0].lower()     # "TIMED OUT after 120s: ..."
    if rc == -1 and err and _LAUNCH_FAILED_RE.match(err):
        return err.strip().splitlines()[0]
    if rc and rc < 0 and not wsl:
        return "killed by signal %d" % -rc
    if not wsl and is_windows_status(rc):
        return status_ending(rc)
    if rc:
        return "exited with status %d" % rc
    return None


def failure_reason(rc, err, wsl=False, refusals=(1,)):
    """Why a tool drew nothing, in one line; None when it did not say.

    What the render call's stderr says, less warnings and mutool's generic
    closing line, with mutool's "error: " prefix dropped:
    "too many separations"; several lines are joined with REASON_SEP.

    A timeout reads as one ("timed out after 120s"). Without any line, the
    ending alone ("killed by signal 9", "exited with status 3", "ended with
    status 0xC0000005, a crash").

    Natively, a death is always said, and FIRST, so that no non-fatal line
    can hide it and the console's cut never takes it: killed by a signal,
    which subprocess reports as rc < 0 and nothing else can, or an exit
    status of 128 and up, which is how Windows reports a crash (an NTSTATUS
    error, 0xC0000005 and kin, worded by status_ending) and how a shell
    wrapper set as the tool's path reports a child killed by signal N. A
    lower status with a line beside it is the tool failing on purpose --
    mutool exits 1 for every refused page -- and the line says more than
    the 1.

    Through wsl.exe (`wsl`), rc says nothing reliable about a signal.
    Measured: wsl.exe returns N itself for SIGKILL (9) and SIGTERM (15) --
    an OOM kill comes back as 9 -- and 128 + N only for a signal that dumps
    core (SEGV 139, ABRT 134, BUS 135). So nothing is named a signal; a
    status other than 0 and the tool's own `refusals` is shown beside the
    line, " (exit 9)", so a kill cannot pass for the line it interrupted.
    One blind spot stays: SIGHUP and SIGINT come back as 1 and 2, which are
    refusal statuses too, so those two read as the tool's own verdict --
    neither is how a background render gets killed.
    """
    ending = run_ending(rc, err, wsl)
    if timed_out(err) or (rc == -1 and err and _LAUNCH_FAILED_RE.match(err)):
        return ending
    said = []
    for line in (err or "").splitlines():
        line = line.strip()
        if not line or _NOT_A_REASON_RE.match(line):
            continue
        if line.startswith("error: "):
            line = line[len("error: "):]
        if line not in said:
            said.append(line)
    if wsl:
        if said and rc and rc not in refusals:
            return REASON_SEP.join(said) + " (exit %d)" % rc
        return REASON_SEP.join(said) if said else ending
    if rc and (rc < 0 or rc >= 128):
        return REASON_SEP.join([ending] + said)
    if said:
        return REASON_SEP.join(said)
    return ending


# A page the tint script could not draw: "E <page> <what was thrown>". A
# thrown Error stringifies with its stack trace on the lines after it
# ("\tat PDFPage.toPixmap (native)"), which this never matches.
_SCRIPT_ERROR_RE = re.compile(r"^E (\d+) (.+)$")


def _script_errors(out):
    """page -> the reason the tint script printed for it.

    The first line of what was thrown, its stack left behind, and with the
    plain "Error: " prefix dropped as mutool's "error: " is -- a named class
    ("TypeError: ...") is kept, because the name says something.
    """
    said = {}
    for line in (out or "").splitlines():
        m = _SCRIPT_ERROR_RE.match(line)
        if not m:
            continue
        text = m.group(2).strip()
        if text.startswith("Error: "):
            text = text[len("Error: "):]
        if text:
            said.setdefault(int(m.group(1)), text)
    return said


class Rendered(dict):
    """render()'s answer: page -> PNG, as a plain dict has always been.

    Plus `reasons`, page -> why a requested page did not come back, where
    its tool said: failure_reason() of a draw, or the tint script's own
    line (_script_errors). A dict still, so every caller
    that reads it as one is untouched; a backend that returns a plain dict
    simply has no reasons to give.
    """

    def __init__(self, *args, **kwargs):
        dict.__init__(self, *args, **kwargs)
        self.reasons = {}


# ------------------------------------------------------------ running tools
#
# Every tool PdfPane waits for is started, waited for and killed by
# _Started, and by nothing else (killable/design.md, rule 6). Its rules:
#   1. No wait without a bound: a run returns within its timeout plus
#      STOP_GRACE, and within STOP_GRACE of a stop(). The one exception is
#      the in-place save (`until_eof`, rule 5), whose timeout also grows by
#      FLUSH_GRACE at most while its append is under way (`grace`, R2-1).
#   2. A kill of wsl.exe ends its whole Windows tree. wsl.exe is started
#      suspended, put in a Windows job of its own and only then let run, and
#      its kill is TerminateJobObject: the job holds every process it starts,
#      the ones born while it is being killed included, which a kill of
#      wsl.exe alone left alive and holding our pipes -- a wait on them never
#      ended (J10). Inside WSL only the top process gets a signal, SIGHUP
#      (with SIGCONT): a tool run directly dies of it, but an `sh` wrapper
#      (_W1_SH) runs its HUP trap only once the command it waits for has
#      ended, and its children run on until then (MEASURED 2026-11-30,
#      PLAN X-W1-KILLED).
#      Every other tool is killed as it always was: the process PdfPane
#      started, and nothing it started -- but for the one run in a POSIX
#      session of its own, the Linux clipboard route
#      (clipboard._linux_route), whose kill is its group's, while its
#      leader is unreaped (copy-image 10.15 v3). At Sublime's exit no
#      wsl.exe is started suspended, and one already between its
#      CreateProcess and its resume is waited for (the start gate, E1).
#   3. A stop() wakes the thread that waits for the run.

#: How long a killed run's tree has to let go of its output (s).
STOP_GRACE = 5.0

#: One read of a tool's pipe (_Started._read): what is there, up to this.
_READ_SIZE = 1 << 16

CREATE_SUSPENDED = 0x00000004


def _no_job(why):
    """The one line for a wsl.exe run that cannot have a job: it runs and
    is killed as before, its waits still bounded."""
    print("PdfPane: cannot put wsl.exe in a Windows job here (%s); a run "
          "stopped while wsl.exe starts may leave its helpers running" % why)


class _JobApi:
    """The Windows job calls a wsl.exe run needs, through ctypes.

    Every HANDLE is a c_void_p, in and out, so that none is cut to 32 bits;
    no ctypes.wintypes, which does not import everywhere the package must
    (3.8 off Windows). No limit is set on a job: no KILL_ON_JOB_CLOSE (a
    tool lives on when the plugin host dies, as it always did) and never a
    breakaway, which would let wslhost.exe out of it again. `ctypes`,
    `kernel32` and `ntdll` are injectable, so the declarations are checked
    headless."""

    def __init__(self, ctypes, kernel32, ntdll):
        handle = ctypes.c_void_p
        for function, argtypes, restype in (
                (kernel32.CreateJobObjectW, [handle, ctypes.c_wchar_p],
                 handle),
                (kernel32.AssignProcessToJobObject, [handle, handle],
                 ctypes.c_int),
                (kernel32.TerminateJobObject, [handle, ctypes.c_uint32],
                 ctypes.c_int),
                (kernel32.CloseHandle, [handle], ctypes.c_int),
                (ntdll.NtResumeProcess, [handle], ctypes.c_int32)):
            function.argtypes = argtypes
            function.restype = restype
        self.kernel32 = kernel32
        self.ntdll = ntdll
        self.last_error = getattr(ctypes, "get_last_error", lambda: 0)

    def create(self):
        """A new job, or None (said) when Windows will not make one."""
        job = self.kernel32.CreateJobObjectW(None, None)
        if not job:
            _no_job("CreateJobObjectW: WinError %d" % self.last_error())
            return None
        return job

    def adopt(self, job, p):
        """Put `p`, started suspended, in `job`, then let it run. The job;
        None when it could not be put there (said): it runs unjobbed and the
        job is closed. OSError when it cannot be let run, killed first."""
        process = int(p._handle)
        if self.kernel32.AssignProcessToJobObject(job, process):
            status = self.ntdll.NtResumeProcess(process)
            if status >= 0:
                return job
            self.kernel32.TerminateJobObject(job, 1)
            self.kernel32.CloseHandle(job)
            raise OSError("wsl.exe could not be resumed in its job "
                          "(NTSTATUS 0x%08X)" % (status & 0xFFFFFFFF))
        why = "AssignProcessToJobObject: WinError %d" % self.last_error()
        status = self.ntdll.NtResumeProcess(process)
        self.kernel32.CloseHandle(job)
        _no_job(why)
        if status < 0:
            p.kill()
            raise OSError("wsl.exe could not be resumed (NTSTATUS 0x%08X)"
                          % (status & 0xFFFFFFFF))
        return None

    def terminate(self, job):
        """Did Windows end every process in `job`?"""
        return bool(self.kernel32.TerminateJobObject(job, 1))

    def close(self, job):
        self.kernel32.CloseHandle(job)


def _load_job_api():
    """The job API, loaded once at import, outside every lock; None off
    Windows, and None (said once) where ctypes, kernel32 or ntdll's
    NtResumeProcess cannot be had: then no wsl.exe run of this generation
    has a job. Every Windows-only import stays in here, behind the
    platform."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return _JobApi(ctypes, ctypes.WinDLL("kernel32", use_last_error=True),
                       ctypes.WinDLL("ntdll"))
    except Exception as e:
        _no_job("%s: %s" % (type(e).__name__, e))
        return None


#: The job API (None: no jobs), and whether the runs are Windows'. Both are
#: read at each start, so a test can stand in for Windows.
_JOBS = _load_job_api()
_ON_WINDOWS = sys.platform == "win32"

# The start gate (E1). A wsl.exe started suspended stays suspended for good,
# in no job and with no parent, when the plugin host dies between its
# CreateProcess and its resume -- which Sublime's exit did: a hand-over's
# geometry start began 1-4 ms before the host died (relay, 3 of 5 exits).
# So from the exit on (pdfpane.at_exit, the one caller of close_start_gate)
# no wsl.exe is started suspended, and on_exit does not return while one is
# still between its gate check and the end of its adopt, for up to
# START_GATE_WAIT. Only suspended starts count (_Started with self.jobs):
# nothing else can be left suspended. The one call inside the window that
# is not a process call is _no_job's print, which during the gate's wait
# goes to the exit's StringIO (true text, the log kept); no sublime call.

#: Guards the two below; a leaf lock: nothing else is taken under it, and
#: no process call is made under it.
_start_gate = threading.Condition()
#: Suspended starts between their gate check and the end of their adopt.
_unresumed = 0
#: Set once, by close_start_gate (Sublime's exit only).
_gate_closed = False
#: How long Sublime's exit waits for _unresumed to reach 0 (s).
START_GATE_WAIT = 1.0


def _enter_start_gate():
    """A suspended start may begin: count it. After Sublime's exit closed the
    gate, SystemExit instead, before anything is made -- the same silent end
    as _scratch_held's after the stop."""
    global _unresumed
    with _start_gate:
        if _gate_closed:
            raise SystemExit("PdfPane: the process is exiting")
        _unresumed += 1


def _leave_start_gate():
    """A counted start's every way out: adopt returned or raised, or
    create() or Popen raised."""
    global _unresumed
    with _start_gate:
        _unresumed -= 1
        _start_gate.notify_all()


def close_start_gate(wait=START_GATE_WAIT):
    """Sublime's exit (pdfpane.at_exit), before release_scratch: no wsl.exe
    is started suspended after this, and every one already between its
    CreateProcess and its resume gets through its adopt -- resumed in its
    job, or killed by adopt's own failure path -- before the host can die,
    for up to `wait` s. True when none was left; never raises, prints
    nothing. Idempotent. Not at an unload: the host lives then, so every
    adopt ends by itself."""
    global _gate_closed
    with _start_gate:
        _gate_closed = True
        return _start_gate.wait_for(lambda: _unresumed == 0, wait)


# ------------------------------------------------------------ the readers
#
# R-READ-END (perf2, item 3): the reads a Viewer runs for itself -- its
# geometry, render batches, index chunks, links, annotations, outline, find
# pages, count and picture scan -- are ended at its close() and at
# Sublime's exit. Before, close() ended only the count and the picture scan,
# and at the exit a native mutool.exe, which is in no job, ran on to the end
# of its call (rig p2-exit-win, master 843a078: 3 of 3 exits at the landing
# left one running 4.9-6.9 s).
#
# A run is a reader when it STARTS on a thread inside a group's reading():
# only the Viewer's reading threads enter one (Viewer._read_geometry, _run,
# _run_text). Every writer -- the in-place save, W1's, a Save As copy, the
# clipboard's server, a print -- starts outside any, so none is ever ended
# here. A reader is killed with no wait (stop(): its collect() answers
# "stopped"); one that would start after its group ended, or after the
# exit's end_readers, is refused before anything is made (ReadersEnded).

#: Guards every group's `live` and `ended`, _LIVE_READERS and _readers_over:
#: a leaf lock, no process call under it.
_readers_lock = threading.Lock()
#: Every reader run in flight, of every group: what the exit ends.
_LIVE_READERS = set()
#: Set once, by end_readers (Sublime's exit).
_readers_over = False
#: The group the calling thread reads for, inside Readers.reading().
_reading = threading.local()


class ReadersEnded(OSError):
    """A reader not started: its group was ended (its Viewer closed), or
    Sublime is exiting. An OSError, so that every caller answers it as the
    start that did not happen; nothing was made."""


class Readers:
    """One Viewer's reader runs (R-READ-END): enlisted while they run, all
    killed by end(), and none started after it."""

    def __init__(self):
        self.live = set()
        self.ended = False

    def reading(self):
        """`with group.reading():` -- every tool started on this thread
        inside it is this group's reader."""
        return _ReadingFor(self)

    def end(self):
        """Kill every reader of this group in flight without a wait, and
        refuse every later one. Never blocks; idempotent."""
        with _readers_lock:
            self.ended = True
            runs = list(self.live)
        for started in runs:
            started.stop()


class _ReadingFor:
    """Readers.reading()'s context: the thread's group, put back after."""

    def __init__(self, group):
        self.group = group
        self.before = None

    def __enter__(self):
        self.before = getattr(_reading, "group", None)
        _reading.group = self.group
        return self.group

    def __exit__(self, *exc):
        _reading.group = self.before
        return False


def end_readers():
    """Sublime's exit (pdfpane.at_exit): every reader in flight, of every
    Viewer, is killed without a wait, and none starts after. No sublime
    call, nothing printed; idempotent. Not at an unload: each Viewer's
    close() ends its own there."""
    global _readers_over
    with _readers_lock:
        _readers_over = True
        runs = list(_LIVE_READERS)
    for started in runs:
        started.stop()


def _reader_group():
    """The calling thread's group, or None for a run that is no reader.
    Raises ReadersEnded, before anything is made, for a reader whose group
    or whose process is done reading."""
    group = getattr(_reading, "group", None)
    if group is not None:
        with _readers_lock:
            if group.ended or _readers_over:
                raise ReadersEnded("PdfPane ended the reads of this PDF")
    return group


def _enlist(started):
    """A reader's run, started: in its group until collect() returns. One
    whose group ended between _reader_group and here is killed at once."""
    group = started.readers
    with _readers_lock:
        ended = group.ended or _readers_over
        if not ended:
            group.live.add(started)
            _LIVE_READERS.add(started)
    if ended:
        started.stop()


def _discharge(started):
    """collect()'s end: the run leaves its group."""
    with _readers_lock:
        started.readers.live.discard(started)
        _LIVE_READERS.discard(started)


#: R-TOOLGONE (b), the tool map's step 6: who is told of each launch of a
#: tool, as (argv, gone) -- `gone` a launch that failed with kind `file`
#: (the exe not there: a native FileNotFoundError, WSL's execvpe "No such
#: file" line), else a launch that started. viewer.launch_seen, set at its
#: import; called on any thread, and cheap: it posts only a change.
LAUNCH_OBSERVERS = []


def _launched(argv, gone):
    """Tell the observers of a launch (LAUNCH_OBSERVERS); never raises."""
    for observer in LAUNCH_OBSERVERS:
        try:
            observer(argv, gone)
        except Exception:
            pass


class _Started:
    """One tool PdfPane started: its output read to the end by two threads
    of its own, its kill, and the one wait for it (collect).

    `session` starts it in a session of its own, killed as a group: only
    the Linux clipboard route (clipboard._linux_route, whose tool's server
    must outlive Sublime's SIGHUP), pinned by
    test_wiring. Raises OSError when it cannot start, as Popen; and
    SystemExit, making nothing, for a wsl.exe start that would be
    suspended once Sublime's exit has closed the start gate. Started inside
    a group's reading(), it is that group's reader (R-READ-END): refused
    (ReadersEnded, nothing made) once the group or the process is done
    reading, and killed by its end."""

    def __init__(self, argv, session=False):
        self.readers = _reader_group()
        si, flags = _hidden()
        self.argv = argv
        self.session = session
        # Only the name decides, never where wsl.exe is installed.
        self.wsl = (_ON_WINDOWS
                    and ntpath.basename(argv[0]).lower() == "wsl.exe")
        self.jobs = _JOBS if self.wsl else None
        extra = {"start_new_session": True} if session else {}
        if self.jobs:
            # A suspended start: counted until its adopt is over, refused
            # (SystemExit, nothing made) once Sublime's exit closed the gate.
            _enter_start_gate()
        try:
            job = self.jobs.create() if self.jobs else None
            if job:
                flags |= CREATE_SUSPENDED
            try:
                self.p = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE,
                                          startupinfo=si,
                                          creationflags=flags, **extra)
            except BaseException as e:
                if job:
                    self.jobs.close(job)
                if isinstance(e, FileNotFoundError) and not self.wsl:
                    _launched(argv, True)       # R-TOOLGONE (b)
                raise
            if not self.wsl:
                _launched(argv, False)
            try:
                self.job = self.jobs.adopt(job, self.p) if job else None
            except OSError:
                self.p.stdout.close()
                self.p.stderr.close()
                raise
        finally:
            if self.jobs:
                _leave_start_gate()
        self.lock = threading.Lock()
        self.closed = False         # the job's handle is closed: never again
        self.stopped = False
        self.eof = threading.Event()        # both pipes at their end
        self.wake = threading.Event()       # eof, or a stop()
        self.finished = threading.Event()   # collect() has returned
        self.output = ([], [])
        self.stdout_eof = False             # stdout read to its end
        self.grew = threading.Event()       # more output, an end or a stop
        self._open = 2
        for pipe, chunks, ours in ((self.p.stdout, self.output[0], True),
                                   (self.p.stderr, self.output[1], False)):
            threading.Thread(target=self._read, args=(pipe, chunks, ours),
                             name="PdfPane tool output", daemon=True).start()
        if self.readers is not None:
            _enlist(self)

    def _read(self, pipe, chunks, stdout):
        """One pipe read as it comes (R2-1 [A4]): each read's bytes go
        into `chunks` under the lock, so that a run's output so far can be
        looked at while it runs (stdout_now: the in-place save's grace
        reads it at its deadline). One blocking read to the end showed
        nothing before the end (attack 4: 0 bytes after SAVING was
        flushed). `stdout` is set only when the pipe reached its end."""
        read = getattr(pipe, "read1", None)
        if read is None:
            fd = pipe.fileno()

            def read(size):
                return os.read(fd, size)
        try:
            while True:
                data = read(_READ_SIZE)
                if not data:
                    if stdout:
                        with self.lock:
                            self.stdout_eof = True
                    break
                with self.lock:
                    chunks.append(data)
                self.grew.set()
        except (OSError, ValueError):
            pass
        finally:
            try:
                pipe.close()
            except OSError:
                pass
            with self.lock:
                self._open -= 1
                last = self._open == 0
            if last:
                self.eof.set()
                self.wake.set()
            self.grew.set()

    def stdout_whole(self):
        """Was stdout read to its end? Its own flag, set only at the end
        -- never "some bytes came", which a live read has from its first
        chunk on (R2-1 [A4]: a cut report would pass as whole, R2-5)."""
        with self.lock:
            return self.stdout_eof

    def stdout_now(self):
        """stdout as far as it has come, one snapshot taken under the
        lock."""
        with self.lock:
            return b"".join(self.output[0])

    def _kill(self):
        """The run's kill, under self.lock: its job, whose handle is good
        until it is closed, reaped or not; else the process PdfPane started
        (its group, for a session) while it is not reaped."""
        if self.closed:
            return
        try:
            if self.job is not None:
                if not self.jobs.terminate(self.job):
                    # Then at least wsl.exe itself dies (its kill as
                    # before; nothing once it is reaped).
                    self.p.kill()
            elif self.p.returncode is not None:
                return
            elif self.session:
                try:
                    # An unreaped leader keeps the group's id its own.
                    os.killpg(self.p.pid, signal.SIGKILL)
                except OSError:
                    self.p.kill()
            else:
                self.p.kill()
        except OSError:
            pass

    def stop(self):
        """Kill the run and wake its collect(). Never blocks: a preempting
        caller holds its own lock around it."""
        with self.lock:
            self.stopped = True
            self._kill()
        self.wake.set()
        self.grew.set()

    def _exited(self, end):
        """Has the process exited by monotonic `end`? Reaps it."""
        try:
            self.p.wait(max(0.0, end - time.monotonic()))
            return True
        except subprocess.TimeoutExpired:
            return False

    def _after_kill(self, until_eof):
        """The kill, then the wait for the tree to let go: one deadline,
        STOP_GRACE, for its output and its exit together, with the kill
        again when the grace runs out. `until_eof` -- the in-place save,
        unless through wsl.exe -- waits for the output's end without a
        bound: whatever still holds it may still be writing the file."""
        with self.lock:
            self._kill()
        if until_eof and not self.wsl:
            self.eof.wait()
            self._exited(time.monotonic() + STOP_GRACE)
            return
        end = time.monotonic() + STOP_GRACE
        if not self.eof.wait(STOP_GRACE):
            with self.lock:
                self._kill()
        self._exited(end)

    def _grace(self, seconds, appending):
        """At the deadline (R2-1 R-C): while `appending` says of stdout so
        far that the save's append is under way, wait up to `seconds` more
        for the run's end or a stop -- and no longer than that: the moment
        it says otherwise (SAVED came), the wait ends, and the kill follows
        at once (attack 4: the walk after SAVED needs no waiting for). The
        new end of the wait, or None when it did not wait."""
        if not appending(self.stdout_now()):
            return None
        end = time.monotonic() + seconds
        while not self.wake.is_set():
            left = end - time.monotonic()
            if left <= 0:
                break
            self.grew.wait(left)
            self.grew.clear()
            if not self.wake.is_set() and not appending(self.stdout_now()):
                break
        return end

    def stdout_since(self, index):
        """(the stdout chunks read after the first `index` of them, joined;
        the new index), under the lock: what a progress reader has not seen
        yet, without joining the whole stream again."""
        with self.lock:
            chunks = self.output[0][index:]
            return b"".join(chunks), index + len(chunks)

    def _watch(self, timeout, progress):
        """The wait for the run's end, `timeout` at most, with `progress`
        called with each piece of stdout as it arrives (the geometry read's
        page count). A progress that raises is said once and not called
        again; the wait goes on."""
        end = time.monotonic() + timeout
        seen = 0
        while not self.wake.is_set():
            left = end - time.monotonic()
            if left <= 0:
                break
            self.grew.wait(left)
            self.grew.clear()
            data, seen = self.stdout_since(seen)
            if data and progress is not None:
                try:
                    progress(data)
                except Exception as e:
                    print("PdfPane: the progress of %s stopped (%s: %s)"
                          % (ntpath.basename(self.argv[0]),
                             type(e).__name__, e))
                    progress = None

    def collect(self, timeout, until_eof=False, grace=None, progress=None):
        """(rc, stdout bytes, stderr bytes, how, stuck), once, on the one
        thread that waits for this run; only this thread reaps it.

        `how` is None for a run that ended, its rc its exit status; else
        "stopped" (a stop() came) or "timeout", and rc is -1. `stuck`: its
        output was still held when the grace ran out, which is said.

        `grace` is the in-place save's (seconds, appending): a run still
        going at its timeout whose stdout so far is `appending` gets that
        much longer (_grace), and is killed at its end or as soon as it
        stops appending.

        `progress(bytes)` is called with each piece of stdout as it comes
        while the run is waited for (the geometry read's count, the loading
        line); without it the wait is one wake.wait, as it always was.
        """
        try:
            end = time.monotonic() + timeout
            if progress is None:
                self.wake.wait(timeout)
            else:
                self._watch(timeout, progress)
            if grace is not None and not self.wake.is_set():
                end = self._grace(*grace) or end
            how = None
            if self.stopped:
                how = "stopped"
            elif not self.eof.is_set() or not self._exited(end):
                how = "timeout"
            if how is not None:
                self._after_kill(until_eof)
            stuck = not self.eof.is_set()
            with self.lock:
                if self.job is not None:
                    if how is not None:
                        self.jobs.terminate(self.job)   # a late-born child
                    self.jobs.close(self.job)
                self.closed = True
            if stuck:
                print("PdfPane: %s (pid %d) was stopped, but something it "
                      "started still holds its output; PdfPane stopped "
                      "waiting after %g s"
                      % (ntpath.basename(self.argv[0]), self.p.pid,
                         STOP_GRACE))
            rc = self.p.returncode if how is None else -1
            return (rc, b"".join(self.output[0]), b"".join(self.output[1]),
                    how, stuck)
        finally:
            if self.readers is not None:
                _discharge(self)
            self.finished.set()


#: wsl.exe's own notice when the caller's folder or a Windows PATH entry
#: lies in another distribution (MEASURED, rg1: `wsl -d NixOS -e` run from
#: Ubuntu, exit 0): never the tool's words, so no line of a run's stderr.
_WSL_TRANSLATE_RE = re.compile(r"^wsl: Failed to translate '.*$\n?", re.M)


def without_wsl_notices(argv, err):
    """`err`, a wsl.exe run's decoded stderr, without wsl.exe's own
    "Failed to translate" notices; any other run's as it is."""
    if err and argv and ntpath.basename(str(argv[0])).lower() == "wsl.exe":
        return _WSL_TRANSLATE_RE.sub("", err)
    return err


def run_bytes(argv, timeout=120, until_eof=False, grace=None,
              progress=None):
    """Run a command silently. Returns (rc, stdout bytes, stderr str).

    stdout stays binary because render() reads PNG from it. stderr is kept
    separate and decoded because both tools write warnings there ("ICC
    support is not available") that would otherwise corrupt every parser
    in this file.

    `until_eof`: the in-place save's run, whose writer is never answered
    early (_Started._after_kill). When its timeout came but its stdout was
    read to the end, that output is returned beside the TIMED OUT line.
    `grace` is its bounded wait past the timeout, and `progress` a reader
    of stdout as it comes (_Started.collect).
    """
    try:
        started = _Started(argv)
    except OSError as e:
        return -1, b"", "%s: %s" % (type(e).__name__, e)
    extra = {"progress": progress} if progress is not None else {}
    rc, out, err, how, _stuck = started.collect(timeout, until_eof, grace,
                                                **extra)
    if how is not None and until_eof and started.stdout_whole():
        # The save's run read its writer's stdout to the end, so what that
        # said stands beside the timeout: a SAVED in it is a save made, and
        # answering "not saved" would leave the marks pending and write
        # them twice at the next save. Whether something still held its
        # stderr past the grace does not change what stdout said; the stuck
        # line has said that.
        return -1, out, _timeout_said(timeout, argv) + "\n" + _decode(err)
    if how == "stopped":
        # R-READ-END: a reader its Viewer's close or Sublime's exit ended.
        # No clock ran out, so it is never said as a timeout.
        return -1, b"", _stopped_said(argv)
    if how is not None:
        # TIMED OUT is a prefix callers test for. A batch that timed out will
        # not render faster one page at a time, and retrying each page cost
        # (N+1) x the timeout of the single render thread -- thirteen minutes
        # of a dead tab for a batch of six, with the reader watching blank
        # pages the whole time.
        return -1, b"", _timeout_said(timeout, argv)
    err = without_wsl_notices(argv, _decode(err))
    if started.wsl:
        # R-TOOLGONE (b): through wsl.exe only the run tells whether the
        # tool is there -- WSL's execvpe line when it is not.
        said = wsl_exec_failure(err) if rc else None
        _launched(argv, said is not None and said[0] == "file"
                  and "No such file" in said[1])
    return rc, out, err


def run(argv, timeout=120, until_eof=False, grace=None, progress=None):
    """run_bytes() with stdout decoded."""
    extra = {"progress": progress} if progress is not None else {}
    rc, out, err = run_bytes(argv, timeout, until_eof, grace, **extra)
    return rc, _decode(out), err


def run_raw(argv, timeout=120):
    """A run as it happened, for a caller that must tell a failure from an
    answer (find-all 8.2, v3.15): (rc, stdout bytes, stderr bytes, how),
    `how` None for a run that ended by itself, "timed out", or "could not
    be started: <OSError>" with rc None."""
    try:
        started = _Started(argv)
    except OSError as e:
        return None, b"", b"", "could not be started: %s: %s" % (
            type(e).__name__, e)
    rc, out, err, how, _stuck = started.collect(timeout)
    if how is not None:
        return rc, out, err, "timed out"
    return rc, out, err, None


def wsl_said(blob):
    """Is this wsl.exe's own diagnostic -- UTF-16, as _decode recognises it
    -- rather than the guest's output?"""
    return bool(blob) and b"\x00" in blob[:64]


class Reason(str):
    """A short, path-free reason, with the `detail` the console gets, and
    its `kind` (reason_kind): "failed", "wsl_said" (wsl.exe's own UTF-16
    diagnostic) or "file" (WSL ran, and the file is not there or cannot
    run: no failure). A launch error keeps its OSError as `launch`, a
    timeout the probe's timeout as `after`.

    A native probe's failure (xplat-fix part 2, section 0S) also says its
    `stage`: "start" (a launch error), "run" (the tool started and could
    not work: `killed`, the signal's number, `exited`, its exit code 126
    or 127 off Windows, or `status`, the Windows exit status it ended
    with -- an NTSTATUS error, 0xC0000000–0xFFFFFFFF with bit 28 clear,
    F.10) or "js" (mutool's JavaScript check); None for a timeout and for
    every run through wsl.exe. `tail` is the stderr line
    a text quotes (_stderr_tail), and `detail` the whole decoded stderr,
    for the console. _permanent tells a failure a restart cannot help
    from one it can."""

    def __new__(cls, reason, detail="", kind="failed", launch=None,
                after=None, stage=None, killed=None, exited=None, tail=None,
                status=None):
        self = str.__new__(cls, reason)
        self.detail = detail
        self.kind = kind
        self.launch = launch
        self.after = after
        self.stage = stage
        self.killed = killed
        self.exited = exited
        self.status = status
        self.tail = tail
        return self


def _permanent(reason):
    """Is this a failure a restart cannot help (xplat-fix part 2, F.2): a
    launch error, a kill, exit 126/127 off Windows, or a Windows exit
    status (F.10)? A timeout, WSL's own diagnostic and a plain str are
    not."""
    return bool(getattr(reason, "launch", None)
                or getattr(reason, "killed", None)
                or getattr(reason, "exited", None)
                or getattr(reason, "status", None))


def permanent_failure(reason):
    """Is `reason` a native tool's permanent failure (stage "start" or
    "run")? Only those take the permanent texts of Status's synctex line
    and Find All's pause (xplat-fix part 2, L.5's tool rows): a launch
    error of wsl.exe itself carries no stage and keeps its old text."""
    return _permanent(reason) and getattr(reason, "stage", None) in (
        "start", "run")


def reason_kind(reason):
    """A probe reason's kind; a plain str (a kill, WSL's ERROR line) is a
    failure."""
    return getattr(reason, "kind", "failed")


def is_failure(reason):
    """Does this reason say a probe FAILED (asked again), rather than that
    the tool is not there (a `file` reason)?"""
    return reason_kind(reason) != "file"


def entry_kind(reasons, otherwise, native=False, search=False):
    """The one classifier of a probe's reasons, for its state and its
    trouble entry alike (R3-1, F6), over the failures only.

    A native run's (`native`: a set path's, or this system's own search --
    D0; xplat-fix part 2, F.2): the first retryable failure (a timeout)
    gives "own_failed" for a search (`search`, no setting) and "failed"
    for a set path; else the first permanent one (_permanent) gives
    "unstartable" (stage "start", a launch error) or "broken" (stage
    "run": a kill, exit 126/127 off Windows, or a Windows exit status).

    Through wsl.exe, as always: "failed" when one failed other than by a
    launch error, then "failed" for a launch error too (it is wsl.exe's
    own).

    Then "wsl_said" when WSL said why; else `otherwise`."""
    failures = [r for r in reasons if is_failure(r)]
    if native:
        if any(reason_kind(r) == "failed" and not _permanent(r)
               for r in failures):
            return "own_failed" if search else "failed"
        permanent = [r for r in failures if _permanent(r)]
        if permanent:
            return "broken" if getattr(permanent[0], "stage", None) == \
                "run" else "unstartable"
    else:
        if any(reason_kind(r) == "failed" and not getattr(r, "launch", None)
               for r in failures):
            return "failed"
        if any(getattr(r, "launch", None) for r in failures):
            return "failed"
    if any(reason_kind(r) == "wsl_said" for r in failures):
        return "wsl_said"
    return otherwise


def wsl_line(blob, width=60):
    """wsl.exe's diagnostic as a short reason: its first line, cut at a
    word to about `width` characters with "…" (review 11, F2; it follows
    the Windows UI language, so it can run long: rig wsl-diag); the whole
    diagnostic, every line and its language-independent error code, is
    the reason's `detail`, for the console."""
    lines = [line.strip() for line in _decode(blob).strip().splitlines()
             if line.strip()]
    line = lines[0] if lines else "WSL reported an error"
    if len(line) > width:
        cut = line[:width - 1]
        if " " in cut:
            cut = cut[:cut.rindex(" ")]
        line = cut.rstrip(" ,;:") + "…"
    return Reason(line, "\n".join(lines), kind="wsl_said")


_WSL_CODE_RE = re.compile(r"\bWSL_E_[A-Z_]+\b")


def wsl_text(reason):
    """WSL's own words for a console line (R3-1, Re-check R10): the uncut
    first line of a `wsl_said` reason's detail, one trailing "." dropped,
    then its language-independent code in parentheses when it has one. The
    line it goes into adds its own closing "."."""
    detail = getattr(reason, "detail", "") or str(reason)
    first = detail.strip().splitlines()[0].strip() if detail.strip() \
        else str(reason)
    if first.endswith("."):
        first = first[:-1]
    code = _WSL_CODE_RE.search(detail)
    return "%s (%s)" % (first, code.group(0)) if code else first


# ---------------------------------------------------------- tool discovery

# rc == 0 alone is not enough and neither is "the name appears in the output":
# `wsl.exe -e mutool` with no mutool installed prints (captured 2026-11-21)
#     <3>WSL (778773 - Relay) ERROR: CreateProcessCommon:881: execvpe(mutool)
#     failed: No such file or directory
# which contains "mutool", which is how the prototype's actionable
# not-found message became unreachable on the commonest Windows setup.
# Every one of these tools prints its banner on *stderr* and exits 0, so the
# test is: rc == 0 AND a version string we recognise.
_VERSION_PATTERNS = {
    "mutool": r"mutool\s+version\s+([0-9][^\s]*)",
    "pdftoppm": r"pdftoppm\s+version\s+([0-9][^\s]*)",
    "pdfinfo": r"pdfinfo\s+version\s+([0-9][^\s]*)",
    "pdftotext": r"pdftotext\s+version\s+([0-9][^\s]*)",
    "synctex": r"synctex[^\n]*?version\s+([0-9][^\s,]*)",
}

_CANDIDATE_DIRS = {
    # Homebrew on Apple silicon and on Intel, MacPorts, then the system.
    "darwin": ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
               "/usr/bin"],
    # The system first, then the user prefixes (xplat-fix part 2, L.2b):
    # Homebrew on Linux (its installer writes its PATH line into ~/.bashrc
    # or ~/.zshrc, which a desktop session does not read) and ~/.local/bin
    # (pipx, user installs).
    "linux": ["/usr/local/bin", "/usr/bin", "/bin",
              "/home/linuxbrew/.linuxbrew/bin", "~/.local/bin"],
}
#: MacTeX's links, a macOS candidate folder for synctex only (N-b).
_TEXBIN = "/Library/TeX/texbin"
#: ~/.local/bin as the texts spell it (_folder_said).
_USER_BIN = "~/.local/bin"


def _candidate_dirs(platform_name, name):
    """The candidate folders of this system's own search for the tool
    `name` on `platform_name`, in find_tool's order: the one writer of
    them, read at call time (xplat-fix part 2, section 0S 2 and L.2b), a
    leading "~" expanded. None on Windows; on macOS /Library/TeX/texbin
    last for "synctex" only."""
    folders = [os.path.expanduser(folder) if folder.startswith("~")
               else folder for folder in _CANDIDATE_DIRS.get(platform_name,
                                                             [])]
    if platform_name == "darwin" and name == "synctex":
        folders.append(_TEXBIN)
    return folders


def _folder_said(folder):
    """A candidate folder as a text spells it: ~/.local/bin as
    "~/.local/bin", every other folder as written."""
    return _USER_BIN if folder == os.path.expanduser(_USER_BIN) else folder


def _native_search(name="mutool"):
    """Where this system's own search (find_tool, distro None) for `name`
    looks, as far as its answer can be trusted: (the PATH, the folders), in
    find_tool's order. Read at call time. This is the whole search on every
    OS: PdfPane asks no login shell (xplat-fix part 2, §L.A). On macOS the
    PATH Sublime started with holds the login profile's additions when
    Sublime's own read of the login shell succeeded."""
    return "the PATH Sublime started with", _candidate_dirs(sys.platform,
                                                            name)


def _listed(items, word):
    """"a", "a and b", "a, b and c" (`word` "and" or "or")."""
    if len(items) < 2:
        return "".join(items)
    return "%s %s %s" % (", ".join(items[:-1]), word, items[-1])


def native_search_order(name="mutool"):
    """The native search's order for `name`, as "search X", "searched on X"
    and "Searched: X" say it: "the PATH Sublime started with, then
    /usr/local/bin, /usr/bin and /bin"; the PATH alone on Windows."""
    path, folders = _native_search(name)
    folders = [_folder_said(folder) for folder in folders]
    return "%s, then %s" % (path, _listed(folders, "and")) if folders \
        else path


#: The console line of a Windows walk whose ctypes read failed, said the
#: first time only (xplat-fix part 2, section W): `_walk_fell_back` holds
#: True once it was said.
WALK_FELL_BACK = ("PdfPane: %s failed (%s); the Windows tool search falls "
                  "back to %s.")
_walk_fell_back = []


def _walk_kernel32():
    """(ctypes, a private kernel32 with use_last_error) for the walk, as
    _JobApi loads its own (never the shared windll); the seam the rows
    stand a fake kernel32 in at. Raises where there is none: off Windows
    before ctypes is imported (as _load_job_api, test_wiring's pin)."""
    if sys.platform != "win32":
        raise OSError("kernel32 is Windows only")
    import ctypes
    return ctypes, ctypes.WinDLL("kernel32", use_last_error=True)


def _fell_back(call, error, what):
    """Say the walk's first fallback, once (F.5 item 8)."""
    if not _walk_fell_back:
        _walk_fell_back.append(True)
        print(WALK_FELL_BACK % (call, "%s: %s" % (type(error).__name__,
                                                  error), what))


def _create_process_folders(name):
    """The folders Windows' CreateProcess searches the bare name `name`
    in, in its order, by the OS's own rules (xplat-fix part 2, section W):
    the folder the plugin host's image loaded from (GetModuleFileNameW),
    the current folder only when NeedCurrentDirectoryForExePathW(name)
    says so, the system folder (GetSystemDirectoryW), the 16-bit System
    folder beside the Windows folder, the Windows folder
    (GetWindowsDirectoryW), then the PATH Sublime started with. Pure: no
    spawn, the folders read at call time. Where a ctypes read fails it
    falls back -- the image's folder to sys.executable's, the current
    folder to always, the system folders to %SystemRoot%'s -- and the
    first fallback says so on the console."""
    try:
        ctypes, kernel32 = _walk_kernel32()
    except Exception as e:
        ctypes = kernel32 = None
        loaded = e
    else:
        loaded = None

    def read(call, what, fn):
        if kernel32 is None:
            _fell_back(call, loaded, what)
            return None
        try:
            return fn()
        except Exception as e:
            _fell_back(call, e, what)
            return None

    def module_file():
        buffer = ctypes.create_unicode_buffer(32768)
        if not kernel32.GetModuleFileNameW(None, buffer, 32768):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.value

    def folder_of(call):
        def fn():
            buffer = ctypes.create_unicode_buffer(32768)
            if not getattr(kernel32, call)(buffer, 32768):
                raise ctypes.WinError(ctypes.get_last_error())
            return buffer.value
        return fn

    image = read("GetModuleFileNameW", "the folder of %s" % sys.executable,
                 module_file)
    folders = [ntpath.dirname(image) if image
               else os.path.dirname(sys.executable)]
    need = read("NeedCurrentDirectoryForExePathW", "the current folder",
                lambda: bool(kernel32.NeedCurrentDirectoryForExePathW(name)))
    if need is None or need:
        folders.append(os.getcwd())
    system = read("GetSystemDirectoryW", "%SystemRoot%",
                  folder_of("GetSystemDirectoryW"))
    windows = read("GetWindowsDirectoryW", "%SystemRoot%",
                   folder_of("GetWindowsDirectoryW"))
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or ""
    if system is None and root:
        system = os.path.join(root, "System32")
    if windows is None and root:
        windows = root
    if system:
        folders.append(system)
    if windows:
        folders += [os.path.join(windows, "System"), windows]
    folders += [folder.strip('"') for folder in
                os.environ.get("PATH", "").split(os.pathsep) if folder]
    return folders


def _exec_path(name):
    """The host's PATH walk for the bare name `name`, the seam of
    spawn_sees (xplat-fix part 2, F.3 item 12): off Windows
    os.get_exec_path(); on Windows CreateProcess's own order
    (_create_process_folders)."""
    if sys.platform == "win32":
        return _create_process_folders(name)
    return os.get_exec_path()


def spawn_sees(exe):
    """The first file named like `exe` on the spawn's walk, whatever its
    mode, or None: the one writer of that walk (xplat-fix part 1, D0.1).
    An absolute path: itself when it is a file. A bare name off Windows:
    the first file of that name on os.get_exec_path(); on Windows
    CreateProcess's order (_create_process_folders), `.exe` added to a
    name without an extension. Both through _exec_path. On Windows a
    FOLDER of that name earlier on the walk stops CreateProcess (WinError
    5, Access is denied); this walk goes on to the next file and does not
    mirror that (X-WALK-DIR, v32-W1E): the launch error is then still the
    tool's, one that could not start, and with no later file the tool is
    absent. Both are true; stopping at the folder would make one
    of them lie. Pure Python, a stat per folder, never a spawn.

    A bare-name launch error does not say a tool is there: a PATH folder
    that cannot be entered gives the very text of a mode-644 tool. Read
    on the worker after such an error: no file seen means the tool is
    absent, whatever the error says. It decides only whether such an error
    is a failure, never which file a text names (xplat-fix part 2, F.2: a
    search names no file)."""
    try:
        if os.path.dirname(exe):
            return exe if os.path.isfile(exe) else None
        if sys.platform == "win32":
            name = exe if os.path.splitext(exe)[1] else exe + ".exe"
        else:
            name = exe
        for folder in _exec_path(name):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    except (OSError, ValueError):
        return None
    return None


def native_absent(names, name=None):
    """"no <names> on ..." of the native search: `names` "mutool" or
    "mutool or pdftoppm"; the folders are those of `name`, by default the
    first tool's (only "synctex" has folders of its own, and it is never
    merged)."""
    path, folders = _native_search(name or names.split(" or ")[0])
    folders = [_folder_said(folder) for folder in folders]
    if not folders:
        return "no %s on %s" % (names, path)
    return "no %s on %s or in %s" % (names, path, _listed(folders, "or"))


#: A native `-v` probe's timeout (s), read at call time (the rows' seam).
PROBE_TIMEOUT = 20
#: A native probe the OS killed (xplat-fix part 2, F.3): its words, and a
#: kill after its version was printed (T11).
KILLED = "ended by %s before it answered"
KILLED_AFTER_VERSION = "printed its version, then ended by %s"
#: A native probe that exited 126 or 127 off Windows: it started, and
#: could not run (a missing #! interpreter through env, a missing shared
#: library, a wrapper's missing program).
EXITED = "exited with code %d"
#: A native probe that ended with a Windows exit status (xplat-fix part 2,
#: F.10): an NTSTATUS error, 0xC0000000–0xFFFFFFFF with bit 28 clear (a
#: program's own exit(-n) has it set: it answered on purpose). It started,
#: and could not work: a missing DLL, a crash, a fail-fast. W2 measured the
#: three named here, with no box under Sublime's error mode 0x8001; any
#: other status is shown bare (0xC000007B too: a damaged image gives it as
#: well). The hex and its name come from _status_said alone; a probe's
#: words from _status_words, a run's ending from status_ending.
ENDED_STATUS = "ended with status %s"
STATUS = ENDED_STATUS + " before it answered"
STATUS_AFTER_VERSION = "printed its version, then " + ENDED_STATUS
STATUS_NAMES = {0xC0000135: "a missing DLL",          # STATUS_DLL_NOT_FOUND
                0xC0000005: "a crash",                # ACCESS_VIOLATION
                0xC0000409: "a crash"}                # every __fastfail
#: N2's hint (F.2): a FileNotFoundError for a file that is there. One
#: fixed text, true for every cause; never in the note key.
N2_HINT = ("; the file is there, but its #! interpreter or loader may be "
           "missing, or its #! line may end in a carriage return")
#: The stderr tail's length in a text (F.2, frozen).
TAIL_WIDTH = 200
_CONTROL_RE = re.compile("[\x00-\x1f\x7f]")


def is_windows_status(rc):
    """Is `rc` a Windows exit status (F.10): an NTSTATUS error,
    0xC0000000 <= rc <= 0xFFFFFFFF with bit 28 clear? A program's own
    exit(-n) has bit 28 set: it answered on purpose. Only Windows produces
    one; a caller asks it of a native run only (through wsl.exe a status
    is wsl.exe's own, X-WSL-STATUS)."""
    return rc is not None and 0xC0000000 <= rc <= 0xFFFFFFFF \
        and not rc & 0x10000000


def _status_said(rc):
    """A Windows exit status as every text says it, the one writer of its
    hex (0x and eight upper-case digits) and its name: "0xC0000135, a
    missing DLL", bare "0xC000007B" for a status with no name."""
    said = "0x%08X" % rc
    name = STATUS_NAMES.get(rc)
    return said + ", " + name if name else said


def _status_words(rc, version=False):
    """A Windows exit status's words for a probe (F.10): "ended with
    status 0xC0000135, a missing DLL, before it answered", bare for a
    status with no name; after a version (T11) "printed its version, then
    ended with status 0xC0000005, a crash"."""
    said = _status_said(rc)
    if version:
        return STATUS_AFTER_VERSION % said
    return STATUS % (said + "," if rc in STATUS_NAMES else said)


def status_ending(rc):
    """A native run that ended with a Windows exit status, as its ending
    (winstatus): "ended with status 0xC0000005, a crash" -- run_ending's
    and the JavaScript check's words, never the decimal 3221225477."""
    return ENDED_STATUS % _status_said(rc)


def _signal_name(number):
    """A signal's name, "SIGKILL"; "signal 999" for one this Python does
    not know."""
    try:
        return signal.Signals(number).name
    except (ValueError, TypeError):
        return "signal %d" % number


def _escaped(char):
    return {"\r": "\\r", "\t": "\\t", "\n": "\\n"}.get(
        char, "\\x%02x" % ord(char))


def _stderr_tail(err, name):
    """The stderr line a native failure's text quotes, or None (xplat-fix
    part 2, F.2, frozen): `err` read through _decode, its first non-empty
    line that is not the tool's version line, the control characters left
    escaped (a lone CR as \\r, ESC as \\x1b), cut at a word to about
    TAIL_WIDTH characters with "…". The console gets every line (the
    Reason's `detail`); a tool that warns first shows its warning here
    (X-TAIL-FIRST)."""
    text = _decode(err) if isinstance(err, bytes) else (err or "")
    pattern = _VERSION_PATTERNS.get(
        name, re.escape(name or "") + r"[^\n]*?version\s+([0-9][^\s,]*)")
    for line in text.split("\n"):
        line = line.strip()
        if not line or re.search(pattern, line, re.I):
            continue
        line = _CONTROL_RE.sub(lambda m: _escaped(m.group()), line)
        if len(line) > TAIL_WIDTH:
            cut = line[:TAIL_WIDTH - 1]
            if " " in cut:
                cut = cut[:cut.rindex(" ")]
            line = cut.rstrip(" ,;:") + "…"
        return line
    return None


def _native_argv(argv):
    """Is `argv` a native run, not one through wsl.exe? Only the name
    decides, as _Started's."""
    return ntpath.basename(str(argv[0])).lower() != "wsl.exe"


def _version_of(name, argv, timeout=None, report=None, seen=None):
    """Probe `argv -v`; return the version string, or None if it isn't the
    tool. With `report`, a list, a probe that FAILED -- timed out, killed,
    could not start for a reason other than not being there, exited
    126/127 natively off Windows, ended natively with a Windows exit
    status (F.10), or WSL itself reporting an error -- appends its short
    reason: that is not "no such tool" (find-all 8.2, v3.15); a kill or a
    status after the version was printed says so (T11). The result is the
    same either way. With `seen`, a dict, the run itself is kept there
    (rc, out, err, how), for a caller that must say why a path did not
    answer (find_tool's WSL override). `timeout` defaults to
    PROBE_TIMEOUT, read at call time."""
    if timeout is None:
        timeout = PROBE_TIMEOUT
    rc, raw_out, raw_err, how = run_raw(list(argv) + ["-v"], timeout=timeout)
    if seen is not None:
        seen.update(rc=rc, out=raw_out, err=raw_err, how=how, timeout=timeout,
                    argv=argv)
    out, err = _decode(raw_out), _decode(raw_err)
    pattern = _VERSION_PATTERNS.get(name, re.escape(name) + r"[^\n]*?version\s+([0-9][^\s,]*)")
    if report is not None:
        reason = _probe_failure(rc, raw_out, raw_err, how, timeout, name=name,
                                native=_native_argv(argv))
        if (getattr(reason, "killed", None)
                or getattr(reason, "status", None)) and re.search(
                pattern, out + "\n" + err, re.I):
            # It started and said its version, then died (T11) or ended
            # with a Windows status (F.10).
            words = _status_words(reason.status, version=True) \
                if reason.status else \
                KILLED_AFTER_VERSION % _signal_name(reason.killed)
            reason = Reason(words, detail=reason.detail, stage="run",
                            killed=reason.killed, status=reason.status,
                            tail=reason.tail)
        if reason is not None:
            report.append(reason)
            _console_stderr(name, argv, reason)
    if how is not None or rc != 0:
        return None
    m = re.search(pattern, out + "\n" + err, re.I)
    if not m:
        return None
    return "%s %s" % (name, m.group(1))


def _console_stderr(name, argv, reason):
    """The console's whole account of a native tool that started and could
    not work (xplat-fix part 2, F.2): every line it wrote to stderr (the
    Reason's `detail`), where a text quotes only the tail. SyncTeX's own
    surfaces print it there (viewer._console_detail), so its probe does
    not."""
    detail = getattr(reason, "detail", "")
    if name == "synctex" or getattr(reason, "stage", None) != "run" \
            or not detail:
        return
    print("PdfPane: %s (%s) %s; what it wrote to stderr:\n%s" % (
        name, argv[0], reason, "\n".join(
            "  " + line for line in detail.split("\n"))))


def _probe_failure(rc, out, err, how, timeout=None, name=None, native=False):
    """Why a `-v` probe failed, or None when it ran and answered (yes or
    no): a timeout (its `after`, the probe's `timeout`), a launch error
    other than "not there" (its OSError as `launch`), a kill, a native
    Windows exit status, or WSL's own UTF-16 diagnostic.

    A `native` run's (argv[0] not wsl.exe; xplat-fix part 2, F.3 item 1)
    says its stage: a launch error "start"; a kill (rc < 0) "run", KILLED
    with the signal's name; off Windows exit 126 or 127 "run" too, EXITED,
    whatever stderr says; on every OS a Windows exit status --
    is_windows_status, an NTSTATUS error (F.10; only Windows produces
    one) -- "run" too, _status_words, its `status` rc.
    Any other rc > 0, outside the status range, stays "not this tool". All
    keep the stderr line a text quotes as `tail` (_stderr_tail, `name`'s
    version line skipped) and the whole decoded stderr as `detail`.
    Through wsl.exe a kill stays the plain "exited with code %d", and a
    status reads as any other rc (wsl.exe's own; X-WSL-STATUS)."""
    if how == "timed out":
        return Reason("timed out", after=timeout)
    if how is not None:
        if "FileNotFoundError" in how:
            return None
        return Reason("could not be started",
                      launch=_strip_prefix(how, _NOT_STARTED),
                      stage="start" if native else None)
    if wsl_said(out):
        # wsl.exe's own diagnostic on stdout (find-all 8.2); stderr is not
        # read for it (review 11, F3).
        return wsl_line(out)
    if native and is_windows_status(rc):
        # A tool that started and ended with a Windows status (F.10).
        return Reason(_status_words(rc), detail=_decode(err).strip(),
                      stage="run", status=rc, tail=_stderr_tail(err, name))
    if native and rc is not None and (
            rc < 0 or (rc in (126, 127) and sys.platform != "win32")):
        words = KILLED % _signal_name(-rc) if rc < 0 else EXITED % rc
        return Reason(words, detail=_decode(err).strip(), stage="run",
                      killed=-rc if rc < 0 else None,
                      exited=rc if rc > 0 else None,
                      tail=_stderr_tail(err, name))
    if rc is not None and rc < 0:
        return "exited with code %d" % rc
    return None


def _launch_words(launch):
    """A launch error as a text says it: off Windows a FileNotFoundError
    -- the file was seen, so it is there -- gets N2's hint."""
    if sys.platform != "win32" and launch.startswith("FileNotFoundError"):
        return launch + N2_HINT
    return launch


def _permanent_words(reason):
    """The words inside a permanent failure's phrase (F.4): the launch
    text, with N2's hint; or "it <ended by SIGKILL before it answered>",
    its stderr tail after a colon when it has one."""
    launch = getattr(reason, "launch", None)
    if launch:
        return _launch_words(launch)
    tail = getattr(reason, "tail", None)
    return "it %s%s" % (reason, ": %s" % tail if tail else "")


def _key_words(reason):
    """A permanent failure's words as the note keys them: the launch text,
    or "ended by SIGKILL before it answered" -- never the hint or the
    tail, which may change between starts."""
    return getattr(reason, "launch", None) or str(reason)


def _probe_path(name, path, report, failed_inodes):
    """One absolute candidate `path` of `name` probed (xplat-fix part 2,
    section 0S 3: the candidate loop's body): its ToolSpec, or None with
    each failure appended to `report` (when a list), tagged with its stage
    -- never a path. A FileNotFoundError of the file the caller saw (its
    isfile) is a launch error: a missing #! interpreter or ELF loader.

    The one dedupe rule (F.2), here and nowhere else: a file whose
    (st_dev, st_ino) is in `failed_inodes` is skipped, and a file's inode
    is added only after a PERMANENT failure -- so on merged-/usr one
    EACCES is said once, and a file that only timed out gets its second
    chance."""
    try:
        status = os.stat(path)
        inode = (status.st_dev, status.st_ino)
    except (OSError, ValueError):
        inode = None
    if inode is not None and inode in failed_inodes:
        return None
    own, seen = [], {}
    version = _version_of(name, [path], report=own, seen=seen)
    if version:
        if report is not None:
            report.extend(own)
        return ToolSpec(name, [path], "native", version)
    how = seen.get("how") or ""
    if "FileNotFoundError" in how:
        own.append(Reason("could not be started",
                          launch=_strip_prefix(how, _NOT_STARTED),
                          stage="start"))
    if inode is not None and any(_permanent(r) for r in own):
        failed_inodes.add(inode)
    if report is not None:
        report.extend(own)
    return None


def find_tool(name, override_path=None, report=None, quiet=False,
              trouble=None, distro=None):
    """Locate `name` on one side, returning a ToolSpec or None.

    `distro` None: this system's own side -- an explicit override, or the
    bare name on the PATH Sublime started with, then the platform's
    candidate folders (`_candidate_dirs`); no login shell is asked on any
    OS (on macOS Sublime itself reads the login shell's environment when
    it starts). On Windows that is the native search only: a WSL tool for a
    Windows PDF is the tool map's cross step (resolve), never a fallback
    here. `distro` X (Windows only): WSL distribution X's own side -- its
    entry, or `wsl.exe -d X -e <name>`, X's PATH as `wsl -e` sees it (the
    tool map's R-CAND). Generalised over mutool/poppler/synctex because M4
    needs exactly the same discovery and building it twice is how the two
    drift apart.

    `report`, a list: each candidate whose probe FAILED (not "not this
    tool") adds its reason, so None with no failure in the report
    (is_failure) is "absent" -- a `file` reason is absent too -- and None
    with a failure is "failed" (find-all v3.15). The result is the same
    with or without it.

    An override is respected to the letter (_override_tool); `quiet` keeps
    its refusal line to itself (an optional tool's, _add_optional).
    `trouble`, a list: an override that is not used appends its entry
    (_override_tool).
    """
    if override_path:
        spec = _override_tool(name, override_path, report, quiet, trouble,
                              distro)
        if spec is not None:
            spec.setting = setting_label(override_path, name)
        return spec

    if distro is not None:
        argv = wsl_argv(distro, name)
        seen = {}
        version = _version_of(name, argv, report=report, seen=seen)
        if version:
            return ToolSpec(name, argv, "wsl", version)
        if report is not None:
            reason = _wsl_search_reason(name, seen, distro)
            if reason is not None:
                report.append(reason)
        return None

    # The bare name's reasons go to a list of their own first: a launch
    # error there is the tool's only when the spawn's walk sees a file of
    # that name (spawn_sees, D0.1). Without one -- a PATH folder that
    # cannot be entered gives the very text of a mode-644 tool -- it is
    # no failure: the search goes on, and with nothing found the tool is
    # absent. FileNotFoundError is no failure either, unless the walk sees
    # the file: then the tool is there and could not start -- a script
    # whose #! names a missing program, an ELF whose loader is absent
    # (the review of 172929e, F1) -- and its text is the launch error.
    # On Windows a folder of that name earlier on the walk is what
    # CreateProcess met (X-WALK-DIR); the launch text then says so, and
    # names no file.
    bare, seen = [], {}
    version = _version_of(name, [name], report=bare, seen=seen)
    how = seen.get("how") or ""
    launched = any(getattr(r, "launch", None) for r in bare)
    if launched or "FileNotFoundError" in how:
        if spawn_sees(name) is None:
            bare = [r for r in bare if not getattr(r, "launch", None)]
        elif not launched:
            bare.append(Reason("could not be started",
                               launch=_strip_prefix(how, _NOT_STARTED),
                               stage="start"))
    if report is not None:
        report.extend(bare)
    if version:
        return ToolSpec(name, [name], "native", version)

    # The candidate folders, each file through _probe_path and its one
    # dedupe rule. The bare name's file is not known (a search names no
    # file), so it is never deduped against.
    failed_inodes = set()
    for directory in _candidate_dirs(sys.platform, name):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        spec = _probe_path(name, path, report, failed_inodes)
        if spec is not None:
            return spec

    return None


def _wsl_search_reason(name, seen, distro):
    """What WSL's stderr says about the bare-name `wsl.exe -d <distro> -e
    <name>` candidate that did not answer (Q3, R3-1), as a reason, or None:
    read only when it ended by itself (`how` None) with rc != 0 and nothing
    on stdout -- the tool never ran, so the line is WSL's. An execvpe line
    (any errno) is a `file` reason: WSL ran and the file is not there or
    cannot run, which is no failure; another WSL ERROR line is a failure;
    anything else nothing (absent, as before)."""
    if seen.get("how") is not None or seen.get("rc") == 0 or seen.get("out"):
        return None
    err = without_wsl_notices(seen.get("argv"),
                              _decode(seen.get("err") or b""))   # RG1
    said = wsl_exec_failure(err)
    if said is None:
        return None
    if said[0] == "file":
        return Reason("WSL could not run %s in %s: %s" % (name, distro,
                                                          said[1]),
                      detail=err.strip(), kind="file")
    return Reason(said[1], kind="failed")


# ------------------------------------------------------- explicit tool paths
#
# The settings' tool paths (toolpath design, Round 2; the tool map's
# R-VALUE). Values are paths only, and the shape decides where the tool
# runs. On Windows, for a Windows PDF (`*_path`): a Windows path runs
# natively, a \\wsl.localhost\Y\R path runs inside Y as /R, and a bare
# /R names no distribution and is refused. For a PDF inside WSL's X (the
# `wsl_*_paths` maps, X's entry): /R and \\wsl.localhost\X\R run inside X,
# a Windows path natively, another distribution's path is refused. Every
# WSL argv carries `-d` (wsl_argv), so the backends translate PDF paths
# for the distribution the tool runs in. Off Windows a Windows path is
# refused before any probe: a Windows program cannot open the paths a
# Linux or macOS Sublime hands it.


class ToolPath(str):
    """An explicit tool path, and the setting it came from: `setting` the
    key the user wrote ("mutool_path", "wsl_mutool_paths"), `entry` the
    map's key for a `wsl_*_paths` entry (the distribution's name as he
    wrote it), `written` its value. A sibling derived from a pdftoppm path
    is one too, naming that setting and the pdftoppm the user wrote, so its
    line says where it came from (F4). A plain str is its own
    `<name>_path`."""

    def __new__(cls, path, setting, written=None, entry=None):
        self = str.__new__(cls, path)
        self.setting = setting
        self.written = path if written is None else written
        self.entry = entry
        return self


def setting_label(path, name):
    """How a line names the setting `path` came from: "mutool_path", or
    "wsl_mutool_paths' Debian entry" for a map's entry (the tool map's
    R-TEXT example). A plain str is its own `<name>_path`."""
    setting = str(getattr(path, "setting", name + "_path"))
    entry = getattr(path, "entry", None)
    if entry is not None:
        return "%s' %s entry" % (setting, entry)
    return setting


class ScratchCopy(str):
    """The host path of print_copy's copy in print_scratch's folder, and
    its `tool_path` there. The file is PdfPane's own, in the distribution
    that has just named itself (print_scratch's echo, run with the tool's
    own `-d`), so Backend.path hands the tool `tool_path` as it is: no
    document check (F15 rig F1). Read by attribute, as
    a module reload of renderer leaves an in-flight print's object of the
    old class."""

    def __new__(cls, host, tool_path):
        self = str.__new__(cls, host)
        self.tool_path = tool_path
        return self


#: A Save As's own folder in WSL's /tmp (repaired-saveas WS-4): its name's
#: prefix, the two files it ever holds, and the age past which a scratch
#: start sweeps one (minutes).
SAVEAS_SCRATCH_PREFIX = "pdfpane-saveas-"
SAVEAS_SCRATCH_COPY = "copy.pdf"
SAVEAS_SCRATCH_WHOLE = "whole.pdf"
SAVEAS_SWEEP_MIN = 15
#: What a read-back that does not match the scratch's own digest says.
READ_BACK_SAID = ("the copy read back from WSL did not match what was "
                  "written there")


def read_back(source, dest, size, sha):
    """WS-4 step 4: `source` (the scratch's result, by its host path) copied
    to `dest` (the Save As's whole-file path in TEMP), hashed as it is read;
    its size and sha256 must be `size` and `sha`, the digest WSL read of it
    (F4). On a mismatch, or any error, `dest` is deleted and it raises."""
    digest = hashlib.sha256()
    got = 0
    try:
        with open(source, "rb") as src, open(dest, "wb") as out:
            for chunk in iter(lambda: src.read(1 << 20), b""):
                digest.update(chunk)
                got += len(chunk)
                out.write(chunk)
        if got != size or digest.hexdigest() != sha:
            raise RendererError(READ_BACK_SAID)
    except BaseException:
        try:
            os.unlink(dest)
        except OSError:
            pass
        raise


def beside(path, name):
    """The file `name` in the folder of the print chain's copy `path`: a
    ScratchCopy's sibling a ScratchCopy too, each of its two paths with
    its own leaf swapped (the host's a \\wsl.localhost path on Windows,
    the tool's WSL's), any other path's a plain path. Read by attribute,
    as ScratchCopy is."""
    tool = getattr(path, "tool_path", None)
    if tool is None:
        return os.path.join(os.path.dirname(path), name)

    def swapped(p):
        cut = max(p.rfind("/"), p.rfind("\\"))
        return p[:cut + 1] + name
    return ScratchCopy(swapped(path), swapped(tool))


def is_wsl_override(path):
    r"""Is an explicit tool path one PdfPane runs inside WSL? On Windows only:
    a WSL UNC path (\\wsl$ or \\wsl.localhost, either slash or behind
    \\?\UNC\, any distro -- _override_tool compares the distro), or a path
    starting with "/" that is not a Windows program (ending in .exe).
    Spawns nothing and touches no filesystem: the settings' plans ask it on
    the UI thread (F13)."""
    if sys.platform != "win32":
        return False
    if _wsl_unc(path):
        return True
    return path.startswith("/") and not path.lower().endswith(".exe")


def sibling_paths(pdftoppm, names):
    """{name: path} for the Poppler tools beside `pdftoppm` (the one Poppler
    key there is): on its own side. A WSL path's siblings are derived inside
    WSL (a UNC path translated first, F3) and not looked for -- find_tool
    probes each there, and says what fails; a native path's are the files
    that exist beside it, as before."""
    if _wsl_unc(pdftoppm):
        # Spelled as it is, so each still names its distribution (the tool
        # map's R-VALUE: a bare /R in pdftoppm_path names none).
        cut = max(pdftoppm.rfind("/"), pdftoppm.rfind("\\"))
        return {name: pdftoppm[:cut + 1] + name for name in names}
    if is_wsl_override(pdftoppm):
        directory = posixpath.dirname(win_to_wsl(pdftoppm))
        return {name: posixpath.join(directory, name) for name in names}
    directory = os.path.dirname(pdftoppm)
    suffix = ".exe" if pdftoppm.lower().endswith(".exe") else ""
    found = {}
    for name in names:
        sibling = os.path.join(directory, name + suffix)
        if os.path.isfile(sibling):
            found[name] = sibling
    return found


#: A trouble entry's fields (R3-1): a plain tuple -- it crosses a vouched
#: reload (viewer.carry_backend) -- read by these indices.
ENTRY_NAME, ENTRY_SETTING, ENTRY_WRITTEN, ENTRY_LINE, ENTRY_KIND = range(5)
#: A mutool that could not run JavaScript, for any reason (F12, Re-check R7).
JS_CHECK = "failed its JavaScript check"
#: The one pointer to PdfPane: Status, where a tool's trouble is said in
#: full (R3-7; design status-report rev 3.1, F-K): its users write
#: ' -- ' + SEE_STATUS.
SEE_STATUS = 'see "PdfPane: Status"'
#: The words of a WSL that could not be asked at all (its own UTF-16
#: diagnostic), written once (R3-1, Re-check R9).
WSL_NOT_ASKED = "WSL could not be asked for %s"
#: A probe PdfPane's own timeout stopped, written once (Re-check R9): a
#: WSL place's words, and every trouble line's.
STOPPED_AFTER = "PdfPane stopped its probe after %g s"
#: The native place's FAILED words, naming the tool (xplat-fix part 2,
#: F.3 item 10): "PdfPane stopped its probe of mutool after 20 s".
STOPPED_OF = "PdfPane stopped its probe of %s after %g s"
#: A native tool that started and could not work, its short form.
NOT_USED_SHORT = "%s could not be used"
#: A tool that did not answer, written once (R3-2, F5).
DID_NOT_ANSWER = "%s did not answer"
#: A set path that is not used, its short form, written once (R3-2; the
#: tool map's bar line says it too).
DOES_NOT_WORK = "%s does not work"
#: A set path, or this system's own tool (D0's UNSTARTABLE), that could
#: not be started: its short form, written once (tool_trouble's and the
#: verdict's, through unstartable_short for a tool).
NOT_STARTED_SHORT = "%s could not be started"
#: A Poppler tab's note on the bar, written once (master's note, and the
#: tool map's bar line on Windows).
VIEW_ONLY = "view only (%s)"
#: When discovery looks again (R3-2, F1): only its key -- "backend" and the
#: mutool and Poppler overrides -- re-runs it, and a restart has no
#: hand-over of a backend that was not found.
LOOK_AGAIN = ('PdfPane looks again when "backend", "mutool_path" or '
              '"pdftoppm_path" changes, or at a restart of Sublime.')
#: The same on Windows, where the tool map's maps feed it too: each place
#: looks again when a setting it reads changes (R-LOOK), at a restart, and
#: at no other time.
LOOK_AGAIN_WINDOWS = ('PdfPane looks again when "backend" or a tool path it '
                      'reads ("mutool_path", "pdftoppm_path", '
                      '"wsl_mutool_paths", "wsl_pdftoppm_paths") changes, or '
                      'at a restart of Sublime.')
#: When synctex is looked for again (R3-2, Re-check R5): a change of
#: "synctex" or "synctex_path" drops its cache (forget_synctex; since hue
#: rev3 F9 no other setting does), and it is probed at its next use.
SYNCTEX_LOOK_AGAIN = ("PdfPane looks for synctex again at its next use after "
                      '"synctex" or "synctex_path" changes, or after a '
                      "restart of Sublime.")
#: The same on Windows, where "wsl_synctex_paths" feeds it too.
SYNCTEX_LOOK_AGAIN_WINDOWS = (
    "PdfPane looks for synctex again at its next use after \"synctex\", "
    '"synctex_path" or "wsl_synctex_paths" changes, or after a restart of '
    "Sublime.")


def look_again():
    """LOOK_AGAIN as this platform has it."""
    return LOOK_AGAIN_WINDOWS if sys.platform == "win32" else LOOK_AGAIN


def synctex_look_again():
    """SYNCTEX_LOOK_AGAIN as this platform has it."""
    return SYNCTEX_LOOK_AGAIN_WINDOWS if sys.platform == "win32" \
        else SYNCTEX_LOOK_AGAIN


def override_line(name, path, why, kind="refused"):
    """The one line an explicit path that is not used prints, for each of
    its kinds (R3-1): whose setting it is, `why` (each true), and -- for a
    path that is the problem, `refused` or `unstartable` -- the shared
    remedy. `failed` carries no remedy (it is asked again); `wsl_said`
    takes WSL's Reason as `why` and says WSL's own words; `unstartable`
    takes the launch error as `why`; `broken` (xplat-fix part 2: it
    started, then was killed, exited 126/127 or ended with a Windows
    status) takes its run words, "it ended by SIGKILL before it answered".
    An explicit path is respected to the letter -- naming one and getting
    a different binary would be its own surprise -- but never in silence:
    a typo in mutool_path used to demote the package to Poppler with
    nothing said anywhere, and this is the one discovery failure a user
    can correct."""
    setting = getattr(path, "setting", name + "_path")
    written = getattr(path, "written", path)
    label = setting_label(path, name)
    if setting in (name + "_path", "wsl_%s_paths" % name):
        subject = "%s is set to %r" % (label, str(path))
    else:
        subject = "%s, beside %s (%r), is %r" % (name, label, str(written),
                                                 str(path))
    if kind == "wsl_said":
        return "PdfPane: %s, and %s: %s." % (subject, WSL_NOT_ASKED % "it",
                                             wsl_text(why))
    if kind == "unstartable":
        why = "%swhich could not be started (%s)" % (
            "a path inside WSL, " if is_wsl_override(str(path)) else "", why)
    if kind == "broken":
        why = "which could not be used (%s)" % why
    if kind in ("refused", "unstartable", "broken"):
        # The remedy names the palette command on every OS (R-TEXT's "entry
        # wrong": "Fix or clear <setting> (PdfPane: Choose the tools...)"),
        # for the tools it chooses: mutool and synctex, never Poppler's (his
        # "Leave it out"; the re-review's R2-1). On Windows "auto" may well
        # go on to the other side's tool (the tool map's R-AUTO: a wrong
        # entry counts as absent), so the line promises nothing about a
        # fallback there; elsewhere there is no other side.
        choose = " (%s)" % CHOOSE_TOOLS if name in ("mutool", "synctex") \
            else ""
        never = "" if sys.platform == "win32" else \
            "; PdfPane will not fall back to a different %s" % name
        return ("PdfPane: %s, %s. Fix or clear that setting%s%s."
                % (subject, why, choose, never))
    return "PdfPane: %s, %s." % (subject, why)


# WSL's own line when the file could not be run (rig 'Toolpath F2
# (c91308f)', bytes from Windows): "<3>WSL (3961526 - Relay) ERROR:
# CreateProcessCommon:881: execvpe(/usr/bin/nope) failed: No such file or
# directory" -- WSL started, and the FILE is the problem.
_WSL_EXEC_RE = re.compile(
    r"ERROR: CreateProcess\w*:\d+: execvpe\((.*)\) failed: (.+)$", re.M)


def wsl_exec_failure(err):
    """What WSL's stderr says about a run it could not make: ("file",
    reason) when the file could not be executed (WSL's own strerror),
    ("wsl", line) when WSL itself said it failed (_WSL_LAUNCH_RE), else
    None. Read for a WSL override and for find_tool's bare-name WSL
    candidate (Q3), each with rc != 0 and nothing on stdout: the tool never
    ran, so this is WSL's text, not the tool's (review 11's
    F3 kept stderr out of _probe_failure for that reason)."""
    found = _WSL_EXEC_RE.search(err or "")
    if found:
        return "file", found.group(2).strip()
    found = _WSL_LAUNCH_RE.search(err or "")
    if found:
        start = found.start()
        end = err.find("\n", start)
        return "wsl", err[start:end if end >= 0 else len(err)].strip()
    return None


def _wsl_failure_why(name, seen, own, distro):
    """Why a WSL override did not answer `-v` in `distro`, each reason
    true (R2-1): WSL itself not started (never a claim about the file), the
    file not run (WSL's own reason), or a program that ran and is not the
    tool. A failure of WSL's goes into `own`, the probe's report; the
    line's kind is entry_kind's over `own`. Returns (why, otherwise):
    `otherwise` the kind when `own` holds no failure -- "unstartable" for a
    file WSL could not run for a reason other than its not being there
    (Re-check R2, the twin of a native launch error), else "refused"."""
    rc, out, err, how = (seen.get(k) for k in ("rc", "out", "err", "how"))
    if how == "timed out":
        # PdfPane's own timeout stopped it; not a claim about WSL (T6).
        return ("a path inside WSL, and " + STOPPED_AFTER % seen["timeout"],
                "refused")
    if how is not None:
        # run_raw's own words, once: "could not be started: <the OSError>"
        # -- wsl.exe itself did not start (C3-1).
        return ("a path inside WSL, but WSL could not be started: %s"
                % _strip_prefix(how, _NOT_STARTED), "refused")
    if wsl_said(out):
        line = wsl_line(out)
        own.append(line)
        return ("a path inside WSL, but WSL could not be started: %s" % line,
                "refused")
    if rc != 0 and not out:
        said = wsl_exec_failure(_decode(err))
        if said is not None and said[0] == "file":
            if said[1] != "No such file or directory":
                return "WSL: %s" % said[1], "unstartable"
            return ("a path inside WSL; WSL could not run it in %s: %s"
                    % (distro, said[1]), "refused")
        if said is not None:
            own.append(said[1])
            return ("a path inside WSL, but WSL could not be started: %s"
                    % said[1], "refused")
    if rc == 0:
        return ("a path inside WSL, which runs in %s, but is not %s"
                % (distro, name), "refused")
    killed = _probe_killed(rc, wsl=True)
    if killed:
        if rc > 0:
            # A failure, not "no such tool" (C3-3): _probe_failure counts
            # only a native kill, rc < 0, and has reported that one.
            own.append("exited with code %d" % rc)
        return "a path inside WSL, " + killed, "refused"
    return ("a path inside WSL, which does not run as %s in %s"
            % (name, distro), "refused")


#: run_raw's launch error starts with this, the OSError after it.
_NOT_STARTED = "could not be started: "


def _strip_prefix(text, prefix):
    return text[len(prefix):] if text.startswith(prefix) else text


def _probe_killed(rc, wsl):
    """Why a probe that ended with `rc` did not answer, when rc says a kill
    stopped it -- never a claim about the file (toolpath C3-3) -- else None.
    Natively a kill is rc < 0 and nothing else is. Through wsl.exe, rc says
    nothing reliable about a signal (run_reason): wsl.exe returns 9 for a
    SIGKILL (an OOM kill) and 15 for a SIGTERM, which a program could also
    exit with, so the line says what WSL's status means, not that it was
    one."""
    if rc is not None and rc < 0:
        return "whose probe was killed by signal %d before it answered" % -rc
    if wsl and rc in (9, 15):
        return ("whose probe ended with exit %d before it answered, which is "
                "how WSL reports a kill" % rc)
    return None


def _windows_path(path):
    """A drive path or a UNC path: one only Windows can run."""
    return bool(_DRIVE_RE.match(path) or path.startswith("\\")
                or _wsl_unc(path))


def _off_windows_why(name):
    """Why a Windows path is refused here, for the platform Sublime runs on
    (R2-4, F5)."""
    if sys.platform == "darwin":
        return ("a Windows path; Sublime runs on macOS here: give %s's path "
                "on this Mac (e.g. /opt/homebrew/bin/%s)" % (name, name))
    if "microsoft" in platform.release().lower():
        return ("a Windows path; Sublime runs inside WSL here, where a "
                "Windows program cannot open PdfPane's paths: give %s's path "
                "inside WSL (e.g. /usr/bin/%s)" % (name, name))
    return ("a Windows path; Sublime runs on Linux here: give %s's path on "
            "this system (e.g. /usr/bin/%s)" % (name, name))


def _override_tool(name, path, report, quiet, trouble=None, distro=None):
    """find_tool for an explicit path, its shapes in R-VALUE's order (the
    tool map): `distro` None for this system's side (`*_path`), X for WSL
    distribution X's entry (`wsl_*_paths[X]`). It keeps its own report
    (F1) -- appended to the caller's when one is given -- so its line can
    tell WSL failing from the file failing.

    `path` may be a ToolPath, for its line; a spec gets the plain text: a
    str subclass in an argv would stop the backend crossing a reload
    (toolpath F-A, viewer._require_plain). A path not used appends its
    trouble entry to `trouble` (R3-1): (name, setting, written, line,
    kind), plain strs -- the setting as setting_label names it -- its kind
    entry_kind's over `own` -- the data the probe's state is read from --
    and its line override_line's. `quiet` (an optional tool) appends
    none."""
    own = []
    text = str(path)

    def refused(why, otherwise="refused", native=False):
        if report is not None:
            report.extend(own)
        kind = entry_kind(own, otherwise, native=native)
        if kind == "wsl_said":
            # WSL's own words, not the why (Re-check R10).
            why = next(r for r in own if reason_kind(r) == "wsl_said")
        line = override_line(name, path, why, kind)
        if not quiet:
            print(line)
            if trouble is not None:
                trouble.append((
                    name, setting_label(path, name),
                    str(getattr(path, "written", path)), str(line), kind))
        return None

    def found(spec):
        if report is not None:
            report.extend(own)
        return spec

    if sys.platform != "win32":
        if _windows_path(text):
            return refused(_off_windows_why(name))
    else:
        unc = _wsl_unc(text)
        argv = None
        if unc:
            named = unc.group(1)
            if distro is not None and named.casefold() != distro.casefold():
                return refused(
                    "which names a %s inside WSL's %s, which cannot read %s's "
                    "files" % (name, named, distro))
            argv = wsl_argv(named, _unc_rest(unc))
        elif is_wsl_override(text):
            if distro is None:
                # A path inside WSL that names no distribution (R-VALUE):
                # nothing here says which one it would run in.
                return refused(
                    "a path inside WSL that names no distribution: give it "
                    "as \\\\wsl.localhost\\<distribution>%s"
                    % text.replace("/", "\\"))
            argv = wsl_argv(distro, text)
        if argv is not None:
            seen = {}
            version = _version_of(name, argv, report=own, seen=seen)
            if version:
                return found(ToolSpec(name, argv, "wsl", version))
            why, otherwise = _wsl_failure_why(name, seen, own,
                                              argv_distro(argv))
            return refused(why, otherwise)
        if _MNT_RE.match(text):
            # A Windows program seen from WSL (F10): run through wsl.exe it
            # would be handed /mnt/... PDF paths it cannot open.
            return refused("a Windows program seen from WSL; give its "
                           "Windows path: %s" % wsl_to_win(text))
    seen = {}
    version = _version_of(name, [text], report=own, seen=seen)
    if version:
        return found(ToolSpec(name, [text], "native", version))
    return refused(_native_failure_why(name, seen, own), native=True)


def _native_failure_why(name, seen, own):
    """Why a native explicit path did not answer `-v`, each reason true:
    PdfPane's own timeout (checked first: rc is -1 for every timeout,
    _Started.collect, T6), a launch error other than "not there" -- only
    the OSError, override_line's `unstartable` says the rest (Re-check R2)
    -- a run that started and could not work (a kill, exit 126/127 off
    Windows, a Windows exit status: its words, override_line's `broken`
    says the rest; xplat-fix part 2, F.10), or a program that is not the
    tool."""
    if seen.get("how") == "timed out":
        return "and " + STOPPED_AFTER % seen["timeout"]
    launch = next((r.launch for r in own if getattr(r, "launch", None)), None)
    if launch:
        return launch
    ran = next((r for r in own if getattr(r, "stage", None) == "run"), None)
    if ran is not None:
        return _permanent_words(ran)
    return (_probe_killed(seen.get("rc"), wsl=False)
            or "which does not run as %s" % name)


# --------------------------------------------------------- path translation

_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$", re.S)
_WSL_UNC_RE = re.compile(
    r"^[\\/]{2}(?:wsl\$|wsl\.localhost)[\\/]([^\\/]+)(?:[\\/](.*))?$",
    re.I | re.S)
_MNT_RE = re.compile(r"^/mnt/([A-Za-z])(?:/(.*))?$", re.S)


def _wsl_unc(path):
    r"""The match of a WSL UNC path -- \\wsl$\<distro>\... or
    \\wsl.localhost\..., either slash, or behind \\?\UNC\ (toolpath C3-4)
    -- group 1 the distro, group 2 the rest; else None."""
    return _WSL_UNC_RE.match(_strip_long_prefix(path))


def _unc_rest(match):
    """The POSIX path inside its distribution of a _wsl_unc `match`."""
    return "/" + (match.group(2) or "").replace("\\", "/").lstrip("/")


#: The location of every path off WSL (R-LOC): this system's own side --
#: on Windows its drives and shares, off Windows everything.
NATIVE = ""


def location(path):
    r"""A file's location (the tool map's R-LOC), pure -- it spawns nothing
    and touches no file: on Windows, (the casefold name, the name as
    spelled) of WSL distribution X for \\wsl.localhost\X\... or
    \\wsl$\X\..., either slash, behind \\?\UNC\, any case; else (NATIVE,
    "") -- a drive letter (mapped, subst: X-MAP-SPELLING), a network
    share, and off Windows every path. A SyncTeX's location is its
    PDF's."""
    if sys.platform != "win32" or not path:
        return NATIVE, ""
    unc = _wsl_unc(path)
    if unc is None:
        return NATIVE, ""
    return unc.group(1).casefold(), unc.group(1)


def on_share(path):
    r"""Is `path` on a network share (\\server\share, not WSL's), on
    Windows: a place WSL cannot reach (R-CROSS, RL4)?"""
    if sys.platform != "win32" or not path:
        return False
    plain = _strip_long_prefix(path)
    return plain.startswith(("\\\\", "//")) and _wsl_unc(plain) is None


def share_root(path):
    r"""`path`'s \\server\share, casefolded with backslashes, where
    on_share(path); else None. Two paths with one root are on one share:
    the .tex's menu row stats a PDF candidate only on the .tex's own
    (openinpdf rev 3, row 4, attack M4)."""
    if not on_share(path):
        return None
    parts = [p for p in _strip_long_prefix(path).replace("/", "\\")
             .split("\\") if p]
    return ("\\\\" + "\\".join(parts[:2])).casefold()


def _strip_long_prefix(path):
    r"""Drop the \\?\ / \\?\UNC\ escape that makes a path >260 chars legal
    (UNC in any case, as Windows reads it)."""
    if path[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def win_to_wsl(path):
    r"""Translate a host path into something a Linux binary can open.

    Handles the four shapes a Sublime user actually produces:
      C:\Users\x\a.pdf              -> /mnt/c/Users/x/a.pdf
      \\wsl$\Ubuntu\home\x\a.pdf    -> /home/x/a.pdf
      \\wsl.localhost\Ubuntu\...    -> /...
      \\?\C:\very\long\...          -> /mnt/c/very/long/...
    A POSIX path is returned unchanged, so this is safe to call on both
    sides. Anything else UNC is a real share that WSL cannot see without a
    mount, and saying so beats handing mutool a path it will reject.

    The \\wsl$ forms assume the distro in the path is the one our tools run
    in; translating across distros is not something we can do from here.
    For a document doc_path checks that assumption first (R-GUARD): this
    stays pure, for tool paths, sibling_paths and w1_trigger.
    """
    # A WSL UNC path first, either slash: "//wsl.localhost/..." starts
    # with "/" too (toolpath F6).
    m = _wsl_unc(path)
    if m:
        return _unc_rest(m)

    if path.startswith("/"):
        return path

    path = _strip_long_prefix(path)

    if path.startswith("\\\\"):
        raise Said(
            "cannot use the UNC path %s from WSL: map it to a drive letter, "
            "or copy the PDF somewhere local." % path)

    m = _DRIVE_RE.match(path) or _DRIVE_RE.match(os.path.abspath(path))
    if not m:
        return path.replace("\\", "/")
    return "/mnt/%s/%s" % (m.group(1).lower(), m.group(2).replace("\\", "/"))


def wsl_to_win(path, distro=None):
    r"""Translate a WSL path back for Windows -- M4 needs it for synctex.

      /mnt/c/Users/x/a.tex -> C:\Users\x\a.tex
      /home/x/a.tex        -> \\wsl.localhost\<distro>\home\x\a.tex

    synctex records the path in whatever namespace it compiled in, so a user
    who builds inside WSL gets the second form back and Sublime has to be
    handed a UNC path to open it. Without a distro name that mapping does not
    exist, so we say so rather than return something that silently fails to
    open.
    """
    if not path.startswith("/"):
        return _strip_long_prefix(path)

    m = _MNT_RE.match(path)
    if m:
        rest = (m.group(2) or "").replace("/", "\\")
        return "%s:\\%s" % (m.group(1).upper(), rest)

    if distro:
        return "\\\\wsl.localhost\\%s%s" % (distro, path.replace("/", "\\"))

    raise Said(
        "%s lives inside WSL; a distro name is needed to build the "
        "\\\\wsl.localhost path Windows can open." % path)


#: How long the cross step's one spawn in WSL's default distribution may
#: take (default_distro_tool).
DISTRO_ASK_TIMEOUT = 20
#: What an answer of that spawn that does not name the default
#: distribution says (F15 C5's words) -- an empty answer, anything that is
#: not one name, an exit that is not WSL's own diagnostic.
NOT_NAMED = "WSL did not name its default distribution"


def _a_distro_name(text):
    """Is `text` one distribution's name: one line, no whitespace or
    control character in it?"""
    return bool(text) and text.isprintable() and not any(
        c.isspace() for c in text)


#: The language-free marks of the wsl.exe answers that say no WSL tool can
#: run at all (the tool map's R-VERDICT whitelist, W5): no distribution
#: installed, the one asked for not installed, virtualisation off, and the
#: code-less "not installed" by its link. Every other diagnostic of
#: wsl.exe's is a failure: unknown, never "none".
WSL_UNAVAILABLE_MARKS = ("WSL_E_DEFAULT_DISTRO_NOT_FOUND",
                         "WSL_E_DISTRO_NOT_FOUND",
                         "HCS_E_HYPERV_NOT_INSTALLED",
                         "aka.ms/wslinstall")


def wsl_unavailable(reason):
    """Is `reason` (a probe's) wsl.exe's own answer that WSL cannot run a
    tool here at all -- one of WSL_UNAVAILABLE_MARKS in WSL's own bytes
    (R-VERDICT's whitelist)?"""
    if reason_kind(reason) != "wsl_said":
        return False
    detail = "%s\n%s" % (getattr(reason, "detail", "") or "", reason)
    return any(mark in detail for mark in WSL_UNAVAILABLE_MARKS)


#: The one shell line of the cross step's spawn: the default distribution's
#: name, then where its PATH has the tool. No quotes: it crosses a Windows
#: command line (print_scratch's rule).
_DEFAULT_TOOL_SH = "echo $WSL_DISTRO_NAME; command -v %s"


def default_distro_tool(name, report=None):
    """The cross step of a Windows PDF (the tool map's R-CROSS): one spawn
    in WSL's default distribution D, `wsl.exe -e /bin/sh -c 'echo
    $WSL_DISTRO_NAME; command -v <name>'`, on a worker. Returns (D, path):
    D's name and the absolute path its PATH has for `name` ('' when none),
    or ("", "") when it could not be told -- with `report`, the reason
    then: wsl.exe's own diagnostic (a `wsl_said` Reason, which
    wsl_unavailable may call definite), a timeout, a launch error, or
    NOT_NAMED. No wsl.exe at all is no reason: no WSL tool, absent."""
    rc, raw_out, raw_err, how = run_raw(
        ["wsl.exe", "-e", "/bin/sh", "-c", _DEFAULT_TOOL_SH % name],
        timeout=DISTRO_ASK_TIMEOUT)
    reason = None
    if how == "timed out":
        reason = Reason("timed out", after=DISTRO_ASK_TIMEOUT)
    elif how is not None:
        if "FileNotFoundError" in how:
            return "", ""
        launch = _strip_prefix(how, _NOT_STARTED)
        reason = Reason("wsl.exe could not be started: %s" % launch,
                        launch=launch)
    elif wsl_said(raw_out):
        reason = wsl_line(raw_out)
    else:
        lines = [line.strip() for line in _decode(raw_out).splitlines()]
        distro = lines[0] if lines else ""
        if _a_distro_name(distro):
            path = lines[1] if len(lines) > 1 else ""
            # `command -v` with nothing there prints nothing and exits 1:
            # D answered, and has none.
            if rc == 0 and path.startswith("/"):
                return distro, path
            if rc in (0, 1) and not path:
                return distro, ""
        reason = Reason(NOT_NAMED, "exit %s, stdout %r, stderr %r"
                        % (rc, raw_out, without_wsl_notices(
                            ["wsl.exe"], _decode(raw_err))))      # RG1
    if report is not None:
        report.append(reason)
    return "", ""


def doc_path(path, spec):
    """A document's path as `spec`, a WSL tool, opens it (the tool map's
    R-GUARD; F15's checked translator, now a pure check): win_to_wsl's for
    every path but a WSL UNC; a WSL UNC of the distribution the tool runs
    in (its argv's `-d`, casefold) as the path inside it. A WSL UNC of
    another distribution cannot reach the tool by R-LOC and R-VALUE -- a
    PDF goes only to its location's tools -- so meeting one is a PdfPane
    bug, said as one and with nothing run."""
    unc = _wsl_unc(path)
    if unc is None:
        return win_to_wsl(path)
    named = unc.group(1)
    runs_in = getattr(spec, "distro", None)
    if runs_in is None or named.casefold() == runs_in.casefold():
        return _unc_rest(unc)
    raise RendererError(
        "PdfPane handed a file of %s to the %s in %s -- a PdfPane bug, "
        "nothing was run" % (named, getattr(spec, "name", "tool"), runs_in))


# ------------------------------------------------------------- PNG plumbing

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_size(png_bytes):
    """(width, height) from the IHDR chunk."""
    if len(png_bytes) < 24 or not png_bytes.startswith(_PNG_SIG):
        raise RendererError("not a PNG")
    return struct.unpack(">II", png_bytes[16:24])


def split_pngs(blob):
    """Split a stream of concatenated PNGs into a list of PNGs.

    pdftoppm writing to stdout for a page range emits one PNG after another
    with no separator, and so does `mutool draw -o -`. Splitting on the
    signature alone would misfire if those eight bytes turned up inside
    compressed image data, so walk the chunk lengths to the IEND instead.
    """
    out = []
    start = blob.find(_PNG_SIG)
    while start >= 0:
        pos = start + len(_PNG_SIG)
        end = None
        while pos + 8 <= len(blob):
            length = struct.unpack(">I", blob[pos:pos + 4])[0]
            tag = blob[pos + 4:pos + 8]
            pos += 8 + length + 4
            if tag == b"IEND":
                end = pos
                break
        if end is None or end > len(blob):
            break
        out.append(blob[start:end])
        start = blob.find(_PNG_SIG, end)
    return out


def encode_png(png_bytes):
    """PNG bytes -> data: URL. ~0.4 ms for a 75 KB page.

    Phantoms load images from data: URLs only -- file:// and res:// are
    silently ignored -- so this is not an optimisation, it is the only way
    a page reaches the screen.
    """
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


# The paper a raster shows (png_paper): the modal colour of a grid of this
# many columns and rows of cell centres, in levels of PAPER_LEVEL a channel.
PAPER_GRID = (24, 32)
PAPER_LEVEL = 16
# png_paper feeds zlib at most _PNG_FEED bytes of the IDAT at a time and takes
# at most _PNG_PIECE bytes of rows out of it at a time. Both bound: MuPDF
# writes a raster as ONE IDAT, and fed whole, every piece taken out copied
# the rest of it into `unconsumed_tail` (the review's F2: 579 ms and 92 MB
# on a 45.6 MB PNG).
_PNG_FEED = 1 << 16
_PNG_PIECE = 1 << 18


def png_paper(png):
    """(r, g, b): the paper a PNG shows -- the mean colour of the modal
    bucket (PAPER_LEVEL a channel) of a PAPER_GRID of cell centres -- or
    None where it cannot be read cheaply.

    What the marks' bands are picked by, page by page (Viewer.page_paper).
    Cheap because MuPDF writes every row unfiltered (filter byte 0; measured
    on 1.23.10 and 1.28.5, mutool draw with and without -I and the tint
    script's saveAsPNG): a sampled row is its own pixels. The IDAT is fed
    in slices of _PNG_FEED and its rows taken out in pieces of _PNG_PIECE,
    dropped as they are read, so memory stays under a megabyte whatever the
    raster's size, and the read stops at the last sampled row. A filtered
    row (Poppler's pdftoppm filters adaptively), an
    interlaced PNG or one that is not 8-bit RGB or RGBA, and a damaged one
    give None.
    """
    try:
        if not png.startswith(_PNG_SIG):
            return None
        view = memoryview(png)
        inflate = zlib.decompressobj()
        stride = bpp = cols = wanted = None
        counts, buffered, row = {}, bytearray(), 0
        i = len(_PNG_SIG)
        while i + 8 <= len(png):
            length, tag = struct.unpack(">I4s", png[i:i + 8])
            data = view[i + 8:i + 8 + length]
            i += 12 + length
            if tag == b"IHDR":
                width, height, depth, ctype, _c, _f, interlace = struct.unpack(
                    ">IIBBBBB", data[:13])
                bpp = {2: 3, 6: 4}.get(ctype)
                if depth != 8 or bpp is None or interlace or not width \
                        or not height:
                    return None
                stride = width * bpp + 1
                across, down = PAPER_GRID
                cols = sorted({min(width - 1, int((k + 0.5) * width / across))
                               for k in range(across)})
                wanted = sorted({min(height - 1, int((k + 0.5) * height / down))
                                 for k in range(down)})
            elif tag == b"IDAT" and stride:
                for start in range(0, len(data), _PNG_FEED):
                    feed = data[start:start + _PNG_FEED]
                    while True:
                        out = inflate.decompress(feed, _PNG_PIECE)
                        feed = inflate.unconsumed_tail      # <= _PNG_FEED
                        buffered += out
                        while len(buffered) >= stride:
                            if row == wanted[0]:
                                if buffered[0] != 0:
                                    return None             # a filtered row
                                for x in cols:
                                    at = 1 + x * bpp
                                    pixel = bytes(buffered[at:at + 3])
                                    counts[pixel] = counts.get(pixel, 0) + 1
                                wanted.pop(0)
                                if not wanted:
                                    return _modal_colour(counts)
                            # Every whole row before the next one sampled.
                            skip = max(1, min(len(buffered) // stride,
                                              wanted[0] - row))
                            del buffered[:skip * stride]
                            row += skip
                        if not feed and len(out) < _PNG_PIECE:
                            break
            elif tag == b"IEND":
                break
        return None                                     # the rows ran out
    except (struct.error, zlib.error, ValueError, IndexError):
        return None


def _modal_colour(counts):
    """The mean colour of the most counted bucket of `counts` (pixel bytes
    -> count), PAPER_LEVEL a channel; the first such bucket on a tie."""
    buckets = {}
    for pixel, n in counts.items():
        key = tuple(c // PAPER_LEVEL for c in pixel)
        total, sums = buckets.get(key, (0, (0, 0, 0)))
        buckets[key] = (total + n,
                        tuple(s + c * n for s, c in zip(sums, pixel)))
    total, sums = max(buckets.values(), key=lambda entry: entry[0])
    return tuple(int(round(s / float(total))) for s in sums)


def solid_png(rgb):
    """A 1x1 PNG of one colour, as a data: URL.

    Stretched by width/height attributes this becomes a page-sized
    placeholder. minihtml reserves a declared box even for an image it cannot
    decode, so placeholders hold the document's total height constant
    whichever pages happen to be resident, and the scrollbar never jumps.
    """
    raw = bytes([0]) + bytes(rgb)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (_PNG_SIG +
           chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    return encode_png(png)


def translucent_png(rgba):
    """A 1x1 RGBA PNG as a data: URL -- the search-highlight band.

    solid_png writes colour type 2, which has no alpha channel, so a
    highlight built from it would hide the words it is meant to mark. Colour
    type 6 is the same file with a fourth byte per pixel.
    """
    raw = bytes([0]) + bytes(rgba)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (_PNG_SIG +
           chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    return encode_png(png)


def _luma(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def light_paper(paper, ink):
    """Is `paper` the light end of the pair? The one test of which side of
    the scale a scheme's paper is on (hue design rev2): the scheme
    appearance's tint runs from the darker colour to the lighter (_TINT_JS),
    and "auto" takes a scheme whose paper is NOT the light end as dark.
    Rec. 709 weights; a tie is dark paper, today's path."""
    return _luma(paper) > _luma(ink)


def _rgb(c):
    """0xRRGGBB -> (r, g, b)."""
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


# The page appearance (hue design rev4): the values of `page_appearance`
# and what each draws. Pure, so the headless suite renders every value.
ORIGINAL, SCHEME, READABLE, INVERT, AUTO = (
    "original", "scheme", "readable", "invert", "auto")
APPEARANCES = (ORIGINAL, SCHEME, READABLE, INVERT, AUTO)
TINTED = (SCHEME, READABLE)             # drawn by render_tinted
BETTER = 1.2                            # readable's "reads better": by this ratio


def resolve_appearance(value, paper, ink, backend):
    """(drawn, why) for the appearance `value` on a scheme of `paper` and
    `ink` with `backend`: drawn is ORIGINAL (render), INVERT (render with
    invert=True), SCHEME or READABLE (render_tinted(ink, paper), strict or
    readable); why, the reason it is ORIGINAL against `value`, or None.
    "auto" is READABLE while the scheme's paper is not the light end of its
    pair (light_paper), ORIGINAL on a light scheme."""
    if value == AUTO:
        value = ORIGINAL if light_paper(paper, ink) else READABLE
    if value in TINTED and not backend.supports_tint:
        return ORIGINAL, "scheme colours need MuPDF"
    if value == INVERT and not backend.supports_invert:
        return ORIGINAL, "inverting needs MuPDF"
    return (value if value in TINTED + (INVERT,) else ORIGINAL), None


def parse_color(value, fallback=(48, 56, 65)):
    """'#303841' or [r, g, b] -> (r, g, b).

    The eight-digit form matters: view.style() normalises every colour to
    "#RRGGBB" *or* "#RRGGBBAA", so a viewer that only understood six digits
    would silently fall back for any scheme that carries an alpha channel --
    and the fallback is dark, which would invert the pages of a light theme.
    Alpha is dropped rather than composited; these colours are opaque
    backgrounds in practice.
    """
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return tuple(int(c) for c in value[:3])
    if isinstance(value, str):
        text = value.strip()
        m = re.match(r"^#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?$", text)
        if m:
            h = m.group(1)
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        m = re.match(r"^#?([0-9a-fA-F]{3})[0-9a-fA-F]?$", text)
        if m:
            return tuple(int(c * 2, 16) for c in m.group(1))
    return fallback


# --------------------------------------------------------------- page specs

def contiguous_runs(pages):
    """[1,2,3,7,8] -> [(1,3),(7,8)]. Input need not be sorted or unique."""
    runs = []
    start = prev = None
    for p in sorted(set(pages)):
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            runs.append((start, prev))
            start = prev = p
    if start is not None:
        runs.append((start, prev))
    return runs


def page_spec(pages):
    """[1,2,3,7] -> '1-3,7'. mutool takes this in one invocation; pdftoppm
    has no page-list syntax at all and needs one call per run."""
    return ",".join(str(a) if a == b else "%d-%d" % (a, b)
                    for a, b in contiguous_runs(pages))


def clamp_pages(pages, page_count=None):
    """Sorted, unique, in-range page numbers.

    `mutool draw file.pdf 3-999` on a 4-page document silently renders pages
    3 and 4 -- and `... 999` renders page 4 -- so an out-of-range request
    comes back as a real PNG of the wrong page rather than as an error. That
    is one recompile away from happening for real (the .tex shrinks, the
    viewer still holds the old page indices), so callers pass the page count
    from geometry() and we drop anything outside it here.
    """
    pages = sorted(set(p for p in pages if p >= 1))
    if page_count is not None:
        pages = [p for p in pages if p <= page_count]
    return pages


def _split_text_pages(text, count):
    r"""Both tools separate pages with \f and leave a trailing one."""
    chunks = text.split("\f")
    return chunks[:count]


# mutool stops AT a page it cannot handle and hands over every page before
# it -- measured on tests/fixtures/verify.pdf, whose page 69 declares one
# /Separation colour space more than MuPDF keeps. So a short answer names the
# unreadable page exactly: it is the first page missing. `render` retries a
# short batch one page at a time, which costs a call per page; text can skip
# that one page and resume after it, which costs a call per BAD page.
#
# Until 2026-09-11 nothing did, and the page took the rest of its batch with
# it: the index then refused the short chunk -- rightly, since the JSON form
# carries no page numbers -- and search was off for the whole document.
#
# Counted and cut with the names mutool does not escape taken out first
# (pdftext.without_names): the path it was given is in the XML as it is, so
# a file name holding "<page" was a page more, and _join_xml cut from it.
_XML_PAGE = re.compile(r"<page\b")
_UNREADABLE_XML = ('<page id="page%d" width="0" height="0" unreadable="1">'
                   "\n</page>\n")


def _resume_short(wanted, fetch, count, opens):
    """Run `fetch` over `wanted` until every page is answered for.

    Returns (parts, unreadable): a (pages, output) pair per call, and the
    pages mutool stopped at. They alternate -- a part, the page it stopped
    at, the next part -- which is what lets the callers splice one answer
    back together in page order.

    Stops rather than resumes in the two cases where the page is not the
    problem, because each would otherwise cost a call per remaining page and
    call every one of them unreadable: a call that ran out of clock, and a
    document that no longer opens. The second looks exactly like a page
    failure whenever a call makes no progress at all -- and not only when it
    returns nothing: the structured forms still write an empty document
    around zero pages, which is how a junk file first slipped through as
    three unreadable pages. So on the first call that makes no progress, the
    document is asked whether it opens, once.
    """
    parts, unreadable = [], []
    todo = list(wanted)
    confirmed = False
    while todo:
        out, err = fetch(todo)
        got = count(out)
        if got is None:
            raise RendererError(err or "mutool's structured text could not "
                                       "be read")
        got = min(got, len(todo))
        parts.append((todo[:got], out))
        if got == len(todo):
            break
        if timed_out(err):
            raise RendererError(err)
        if not got and not confirmed:
            try:
                opens()         # raises if the document is the problem
            except DamagedDocument as e:
                if not e.recoverable:
                    raise       # a recoverable one opens (EOF 1.4)
            confirmed = True
        unreadable.append(todo[got])
        todo = todo[got + 1:]
    return parts, unreadable


# wsl.exe's own words when it could not start the tool in the VM, with rc 1:
# "<3>WSL (2710715 - ) ERROR: UtilAcceptVsock:281: accept4 failed 110"
# (attack-v41s10-mechanism A5). The tool never ran.
_WSL_LAUNCH_RE = re.compile(r"^<\d+>WSL \(.*?\) ERROR: ", re.M)


def _stop_kind(rc, err):
    """How a run that left no answer ended, as pictures.Stopped names it
    (design v4.1 10.2): the machine's when the tool did not start -- the
    OSError run_bytes reports, or wsl.exe's own ERROR line with rc 1 --
    out of clock, or a crash. A kill is a crash, whoever killed it: an OOM
    kill through wsl.exe comes back as 9, and it would come back at every
    retry (R15), so it is split and its one-page job fails."""
    if rc == -1 and err and _LAUNCH_FAILED_RE.match(err):
        return pictures.Stopped.LAUNCH
    if rc == 1 and err and _WSL_LAUNCH_RE.search(err):
        return pictures.Stopped.LAUNCH
    if timed_out(err):
        return pictures.Stopped.TIMEOUT
    return pictures.Stopped.CRASH


def _json_page_count(out):
    if not out.strip():
        return 0
    try:
        # load_json's hand-over, and every object but the one holding
        # "pages" hollowed as it is decoded (pdftext._hollow): the count
        # reads only len() and .get("pages"), and the rest dies young
        # instead of feeding the worker's full GC passes.
        doc = json.loads(out, object_hook=pdftext._hollow)
    except ValueError:
        return None
    return len(doc.get("pages", []) if isinstance(doc, dict) else doc)


def _join_json(parts, unreadable):
    """One stext.json document from resumed calls, the unreadable pages
    empty and marked -- parse_json maps array position to page, so the
    slot has to be there."""
    pages = []
    for i, (numbers, out) in enumerate(parts):
        if numbers:
            doc = pdftext.load_json(out)
            got = doc.get("pages", []) if isinstance(doc, dict) else doc
            pages.extend(got[:len(numbers)])
        if i < len(unreadable):
            pages.append({"blocks": [], "unreadable": True})
    return json.dumps({"pages": pages})


def _join_xml(parts, unreadable):
    """The same for the XML form, keeping each page's real id -- a caller
    pairs page_numbers() with the parsed pages and refuses a mismatch."""
    body = []
    for i, (numbers, out) in enumerate(parts):
        out = pdftext.without_names(out)
        start, end = out.find("<page"), out.rfind("</page>")
        if numbers and start >= 0 and end >= 0:
            body.append(out[start:end + len("</page>")] + "\n")
        if i < len(unreadable):
            body.append(_UNREADABLE_XML % unreadable[i])
    return "<document>\n%s</document>\n" % "".join(body)


# ------------------------------------------------------ raster area bound

# max_raster_width bounds the width and nothing else, which on a tall page is
# not a bound at all. Measured on a 612 x 20000 pt page built for this
# (mutool 1.23.10 / poppler 24.02.0, WSL2), rendering its one page:
#
#       width     raster        mutool         peak RSS
#         800    20.9 Mpx       0.41 s          129 MB
#        2000   130.7 Mpx       2.48 s          758 MB
#        4000   522.9 Mpx      10.11 s         3004 MB
#
# Ten seconds and three gigabytes for one page, on the single render thread,
# at the default max_raster_width of 4000. pdftoppm is worse on the same
# file: 21.6 s and 2.0 GB. Cost is linear in pixels for both -- 5.8 MB of
# resident set and ~19 ms per megapixel.
#
# 40 Mpx is where the bound goes. It is clear of every ordinary page even at
# the width cap: A4 at 4000 px wide is 22.6 Mpx, US Letter 20.7, a 16:9 slide
# 9.0, so no document a reader is likely to open changes at all. The worst
# case it still allows was measured at 4000x10000 -- 0.94 s and 238 MB.
MAX_RASTER_PIXELS = 40000000


def raster_height_cap(width, max_pixels=MAX_RASTER_PIXELS):
    """The pixel height that keeps `width` x height inside the bound.

    This is what `mutool draw -h` wants. Given both -w and -h and no -f,
    mutool fits the page inside that box and keeps its aspect ratio --
    measured, the 20000 pt page above came back 306x10000 for -w 4000
    -h 10000, and an A4 page is untouched because 5659 < 10000. So the whole
    bound costs one flag and no knowledge of the page size.
    """
    return max(1, int(max_pixels // max(1, int(width))))


def bounded_width(width, w_pt, h_pt, max_pixels=MAX_RASTER_PIXELS):
    """The largest width <= `width` whose raster stays inside the bound.

    For anyone holding the page box -- the viewer does, from geometry() --
    this is the exact answer rather than raster_height_cap's conservative
    one, and it is what the Poppler backend has to use: pdftoppm has no
    fit-within flag pair. Passing -scale-to-x and -scale-to-y together
    distorts instead of fitting (measured: the 612 x 20000 pt page came back
    4000x10000, its aspect flattened from 32.7 to 2.5), and -scale-to fits
    within a square, which would resize every ordinary page too.

    The height a rasteriser derives from a width is rounded *up*, so the
    condition solved here is `a*w^2 + w <= max_pixels`, not `a*w^2`. Dropping
    that `+ w` overshot the bound by 5080 pixels on the first tall page it
    was tried on -- a quarter of a percent, which is nothing, but a bound
    that is only nearly a bound has to be argued about every time.
    """
    width = int(width)
    if width <= 0:
        return 1
    if w_pt <= 0 or h_pt <= 0:
        return width
    aspect = h_pt / float(w_pt)
    if width * (width * aspect + 1) <= max_pixels:
        return width
    return max(1, int((-1.0 + (1.0 + 4.0 * aspect * max_pixels) ** 0.5) /
                      (2.0 * aspect)))


def raster_dims(width, scale, box, max_pixels=MAX_RASTER_PIXELS):
    """(w, h) device px a page laid `width` units wide on a display of
    `scale` is drawn at, exactly, or None: drawn as before 077 (077 rows).

    None at scale 1.0 (master's argv and bytes) and for a box that was not
    read (layout.box_read). Otherwise the box's own size times the scale,
    render_px of `width` and of layout.declared_height, both whole numbers
    on the grid, so minihtml shows the PNG 1:1 down as across; the page is
    stretched by at most step / (2 E) down, which Layout.y_ratio maps.

    Past the pixel bound (R4): only when bounded_width really cuts the
    width -- it solves w (w a + 1) <= max_pixels, so a page whose box is a
    little over the bound but whose width it does not cut is drawn exact
    at the box (a2 F5) -- the page is drawn uniform at the bounded width
    and its own rows, and shown stretched, as before 077."""
    if scale == 1.0 or not layout.box_read(box):
        return None
    aspect = layout.page_aspect(box)
    wide = layout.render_px(width, scale)
    tall = layout.render_px(layout.declared_height(width, scale, aspect),
                            scale)
    if max_pixels and wide * tall > max_pixels:
        bounded = bounded_width(wide, box.w_pt, box.h_pt, max_pixels)
        if bounded < wide:
            return bounded, layout.drawn_px(bounded * aspect)
    return wide, tall


def dims_groups(pages, dims):
    """`pages` (1-based) split by the size `dims` asks of each, in the
    order of each size's first page: [((w, h) or None, [pages])]. A page
    `dims` has no size for is drawn as before 077, in the None group."""
    groups = {}
    for n in pages:
        groups.setdefault(dims.get(n), []).append(n)
    return list(groups.items())


# ------------------------------------------------------------- printing
#
# Print draws the chosen pages into a temp folder at print resolution, for
# the page printout.py writes; printing.py runs the job. This is the part
# that needs the tools: the resolution each page gets, how the pages are cut
# into chunks, and the chunk runners, on a Popen the job can kill.

PRINT_DPI = 300.0
# A JPEG cannot be wider or taller than 65,535 px; a little under that.
MAX_PRINT_SIDE = 65500
# A chunk: at most this many pages and this many pixels, all at one dpi.
PRINT_CHUNK_PAGES = 4
PRINT_CHUNK_PIXELS = 34000000
# The pixels a job may have in flight at once, counted as each running
# chunk's LARGEST page: about 12 bytes a pixel at the peak (473 MB for one
# 40 Mpx page, measured), so the job stays near 600 MB.
PRINT_BUDGET_PIXELS = 50000000
# What a MuPDF page is written at: JPEG q95 (4:4:4, measured on mutool
# 1.23.10's saveAsJPEG).
PRINT_JPEG_QUALITY = 95


def _print_px(length_pt, dpi):
    """The pixels a tool draws along one side, as mutool and pdftoppm both
    round it (layout.drawn_px; measured: 595.276 pt at 300 dpi is 2481 px,
    at 287.37 dpi 2376)."""
    return layout.drawn_px(length_pt * dpi / 72.0)


def print_scale(w_pt, h_pt, dpi=PRINT_DPI, max_pixels=MAX_RASTER_PIXELS,
                max_side=MAX_PRINT_SIDE):
    """(dpi, w_px, h_px) for printing a page of w_pt x h_pt.

    300 dpi, unless that would pass the 40 Mpx area bound or a side of
    65,500 px -- then the largest dpi, in hundredths, that keeps both, with
    a pixel of slack per side for a page box that does not start on a whole
    pixel. A degenerate box (zero or negative) gets the full dpi and no
    pixels: there is nothing to bound, and nothing here divides by it.
    """
    if w_pt <= 0 or h_pt <= 0:
        return dpi, 0, 0

    def fits(d):
        w, h = _print_px(w_pt, d) + 1, _print_px(h_pt, d) + 1
        return w * h <= max_pixels and max(w, h) <= max_side

    if not fits(dpi):
        inches = (w_pt / 72.0, h_pt / 72.0)
        best = min(dpi, (max_pixels / (inches[0] * inches[1])) ** 0.5,
                   max_side / max(inches))
        dpi = math.floor(best * 100) / 100.0
        while dpi > 0.01 and not fits(dpi):
            dpi = round(dpi - 0.01, 2)
    return dpi, _print_px(w_pt, dpi), _print_px(h_pt, dpi)


def dpi_arg(dpi):
    """A dpi as the tools take it: 300, 287.37."""
    return "%g" % dpi


def print_chunks(scaled, contiguous=False):
    """Cut the chosen pages into chunks: [(dpi, [page, ...], pixels)].

    `scaled` is [(page, dpi, pixels)] in print order. A chunk holds at most
    PRINT_CHUNK_PAGES pages and PRINT_CHUNK_PIXELS pixels, all at one dpi; a
    page bigger than that is a chunk of its own. `contiguous` is Poppler's
    rule: its first pass takes only `-f a -l b`, so a chunk is also one run
    of consecutive pages, cut at every gap.
    """
    chunks = []
    for page, dpi, pixels in scaled:
        if chunks:
            c_dpi, pages, total = chunks[-1]
            if (c_dpi == dpi and len(pages) < PRINT_CHUNK_PAGES
                    and total + pixels <= PRINT_CHUNK_PIXELS
                    and (not contiguous or page == pages[-1] + 1)):
                pages.append(page)
                chunks[-1] = (c_dpi, pages, total + pixels)
                continue
        chunks.append((dpi, [page], pixels))
    return chunks


def may_start(in_flight, largest, budget=PRINT_BUDGET_PIXELS):
    """May a chunk whose largest page is `largest` pixels start now?

    `in_flight` is the largest page of each chunk already running. Yes when
    their sum plus this one stays within the budget -- or when nothing is
    running, so a page bigger than the budget still prints, alone.
    """
    return not in_flight or sum(in_flight) + largest <= budget


def chunk_timeout(pixels):
    """120 s plus 3 s per Mpx of the chunk."""
    return 120.0 + 3.0 * pixels / 1e6


class PrintCancelled(RendererError):
    """The print job was cancelled; nothing more is to be started."""


class PrintFailed(RendererError):
    """The print job cannot go on: a write failed, the disk is full, or a
    tool's output came back cut short. Not one page's fault -- a page the
    tool refuses to draw is a reason on that page, not this.

    `words` is what the reader is told, in PdfPane's words; `detail` is the
    tool's own text, for the console only. str() is the detail.
    """

    def __init__(self, words, detail=""):
        RendererError.__init__(self, detail or words)
        self.words = words
        self.detail = detail or words


# What a PrintFailed says to the reader.
PRINT_WRITE = "the pages could not be written"
PRINT_CUT = "a page came back cut short"


# A tool line that says the OUTPUT could not be written. Every one of these
# means the disk or the folder, not the page.
_WRITE_ERROR_RE = re.compile(
    r"no space left|disk full|cannot write|write error|could not write|"
    r"error writing|couldn't write|cannot open (?:output )?file|"
    r"couldn't open file", re.I)


# A failure that says the disk is full, in whoever's words.
_NO_SPACE_RE = re.compile(r"no space left|disk full|not enough space|enospc",
                          re.I)


def _write_error(text):
    return bool(text) and bool(_WRITE_ERROR_RE.search(text))


class KillableRunner:
    """Runs a print job's tools, one _Started per call, all of them killable.

    The job owns this and its one lock. A worker checks the flag and
    registers its run under the lock, and cancel() sets the flag under
    it -- so after a cancel no new process starts, and every one that had
    started is in `procs` for kill_all(). kill_all() waits, so it belongs on
    the job's own thread, never the UI thread -- but kill_all(0), which
    waits for none, may run anywhere: the exit's (printing Job.end_at_exit).
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.cancelled = False
        self.procs = []

    def run(self, argv, timeout=120):
        """(rc, stdout bytes, stderr str), as run_bytes; or PrintCancelled.

        A tool that cannot start is a job failure: every page would meet
        it. A timeout kills the process and reads as run_bytes says it. A
        kill_all() ends the wait at once: PrintCancelled.
        """
        with self.lock:
            if self.cancelled:
                raise PrintCancelled("printing was cancelled")
            try:
                started = _Started(argv)
            except OSError as e:
                raise PrintFailed("%s would not start"
                                  % os.path.basename(argv[0]),
                                  "%s: %s" % (type(e).__name__, e))
            self.procs.append(started)
        try:
            rc, out, err, how, _stuck = started.collect(timeout)
        finally:
            with self.lock:
                if started in self.procs:
                    self.procs.remove(started)
        if how == "timeout":
            return -1, b"", _timeout_said(timeout, argv)
        if how == "stopped" or self.cancelled:
            raise PrintCancelled("printing was cancelled")
        return rc, out, without_wsl_notices(argv, _decode(err))

    def cancel(self):
        with self.lock:
            self.cancelled = True

    def kill_all(self, wait=5.0):
        """Kill every registered run, then wait up to `wait` s each for it
        to return; 0 waits for none. The runs' own threads reap them."""
        with self.lock:
            runs = list(self.procs)
        for started in runs:
            started.stop()
        for started in runs:
            started.finished.wait(wait)


def _print_run(runner, argv, timeout, wsl):
    """(rc, stderr) of one print step; a write error is the job's failure,
    not the page's."""
    rc, _out, err = runner.run(argv, timeout=timeout)
    if _write_error(err):
        raise PrintFailed(PRINT_WRITE, failure_reason(rc, err, wsl))
    return rc, err


def _redraw_missing(pages, complete, discard, draw_one, wsl, refusals,
                    nothing):
    """Draw again, one by one, each page a batch did not leave whole.

    A page that aborts a batch takes the pages after it along, so each is
    tried on its own: `complete(n)` says whether page n's output is whole,
    `discard(n)` removes what there is of it, `draw_one(n)` draws it alone
    and answers (rc, stderr). Returns {page: reason} for the pages still
    missing, their leftovers gone; `nothing` is the reason when the tool
    gave none.
    """
    reasons = {}
    for n in pages:
        if complete(n):
            continue
        discard(n)
        rc, err = draw_one(n)
        if not complete(n):
            discard(n)
            reasons[n] = failure_reason(rc, err, wsl, refusals) or nothing
    return reasons


def _df_free(line):
    """Free bytes from a `df -Pk` line, or None."""
    try:
        return int(line.split()[3]) * 1024
    except (IndexError, ValueError):
        return None


def _pnm_complete(path):
    """Is this PNM whole? Its header says how many bytes it must have.

    A draw that aborts mid-page can leave a file behind, and one cut short
    by a full disk certainly does.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(64)
    except OSError:
        return False
    m = re.match(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s", head)
    if not m:
        return False
    w, h, depth = (int(g) for g in m.groups())
    return size >= m.end() + w * h * 3 * (2 if depth > 255 else 1)


def _ends_with(path, tail):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            if f.tell() < len(tail):
                return False
            f.seek(-len(tail), os.SEEK_END)
            return f.read() == tail
    except OSError:
        return False


def jpeg_complete(path):
    """A JPEG ends in the EOI marker FF D9; a full disk leaves one without
    it, which Chromium shows anyway, cut off (measured)."""
    return _ends_with(path, b"\xff\xd9")


def png_complete(path):
    """A PNG ends in its IEND chunk."""
    return _ends_with(path, b"IEND\xaeB`\x82")


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# ------------------------------------------------------- failure signatures

# rc is not a usable signal for encryption: `mutool pages` on an encrypted
# file exits 1 but still writes the filename to stdout, so the prototype's
# "rc != 0 and not out" guard never fired and the user got "no pages found".
_PASSWORD_RE = re.compile(
    r"cannot authenticate password|incorrect password", re.I)

# mutool repairs a broken xref and carries on; poppler refuses. Either way
# the document's page tree is guesswork from here on.
_REPAIR_RE = re.compile(
    r"trying to repair broken xref|repairing PDF document", re.I)
_POPPLER_BROKEN_RE = re.compile(
    r"couldn't read xref table|couldn't find trailer dictionary|"
    r"may not be a pdf file|invalid pdf|document stream is empty", re.I)


# mutool's refusal of an incremental save onto a file it had to repair
# (EOF 3.1). Matched on the run's raw stderr and stdout, never on a
# RendererError's text, which is cut at 200 characters.
_REPAIRED_SAVE_RE = re.compile(
    r"Can't do incremental writes on a repaired file")


def repaired_line(pdf):
    """What a load mutool had to repair says (EOF 1.4): only what PdfPane
    observed -- mutool's repair line, and whether the file ends with %%EOF.
    No forecast and no remedy."""
    name = os.path.basename(pdf)
    if ends_with_eof(pdf) is False:
        return ("%s does not end with %%%%EOF, and mutool had to repair it to "
                "read it" % name)
    return "%s: mutool had to repair it to read it" % name


def _repaired_file(pdf, copy=False):
    """mutool's refusal (RepairedFile), named by `pdf` -- on a Save As
    (`copy`) the tab's file, whose byte copy mutool was run on, never
    PdfPane's temp copy (EOF 3.1)."""
    name = ("a copy of %s" if copy else "%s") % os.path.basename(pdf)
    error = RepairedFile(
        "mutool refused to add to %s: \"Can't do incremental writes on a "
        "repaired file\" -- nothing was written" % name)
    error.brief = "mutool refused to add to %s" % name
    return error


# WSL's temp folder full under W1 (X-W1-TMPFULL): mutool 1.23.10's failed
# save of the working copy says "Error: cannot fwrite: No space left on
# device" and exits 1 (MEASURED 2026-11-28 on a real tmpfs; frame 73).
_NO_ROOM_RE = re.compile(r"No space left on device")


def _raise_for_stderr(err, what, password=None):
    """Turn a tool's stderr into the one failure the caller can act on."""
    if _PASSWORD_RE.search(err):
        if password:
            raise WrongPassword("the password for %s is not correct" % what)
        raise PasswordRequired("%s is encrypted and needs a password" % what)


#: ISO 32000-1 7.2.2's six white-space characters: NUL, HT, LF, FF, CR, SP.
PDF_WHITESPACE = b"\x00\t\n\x0c\r "
#: ends_with_eof's first read, from the end.
EOF_SCAN_BLOCK = 4096
#: How far back ends_with_eof looks past trailing whitespace (C-L2).
EOF_SCAN_LIMIT = 1 << 20


def ends_with_eof(path):
    """Is the file on disk a complete PDF (EOF 1.1): do its bytes END with
    %%EOF, followed only by PDF whitespace? Every reader asks this one
    function (the poll, the geometry verdict, a timed-out save's outcome,
    Q-ACT, the ask's answer, the save's cause).

    True or False; None when the file cannot be read now -- no verdict,
    falsy, so no reader takes it as complete. Anything but whitespace after
    the marker is False: `startxref N` without it, `%EOF`, ^Z, a comment.
    A marker anywhere else proves nothing: an incremental append cut short
    leaves the previous revision's near the end (44 of 44 cut points of
    one mark's append passed the old "%%EOF in the last 2 KB" test).

    The last EOF_SCAN_BLOCK bytes are read first; when they are all
    whitespace, the rest of the last EOF_SCAN_LIMIT in one read (4 KiB
    steps over drvfs took 146-159 ms against about 6 ms), and nothing but
    whitespace within the limit is False (C-L2). The 5 bytes before the
    first non-whitespace one are then read where they lie, so a marker
    split across a block's edge is found. At most 3 reads."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            first = min(EOF_SCAN_BLOCK, end)
            start = end - first
            f.seek(start)
            body_end = start + len(f.read(first).rstrip(PDF_WHITESPACE))
            if body_end == start and start > 0:
                # One all-whitespace block: the rest of the limit in one go.
                more = min(EOF_SCAN_LIMIT, end) - first
                start -= more
                f.seek(start)
                body_end = start + len(f.read(more).rstrip(PDF_WHITESPACE))
                if body_end == start:
                    return False    # only whitespace within the limit
            if body_end < 5:
                return False
            f.seek(body_end - 5)
            return f.read(5) == b"%%EOF"
    except OSError:
        return None


# ------------------------------------------------------------ page geometry

def _norm(box):
    """(x0, y0, x1, y1) with each pair in ascending order -- PDF rectangles
    are allowed to be written corner-to-corner in any order."""
    x0, y0, x1, y1 = box
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def normalise_rotate(value, snap):
    """/Rotate as the rasteriser will actually apply it.

    PDF 1.7 7.7.3.3 says /Rotate is a multiple of 90. Files in the wild are
    not, and the two rasterisers then disagree with each other. Measured on a
    612x792 pt page rendered 300 px wide, one file per value:

        /Rotate      45    100     30    360    450    -90
        mutool      300    300    300    300    300    300
          x         x232   x232   x389   x389   x232   x232   -> 90 90 0 0 90 270
        pdftoppm    300    300    300    300    300    300
          x         x389   x389   x389   x389   x232   x232   -> 0 0 0 0 90 270

    MuPDF snaps to the nearest multiple of 90 (fz's 90*((rot+45)/90) after
    folding the value into 0..359); Poppler throws away anything that is not
    one already. They agree for every legal value, which is every real
    document. `snap` picks the rule.

    Normalising at the point of reading is what makes PageBox.rot mean the
    same thing to synctex as it did to the rasteriser: a raw 45 left the
    transform rotating a page mutool had turned by 90.
    """
    value = int(value)
    if value < 0:
        value = 360 - (-value) % 360
    value %= 360
    if not snap:
        return value if value % 90 == 0 else 0
    return (90 * ((value + 45) // 90)) % 360


def _page_box(media, crop, bounds=None, rot=0, clip_crop=True):
    """Assemble a PageBox from the raw rectangles a probe reported.

    `bounds` is the already-rotated rendered box when the backend can give
    us one (MuPDF's getBounds); otherwise the CropBox stands in and the
    caller applies /Rotate itself.

    `clip_crop` is not taste. PDF 1.7 14.11.2 says the CropBox is intersected
    with the MediaBox and Poppler obeys: on a page with MediaBox
    [0 0 612 792] and CropBox [-100 -100 800 1000], pdftoppm rendered
    300x389, the MediaBox aspect, and pdfinfo -box reported the CropBox
    already clipped to 612x792. MuPDF does not obey: mutool rendered the same
    page 300x367, which is the full 900x1100 CropBox. Clipping on the MuPDF
    side therefore put the rendered box's origin 100 pt right and 208 pt down
    from where mutool starts drawing -- a synctex transform pointing
    confidently at the wrong place, on a page that looks fine.
    """
    mx0, my0, mx1, my1 = _norm(media)
    cx0, cy0, cx1, cy1 = _norm(crop)
    if clip_crop:
        cx0, cy0 = max(cx0, mx0), max(cy0, my0)
        cx1, cy1 = min(cx1, mx1), min(cy1, my1)
    bx0, by0, bx1, by1 = _norm(bounds) if bounds else (cx0, cy0, cx1, cy1)
    return PageBox(bx1 - bx0, by1 - by0, cx0 - mx0, my1 - cy1, rot)


# ----------------------------------------------------------------- backends

class Backend:
    """Common shape of a rasterising backend.

    Subclasses supply geometry/render/text/outline. `speed_factor` is how
    much slower this backend is than MuPDF per marginal page, so the viewer
    can shrink its prefetch window without knowing which backend it got.

    render() and text() take page numbers 1-based, return {page: result},
    and quietly skip pages they could not produce -- a page that fails once
    will fail again, so the caller should mark it rather than re-request it.
    Both take an optional `page_count`; pass it (see clamp_pages) whenever
    the count is known, which after geometry() it always is.

    Every call also takes `password`, which is threaded down to the tool's
    own flag. It is optional and defaults to None, so a caller that never
    opens an encrypted document need not know it exists; a caller that does
    gets PasswordRequired when the document is locked and none was given,
    and WrongPassword when one was given and refused. The password reaches
    both tools on the command line, because that is the only interface
    either of them offers -- it is visible in the process table for the
    lifetime of the call, and nothing here can change that.

    The render paths also take `max_pixels`, the bound on width x height for
    one page; see MAX_RASTER_PIXELS. Pass 0 to disable it.
    """

    name = ""
    mode = "native"
    supports_outline = False
    supports_invert = False
    # Whether stext() returns anything. Without this the only way to learn a
    # backend cannot place a highlight is to spend a subprocess and get None
    # back, which is too late to tell the user search is unavailable.
    supports_stext = False
    # Whether render_tinted() works. Poppler cannot: the remap is a MuPDF
    # pixmap operation with no command-line equivalent.
    supports_tint = False
    # Whether pictures() can say where the images of a page are (Copy >
    # Image). Only a JS device on MuPDF's display list sees each placement
    # with its clip; Poppler's tools give no positions (copy-image notes).
    supports_pictures = False
    # Whether links() can report anything. Poppler's command-line tools have
    # no way to enumerate link annotations, so cross-references are not
    # clickable there -- and that is a gap to announce rather than a failure
    # to log.
    supports_links = False

    # Reading the annotations a file already carries. Poppler renders them
    # into the page image but has no dumper, so the bands and the contents
    # are MuPDF-only -- the page still LOOKS right on Poppler, it just
    # cannot be asked what is on it.
    supports_annotations = False
    speed_factor = 1.0

    # Printing (printing.py): the image type a print page is written as,
    # and how many pages a document may have before Print asks which --
    # for a bar of about 10 s from the click to the dialog. Measured on his
    # machine (the dev rig's J6, 2026-10-16): MuPDF 0.13 s a page + 1.9 s
    # quiet and about twice that under load, so 30; Poppler 0.16 s + 2.8 s
    # quiet, 0.22 s + 8 s loaded, so 15.
    print_ext = "png"
    print_threshold = 15

    def __init__(self, tools):
        self.tools = tools                      # {name: ToolSpec}
        self.mode = list(tools.values())[0].mode

    def __repr__(self):
        versions = ", ".join(sorted(t.version for t in self.tools.values()))
        return "<Backend %s (%s) %s>" % (self.name, self.mode, versions)

    def path(self, p):
        """Translate a host path for whichever side the tool runs on: in
        WSL through doc_path, for the distribution the tool runs in (its
        argv's `-d`; R-GUARD) -- but print's own copy in WSL (a
        ScratchCopy) as its tool path."""
        if self.mode != "wsl":
            return p
        own = getattr(p, "tool_path", None)
        if own is not None:
            return own
        return doc_path(p, self.tools[self.doc_tool])

    def argv(self, tool, *args):
        return list(self.tools[tool].argv) + [str(a) for a in args]

    def usable(self):
        """Second gate after discovery: the binary is present, but can it do
        what this backend needs? Overridden where a build option can remove a
        capability the version banner still advertises."""
        return True

    #: Its geometry() takes `progress` (the loading line's count). A stand-in
    #: without this says nothing, and is called as it always was.
    geometry_progress = True

    def geometry(self, pdf, password=None, progress=None):
        raise NotImplementedError

    def render(self, pdf, pages, width, invert=False, page_count=None,
               password=None, max_pixels=MAX_RASTER_PIXELS, dims=None):
        """`dims` {page: (w, h)}: those pages drawn at exactly w x h px
        (raster_dims); None, or a page without an entry, as before 077."""
        raise NotImplementedError

    def text(self, pdf, pages, page_count=None, password=None):
        raise NotImplementedError

    def render_tinted(self, pdf, pages, width, ink, paper, page_count=None,
                      password=None, max_pixels=MAX_RASTER_PIXELS,
                      readable=False, dims=None):
        """Render remapped to two colours, or None where unsupported.
        `dims` as render's.

        None rather than an exception, like stext(): a backend that cannot do
        this still renders pages perfectly well, it just cannot offer the
        scheme and readable appearances.
        """
        return None

    def stext(self, pdf, pages, form="json", page_count=None, password=None):
        """Structured text with positions, or None where unsupported.

        None rather than an exception: search highlighting is a feature that
        degrades, not a failure. poppler-utils has no equivalent output --
        `pdftotext -bbox-layout` gives word boxes in an HTML dialect with a
        different model -- so the Poppler backend reads pages fine and simply
        cannot place a highlight on them.
        """
        return None

    def outline(self, pdf, password=None):
        return []

    def links(self, pdf, password=None):
        """Clickable rectangles, as PageLink, or [] where unsupported."""
        return []

    def annotations(self, pdf, password=None):
        """The annotations already in a file, or [] where unsupported."""
        return []

    def apply_annotations(self, pdf, removals=(), edits=(), additions=(),
                          password=None, author="", claim=False, **_):
        """Change a file's annotations in one run (MuPdfBackend's). Raises
        ViewOnly where unsupported, because a write that silently does
        nothing loses the reader's work. Takes every keyword write_pending
        passes MuPdfBackend's (`runner`, `w1`, `expect`, ...): without them
        a save of a Poppler tab's marks raised a TypeError, which the save
        net said as "found it unwritable" (R-POPSAVE)."""
        raise ViewOnly(
            "the %s backend cannot write annotations" % self.name)

    def write_annotations(self, pdf, annots, password=None, author=""):
        """Append annotations to a file. Raises where unsupported, because
        a write that silently does nothing loses the reader's work."""
        raise RendererError(
            "the %s backend cannot write annotations" % self.name)

    def delete_annotations(self, pdf, annots, password=None):
        """Remove annotations from a file. Raises where unsupported, for
        the same reason."""
        raise RendererError(
            "the %s backend cannot remove annotations" % self.name)

    def update_annotations(self, pdf, changes, password=None,
                           author="", claim=False):
        """Change the text of annotations in a file. Raises where
        unsupported, for the same reason."""
        raise RendererError(
            "the %s backend cannot edit annotations" % self.name)

    def can_print(self):
        """Whether this backend has every tool a print needs."""
        return False

    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        """Make a COPY of a document print as it should, in place. Returns
        the prepared copy's path -- `pdf`, or `full` where the copy had to
        be written whole there (C-L8) -- or None when the document does not
        allow printing."""
        raise RendererError("the %s backend cannot print" % self.name)

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        """Draw `pages` of a prepared copy into `out_dir`; returns
        {page: reason} for the pages that could not be drawn. `scratch` is
        print_scratch's folder for the intermediates, or None."""
        raise RendererError("the %s backend cannot print" % self.name)

    def print_scratch(self, runner, name, timeout=30):
        """A folder for a print job's large intermediates on the tool's own
        side, as (tool path, host path, free bytes or None); or None, and
        they go to the job folder. Only MuPDF through wsl.exe has one."""
        return None

    def scratch_free(self, runner, scratch, timeout=30):
        """Free bytes where print_scratch's folder lives, or None."""
        return None

    def print_copy(self, runner, source, scratch, timeout=120):
        """The print chain's own copy of `source` in print_scratch's
        folder, made on the tool's side (W-7): its host path, or None, and
        the chain stays on the job folder. Only MuPDF through wsl.exe."""
        return None

    def saveas_scratch(self, source, timeout=120):
        """A Save As's own folder on the tool's side, with `source` (the
        byte copy in TEMP) copied into it as copy.pdf: the copy's
        ScratchCopy (repaired-saveas WS-4). Raises ScratchUnavailable.
        Only MuPDF through wsl.exe has one."""
        raise ScratchUnavailable("the %s backend has no temp folder of its "
                                 "own" % self.name)


# The prelude every script below is built on. It puts the password at
# scriptArgs[1] whenever there is a document at all, so a script's own
# arguments keep fixed indices whether or not one was supplied -- mutool does
# pass an empty argument through, measured, so the caller always sends one.
#
# countPages() answers even on a document nothing has authenticated
# (measured: 1 for the encrypted fixture), so needsPassword() is the only
# honest gate. authenticatePassword() accepts either the user or the owner
# password -- both returned true for the same fixture -- which is why the
# interface out of this module is one password and not two.
#
# saveIncremental() is the only save a script makes, and it drops /XRefStm
# from the trailer the save appends, as MuPDF itself does from 1.24.0 on
# (bug 707559). 1.23.10 copies the previous trailer's /XRefStm into the
# classic table it appends after one. On a hybrid-reference file whose update
# section carries the stream -- Word writes them; slides.pdf is one --
# every section PdfPane appended then claimed the file's original
# cross-reference stream as its own, and ISO 32000-1 7.5.8.4 has a reader
# search that stream before /Prev: whatever an earlier save rewrote and
# this one did not resolved to the original again. Measured 2026-10-20: a
# save that only edited a note took every note saved before it off its
# page, for mutool and poppler alike, and every script reported success. A
# section with no stream of its own names none; the original stream is
# still found through /Prev, from the trailer it belongs to.
_OPEN_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var pw = scriptArgs.length > 1 ? scriptArgs[1] : "";
var locked = doc.needsPassword() && !doc.authenticatePassword(pw);
function reportLock() { print(pw ? "BADPASSWORD" : "PASSWORD"); }
function saveIncremental() {
	doc.getTrailer().delete("XRefStm");
	doc.save(scriptArgs[0], "incremental");
}
"""

# A print's save into its THROWAWAY copy (C-L8), and only that: the print
# rules' bake and the unsaved marks. saveCopy(full) appends, as every save
# does; when mutool refuses that because it had to repair the file (EOF
# 3.1 -- every pdfunite output is one), it writes the whole document to
# `full` instead, a file beside the copy, and says "FULL": the chain goes
# on from there. Never on the refusal of anything else, and never without
# `full` -- a save of the reader's own file has none, and calls
# saveIncremental() as before. Measured 1.23.10: the refusal is thrown
# before a byte is written, the copy is left as it was, and the whole
# write keeps the document's encryption. "WHOLE" comes just before the
# whole write: a run that then fails with "No space left on device" ran
# out of room writing `full`, never the copy (NoRoomTemp, WS-9). A Save
# As copy takes the same path (repaired-saveas WS-1), its `full` given
# only where the writer's run is not W1's.
_SAVE_COPY_JS = r"""
function saveCopy(full) {
	try {
		saveIncremental();
		return scriptArgs[0];
	} catch (e) {
		if (!full || String(e).indexOf(
				"Can't do incremental writes on a repaired file") < 0)
			throw e;
	}
	print("WHOLE");
	doc.save(full, "");
	print("FULL");
	return full;
}
"""

# Time inside a script, ONE fragment for every script that measures any
# (the picture scan's slice, the outline walk's budget, the geometry run's
# skip check), spliced once into each; no script reads Date.now() itself.
# The VM's realtime clock steps (J10): BACK by 2-3 s about every 31.5 s (the
# journal to 2026-12-01), FORWARD by +2.1 to +3.4 s every 32 s since the
# reboots of 2026-12-02. mujs has no monotonic clock: Date.now() reads
# gettimeofday. A deadline (Date.now() + budget) therefore runs long by a
# backward step, and a difference (Date.now() - began) reads short by it. A
# stopwatch counts the forward differences between its readings: a
# backward step counts 0, so it costs the one interval it falls in, never
# the step (design v4.1 10.12). A FORWARD step counts in full: it ends a
# budget early by the step (a cost in time only: PLAN "Test reliability",
# 2026-12-02). So it is read often (per page, per item): in an interval
# with no reading in it -- an open, a loadOutline -- a backward step can
# still hide up to that interval. CLOCK is the tests' scripted clock; null:
# Date.now. The tests' planted spins count with a cap per reading instead
# (tests/planted_spin.py): a run that must last is moved by neither kind.
_FORWARD_TIME_JS = r"""
var CLOCK = null;
function now() { return CLOCK ? CLOCK() : Date.now(); }
function stopwatch() {
	var last = now(), counted = 0;
	return function () {
		var at = now();
		if (at > last) counted += at - last;    // a backward step counts 0
		last = at;
		return counted;
	};
}
"""

# The outline walk, ONE fragment spliced into _OUTLINE_JS (the worker's
# read) and into _GEOMETRY_JS (the open's and the reload's read, behind
# scriptArgs[2] == "1"), so the two reads cannot drift apart (the section
# drop, Part 1 P1-1). Not _WALK_JS / `function walk`: those are the save
# scripts' annotation walk (F10).
#
# resolveLink on the URI string (the note below _GEOMETRY_JS); titles have
# [\r\n\t] folded, so no title can forge a line. Each item is one line,
# `O <depth> <page> <k> <title>`: `k` is its kind -- i (an internal uri,
# "#..."), x (another uri), f (a destination on a page object outside the
# page tree: outline-foreign), n (none) -- and t, or - for a title mutool has
# not (the marker a lost object leaves: "n-", page -1, last), so a real
# title "undefined" is never misread (outlines of damaged PDFs, B-1). Its
# own try: a throw prints OUTLINE-FAILED ("OUTLINE-FAILED cycle" for
# mutool's "Cycle detected in outlines") and never fails the geometry
# before it. OUTLINE-END
# when it finished; OUTLINE-CUT past `budget` ms of counted time (a
# stopwatch from _FORWARD_TIME_JS, which a script splices before the walk,
# started as the walk begins and read per item). Only the geometry run
# passes one (WALK_BUDGET_S), so a huge outline cannot hold the landing
# long (X-SD-WALK); the worker's outline() walks with none, as it always
# did, and reads the whole outline the geometry run cut (the review, F1).
WALK_BUDGET_S = 5
# And the geometry run skips the walk when it has already run this long,
# counted from before its open and read once per page (_FORWARD_TIME_JS)
# (OUTLINE-SKIPPED; the worker then reads the outline, as master did): the
# budget is checked per item, and doc.loadOutline() before the first item
# cannot be interrupted -- 7.7 s over 9p for big20k's 20,000 named-dest
# items, which held the landing ~8 s and then read the outline twice (rig
# 'Section part 1 (6653b4b)', SD-4b). A slow read is a big document over a
# slow drive, where loadOutline is slow too. 3 s: pgfmanual's read, walk and
# wsl.exe spawn included, is 1.06-1.55 s (RS-2, SD-1) and must walk, about
# twice under it; big20k's 7.3-9.5 s and the locked 10,368-page file's
# 8.6-11 s from the Windows drive must skip, more than twice over it.
WALK_SKIP_S = 3
# One destination as both reads print it (precise jumps, design rev 2.1
# §6.1): ONE fragment, spliced into _OUTLINE_WALK_JS (the open's, the
# reload's and the worker's walk) and _LINKS_JS, so the outline and the
# links cannot drift apart.
#
# isInternal is the one rule for "a place in THIS document": "#...", or the
# file:# / file://# form mupdf gives a /URI (#page=N) action (MEASURED,
# attack A's q12). A GoToR or Launch (file:other.pdf#page=1) resolves to
# page 0 of THIS file on both mutools (MEASURED) -- not internal.
#
# destOf -> [page, y, x]: the page resolveLinkDestination names (equal to
# resolveLink's on every file measured, both mutools; resolveLink only where
# the call throws -- a mutool without it), -1 for none; y (a top) for XYZ,
# FitH, FitBH and x (a left) for XYZ, FitV, FitBV, in the page's rendered
# space (stext's, the link boxes'), "-" for none. FitR is left out: 1.23.10
# returns it untransformed (y 300 against 1.28.5's 292, MEASURED). A page
# past the end (file://#page=40 in 5 pages: 39, MEASURED) is -1.
#
# A destination whose page object is outside the page tree (pdfunite, every
# link of the first document; a page deleted under an outline that kept it;
# MEASURED both mutools) resolves to page 0, and for an explicit one mupdf
# writes "#page=1" into the URI itself, so only the raw destination tells:
# foreignDest. `foreign(uri)` is the caller's check of a page-0 answer: true
# -- foreign, destOf answers -1 and marks it (its 4th element), so the walk
# skips the entry (his D3, 2026-12-10: "Skip it"); false -- page 1 for sure,
# with its spot; null -- not read: a named answer keeps its spot (as before),
# an explicit one keeps page 1 and drops its spot, so an unread foreign one
# never lands precisely on page 1 (A7). Page 1 for sure is a page index 0 or
# the page tree's first page object: in a tree mupdf cannot map (a lost page
# object) its slow lookup answers 0 for a page object outside the tree
# (MEASURED, outline-foreign §2.3). 1.23.10 and 1.28.5 both return JS null
# from get() for a missing key: none() first (MEASURED, the first probe
# threw on both).
_DEST_JS = r"""
function isInternal(uri) {
	return typeof uri === "string" && (uri.charAt(0) === "#" ||
		uri.indexOf("file:#") === 0 || uri.indexOf("file://#") === 0);
}
var DEST_TOP = {XYZ: 1, FitH: 1, FitBH: 1}, DEST_LEFT = {XYZ: 1, FitV: 1, FitBV: 1};
function destNumber(v) {
	return (typeof v === "number" && isFinite(v)) ? String(Math.round(v * 100) / 100) : "-";
}
function none(o) { return o === null || o === undefined || o.isNull(); }
/* An outline item's or a link annotation's raw destination: /Dest, or a GoTo
 * action's /D; null for none. */
function rawDest(dict) {
	var dest = dict.get("Dest");
	if (none(dest)) {
		var act = dict.get("A");
		if (!none(act) && act.isDictionary() && !none(act.get("S")) &&
		    act.get("S").asName() == "GoTo") dest = act.get("D");
	}
	return none(dest) ? null : dest;
}
/* Asked of a page-0 answer only: true foreign; false page 1 for sure; null
 * not readable (no destination array, an empty one, a throw). A null target
 * (the array's first element), or a page index other than 0 (a real 1.0 or
 * 2.0: mupdf answers page 0 for it), is foreign. */
function foreignDest(d, dest) {
	try {
		if (dest.isString() || dest.isName())
			dest = d.lookupDest(dest.isString() ? dest : d.newString(dest.asName()));
		if (none(dest)) return null;
		if (dest.isDictionary()) dest = dest.get("D");
		if (none(dest) || !dest.isArray() || dest.length < 1) return null;
		var target = dest.get(0);
		if (none(target)) return true;
		if (target.isNumber()) return target.asNumber() !== 0;
		var k = d.findPageNumber(target);
		return k < 0 || (k === 0 && !firstPage(d, target));
	} catch (e) { return null; }
}
var firstPageNum = null;
function firstPage(d, target) {
	if (firstPageNum === null) firstPageNum = d.findPage(0).asIndirect();
	return target.isIndirect() && target.asIndirect() === firstPageNum;
}
var foreignByName = {};
function namedForeign(d, uri) {
	if (!(uri in foreignByName)) {
		var verdict = null;
		var m = /^#nameddest=([^&]*)/.exec(uri);
		if (m) {
			try { verdict = foreignDest(d, d.newString(decodeURIComponent(m[1]))); }
			catch (e) { verdict = null; }
		}
		foreignByName[uri] = verdict;
	}
	return foreignByName[uri];
}
function isNamed(uri) { return /^#nameddest=/.test(uri); }
function destOf(d, uri, n, foreign) {
	var p = -1, y = "-", x = "-";
	if (!isInternal(uri)) return [p, y, x];
	try {
		var t = d.resolveLinkDestination(uri);
		p = t.page;
		if (DEST_TOP[t.type]) y = destNumber(t.y);
		if (DEST_LEFT[t.type]) x = destNumber(t.x);
	} catch (e) {
		try { p = d.resolveLink(uri); } catch (e2) { p = -1; }
	}
	if (typeof p !== "number" || p < 0 || p >= n) return [-1, "-", "-"];
	if (p === 0) {
		var verdict = foreign(uri);
		if (verdict === true) return [-1, "-", "-", true];
		if (verdict !== false && !isNamed(uri)) return [0, "-", "-"];
	}
	return [p, y, x];
}
"""

# The outline's raw items, for an explicit page-0 answer's check (outline-
# foreign): loadOutline() gives no raw object. rawOutline(d) -> at(pos):
# {depth, title, node} of the pos-th item of a pre-order walk over /Root
# /Outlines /First ... /Next -- loadOutline()'s own order (MEASURED on the 83
# outline_cases and 11 real files, both mutools: same order, depth and title
# up to a lost object, where loadOutline prints its marker and stops) --
# read lazily, only as far as asked, and stopped for good at a lost or
# non-dictionary node, a cycle or a throw (undefined from there on). The
# walk pairs an item with it only when depth and title agree; else, or when
# undefined, no verdict (null): today's page 1 without a spot.
_OUTLINE_WALK_JS = _DEST_JS + r"""
function rawOutline(d) {
	var items = [], stack = [], seen = {}, stopped = false, begun = false;
	function begin() {
		begun = true;
		var outlines = d.getTrailer().get("Root").get("Outlines");
		if (!none(outlines) && outlines.isDictionary())
			stack.push([outlines.get("First"), 0]);
	}
	function step() {
		while (stack.length) {
			var top = stack.pop(), node = top[0];
			if (node === null || node === undefined) continue;  /* no /Next, /First */
			if (node.isNull()) {
				if (node.isIndirect()) { stopped = true; return; }  /* lost: the marker */
				continue;
			}
			if (!node.isDictionary()) { stopped = true; return; }
			if (node.isIndirect()) {
				var num = node.asIndirect();
				if (seen[num]) { stopped = true; return; }
				seen[num] = 1;
			}
			stack.push([node.get("Next"), top[1]]);
			stack.push([node.get("First"), top[1] + 1]);
			var t = node.get("Title");
			items.push({depth: top[1], node: node,
			            title: (!none(t) && t.isString()) ? t.asString() : ""});
			return;
		}
		stopped = true;
	}
	return function at(pos) {
		try {
			if (!begun) begin();
			while (items.length <= pos && !stopped) step();
		} catch (e) { stopped = true; }
		return items[pos];
	};
}
function walkOutline(d, budget) {
	var spent = stopwatch();
	var cut = false;
	/* A page past it is no page. Guarded: load-bearing for test_renderer's
	 * p6 fakes (slowDoc, quickDoc), docs with no countPages -- without the
	 * try their walk throws and the budget rows lose their outline. */
	var nPages = Infinity;
	try { nPages = d.countPages(); } catch (e) { }
	/* A page-0 answer's check: a named one by its name; an explicit one by
	 * its raw item, paired by position (pos counts every item, in pre-order)
	 * and checked by depth and title. */
	var raw = rawOutline(d), pos = -1, here = null;
	function outlineForeign(u) {
		if (isNamed(u)) return namedForeign(d, u);
		var r = raw(pos);
		if (!r || r.depth !== here.depth || r.title !== here.title) return null;
		var dest = rawDest(r.node);
		return dest === null ? null : foreignDest(d, dest);
	}
	function outlineItems(items, depth) {
		if (!items) return;
		for (var i = 0; i < items.length && !cut; i++) {
			if (budget > 0 && spent() > budget) { cut = true; return; }
			var it = items[i];
			pos++;
			here = {depth: depth, title: (it.title === undefined || it.title === null)
			                             ? "" : String(it.title)};
			var dest = [-1, "-", "-"];
			if (typeof it.page === "number") dest = [it.page, "-", "-"];
			else if (it.uri) dest = destOf(d, it.uri, nPages, outlineForeign);
			/* A foreign destination (dest[3]) names no page of this document:
			 * kind f -- no row, and a nameless span (_read_outline rule 3b;
			 * his D3, "Name nothing there"). */
			var kind = dest[3] ? "f" : isInternal(it.uri) ? "i" : (it.uri ? "x" : "n");
			var titled = (it.title === undefined || it.title === null) ? "-" : "t";
			print("O " + depth + " " + dest[0] + " " + kind + titled + " " + dest[1] + " " + dest[2] + " " +
			      String(it.title).replace(/[\r\n\t]+/g, " "));
			outlineItems(it.down, depth + 1);
		}
	}
	try {
		outlineItems(d.loadOutline(), 0);
		print(cut ? "OUTLINE-CUT" : "OUTLINE-END");
	} catch (e) {
		print(/cycle/i.test(String(e)) ? "OUTLINE-FAILED cycle" : "OUTLINE-FAILED");
	}
}
"""

# The geometry probe. It has to be a string written to a temp file at call
# time: once the package is installed as a zipped .sublime-package there is
# no .js file on disk to hand mutool.
#
# `mutool pages` cannot do this job. When a page inherits /MediaBox from
# /Pages it emits an empty <page> element, and the prototype then defaulted
# every page of the document to 612x792 -- silently, on every LaTeX PDF
# produced by dvipdfm and friends. getBounds() resolves inheritance, applies
# /Rotate, and intersects with the CropBox, which is the box `mutool draw`
# actually rasterises.
_GEOMETRY_JS = _FORWARD_TIME_JS + "var sinceBegan = stopwatch();\n" + \
    _OPEN_JS + _OUTLINE_WALK_JS + r"""
if (locked) {
	reportLock();
} else {
	var n = doc.countPages();
	print("PAGES " + n);
	for (var i = 0; i < n; i++) {
		sinceBegan();                   // a reading per page: the skip's clock
		var pg = doc.loadPage(i);
		var b = pg.getBounds();
		var mx0 = b[0], my0 = b[1], mx1 = b[2], my1 = b[3];
		var cx0 = mx0, cy0 = my0, cx1 = mx1, cy1 = my1;
		var rot = 0;
		try {
			var o = pg.getObject();
			var mb = o.getInheritable("MediaBox");
			if (mb && mb.length === 4) {
				mx0 = mb.get(0).asNumber(); my0 = mb.get(1).asNumber();
				mx1 = mb.get(2).asNumber(); my1 = mb.get(3).asNumber();
				cx0 = mx0; cy0 = my0; cx1 = mx1; cy1 = my1;
			}
			var cb = o.getInheritable("CropBox");
			if (cb && cb.length === 4) {
				cx0 = cb.get(0).asNumber(); cy0 = cb.get(1).asNumber();
				cx1 = cb.get(2).asNumber(); cy1 = cb.get(3).asNumber();
			}
			var r = o.getInheritable("Rotate");
			if (r !== null && r !== undefined) rot = r.asNumber();
		} catch (e) { }
		/* The page's transform last (R-RECT: PageBox.ctm). */
		var ctm = "";
		try { ctm = " " + pg.getTransform().join(" "); } catch (e) { }
		print("P " + (i + 1) +
			" " + b[0] + " " + b[1] + " " + b[2] + " " + b[3] +
			" " + mx0 + " " + my0 + " " + mx1 + " " + my1 +
			" " + cx0 + " " + cy0 + " " + cx1 + " " + cy1 +
			" " + rot + ctm);
	}
	// Whether the document was repaired so far: the pages were read, the
	// walk not begun. A repair line on stderr with REPAIRED 0 came from the
	// walk (SD-7: the flag flips only when something read is broken).
	try { print("REPAIRED " + (doc.wasRepaired() ? 1 : 0)); } catch (e) { }
	if (scriptArgs[2] == "1") {
		if (sinceBegan() > @WALK_SKIP_MS@) print("OUTLINE-SKIPPED");
		else walkOutline(doc, @WALK_BUDGET_MS@);
	}
}
""".replace("@WALK_BUDGET_MS@", str(int(WALK_BUDGET_S * 1000))).replace(
    "@WALK_SKIP_MS@", str(int(WALK_SKIP_S * 1000)))

# doc.resolveLink() turns any destination -- including the named ones every
# hyperref PDF emits -- into a 0-based page, or -1. The prototype matched
# only '#page=N', so the outline of a LaTeX document came back empty; and it
# took depth from line.count("|"), which mutool writes exactly once per line,
# so every outline was flat. loadOutline() gives the real tree.

# Link rectangles. Two traps, both measured on the fixtures:
#
#   doc.resolveLink() must be given the URI *string*. Passing the Link object
#   returns -1 for every named destination -- which is what hyperref emits,
#   so it is every cross-reference in every LaTeX PDF. The outline probe
#   already learned this; the same mistake here would have produced links
#   that are all "external" and none of which go anywhere.
#
#   getLinks() bounds are in the rendered box's space, the same one the
#   structured text uses, so no separate transform is needed.
# One annotation as every script reads it (design 14.23.17.18 M1, M4): the
# reading of the file and the flush's fresh read after its save use the
# same function, spliced into both, so what the flush books is what the next
# read will say. One line per RECT rather than per annotation, with the
# annotation's index on it, because a text-markup annotation has one quad
# per line of text it covers and joining them here would mean inventing a
# separator that the contents could contain.
#
# Quads first, rect second, and getBounds() nowhere: see PageAnnotation for
# what that ordering is protecting against. The object number is the
# entry's own (getObject().asIndirect()), 0 for a direct dictionary: never
# the position in /Annots, which on verify.pdf page 16 holds Links and
# Popups getAnnotations() skips (o5, MEASURED).
#
# A record is matched by its PLACE, never by its rects (R-RECT, 2026-12-04;
# docs/PLAN.md "A mark's record lives in the PDF's own space"): every line
# carries, beside the rect, the same geometry in the PDF's own space,
# untransformed -- the /Rect, or each quad of /QuadPoints, read as mupdf
# reads them (an indirect array or number resolved, any other entry 0) --
# which same_record and the flush's fits() compare. The rects are this
# mutool's page, for drawing only, and two mutools give them differently
# (MEASURED on 1.23.10 and 1.28.5): 1.28.5's getRect() is the /Rect less /RD
# on every kind that answers, 1.23.10's the /Rect; without /AP a Square or
# Circle and the icon kinds are synthesized differently; and where the
# CropBox reaches past the MediaBox, 1.28.5 cuts the page to the MediaBox
# and 1.23.10 does not, so every rect and quad moves. BOXED is the kinds
# that answer getRect() on either tool: 3D and RichMedia throw on 1.23.10,
# so there their rect is the /Rect through the page's transform -- a mark
# on one tool is a mark on both. A /Rect that is not an array has the place
# 0,0,0,0 on both tools.
_READ_MARK_JS = r"""
function boxOfQuad(q) {
	var x0 = q[0], y0 = q[1], x1 = q[0], y1 = q[1];
	for (var i = 2; i < 8; i += 2) {
		if (q[i] < x0) x0 = q[i];
		if (q[i] > x1) x1 = q[i];
		if (q[i + 1] < y0) y0 = q[i + 1];
		if (q[i + 1] > y1) y1 = q[i + 1];
	}
	return [x0, y0, x1, y1];
}
var BOXED = {"Text": 1, "FreeText": 1, "Square": 1, "Circle": 1, "Stamp": 1,
             "Caret": 1, "FileAttachment": 1, "Sound": 1, "Redact": 1,
             "Movie": 1, "3D": 1, "RichMedia": 1};
/* Page pg's transform, or null where it throws (readMark then falls back
 * to getRect). */
function pageTransform(pg) {
	try { return pg.getTransform(); } catch (e) { return null; }
}
/* The entries of annotation a's array `key` as mupdf reads them
 * (pdf_array_get_real): a number, an indirect one resolved, and 0 for
 * anything else; null when the value is not an array (MEASURED, both
 * tools). */
function pdfNumbers(a, key) {
	var r = null;
	try { r = a.getObject().get(key); if (r) r = r.resolve(); }
	catch (e) { r = null; }
	if (!r || !r.isArray()) return null;
	var v = [];
	for (var k = 0; k < r.length; k++) {
		var e = null;
		try { e = r.get(k); if (e) e = e.resolve(); } catch (x) { e = null; }
		v.push(e && e.isNumber() ? +e.valueOf() : 0);
	}
	return v;
}
/* Numbers v from `from`, `count` of them, a missing one 0. */
function padded(v, from, count) {
	var out = [];
	for (var k = 0; k < count; k++)
		out.push(from + k < v.length ? v[from + k] : 0);
	return out;
}
/* Box b's four corners through transform ctm, as [x0, y0, x1, y1]. */
function through(b, ctm) {
	var xs = [], ys = [], corners = [[0, 1], [2, 1], [0, 3], [2, 3]];
	for (var k = 0; k < 4; k++) {
		var x = b[corners[k][0]], y = b[corners[k][1]];
		xs.push(ctm[0] * x + ctm[2] * y + ctm[4]);
		ys.push(ctm[1] * x + ctm[3] * y + ctm[5]);
	}
	return [Math.min.apply(null, xs), Math.min.apply(null, ys),
	        Math.max.apply(null, xs), Math.max.apply(null, ys)];
}
/* Annotation a, entry j of page i, whose transform is ctm (pageTransform:
 * the caller's, once per page). */
function readMark(i, j, a, ctm) {
	var kind = "Unknown";
	try { kind = String(a.getType()); } catch (e) { }
	var contents = "";
	try { contents = String(a.getContents()); } catch (e) { }
	var colour = "";
	try {
		var c = a.getColor();
		if (c && c.length) colour = c.join(",");
	} catch (e) { }
	/* MEASURED 2026-08-28 against mutool 1.23.10: getAuthor() returns a
	 * STRING, and getModificationDate() a Date OBJECT -- not the
	 * "D:20240820190655-06'00'" the file stores. An annotation with no
	 * date reads back at the epoch, so the Python side treats anything
	 * before 1990 as absent rather than printing 1970 under every note. */
	var author = "";
	try { author = String(a.getAuthor()); } catch (e) { }
	var when = "";
	try {
		var d = a.getModificationDate();
		if (d && typeof d.toISOString === "function")
			when = d.toISOString();
	} catch (e) { }
	var rects = [], place = [];
	try {
		var q = a.getQuadPoints();
		for (var k = 0; k < q.length; k++)
			rects.push(boxOfQuad(q[k]));
	} catch (e) { }
	if (rects.length) {
		var quads = pdfNumbers(a, "QuadPoints") || [];
		for (var k = 0; k < rects.length; k++)
			place.push(boxOfQuad(padded(quads, 8 * k, 8)));
	} else if (BOXED[kind] === 1) {
		/* The place: its /Rect's first four entries, the corners
		 * normalized (pdf_to_rect) -- the box of the points (x0, y0) and
		 * (x1, y1), twice. The rect: getRect(), this tool's own reading;
		 * where it throws (3D, RichMedia on 1.23.10), the place through
		 * the page's transform. */
		var own = pdfNumbers(a, "Rect");
		if (own) {
			own = padded(own, 0, 4);
			own = boxOfQuad(own.concat(own));
		}
		var drawn = null;
		try { drawn = a.getRect(); } catch (e) { drawn = null; }
		if (!drawn && own && ctm) drawn = through(own, ctm);
		if (drawn) {
			rects.push(drawn);
			place.push(own || [0, 0, 0, 0]);
		}
	}
	var obj = 0;
	try {
		var o = a.getObject();
		if (o.isIndirect()) obj = o.asIndirect();
	} catch (e) { obj = 0; }
	/* ReadOnly, Locked, LockedContents (LOCKS): a mask, never an equality
	 * -- 1.28.5 ORs NoZoom|NoRotate into a Text's flags (MEASURED). */
	var locks = 0;
	try { locks = a.getFlags() & LOCKS; } catch (e) { locks = 0; }
	return {page: i, index: j, obj: obj, kind: kind, contents: contents,
	        colour: colour, author: author, when: when, rects: rects,
	        place: place, locks: locks};
}
/* Which annotations are MARKS (hidden-marks design rev 3c, section 1): an
 * entry of a page's getAnnotations() that the screen draws, by mupdf's
 * view rule: none of Invisible (1), Hidden (2), NoView (32) -- on every
 * type; ToggleNoView ignored -- and, in a document with layers
 * (/OCProperties in the catalog), the mark's own run() paints something.
 * Without /OCProperties no optional content hides anything, so nothing is
 * run (MEASURED, 1.23.10 and 1.28.5). Replies, groups and review states
 * are the reply feature's (not yet): a drawn one is a mark here. */
var NOT_SHOWN = 1 | 2 | 32;
var READ_ONLY = 64, LOCKED = 128, LOCKED_CONTENTS = 512;
var LOCKS = READ_ONLY | LOCKED | LOCKED_CONTENTS;
function layered(d) {
	try {
		var root = d.getTrailer().get("Root");
		var ocp = root ? root.get("OCProperties") : null;
		return ocp !== null && ocp !== undefined && ocp.isDictionary();
	} catch (e) { return false; }
}
function inked(a) {
	var c = {n: 0};
	var f = function () { c.n++; };
	a.run({fillPath: f, strokePath: f, fillShade: f, fillImage: f,
	       fillImageMask: f, fillText: f, strokeText: f}, Matrix.identity);
	return c.n > 0;
}
function isMark(a, layers) {
	try { if (a.getFlags() & NOT_SHOWN) return false; } catch (e) { }
	if (layers) {
		try { return inked(a); } catch (e) { return true; }
	}
	return true;
}
function printMark(m) {
	for (var k = 0; k < m.rects.length; k++) {
		var r = m.rects[k];
		/* The JSON stays LAST, because the Python side splits with a
		 * maxsplit and a note's text is the one field that can hold
		 * anything. Author goes through JSON too -- a name is as
		 * free-form as a note. */
		print("N\t" + m.page + "\t" + m.index + "\t" + m.obj + "\t" +
		      r[0] + "\t" + r[1] + "\t" + r[2] + "\t" + r[3] + "\t" +
		      m.kind.replace(/[\r\n\t]+/g, " ") + "\t" + m.colour +
		      "\t" + JSON.stringify(m.author) + "\t" + m.when +
		      "\t" + m.locks + "\t" + m.place[k].join(",") +
		      "\t" + JSON.stringify(m.contents));
	}
}
"""

# The SNAPSHOT form (the better undo, design rev 4 3.2): the generic capture
# of a mark's own dictionary and its own Popup's (a /Popup whose /Parent is
# the mark), each {ref: {n, g}, dict}, plus the capturing tool's decoded
# text. The form: {t: "null"}, {t: "b", v}, a number {t: "n", s: printed}
# -- never its JS value (MuJS parses "208.24984741210938" to a double that
# prints "...936": check-rev2 A1) -- {t: "name", v}, a string {t: "s", h:
# hex of asByteString()}, {t: "a", v}, {t: "d", v}, an indirect reference
# {t: "r", n, g} (a generation read from toString(), "5 1 R": mupdf never
# checks it, PdfPane records and writes it). EQUALITY is equal canonical
# JSON: keys sorted, a number by its printed form, "-0" as "0" -- the same
# rule as history.canon (test_history H7 pins the bytes on both tools).
# REBUILD of a number: no "." -> newInteger(parseInt(s, 10)); 1.23.10's
# Number("-5") is NaN, and a negative integer came back 0 (check-rev3
# finding 1) -- with "." -> newReal(Number(s)) (signed reals parse).
# MuJS has no substr and no Uint8Array: substring and plain arrays.
_SER_JS = r"""
function hexOf(b) {
	var o = "";
	for (var i = 0; i < b.length; i++) {
		var c = b[i];
		if (typeof c !== "number") c = String(b).charCodeAt(i) & 255;
		o += (c < 16 ? "0" : "") + c.toString(16);
	}
	return o;
}
function unhex(h) {
	var b = [];
	for (var i = 0; i < h.length; i += 2)
		b.push(parseInt(h.substring(i, i + 2), 16));
	return b;
}
function refOf(o) {
	var m = /^(\d+) (\d+) R$/.exec(String(o));
	return m ? {n: +m[1], g: +m[2]} : null;
}
function ser(o) {
	if (o === null || o === undefined || o.isNull()) return {t: "null"};
	if (o.isIndirect()) {
		var r = refOf(o.toString());
		return {t: "r", n: r ? r.n : o.asIndirect(), g: r ? r.g : 0};
	}
	if (o.isBoolean()) return {t: "b", v: o.valueOf() ? true : false};
	if (o.isNumber()) return {t: "n", s: o.toString()};
	if (o.isName()) return {t: "name", v: String(o.asName())};
	if (o.isString()) return {t: "s", h: hexOf(o.asByteString())};
	if (o.isArray()) {
		var a = [];
		for (var i = 0; i < o.length; i++) a.push(ser(o.get(i)));
		return {t: "a", v: a};
	}
	if (o.isDictionary()) {
		var d = {}, ks = [];
		o.forEach(function (v, k) { ks.push(String(k)); });
		ks.sort();
		for (var i = 0; i < ks.length; i++) d[ks[i]] = ser(o.get(ks[i]));
		return {t: "d", v: d};
	}
	return {t: "?"};
}
function canon(x) {
	if (x === null || typeof x !== "object") return x;
	if (x instanceof Array) {
		var a = [];
		for (var i = 0; i < x.length; i++) a.push(canon(x[i]));
		return a;
	}
	if (x.t === "n") return {s: x.s === "-0" ? "0" : x.s, t: "n"};
	var ks = [], o = {};
	for (var k in x) ks.push(k);
	ks.sort();
	for (var i = 0; i < ks.length; i++) o[ks[i]] = canon(x[ks[i]]);
	return o;
}
function canonJSON(x) { return JSON.stringify(canon(x)); }
function same(a, b) { return canonJSON(a) === canonJSON(b); }
function rebuild(x) {
	switch (x.t) {
	case "null": return doc.newNull();
	case "r": return doc.newIndirect(x.n, x.g);
	case "b": return doc.newBoolean(x.v);
	case "n":
		return x.s.indexOf(".") < 0 ? doc.newInteger(parseInt(x.s, 10))
		                            : doc.newReal(Number(x.s));
	case "name": return doc.newName(x.v);
	case "s": return doc.newByteString(unhex(x.h));
	case "a":
		var a = doc.newArray();
		for (var i = 0; i < x.v.length; i++) a.push(rebuild(x.v[i]));
		return a;
	case "d":
		var d = doc.newDictionary();
		for (var k in x.v) d.put(k, rebuild(x.v[k]));
		return d;
	}
	throw new Error("cannot rebuild " + x.t);
}
/* A number a mutool cannot carry through (3.2): an integer past 2^31, a
 * real of 1e15 or more, a subnormal real. A restore never writes one. */
function exotic(x) {
	if (x === null || typeof x !== "object") return false;
	if (x instanceof Array) {
		for (var i = 0; i < x.length; i++) if (exotic(x[i])) return true;
		return false;
	}
	if (x.t === "n") {
		var v = Number(x.s);
		if (x.s.indexOf(".") < 0 && !/[eE]/.test(x.s))
			return Math.abs(parseInt(x.s, 10)) >= 2147483648;
		return Math.abs(v) >= 1e15 || (v !== 0 && Math.abs(v) <
		                               1.1754943508222875e-38);
	}
	for (var k in x) if (exotic(x[k])) return true;
	return false;
}
function textOf(o) {
	try {
		var c = o.get("Contents");
		if (c && c.isIndirect()) c = c.resolve();
		return c && c.isString() ? String(c.asString()) : "";
	} catch (e) { return ""; }
}
/* The capture of object n (generation g) and its own Popup, with its
 * decoded text; null when it is no dictionary. */
function capture(d, n, g) {
	var o = d.newIndirect(n, g).resolve();
	if (o === null || o === undefined || !o.isDictionary()) return null;
	var out = {mark: {ref: {n: n, g: g}, dict: ser(o)}, popup: null};
	var p = o.get("Popup");
	if (p !== null && p !== undefined && p.isIndirect()) {
		var pd = p.resolve();
		if (pd && pd.isDictionary()) {
			var sub = pd.get("Subtype"), par = pd.get("Parent");
			if (sub && sub.isName() && sub.asName() === "Popup" && par &&
			    par.isIndirect() && par.asIndirect() === n)
				out.popup = {ref: refOf(p.toString()), dict: ser(pd)};
		}
	}
	return {cap: out, text: textOf(o)};
}
/* The keys of two captures' dictionaries that differ, "K" or "Popup.K". */
function diffKeys(a, b) {
	var out = [];
	function walk(prefix, x, y) {
		var xv = (x && x.v) || {}, yv = (y && y.v) || {}, ks = {};
		for (var k in xv) ks[k] = 1;
		for (var k in yv) ks[k] = 1;
		var names = [];
		for (var k in ks) names.push(k);
		names.sort();
		for (var i = 0; i < names.length; i++) {
			var k = names[i];
			if (!(k in xv) || !(k in yv) || !same(xv[k], yv[k]))
				out.push(prefix + k);
		}
	}
	walk("", a.mark.dict, b.mark.dict);
	if (!a.popup !== !b.popup) out.push("Popup");
	else if (a.popup) walk("Popup.", a.popup.dict, b.popup.dict);
	return out;
}
/* ONE pass over every page dictionary's /Annots (3.4, 5.6): where each
 * number is linked, every entry's /IRT target, marks and not alike, and
 * the index of each page object ("<n> <g>", a relink's page check).
 * PASSES counts the passes a run made (row 1636). */
var PASSES = 0, INDEX = null;
function annotsIndex(d) {
	if (INDEX) return INDEX;
	PASSES++;
	var at = {}, replies = {}, pages = {}, n = d.countPages();
	for (var p = 0; p < n; p++) {
		var a = null, pg = null;
		try { pg = d.findPage(p); } catch (e) { pg = null; }
		var pr = pg ? refOf(pg.toString()) : null;
		if (pr) pages[pr.n + " " + pr.g] = p;
		try { a = pg.get("Annots"); } catch (e) { a = null; }
		if (!a || !a.isArray()) continue;
		for (var i = 0; i < a.length; i++) {
			var e = a.get(i);
			if (!e || !e.isIndirect()) continue;
			var num = e.asIndirect();
			(at[num] = at[num] || []).push(p);
			try {
				var irt = e.resolve().get("IRT");
				if (irt && irt.isIndirect()) {
					var to = irt.asIndirect();
					(replies[to] = replies[to] || []).push(num);
				}
			} catch (x) { }
		}
	}
	INDEX = {at: at, replies: replies, pages: pages};
	return INDEX;
}
/* An UNLINK RECORD R checked as a relink is (3.4): "ok", or why not. The
 * mark's own checks come first: "gone" (no dictionary there, or one that
 * is not the mark's kind of object -- a /Type or a /Subtype other than its
 * snapshot's; for a digest record, a /Subtype other than the entry's kind,
 * `R.kind`), "changed <keys>". Then its page:
 * "page" (the page object it was taken from is a page of the file at
 * another index: its page moved), "nopage" (that page object is no page of
 * the file any more). Then "linked" (a page outside R.others holds the
 * number; after the page check, as an insertion shifts those indices).
 * A recompile renumbers the objects: the mark's number is free or another
 * object's, so its own checks say "gone" -- whatever its old page's number
 * names now, maybe another page (the dev rig's RQ7 and its review,
 * 2026-12-12). A digest record's dictionary is Python's to compare
 * (`R.digest`): only its /Subtype is compared here. */
function unlinkVerdict(d, R) {
	var n = R.ref.n, g = R.ref.g, ix = annotsIndex(d), pageGone = false;
	var now = capture(d, n, g);
	if (!now) return "gone";
	var v = now.cap.mark.dict.v, sub = v.Subtype;
	if (!sub || sub.t !== "name") return "gone";
	if (R.digest) {
		/* No snapshot: the entry's kind (`R.kind`, the read's) names it. */
		if (R.kind && R.kind !== "Unknown" && sub.v !== R.kind)
			return "gone";
	} else {
		var was = R.snap.mark.dict.v;
		if (!was.Subtype || was.Subtype.t !== "name" ||
		    was.Subtype.v !== sub.v) return "gone";
		if (!v.Type !== !was.Type || (v.Type && !same(v.Type, was.Type)))
			return "gone";
		if (!same(now.cap.mark, R.snap.mark)) {
			var ks = diffKeys(now.cap, R.snap);
			return "changed " + ks.join(",");
		}
	}
	var pref = R.page >= 0 && R.page < d.countPages()
	           ? refOf(d.findPage(R.page).toString()) : null;
	if (!pref || pref.n !== R.pref.n || pref.g !== R.pref.g) {
		if (ix.pages[R.pref.n + " " + R.pref.g] !== undefined) return "page";
		pageGone = true;
	}
	var on = ix.at[n] || [], others = {};
	for (var i = 0; i < (R.others || []).length; i++) others[R.others[i]] = 1;
	for (var i = 0; i < on.length; i++)
		if (!others[on[i]]) return "linked";
	return pageGone ? "nopage" : "ok";
}
"""

# The marks a file already carries: the entries isMark keeps. With a CHECK
# (the better undo, design rev 4 5.1), after the page pass: each UNLINK
# RECORD as a relink checks it ("U <n> <g> <verdict>"; a digest record's
# capture printed as "UCAP" for Python to hash), each LINKED SNAPSHOT
# ("S <n> same|differs <keys>|gone", the capture printed as "SCAP" where it
# differs or is a digest's), and every /Annots entry's /IRT target, marks
# and hidden annotations alike ("R <reply> <parent> mark|hidden", 5.6).
# Compares, never stores: snapshots are taken by the saves' scripts only.
_ANNOTS_JS = _OPEN_JS + _READ_MARK_JS + _SER_JS + r"""
var CHECK = /*CHECK*/null;
if (locked) {
	reportLock();
} else {
	var n = doc.countPages(), layers = layered(doc), marked = {};
	for (var i = 0; i < n; i++) {
		var page = doc.loadPage(i);
		var annots = [];
		try { annots = page.getAnnotations(); } catch (e) { annots = []; }
		var ctm = annots.length ? pageTransform(page) : null;
		for (var j = 0; j < annots.length; j++)
			if (isMark(annots[j], layers)) {
				var m = readMark(i, j, annots[j], ctm);
				if (m.obj > 0) marked[m.obj] = true;
				printMark(m);
			}
	}
	if (CHECK) {
		var ix = annotsIndex(doc);
		for (var parent in ix.replies) {
			var rs = ix.replies[parent];
			for (var k = 0; k < rs.length; k++)
				print("R\t" + rs[k] + "\t" + parent + "\t" +
				      (marked[rs[k]] ? "mark" : "hidden"));
		}
		for (var k = 0; k < CHECK.u.length; k++) {
			var R = CHECK.u[k], verdict = unlinkVerdict(doc, R);
			/* The capture it met, for Python: a digest record's to hash,
			 * a changed one's for the cause rule (8.5). */
			if (R.digest || verdict.indexOf("changed") === 0) {
				var c = capture(doc, R.ref.n, R.ref.g);
				print("UCAP\t" + R.ref.n + "\t" +
				      (c ? JSON.stringify(c.cap) : "null"));
			}
			print("U\t" + R.ref.n + "\t" + R.ref.g + "\t" + verdict);
		}
		for (var k = 0; k < CHECK.s.length; k++) {
			var S = CHECK.s[k], c = null;
			if ((ix.at[S.n] || []).length) c = capture(doc, S.n, S.g);
			if (!c) { print("S\t" + S.n + "\tgone"); continue; }
			if (S.digest) {
				print("SCAP\t" + S.n + "\t" + JSON.stringify(c.cap) + "\t" +
				      JSON.stringify(c.text));
				print("S\t" + S.n + "\tdigest");
			} else if (same(c.cap, S.snap)) {
				print("S\t" + S.n + "\tsame");
			} else {
				print("SCAP\t" + S.n + "\t" + JSON.stringify(c.cap) + "\t" +
				      JSON.stringify(c.text));
				print("S\t" + S.n + "\tdiffers " + diffKeys(c.cap, S.snap)
				      .join(","));
			}
		}
		print("CHECKED\t" + PASSES);
	}
}
"""


# Writing annotations INTO a document -- the only thing in this package
# that changes a file the reader owns. ONE run per flush (design
# 14.23.15.3, C-21): its removals, then its note edits, then its additions
# (the order R9 measured), then ONE incremental save. Three runs, each with
# a save of its own, left the PDF appended to with every mark still pending
# when the second or third failed (B4; R9 16/16); one run is all or
# nothing, but for a kill inside the save itself.
#
# `doc.save(path, "incremental")` appends: measured, the original bytes are
# byte-for-byte the first 116,140 of the resulting file. So a failed write
# leaves a longer file whose original is intact at the head, which is what
# makes writing to the document itself defensible rather than reckless. A
# delete is an append too (it GREW the file by 186 bytes, 2026-08-27), and
# so is an edit. Written in place, an edit keeps the annotation's identity,
# where a removal and an addition would drop it, and it is a raw write: its
# text (and /T, /M as annotation_edit says) put straight into the
# dictionary, no setter and no update(), so the producer's /AP, /Rect and
# every other key but /RC stay (its own popup's copies follow it) -- update() replaced another program's look and, on
# mutool 1.23.10, moved its /Rect (raw-edit W1). A FreeText, whose look
# mupdf draws from its text, is redrawn (setContents, update()), its READ
# rect kept (measured, 1.23.10 and 1.28.5). Its PLACE (R-RECT,
# _READ_MARK_JS) moves where 1.28.5's redraw rewrites its /Rect (one with
# /RD: a callout, a cloudy box): the walk books the new one.
#
# A removal or an edit names its mark by OBJECT NUMBER on the op's page
# (M9), never by contents and never by index: master's key -- kind, exact
# contents, the first quad's box -- deleted a two-line highlight A for the
# one-line B that shares its first line, and never matched a note holding
# "\r" (round 1, MEASURED). The object found must still be the record the
# op was made against, every field but its contents (M3, K2: by kind and
# rects alone a removal after a renumbering deleted a colleague's green
# twin, and the save reported success), and its contents must still be the
# op's base (M5), a mark the screen still draws ("hidden", "undrawn") and
# one the file's locks do not close to the op ("locked"; hidden-marks):
# else the op is ORPHANED -- printed, nothing changed -- never applied
# elsewhere. A removal deletes every entry of the number on
# that page (M8). An addition whose page the file no longer has is orphaned
# too, not the end of the run (K3: "Page not found", nothing written).
# Every removal and edit is matched in ONE pass before the run's first write
# of any kind: a mark without /AP was read by the rect mupdf synthesizes when
# its page loads, which is what the tab's record held, and any write
# discards those appearances -- a found() after it read the file's raw /Rect
# and orphaned the op as another program's (raw-edit W2-W4, no-update M3).
# Since R-RECT (_READ_MARK_JS) a record is matched by its place, the file's
# own /Rect or quads, which no synthesized appearance moves; the one pass
# stays as it was.
#
# After the save, the file is opened afresh in the same run and every entry
# of each object edited or added is printed by readMark (M4, K7): what the
# flush books is what the file now says, /UserUnit's 180 x 180 note and a
# note's own /AP included (o3, RNOTE; H2 (a), (e) CONFIRMED). On the spec's
# `walk` pages only (R2-1 R-A): the ops' pages and, for an edited object,
# every page the tab's read has it on (M8) -- attack 3 found the set
# complete for every record the booking needs.
#
# The rects go in as QuadPoints for the text-markup kinds and as a Rect for
# the rest, and never through getBounds -- see PageAnnotation for the
# rotated-page measurement that decides it. A quad is written in the same
# space the structured text uses, corner order upper-left, upper-right,
# lower-left, lower-right.
_MARKUP_KINDS = ("Highlight", "Underline", "StrikeOut", "Squiggly")

# The walk after a save, and the read that stands in for its cut part
# (R2-1 R-B): the records of the objects `objs` names on `pages` of document
# `d`, page by page in the order given, each page's WALKED line printed
# after its last record -- a page whose WALKED arrived came whole. Only the
# pages the caller names, never every page: on 20,000 pages the full walk
# was 94 % of a flush (attack 2), the window a timeout fell into.
#
# The Page is held in `pg` while its annotations are read: an annotation
# does not keep its page alive in MuJS, so `d.loadPage(p).getAnnotations()`
# left the page to the GC, a cycle in the loop freed it, and getRect /
# getQuadPoints read freed memory -- mutool 1.23.10 died of SIGSEGV after
# SAVED on a page of dozens of commented marks, more often the longer the
# script's path (class-1 triage (A), 2026-11-25: a 10-line reproduction rc
# 139 3/3 unheld, 0 held; savenet_probe 1506).
_WALK_JS = r"""
function walk(d, pages, objs) {
	var n = d.countPages(), layers = layered(d);
	for (var i = 0; i < pages.length; i++) {
		var p = pages[i];
		var an = [];
		if (p >= 0 && p < n) {
			/* pg holds the Page: the note above _WALK_JS. */
			var pg = null;
			try { pg = d.loadPage(p); an = pg.getAnnotations(); }
			catch (e) { an = []; }
		}
		var ctm = an.length ? pageTransform(pg) : null;
		for (var j = 0; j < an.length; j++) {
			if (!isMark(an[j], layers)) continue;
			var m = readMark(p, j, an[j], ctm);
			if (m.obj > 0 && objs[m.obj]) printMark(m);
		}
		/*SPIN walk*/
		print("WALKED\t" + p);
	}
}
"""

# R-B's read: scriptArgs[2] the pages, scriptArgs[3] the objects, each a
# comma-separated list of numbers.
_RECORDS_JS = _OPEN_JS + _READ_MARK_JS + _WALK_JS + _SER_JS + r"""
function numbers(text) {
	var out = [], parts = String(text).split(",");
	for (var i = 0; i < parts.length; i++)
		if (parts[i] !== "") out.push(Number(parts[i]));
	return out;
}
if (locked) {
	reportLock();
} else {
	var objs = {}, wanted = numbers(scriptArgs[3]);
	for (var i = 0; i < wanted.length; i++) objs[wanted[i]] = true;
	walk(doc, numbers(scriptArgs[2]), objs);
	/* The better undo's R-B, in the same run: a SNAP of every object a
	 * cut report wrote and lost the SNAP of ({number: generation}). */
	if (scriptArgs.length > 4) {
		var snaps = JSON.parse(scriptArgs[4]);
		for (var n in snaps) {
			var c = capture(doc, +n, snaps[n]);
			print("SNAP\t" + n + "\t" + snaps[n] + "\t" +
			      (c ? JSON.stringify(c.cap) : "null") + "\t" +
			      JSON.stringify(c ? c.text : ""));
		}
		print("SNAPPED");
	}
}
"""

_FLUSH_JS = _OPEN_JS + _SAVE_COPY_JS + _READ_MARK_JS + _WALK_JS + _SER_JS + r"""
function near(a, b) { return Math.abs(a - b) < %(near)s; }
function noteText(t) {
	return String(t).replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}
function byNumber(page, obj) {
	var an = page.getAnnotations(), hits = [];
	for (var j = 0; j < an.length; j++) {
		var o = an[j].getObject();
		if (o.isIndirect() && o.asIndirect() === obj) hits.push(an[j]);
	}
	return hits;
}
/* Is read mark m still record r (same_record's rule): by its place, the
 * PDF's own space, which every mutool reads alike, where r carries one --
 * never its rects, which are this tool's page (R-RECT) -- else by its
 * rects (a record from before places). */
function fits(m, r) {
	if (m.kind !== r.kind || m.colour !== r.colour ||
	    m.author !== r.author || m.when !== r.when) return false;
	var mine = r.place ? m.place : m.rects, theirs = r.place || r.rects;
	if (mine.length !== theirs.length) return false;
	for (var k = 0; k < mine.length; k++)
		for (var e = 0; e < 4; e++)
			if (!near(mine[k][e], theirs[k][e])) return false;
	return true;
}
/* PDF date of `d`, as mupdf's setModificationDate writes it. */
function pdfDate(d) {
	function two(n) { return (n < 10 ? "0" : "") + n; }
	return "D:" + d.getUTCFullYear() + two(d.getUTCMonth() + 1) +
	       two(d.getUTCDate()) + two(d.getUTCHours()) +
	       two(d.getUTCMinutes()) + two(d.getUTCSeconds()) + "Z";
}
/* Whether mupdf draws this mark's look from its text: FreeText (measured,
 * 1.23.10 and 1.28.5; of the kinds readMark reads, the only one). */
function drawsText(a) {
	return String(a.getType()) === "FreeText";
}
/* Op s's text, author and date into annotation a: put straight into its
 * dictionary, no setter and no update(), so the producer's /AP and /Rect
 * stay; a mark whose look is its text is drawn anew by mupdf. The mark's
 * own Popup (its /Parent is the mark) follows: each copy of an entry it
 * carries, and its /RC goes whenever the text moves. */
function writeNote(a, s) {
	var keepAuthor = false;
	try { keepAuthor = (a.getFlags() & LOCKED) !== 0; } catch (e) { }
	var drawn = drawsText(a);
	writeNoteDict(a.getObject(), s, drawn, keepAuthor);
	if (drawn) {
		a.setContents(s.text);
		a.update();
	}
}
/* writeNote's raw puts on dictionary o (and its own Popup): also a
 * relink+note's text half (3.6), on a mark not drawn from its text. */
function writeNoteDict(o, s, drawn, keepAuthor) {
	var popup = o.get("Popup");
	var dicts = [o];
	if (popup !== null && popup.isDictionary()) {
		var sub = popup.get("Subtype"), parent = popup.get("Parent");
		if (sub !== null && sub.isName() && sub.asName() === "Popup" &&
		    parent !== null && parent.isIndirect() &&
		    parent.asIndirect() === o.asIndirect())
			dicts.push(popup);
	}
	var when = pdfDate(new Date());
	/* Locked forbids changing the mark's properties, not its contents
	 * (ISO 32000-1 Table 165): its author stays under claim. */
	for (var k = 0; k < dicts.length; k++) {
		var d = dicts[k], own = k === 0;
		if (s.claim && s.author && !keepAuthor &&
		    (own || d.get("T") !== null))
			d.put("T", doc.newString(s.author));
		if (s.claim && (own || d.get("M") !== null))
			d.put("M", doc.newString(when));
		if (!(own && drawn) && (own || d.get("Contents") !== null))
			d.put("Contents", doc.newString(s.text));
		d.delete("RC");
	}
}
/* A RESTORE's puts (3.5): every key of dictionary o whose value differs
 * from the target's form is put back from it, a key the target lacks is
 * deleted. No setter, no update(): a FreeText gets its own earlier /AP,
 * /Rect, /RD and /RC back, whatever annotation_edit says. */
function restoreDict(o, target, current) {
	for (var k in target.v)
		if (!(k in current.v) || !same(target.v[k], current.v[k]))
			o.put(k, rebuild(target.v[k]));
	for (var k in current.v)
		if (!(k in target.v)) o.delete(k);
}
function restoreCapture(target, current) {
	restoreDict(doc.newIndirect(target.mark.ref.n, target.mark.ref.g)
	            .resolve(), target.mark.dict, current.mark.dict);
	if (target.popup && current.popup)
		restoreDict(doc.newIndirect(target.popup.ref.n, target.popup.ref.g)
		            .resolve(), target.popup.dict, current.popup.dict);
}
/* Would a restore from current to target write an exotic number (3.2)? */
function restoresExotic(target, current) {
	function check(t, c) {
		for (var k in t.v)
			if ((!(k in c.v) || !same(t.v[k], c.v[k])) && exotic(t.v[k]))
				return true;
		return false;
	}
	return check(target.mark.dict, current.mark.dict) ||
	       (target.popup && current.popup &&
	        check(target.popup.dict, current.popup.dict));
}
/* The entries of op s's mark on its page, or [] after printing it as an
 * orphan, by its reason: "gone" (no page or no entry of its number),
 * "hidden" (its flags hide it now), "locked" (a lock refuses this op),
 * "another" (another record under its number), "edited" (its text is not
 * the op's base) or "undrawn" (its flags are clear, but in a layered
 * document it paints nothing). An addition's own reason, "page", is
 * printed by the add loop. An op whose base is a SNAPSHOT (`s.snap`, the
 * better undo 3.2) is matched by its capture, canonical-equal, in place of
 * its record and text: "edited" when its /Contents differs, else
 * "another". */
function found(what, i, s) {
	if (!(s.obj > 0) || s.page < 0 || s.page >= doc.countPages()) {
		print("ORPHAN\t" + what + "\t" + i + "\tgone");
		return [];
	}
	var page = doc.loadPage(s.page);
	var hits = byNumber(page, s.obj);
	if (!hits.length) {
		print("ORPHAN\t" + what + "\t" + i + "\tgone");
		return [];
	}
	var flags = 0;
	try { flags = hits[0].getFlags(); } catch (e) { flags = 0; }
	if (flags & NOT_SHOWN) {
		/* Not a mark now: its flags hide it -- another program's, PdfPane
		 * never writes /F. */
		print("ORPHAN\t" + what + "\t" + i + "\thidden");
		return [];
	}
	if (flags & (READ_ONLY | (what === "remove" ? LOCKED : LOCKED_CONTENTS))) {
		/* Locked since the read (the tab refuses it before). */
		print("ORPHAN\t" + what + "\t" + i + "\tlocked");
		return [];
	}
	if (s.snap) {
		var now = capture(doc, s.obj, s.gen || 0);
		if (!now || !same(now.cap, s.snap)) {
			var ks = now ? diffKeys(now.cap, s.snap) : ["Contents"];
			/* The capture it met, for the cause rule (8.5: exotic
			 * numbers name no cause). */
			if (now) print("OCAP\t" + what + "\t" + i + "\t" +
			               JSON.stringify(now.cap));
			print("ORPHAN\t" + what + "\t" + i + "\t" +
			      (ks.indexOf("Contents") >= 0 ? "edited" : "another") +
			      "\t" + ks.join(","));
			return [];
		}
	} else {
		var m = readMark(s.page, -1, hits[0], pageTransform(page));
		if (!fits(m, s.record)) {
			print("ORPHAN\t" + what + "\t" + i + "\tanother");
			return [];
		}
		if (noteText(m.contents) !== s.base) {
			print("ORPHAN\t" + what + "\t" + i + "\tedited");
			return [];
		}
	}
	if (!isMark(hits[0], layered(doc))) {
		/* Not a mark now, its flags clear: in a layered document it paints
		 * nothing -- a layer switched off, or a look emptied. Tested after
		 * the record and the text, so it is never PdfPane's own: an op is
		 * queued only for a text other than its base, so an own write that
		 * left the mark undrawn changed its text (or its record) and
		 * orphans above as "edited" or "another" (hidden-marks delta check,
		 * finding 1). */
		print("ORPHAN\t" + what + "\t" + i + "\tundrawn");
		return [];
	}
	return [page, hits];
}
/* Page p's /Annots as reference texts ("5 0 R"), in order. */
function annotsRefs(p) {
	var a = doc.findPage(p).get("Annots"), r = [];
	if (a && a.isArray())
		for (var i = 0; i < a.length; i++) r.push(String(a.get(i)));
	return r;
}
/* Insert ref at index `at` INTO array a, its own object kept (3.4; R-bb:
 * never a replacement array). MuJS has no insert: push the last, shift,
 * put (MEASURED: put at the length appends, 1.23.10 and 1.28.5). */
function insertAt(a, at, ref) {
	var len = a.length;
	if (at >= len) { a.push(ref); return; }
	a.push(a.get(len - 1));
	for (var k = len - 1; k > at; k--) a.put(k, a.get(k - 1));
	a.put(at, ref);
}
function printCapture(tag, op, i, c) {
	print(tag + "\t" + op + "\t" + i + "\t" +
	      (c ? JSON.stringify(c.cap) : "null") + "\t" +
	      JSON.stringify(c ? c.text : ""));
}
if (locked) {
	reportLock();
} else {
	/* The spec is a string literal of this script's own source, which
	 * JSON.parse reads, put there by apply_annotations as JSON with every
	 * character as itself: the script file is UTF-8 on every route to
	 * mutool, wsl.exe or native, so no command line's encoding comes into
	 * it, and no command line's length. Not an argument of ASCII JSON:
	 * that spells a character outside the BMP as a surrogate pair, which
	 * MuJS's JSON.parse -- and its lexer, in a literal -- keeps as two
	 * characters where getContents() gives one (MEASURED, mutool 1.23.10),
	 * so a note with an emoji never matched its base (review F2). Not an
	 * object literal: it compiled to bytecode per element, and past 505
	 * marks MuJS failed with "jump address integer overflow" (review round
	 * 2, N1). Joining the halves in JS crashed mutool (SIGSEGV, depending
	 * on the script's path: MEASURED), cause unknown (not the unheld page;
	 * class1-ab's review). */
	var ops = /*SPEC*/null;
	ops.restore = ops.restore || [];
	ops.relink = ops.relink || [];
	/* R2-1 R-A: mutool's stdout to a pipe goes out in 4,096-byte blocks
	 * (measured, natively and through wsl.exe), and a kill delivers only
	 * the blocks already out. A line of 8,192 spaces after a line puts it
	 * out at once, past any kill after it; nothing reads an all-space
	 * line. Built by join, once: a += loop is quadratic in MuJS (RIG-a(4):
	 * about 1 s for 65,536). */
	var PAD = Array(8193).join(" ");
	print("SIZE\t" + doc.countObjects());
	print(PAD);
	var touched = {}, snapOf = {};
	var gone = [], fixed = [], restoring = [], relinking = [];
	/* ONE matching pass before any write (the better undo 3.7): found() for
	 * removals, edits and restores; 3.4 for relinks (one /Annots pass); the
	 * reply check for every removal (5.6). */
	var ix = (ops.remove.length || ops.relink.length) ? annotsIndex(doc)
	                                                  : null;
	for (var i = 0; i < ops.remove.length; i++)
		gone.push(found("remove", i, ops.remove[i]));
	/* A reply counts unless its own removal goes through in this run
	 * (5.6): only removals found() matched leave, and one the reply check
	 * holds back holds back its parent's in turn -- never a reply linked
	 * to a parent taken out (review F7). */
	var leaving = {}, held = true;
	for (var i = 0; i < ops.remove.length; i++)
		if (gone[i].length) leaving[ops.remove[i].obj] = 1;
	while (held) {
		held = false;
		for (var i = 0; i < ops.remove.length; i++) {
			if (!gone[i].length) continue;
			var rs = ix.replies[ops.remove[i].obj] || [], counting = 0;
			for (var k = 0; k < rs.length; k++)
				if (!leaving[rs[k]]) counting++;
			if (counting) {
				print("ORPHAN\tremove\t" + i + "\treplies");
				gone[i] = [];
				delete leaving[ops.remove[i].obj];
				held = true;
			}
		}
	}
	for (var i = 0; i < ops.edit.length; i++)
		fixed.push(found("edit", i, ops.edit[i]));
	for (var i = 0; i < ops.restore.length; i++) {
		var s = ops.restore[i];
		var f = found("restore", i, s);
		if (f.length && restoresExotic(s.target,
		                               capture(doc, s.obj, s.gen || 0).cap)) {
			/* A number no mutool carries through: never written wrong. */
			print("ORPHAN\trestore\t" + i + "\texotic");
			f = [];
		}
		restoring.push(f);
	}
	for (var i = 0; i < ops.relink.length; i++) {
		var R = ops.relink[i].rec, why = unlinkVerdict(doc, R);
		if (why !== "ok") {
			var parts = why.split(" ");
			print("ORPHAN\trelink\t" + i + "\t" + parts[0] +
			      (parts.length > 1 ? "\t" + parts[1] : ""));
			relinking.push(null);
			continue;
		}
		var then = ops.relink[i].then;
		if (then && then.kind === "restore" && !R.digest &&
		    restoresExotic(then.target, R.snap)) {
			print("ORPHAN\trelink\t" + i + "\texotic");
			relinking.push(null);
			continue;
		}
		/* The Popup: relinked only if it is what PdfPane took out and no
		 * /Annots holds it; else the mark alone, its state said. */
		var pop = R.popup, withPopup = false;
		if (pop) {
			var pc = capture(doc, R.ref.n, R.ref.g);
			withPopup = !R.digest && pc && pc.cap.popup && R.snap.popup &&
			            same(pc.cap.popup, R.snap.popup) &&
			            !(ix.at[pop.n] || []).length;
			if (R.digest)
				withPopup = !(ix.at[pop.n] || []).length;
			if (!withPopup)
				print("POPUP\t" + i + "\t" + pop.n + "\tnot put back");
		}
		relinking.push({rec: R, withPopup: withPopup});
	}
	print("PASSES\t" + PASSES);
	/* Removals, in step order (3.3): around each deleteAnnotation the page's
	 * /Annots before and after; what left is the UNLINK RECORD's entries. */
	for (var i = 0; i < ops.remove.length; i++) {
		var f = gone[i], s = ops.remove[i];
		if (!f.length) continue;
		var g = 0, before = annotsRefs(s.page);
		for (var k = 0; k < before.length; k++) {
			var r = refOf(before[k]);
			if (r && r.n === s.obj) g = r.g;
		}
		printCapture("PRIOR", "remove", i, capture(doc, s.obj, g));
		for (var h = 0; h < f[1].length; h++) f[0].deleteAnnotation(f[1][h]);
		var after = annotsRefs(s.page), entries = [], k = 0;
		for (var j = 0; j < before.length; j++) {
			if (k < after.length && after[k] === before[j]) { k++; continue; }
			var r = refOf(before[j]);
			if (r) entries.push(j + ":" + r.n + ":" + r.g);
		}
		var others = [], on = ix.at[s.obj] || [];
		for (var j = 0; j < on.length; j++)
			if (on[j] !== s.page && others.indexOf(on[j]) < 0)
				others.push(on[j]);
		var pref = refOf(doc.findPage(s.page).toString());
		print("UNLINKED\t" + i + "\t" + s.page + "\t" + pref.n + "\t" +
		      pref.g + "\t" + g + "\t" + entries.join(",") + "\t" +
		      others.join(","));
		print("REMOVED\t" + i + "\t" + f[1].length);
	}
	/* Relinks, in REVERSE sequence (3.4): each entry at its index INTO the
	 * existing /Annots array, ascending; then their text halves. */
	var order = [];
	for (var i = 0; i < relinking.length; i++) if (relinking[i]) order.push(i);
	order.sort(function (a, b) {
		return ops.relink[b].rec.seq - ops.relink[a].rec.seq;
	});
	for (var o = 0; o < order.length; o++) {
		var i = order[o], R = relinking[i].rec;
		var pobj = doc.findPage(R.page), arr = pobj.get("Annots");
		if (!arr || !arr.isArray()) {
			arr = doc.newArray();
			pobj.put("Annots", arr);
			arr = pobj.get("Annots");
		}
		var es = R.entries.slice().sort(function (a, b) { return a[0] - b[0]; });
		for (var e = 0; e < es.length; e++) {
			if (R.popup && es[e][1] === R.popup.n && !relinking[i].withPopup)
				continue;
			insertAt(arr, es[e][0], doc.newIndirect(es[e][1], es[e][2]));
		}
		touched[R.ref.n] = true;
		snapOf[R.ref.n] = R.ref.g;
		print("RELINKED\t" + i);
	}
	for (var o = 0; o < order.length; o++) {
		var i = order[o], R = relinking[i].rec, then = ops.relink[i].then;
		if (!then) continue;
		var obj = doc.newIndirect(R.ref.n, R.ref.g).resolve();
		if (then.kind === "restore") {
			var cur = capture(doc, R.ref.n, R.ref.g);
			restoreCapture(then.target, cur.cap);
		} else {
			writeNoteDict(obj, then, false, false);
		}
		print("RELINKTEXT\t" + i);
	}
	for (var i = 0; i < ops.edit.length; i++) {
		var s = ops.edit[i];
		var f = fixed[i];
		if (!f.length) continue;
		var a = f[1][0];
		printCapture("PRIOR", "edit", i, capture(doc, s.obj, s.gen || 0));
		writeNote(a, s);
		/* `claim` makes the annotation the editor's: author and date both
		 * move. `keep` leaves the provenance alone -- a reviewer's comment
		 * stays theirs, with their date, after you fix a typo in it -- and
		 * the fact that it was edited is carried in the text instead,
		 * composed on the Python side where the previous such line can be
		 * found and rewritten rather than stacked. */
		touched[s.obj] = true;
		snapOf[s.obj] = s.gen || 0;
		print("CHANGED\t" + i);
	}
	for (var i = 0; i < ops.restore.length; i++) {
		var s = ops.restore[i];
		if (!restoring[i].length) continue;
		var cur = capture(doc, s.obj, s.gen || 0);
		printCapture("PRIOR", "restore", i, cur);
		restoreCapture(s.target, cur.cap);
		touched[s.obj] = true;
		snapOf[s.obj] = s.gen || 0;
		print("RESTORED\t" + i);
	}
	var pages = doc.countPages();
	for (var i = 0; i < ops.add.length; i++) {
		var s = ops.add[i];
		if (s.page < 0 || s.page >= pages) {
			print("ORPHAN\tadd\t" + i + "\tpage");
			continue;
		}
		var page = doc.loadPage(s.page);
		var a = page.createAnnotation(s.kind);
		/* Its place (the PDF's own space) through THIS tool's transform,
		 * which the setters invert: the file gets the place, whichever
		 * mutool the reader made it under (R-RECT). An addition from
		 * before places goes by its rects, as before. */
		var at = s.rects;
		if (s.place) {
			var ctm = pageTransform(page);
			if (ctm) {
				at = [];
				for (var j = 0; j < s.place.length; j++)
					at.push(through(s.place[j], ctm));
			}
		}
		if (s.quads) {
			var quads = [];
			for (var j = 0; j < at.length; j++) {
				var r = at[j];
				quads.push([r[0], r[1], r[2], r[1],
				            r[0], r[3], r[2], r[3]]);
			}
			a.setQuadPoints(quads);
		} else {
			a.setRect(at[0]);
		}
		if (s.colour) a.setColor(s.colour);
		if (s.contents) a.setContents(s.contents);
		/* MEASURED 2026-08-28: mutool sets NEITHER on its own -- an
		 * annotation PdfPane wrote came back with no /T and no /M at all,
		 * so the reader's own marks were the only ones in their own panel
		 * with a blank byline. The date always, because it is a fact and
		 * every other producer writes one. The name only when the reader
		 * has given one: an empty author omits the key entirely rather
		 * than writing "anonymous", which other readers would show as if
		 * it were somebody's name. */
		if (s.author) a.setAuthor(s.author);
		a.setModificationDate(new Date());
		a.update();
		var obj = a.getObject().asIndirect();
		touched[obj] = true;
		snapOf[obj] = refOf(a.getObject().toString()).g;
		print("ADDED\t" + i + "\t" + obj);
	}
	/*SPIN ops*/
	/* SAVING: the append begins, which the runner's deadline reads (its
	 * grace); SAVED: it is done, every op line above with it. */
	print("SAVING");
	print(PAD);
	/*SPIN saving*/
	/* ops.full: the print's copy only (_SAVE_COPY_JS); the read below is of
	 * the file the save wrote. */
	var savedTo = scriptArgs[0];
	if (ops.full)
		savedTo = saveCopy(ops.full);
	else
		saveIncremental();
	/*SPIN saved*/
	print("SAVED");
	print(PAD);
	var fresh = Document.openDocument(savedTo);
	if (fresh.needsPassword()) fresh.authenticatePassword(pw);
	walk(fresh, ops.walk || [], touched);
	/* SNAP (3.2): every object edited, restored, relinked or added, as the
	 * fresh instance reads it after the save. */
	for (var n in snapOf) {
		var c = capture(fresh, +n, snapOf[n]);
		print("SNAP\t" + n + "\t" + snapOf[n] + "\t" +
		      (c ? JSON.stringify(c.cap) : "null") + "\t" +
		      JSON.stringify(c ? c.text : ""));
	}
	print("SNAPPED");
}
""" % {"near": repr(savenet.NEAR_PT)}


_LINKS_JS = _OPEN_JS + _DEST_JS + r"""
/* The rendered-space rects of page i's raw Link annotations (/Dest, or a
 * GoTo's /D) whose destination is a foreign page object: read once per page,
 * and only for a page with an EXPLICIT link that resolved to page 0 (a named
 * one is checked once per name, namedForeign -- a beamer deck links its
 * title frame by name from every page, MEASURED). Matched to a getLinks()
 * link by its bounds, within 0.5 pt, through the page's own transform
 * (MEASURED on a /Rotate 90 page). */
function foreignRects(d, i, pg) {
	var out = [];
	try {
		var annots = d.findPage(i).get("Annots");
		if (none(annots) || !annots.isArray()) return out;
		var m = pg.getTransform();
		for (var k = 0; k < annots.length; k++) {
			var a = annots.get(k);
			if (none(a) || !a.isDictionary() || none(a.get("Subtype")) ||
			    a.get("Subtype").asName() != "Link") continue;
			var dest = rawDest(a);
			if (dest === null || foreignDest(d, dest) !== true) continue;
			var r = a.get("Rect"), xs = [], ys = [];
			[[0, 1], [2, 1], [0, 3], [2, 3]].forEach(function (c) {
				var px = r.get(c[0]).asNumber(), py = r.get(c[1]).asNumber();
				xs.push(m[0] * px + m[2] * py + m[4]);
				ys.push(m[1] * px + m[3] * py + m[5]);
			});
			out.push([Math.min.apply(null, xs), Math.min.apply(null, ys),
			          Math.max.apply(null, xs), Math.max.apply(null, ys)]);
		}
	} catch (e) { }
	return out;
}
function sameBox(f, b) {
	for (var k = 0; k < 4; k++) if (Math.abs(f[k] - b[k]) >= 0.5) return false;
	return true;
}
if (locked) {
	reportLock();
} else {
	var n = doc.countPages();
	for (var i = 0; i < n; i++) {
		var page = doc.loadPage(i);
		var links = page.getLinks();
		var rects = null;
		for (var j = 0; j < links.length; j++) {
			var l = links[j];
			var b = l.getBounds();
			var uri = String(l.getURI());
			var dest = destOf(doc, uri, n, function (u) {
				if (isNamed(u)) return namedForeign(doc, u);
				if (rects === null) rects = foreignRects(doc, i, page);
				for (var f = 0; f < rects.length; f++)
					if (sameBox(rects[f], b)) return true;
				return false;
			});
			/* target: the page, -1 (internal, does not resolve), x (not
			 * internal) -- so isInternal stays the one rule, here. */
			var target = isInternal(uri) ? dest[0] : "x";
			print("K\t" + i + "\t" + b[0] + "\t" + b[1] + "\t" + b[2] +
			      "\t" + b[3] + "\t" + target + "\t" + dest[1] + "\t" +
			      dest[2] + "\t" + uri.replace(/[\r\n\t]+/g, " "));
		}
	}
}
"""


# The page appearances "scheme" and "readable" (hue design rev4). mutool draw
# has -I (invert) and -G (gamma) but no tint, so this is the only route:
# MuPDF's fz_tint_pixmap and fz_invert_pixmap_luminance, through the JS
# binding.
#
# Two operations, because one is not enough. tint alone maps black and white
# onto two chosen colours, and run downhill (light paper to dark ink) it
# complements everything between -- a yellow curve came out blue (177
# degrees). So the tint always runs UPHILL, from the darker of ink and paper
# to the lighter (light_paper, decided in Python), and a page whose dominant
# tone is on the other side from the paper is flipped first with
# invertLuminance, which flips light and dark and leaves hue alone (14
# degrees on the same pixel). The hues of figures survive on a near-grey
# pair; a strongly coloured paper (Solarized Dark) pulls dark figure colours
# toward its own, and a scheme whose ink is brighter than its paper in one
# channel cannot keep that channel.
#
# The SIDE is read on a VERDICT raster, a second render of the page at a
# fixed VERDICT_W px wide, so a page gets one verdict at every zoom (hue
# rev4, rule R2: MuPDF's image scaling moved a near-threshold page's share
# with the width). On it a fixed 24 x 32 grid of the page is sampled, each
# point jittered inside its cell by a fixed R2 sequence (rule R1: centred
# points ran along US wide ruling, 24.75 pt = 792/32), on Rec. 709 luma
# (rev3 F1: the green channel called coral dark and teal light).
#
# A page is only flipped when its modal band is a LANDSLIDE (>= 55 % of the
# grid). Measured on the fixtures on this raster (hue design rev5.1, 2.1): text
# pages 85-100 %, slides 64-92 %, a picture page with a little text 61 %,
# photographs 20 and 37 %, a full-page picture 12 %. A document has a
# background; a page with no dominant tone, as most photographs, is left as
# its author made it, and one that is mostly a single dark tone (a night
# sky, a picture on black) is flipped like a dark slide.
#
# "scheme" is strict: the dominant tone always lands on the scheme's paper.
# "readable" (his, 2026-11-28) starts from that side and leaves it only when
# the page's TEXT reads below WCAG 4.5:1 there and at least BETTER times
# better on the other side (hue rev5, rev5.1). The text is MuPDF's structured
# text of the page already loaded, walked for at most WALK_MAX characters
# (a sentinel throw ends the walk; the C side's stext still grows with the
# page, about 90 bytes a character). A run is a line's characters of one
# colour: its ink is that colour as stext reports it, its paper the modal
# colour of five points in each sampled character's quad on the verdict
# raster. A run counts when its text shows on the raster (runShows); a page
# with fewer than MIN_SHOWN characters that show is judged as having no
# text, and keeps scheme's side. The page's contrast on each side is the
# median over runs weighted by characters, both sides computed in
# arithmetic: invertLuminance's flip (within 0.4 a channel of MuPDF) and the
# tint, which is linear per channel.
#
# The cost (hue design rev5.1, 2.4): the page is interpreted once, into a
# display list that the picture, the verdict raster and the text all read.
# Scheme measured 15-170 % over a plain render (the most at small widths --
# +165 % at 300 px on 1.23.10, the build review --
# the least at 2000 px); readable 10-20 ms a page more on a page of text, on
# both mutools. On a page of a million characters readable's extra is
# MuPDF's own stext: 104 against 32 MB, +0.15 s on 1.23.10, +3.2 s on 1.28.5.
_TINT_JS = _OPEN_JS + r"""
var width = parseInt(scriptArgs[2]);
var outdir = scriptArgs[3];
var ink = parseInt(scriptArgs[4]);
var paper = parseInt(scriptArgs[5]);
var maxpx = parseInt(scriptArgs[6]);
var lightPaper = scriptArgs[7] == "1";
var readable = scriptArgs[8] == "readable";
var low = lightPaper ? ink : paper, high = lightPaper ? paper : ink;
var VERDICT_W = 400, GRID_X = 24, GRID_Y = 32, LANDSLIDE = 55, READS = 4.5;
var BETTER = parseFloat(scriptArgs[9]) || 1.2;
var WALK_MAX = 1500;     // readable walks at most this many characters a page
var TEXT_SAMPLES = 200;  // ... and samples at most this many of them
var MIN_SHOWN = 20;      // fewer characters that show than this: no text
function jit(k, axis) {            // a fixed R2 sequence in [0.1, 0.9)
	var a = axis ? 0.7548776662466927 : 0.5698402909980532;
	return 0.1 + 0.8 * ((0.5 + a * (k + 1)) % 1);
}
var LIN = [];
for (var q = 0; q < 256; q++) {
	var c = q / 255;
	LIN[q] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}
function rel(rgb) {                // WCAG relative luminance, 0..255 input
	function l(v) {
		var i = Math.max(0, Math.min(255, Math.round(v)));
		return LIN[i];
	}
	return 0.2126 * l(rgb[0]) + 0.7152 * l(rgb[1]) + 0.0722 * l(rgb[2]);
}
function ratio(a, b) {
	var x = rel(a), y = rel(b);
	return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
function tinted(rgb) {             // fz_tint_pixmap's map, in arithmetic
	var out = [];
	for (var k = 0; k < 3; k++) {
		var lo = (low >> (16 - 8 * k)) & 255, hi = (high >> (16 - 8 * k)) & 255;
		out.push(lo + rgb[k] * (hi - lo) / 255);
	}
	return out;
}
function colourKey(color) {       // stext's colour as one number, 0xRRGGBB
	if (typeof color == "number") return color;      // 1.23: 0xRRGGBB
	var c = rgbOf(color);
	return (c[0] << 16) | (c[1] << 8) | c[2];
}
function rgbOf(color) {           // stext's colour, as 0..255 RGB
	if (typeof color == "number")
		return [(color >> 16) & 255, (color >> 8) & 255, color & 255];
	var c = color || [0], v = function (x) { return Math.round(255 * x); };
	if (c.length == 1) return [v(c[0]), v(c[0]), v(c[0])];
	if (c.length == 4) return [v((1 - c[0]) * (1 - c[3])), v((1 - c[1]) * (1 - c[3])),
	                           v((1 - c[2]) * (1 - c[3]))];
	return [v(c[0]), v(c[1]), v(c[2])];
}
function runPaper(p, quads, bounds, sc, ink) {
	// The paper a run of text is read against, or null when it does not
	// show. Five points inside each character's quad (its centre and,
	// at a sixth in from each side, its four corners) on the verdict
	// raster; a glyph covers well under half its quad, so the modal colour
	// (16 levels a channel) of the points is the paper. Whether the run
	// shows is runShows'.
	var pw = p.getWidth(), ph = p.getHeight(), counts = {}, sums = {}, best = null, seen = [];
	var at = [[1 / 2, 1 / 2], [1 / 6, 1 / 6], [5 / 6, 1 / 6], [1 / 6, 5 / 6], [5 / 6, 5 / 6]];
	for (var n = 0; n < quads.length; n++) {
		var Q = quads[n];
		for (var ai = 0; ai < at.length; ai++) {
			var u = at[ai][0], v = at[ai][1];  // ul + u (ur - ul) + v (ll - ul)
			var x = Math.floor((Q[0] + u * (Q[2] - Q[0]) + v * (Q[4] - Q[0]) - bounds[0]) * sc);
			var y = Math.floor((Q[1] + u * (Q[3] - Q[1]) + v * (Q[5] - Q[1]) - bounds[1]) * sc);
			if (x < 0 || y < 0 || x >= pw || y >= ph) continue;
			var c = [p.getSample(x, y, 0), p.getSample(x, y, 1), p.getSample(x, y, 2)];
			seen.push(c);
			var key = (c[0] >> 4) + "," + (c[1] >> 4) + "," + (c[2] >> 4);
			counts[key] = (counts[key] || 0) + 1;
			if (!sums[key]) sums[key] = [0, 0, 0];
			for (var k = 0; k < 3; k++) sums[key][k] += c[k];
			if (best === null || counts[key] > counts[best]) best = key;
		}
	}
	if (best === null) return null;
	var bg = [sums[best][0] / counts[best], sums[best][1] / counts[best], sums[best][2] / counts[best]];
	var d = [ink[0] - bg[0], ink[1] - bg[1], ink[2] - bg[2]];
	var dd = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
	if (dd < 1) return null;              // the text is the paper's own colour
	var moved = function (c) {
		return ((c[0] - bg[0]) * d[0] + (c[1] - bg[1]) * d[1] + (c[2] - bg[2]) * d[2]) >= 0.25 * dd;
	};
	for (var k = 0; k < seen.length; k++)
		if (moved(seen[k])) return bg;
	return runShows(p, quads, bounds, sc, moved) ? bg : null;
}
function runShows(p, quads, bounds, sc, moved) {
	// Does a run's text show on the verdict raster? When none of the five
	// points moved a quarter of the way from the paper to the ink, every
	// pixel of each sampled quad's box (at most 12 x 12, a lattice beyond)
	// is looked at, stopping at the first that moved. Invisible text (an
	// OCR layer, Tr 3) and text under a flat fill are in stext but not on
	// the page; a thin or bold glyph whose five points all missed a stroke
	// is (hue rev5.1, F5: a 40 pt bold "MWMW" had counted as no text).
	var pw = p.getWidth(), ph = p.getHeight();
	for (var n = 0; n < quads.length; n++) {
		var Q = quads[n], xs = [Q[0], Q[2], Q[4], Q[6]], ys = [Q[1], Q[3], Q[5], Q[7]];
		var x0 = Math.max(0, Math.floor((Math.min.apply(null, xs) - bounds[0]) * sc));
		var x1 = Math.min(pw - 1, Math.floor((Math.max.apply(null, xs) - bounds[0]) * sc));
		var y0 = Math.max(0, Math.floor((Math.min.apply(null, ys) - bounds[1]) * sc));
		var y1 = Math.min(ph - 1, Math.floor((Math.max.apply(null, ys) - bounds[1]) * sc));
		var sx = Math.max(1, Math.ceil((x1 - x0 + 1) / 12)), sy = Math.max(1, Math.ceil((y1 - y0 + 1) / 12));
		for (var y = y0; y <= y1; y += sy)
			for (var x = x0; x <= x1; x += sx)
				if (moved([p.getSample(x, y, 0), p.getSample(x, y, 1), p.getSample(x, y, 2)]))
					return true;
	}
	return false;
}
function weightedMedian(pairs) {   // [value, weight], the weight's median
	pairs.sort(function (u, v) { return u[0] - v[0]; });
	var total = 0, run = 0;
	for (var k = 0; k < pairs.length; k++) total += pairs[k][1];
	for (var k = 0; k < pairs.length; k++) {
		run += pairs[k][1];
		if (run * 2 >= total) return pairs[k][0];
	}
	return pairs[pairs.length - 1][0];
}
function flipped(rgb) {            // invertLuminance's map, in arithmetic:
	var y = (39336 * rgb[0] + 76884 * rgb[1] + 14900 * rgb[2] + 32768) / 131072;
	var d = 258 - 2 * Math.floor(y);  // within 2 per channel of MuPDF's
	return [Math.max(0, Math.min(255, rgb[0] + d)), Math.max(0, Math.min(255, rgb[1] + d)),
	        Math.max(0, Math.min(255, rgb[2] + d))];
}
function boundedScale(px0, w, h) { // the pixel bound, solved on the width
	var scale = px0 / w, a = h / w;
	if (maxpx > 0 && px0 * (px0 * a + 1) > maxpx) {
		var px = Math.floor((-1 + Math.sqrt(1 + 4 * a * maxpx)) / (2 * a));
		scale = Math.max(1, px) / w;
	}
	return scale;
}
function sample(p, pts) {
	var out = [];
	for (var k = 0; k < pts.length; k++)
		out.push([p.getSample(pts[k][0], pts[k][1], 0),
		          p.getSample(pts[k][0], pts[k][1], 1),
		          p.getSample(pts[k][0], pts[k][1], 2)]);
	return out;
}
function mean(cols, idx) {
	var m = [0, 0, 0];
	for (var k = 0; k < idx.length; k++)
		for (var j = 0; j < 3; j++) m[j] += cols[idx[k]][j] / idx.length;
	return m;
}
var pix, vpix;
if (locked) {
	reportLock();
} else {
	var count = doc.countPages();
	for (var i = 10; i < scriptArgs.length; i++) {
		var n = parseInt(scriptArgs[i]);
		if (n < 1 || n > count) continue;
		// "n:w:h": exactly w x h px (077 rows, raster_dims: the bound is
		// already applied there); "n": the width, as before.
		var sized = scriptArgs[i].split(":");
		try {
			var page = doc.loadPage(n - 1);
			var b = page.getBounds();
			var w = b[2] - b[0], h = b[3] - b[1];
			if (w <= 0) continue;
			// The one place the pixel bound can be applied exactly: the page
			// box is right here, so there is no need for mutool draw's
			// conservative fit-within box (see raster_height_cap).
			var scale = boundedScale(width, w, h), down = scale;
			if (sized.length == 3 && h > 0) {
				scale = parseInt(sized[1]) / w;
				down = parseInt(sized[2]) / h;
			}
			// The page is interpreted once, into a display list, and the
			// picture, the verdict raster and readable's text are all read
			// from it (rev5.1: on 1.28.5 a page of a million characters
			// took 16 s to interpret, once per read).
			var list = page.toDisplayList();
			pix = list.toPixmap(Matrix.scale(scale, down),
			                    ColorSpace.DeviceRGB, false);
			var vscale = boundedScale(VERDICT_W, w, h);
			// Reused only when uniform: runPaper maps it by vscale alone.
			vpix = Math.abs(vscale - scale) < 1e-9 && down == scale ? pix
			       : list.toPixmap(Matrix.scale(vscale, vscale),
			                       ColorSpace.DeviceRGB, false);
			var pw = vpix.getWidth(), ph = vpix.getHeight(), pts = [];
			for (var gy = 0; gy < GRID_Y; gy++)
				for (var gx = 0; gx < GRID_X; gx++) {
					var kk = gy * GRID_X + gx;
					pts.push([Math.min(pw - 1, Math.floor((gx + jit(kk, 0)) * pw / GRID_X)),
					          Math.min(ph - 1, Math.floor((gy + jit(kk, 1)) * ph / GRID_Y))]);
				}
			var cols = sample(vpix, pts), bands = [], hist = [];
			for (var k = 0; k < 16; k++) hist[k] = 0;
			for (var k = 0; k < cols.length; k++) {
				var L = 0.2126 * cols[k][0] + 0.7152 * cols[k][1] + 0.0722 * cols[k][2];
				bands.push(Math.min(15, Math.floor(L / 16)));
				hist[bands[k]]++;
			}
			var modal = 0;
			for (var k = 0; k < 16; k++) if (hist[k] > hist[modal]) modal = k;
			var share = 100 * hist[modal] / cols.length;
			var dominant = share >= LANDSLIDE;
			// strict: the dominant tone lands on the scheme's paper
			var flip = dominant && (modal >= 8) != lightPaper;
			var said = "";
			if (readable && dominant) {
				// The contrast is judged only where the page's text is (his,
				// 2026-11-28), from the text as MuPDF reads it for search:
				// each character's quad and fill colour (stext's own colour;
				// 1.23 gives 0xRRGGBB, 1.28 a component array). A run is a
				// line's characters of one colour; its paper is read on the
				// verdict raster inside those characters' quads (runPaper).
				// The page's contrast is the median over runs, each weighted
				// by its characters, so a big pale watermark of twenty
				// letters does not outvote the body. The walk stops after
				// WALK_MAX characters, so its time and its JS memory are
				// bounded (rev5.1, F1-F3); a page with fewer than MIN_SHOWN
				// characters that show has no text (F5: a page number).
				var runs = [], byKey = null, total = 0, STOP = {};
				try {
					list.toStructuredText().walk({
						beginLine: function () { byKey = {}; },
						onChar: function (c, origin, font, size, quad, color) {
							if (byKey === null || c == " " || c == "\u00a0") return;
							var key = colourKey(color);
							if (!byKey[key]) { byKey[key] = {ink: rgbOf(color), quads: []}; runs.push(byKey[key]); }
							byKey[key].quads.push(quad);
							if (++total >= WALK_MAX) throw STOP;    // the bound (rev5.1, F1-F3)
						}
					});
				} catch (e) {
					if (e !== STOP) { runs = []; total = 0; }   // no text read: scheme's side
				}
				// TEXT_SAMPLES characters at most, by one stride over the walk
				var stride = Math.max(1, Math.ceil(total / TEXT_SAMPLES));
				var keeps = [], turns = [], seenRuns = 0, shown = 0, index = 0, sampled = 0;
				for (var ri = 0; ri < runs.length; ri++) {
					var run = runs[ri], picked = [];
					for (var q = 0; q < run.quads.length; q++, index++)
						if (index % stride == 0) picked.push(run.quads[q]);
					if (!picked.length) continue;
					sampled += picked.length;
					var bg = runPaper(vpix, picked, b, vscale, run.ink);
					if (bg === null) continue;
					seenRuns++;
					shown += run.quads.length;
					keeps.push([ratio(tinted(bg), tinted(run.ink)), run.quads.length]);
					turns.push([ratio(tinted(flipped(bg)), tinted(flipped(run.ink))), run.quads.length]);
				}
				if (shown < MIN_SHOWN) keeps = [];   // a page number alone is not the page's text
				if (keeps.length) {           // a page with no text keeps scheme's side
					var keep = weightedMedian(keeps), turned = weightedMedian(turns);
					var here = flip ? turned : keep, there = flip ? keep : turned;
					if (here < READS && there >= here * BETTER) flip = !flip;
					said = " " + keep.toFixed(2) + " " + turned.toFixed(2) + " " + seenRuns + " " + shown + " " + total + " " + sampled;
				} else {
					said = " - - 0 " + shown + " " + total + " " + sampled;
				}
			}
			if (flip) pix.invertLuminance();
			pix.tint(low, high);
			pix.saveAsPNG(outdir + "/p" + n + ".png");
			print("T " + n + " " + modal + " " + share.toFixed(1) + " " +
			      (flip ? 1 : 0) + said);
		} catch (e) {
			print("E " + n + " " + e);
		}
	}
}
"""

# Copy > Image's device (design v4.1 on v4, 4.1). What every pass over a
# page's display list shares -- the scan's here, and the copy's -- so that
# each counts z the same way (W8): z is the ordinal of fillImage calls,
# those inside a soft mask's definition included, and nothing else. Its
# text handler and glyphBoxes serve a clip made of text (clipText's rings)
# and the copy; the scan walks no text (design v4.1 10.11: Image and the
# text entries do not block each other, his decision of 2026-11-10).
#
# What 1.23.10 does, measured (copy-image notes and attacks):
#   * Page.run draws nothing; a display list's run does (pinned).
#   * toDisplayList(false) leaves the annotations and widgets out, so our
#     own marks never enter the records and z is the page content's (U1).
#   * beginGroup(area, isolated, knockout, blendmode, alpha): the alpha is
#     the FIFTH argument (V2).
#   * a throw from a handler ends that run's delivery, and run() returns as
#     if it had finished, with "Ignoring error during interpretation" on
#     stderr. So every handler is guarded: an error is kept and the page
#     says so, never a page cut short in silence (W8). A pass stopped on
#     purpose throws STOP.
#   * a soft mask stays on the clip stack from endMask until its own
#     popClip: endMask pushes a placeholder for it (V5).
#   * beginTile and op_Do_form are never defined: either breaks mutool
#     (attack-mechanism A1). Images inside a tiling pattern arrive at the
#     pattern's own position (R2).
#   * Path.getBounds overstates by up to 10 pt: clips are walked and
#     flattened (A3).
_PICTURE_DEVICE_JS = r"""
var STOP = new Error("PdfPane: the pass is done");
var FLAT = 0.1;                 // curves flattened to within this, in pt
function tr(m, x, y) {
	return [x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]];
}
function corners(m) { return [tr(m, 0, 0), tr(m, 1, 0), tr(m, 1, 1), tr(m, 0, 1)]; }
function boxOf(points, grow) {
	var b = [Infinity, Infinity, -Infinity, -Infinity];
	for (var i = 0; i < points.length; i++) {
		b[0] = Math.min(b[0], points[i][0]); b[1] = Math.min(b[1], points[i][1]);
		b[2] = Math.max(b[2], points[i][0]); b[3] = Math.max(b[3], points[i][1]);
	}
	grow = grow || 0;
	return [b[0] - grow, b[1] - grow, b[2] + grow, b[3] + grow];
}
function meet(a, b) {
	return [Math.max(a[0], b[0]), Math.max(a[1], b[1]),
	        Math.min(a[2], b[2]), Math.min(a[3], b[3])];
}
function overlaps(a, b) {
	return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
}
// A path in page space: its rings, each a list of points, curves cut into
// lines no further than FLAT from the curve. A closed ring ends where it
// started, so a stroke's band follows the closing line too.
function flatten(path, ctm) {
	var rings = [], ring = null, last = null, start = null;
	function begin(q) { ring = [q]; rings.push(ring); start = q; last = q; }
	path.walk({
		moveTo: function (x, y) { begin(tr(ctm, x, y)); },
		lineTo: function (x, y) {
			var q = tr(ctm, x, y);
			if (!ring) begin(q); else { ring.push(q); last = q; }
		},
		curveTo: function (x1, y1, x2, y2, x3, y3) {
			var p0 = last, p1 = tr(ctm, x1, y1), p2 = tr(ctm, x2, y2), p3 = tr(ctm, x3, y3);
			if (!ring) begin(p0 = p1);
			var d = Math.max(Math.abs(p0[0] - 2 * p1[0] + p2[0]) + Math.abs(p0[1] - 2 * p1[1] + p2[1]),
			                 Math.abs(p1[0] - 2 * p2[0] + p3[0]) + Math.abs(p1[1] - 2 * p2[1] + p3[1]));
			var n = Math.max(1, Math.ceil(Math.sqrt(d * 0.75 / FLAT)));
			for (var i = 1; i <= n; i++) {
				var t = i / n, u = 1 - t;
				ring.push([u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
				           u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]]);
			}
			last = p3;
		},
		closePath: function () {
			if (ring && start) { ring.push(start); last = start; }
			ring = null;
		}
	});
	return rings;
}
// A glyph's box in page space: its advance across, from 0.2 em below the
// baseline to 0.8 em above it.
function glyphBoxes(text, ctm, each) {
	text.walk({ showGlyph: function (font, trm, glyph, unicode, wmode) {
		var m = Matrix.concat(trm, ctm), advance = 0.6;
		try { advance = font.advanceGlyph(glyph, wmode) || 0.6; } catch (e) {}
		each(boxOf([tr(m, 0, -0.2), tr(m, advance, -0.2), tr(m, 0, 0.8), tr(m, advance, 0.8)]));
	} });
}
// The device. `on` holds what a pass does with what it meets: image(z,
// image, ctm, alpha) at depth 0, text(text, ctm, alpha), stencil(image,
// ctm), and clips: whether the clip stack's shapes are kept. Beside the
// shapes, `calls` keeps each clip as it came ([name, its arguments]) and
// each soft mask as ["mask", dev.mask] -- what a pass set there while the
// mask was defined -- for a pass that issues the stack again (the copy). `on.armed` says which of
// text and stencil are handled from the start; the rest are armed at the
// page's first image (A4: a handler costs a call per op, even one that does
// nothing). The pass's state is on the device, for its hooks to read.
function pictureDevice(on) {
	var dev = { z: -1, depth: 0, clips: [], calls: [], mask: null, alphas: [1],
	            error: null };
	function guard(name, fn) {
		return function () {
			if (dev.error) throw STOP;
			try { return fn.apply(null, arguments); }
			catch (e) {
				if (e !== STOP) dev.error = "handler " + name + ": " + e;
				throw e;
			}
		};
	}
	function push(clip, call) {
		dev.clips.push(on.clips ? clip : null);
		dev.calls.push(call);
	}
	function as(name, args) { return [name, Array.prototype.slice.call(args)]; }
	function shape(rule, rings, half) {
		var points = [];
		for (var i = 0; i < rings.length; i++) points = points.concat(rings[i]);
		return { rule: rule, half: half, rings: rings, box: boxOf(points, half) };
	}
	function textRings(text, ctm) {
		var rings = [];
		glyphBoxes(text, ctm, function (b) {
			rings.push([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]);
		});
		return rings;
	}
	function scale(ctm) { return Math.sqrt(Math.abs(ctm[0] * ctm[3] - ctm[1] * ctm[2])); }
	dev.clipPath = guard("clipPath", function (path, evenOdd, ctm) {
		push(on.clips && shape(evenOdd ? "e" : "n", flatten(path, ctm), 0),
		     as("clipPath", arguments));
	});
	dev.clipStrokePath = guard("clipStrokePath", function (path, stroke, ctm) {
		push(on.clips && shape("s", flatten(path, ctm), stroke.lineWidth * scale(ctm) / 2),
		     as("clipStrokePath", arguments));
	});
	dev.clipText = guard("clipText", function (text, ctm) {
		push(on.clips && shape("n", textRings(text, ctm), 0), as("clipText", arguments));
	});
	dev.clipStrokeText = guard("clipStrokeText", function (text, stroke, ctm) {
		push(on.clips && shape("n", textRings(text, ctm), 0), as("clipStrokeText", arguments));
	});
	dev.clipImageMask = guard("clipImageMask", function (image, ctm) {
		push(on.clips && shape("n", [corners(ctm)], 0), as("clipImageMask", arguments));
	});
	dev.popClip = guard("popClip", function () { dev.clips.pop(); dev.calls.pop(); });
	dev.beginMask = guard("beginMask", function () { dev.depth++; });
	dev.endMask = guard("endMask", function () {
		dev.depth--;
		push(null, ["mask", dev.mask]); // the mask's own popClip takes it (V5)
	});
	dev.beginGroup = guard("beginGroup", function () {
		dev.alphas.push(dev.alphas[dev.alphas.length - 1] * arguments[4]);
	});
	dev.endGroup = guard("endGroup", function () { dev.alphas.pop(); });
	dev.groupAlpha = function () { return dev.alphas[dev.alphas.length - 1]; };
	var text = guard("fillText", function (t, ctm, cs, colour, alpha) {
		if (dev.depth == 0) on.text(t, ctm, alpha * dev.groupAlpha());
	});
	var stencil = guard("fillImageMask", function (image, ctm) {
		if (dev.depth == 0) on.stencil(image, ctm);
	});
	function arm() {
		if (on.text) dev.fillText = text;
		if (on.stencil) dev.fillImageMask = stencil;
	}
	dev.fillImage = guard("fillImage", function (image, ctm, alpha) {
		dev.z++;
		if (on.image(dev.z, image, ctm, alpha) === false) return;
		if (!dev.fillText && !dev.fillImageMask) arm();
	});
	if (on.armed) arm();
	return dev;
}
"""

# The picture scan (design v4.1 on v4, 4.1-4.2, and 10.1): every raster
# placement of each page asked, in one record file for the job (pictures.py
# says the form), saved once at its end with D (C33: a save over 9p costs
# ~12 ms a file, measured by the rig's M5b). A job that stops before it has
# no answer at all, and the caller splits it. Nothing is decoded: whether an
# image can have alpha is read from its mask, its colour key and the alphas
# (V3). No text is walked (10.11).
#
# A job is up to an index chunk's pages, and three things bound it (10.1):
#   * the slice: at the first page boundary past SLICE_MS of counted time
#     it writes `Y <n> slice` and ends, so a job holds the text worker 3 s
#     plus two pages at most. Counted time is a stopwatch
#     (_FORWARD_TIME_JS) read at each page boundary: a backward step of the
#     VM's clock (J10) counts 0, so it costs the one page it falls in, never
#     the step (design v4.1 10.12); a forward step counts in full, so it can
#     end the slice early -- the next scan job goes on, a cost in time only.
#     The first page is always scanned.
#   * the reopen: JPX is the one filter 1.23.10 decodes when an image loads,
#     and the document's store keeps what it decoded. So each page's JPX
#     pixels are counted from its resources -- forms, tiling patterns, soft
#     mask groups and an image's own /SMask followed, every object once per
#     open (`seen`) -- and past HELD_MAX the next page is preceded by a fresh
#     open: dropping the last reference empties the store (pdf-xref.c:2037).
#     A reopen that fails ends the job as a yield (`Y <n> reopen ...`),
#     never as page n's error. The count has its own try: a failure counts 0.
#   * the guard: a page's PLACEMENTS_MAX + 1st placement sets `crowded` and
#     throws, and the page is `E <n> crowded` (T1: ~3.5 KB of records each).
# gc() after every page lets go of its display list.
#
# scriptArgs: the PDF, its password, the job's folder, then the pages.
_PICTURES_JS = _FORWARD_TIME_JS + _OPEN_JS + _PICTURE_DEVICE_JS + r"""
var LAZY = true;                // A4; the test of laziness turns it off
var SLICE_MS = 3000;            // the tests set these three, as LAZY
var HELD_MAX = 64 * 1048576;
var PLACEMENTS_MAX = 5000;
var REOPEN = scriptArgs[0];     // what a reopen opens: the tests point it away
var TRACE = false;              // the tests' counters: reopens, resource visits
var folder = scriptArgs[2];
var sliceTime = stopwatch(), held = 0, seen = {}, crowded = false, visits = 0;
function f2(v) { return String(Math.round(v * 100) / 100); }
function f4(v) { return String(Math.round(v * 10000) / 10000); }
function points(ps) {
	var out = [];
	for (var i = 0; i < ps.length; i++) out.push(f2(ps[i][0]), f2(ps[i][1]));
	return out.join(" ");
}
function same(a, b) { return Math.abs(a[0] - b[0]) <= 0.5 && Math.abs(a[1] - b[1]) <= 0.5; }
// Within 0.5 pt corner for corner, in any order (W1): every corner of the
// earlier `a` near some corner of `b`, one way.
function coincide(a, b) {
	for (var i = 0; i < 4; i++) {
		var found = false;
		for (var j = 0; j < 4; j++) if (same(a[i], b[j])) found = true;
		if (!found) return false;
	}
	return true;
}
// The decoded JPX pixels a page's resources name, each object once per open.
function isJpx(v) {
	var f = v.get("Filter");
	if (f && f.isName()) return f.asName() == "JPXDecode";
	if (f && f.isArray())
		for (var i = 0; i < f.length; i++) if (f.get(i).asName() == "JPXDecode") return true;
	return false;
}
function jpxPixels(page) {
	var total = 0;
	function once(v) {
		if (!v.isIndirect()) return true;
		var num = v.asIndirect();
		if (seen[num]) return false;
		seen[num] = true;
		return true;
	}
	function image(v) {
		visits++;
		if (!once(v)) return;
		if (isJpx(v)) total += v.get("Width").valueOf() * v.get("Height").valueOf() * 4;
		var mask = v.get("SMask");
		if (mask && mask.isStream()) image(mask);
	}
	function walk(res, depth) {
		if (!res || !res.isDictionary() || depth > 8) return;
		var xobjects = res.get("XObject");
		if (xobjects && xobjects.isDictionary()) xobjects.forEach(function (v) {
			var type = v.get("Subtype");
			if (type && type.isName() && type.asName() == "Form") {
				visits++;
				if (once(v)) walk(v.get("Resources"), depth + 1);
			} else image(v);
		});
		var patterns = res.get("Pattern");
		if (patterns && patterns.isDictionary()) patterns.forEach(function (v) {
			visits++;
			var type = v.get("PatternType");
			if (type && type.valueOf() == 1 && once(v)) walk(v.get("Resources"), depth + 1);
		});
		var states = res.get("ExtGState");
		if (states && states.isDictionary()) states.forEach(function (v) {
			visits++;
			if (!v.isDictionary()) return;
			var mask = v.get("SMask");
			if (!mask || !mask.isDictionary()) return;
			var group = mask.get("G");
			if (group && group.isStream()) {
				visits++;
				if (once(group)) walk(group.get("Resources"), depth + 1);
			}
		});
	}
	try { walk(page.getObject().getInheritable("Resources"), 0); }
	catch (e) { return 0; }
	return total;
}
function scanPage(n) {
	var page = doc.loadPage(n - 1);
	visits = 0;
	held += jpxPixels(page);
	if (TRACE) print("VISITS " + n + " " + visits);
	var bounds = page.getBounds();
	var list = page.toDisplayList(false);
	var lines = ["P " + n + " " + [bounds[0], bounds[1], bounds[2], bounds[3]].map(f2).join(" ")];
	var images = [];
	// Every placement under its first corner, rounded to whole points: a
	// masked placement looks only under the 3 x 3 keys around each of its
	// four corners, which hold every earlier quad coincide() can accept --
	// its first corner is within 0.5 pt of one of them (Y3).
	var keyed = {};
	var layers = [];
	function layer(quad, box) { layers.push([quad, box]); }
	function layered(quad) {
		for (var c = 0; c < 4; c++) {
			var kx = Math.round(quad[c][0]), ky = Math.round(quad[c][1]);
			for (var dx = -1; dx <= 1; dx++) for (var dy = -1; dy <= 1; dy++) {
				var bucket = keyed[(kx + dx) + "," + (ky + dy)];
				if (bucket) for (var q = 0; q < bucket.length; q++)
					if (coincide(bucket[q], quad)) return true;
			}
		}
		return false;
	}
	var first = pictureDevice({ clips: true, armed: !LAZY,
		image: function (z, image, ctm, alpha) {
			if (first.depth > 0) return false;  // a soft mask's own content (A5)
			if (images.length >= PLACEMENTS_MAX) { crowded = true; throw new Error("crowded"); }
			var quad = corners(ctm), box = meet(boxOf(quad), bounds), clips = [];
			for (var i = 0; i < first.clips.length; i++) {
				var clip = first.clips[i];
				if (!clip) continue;            // a soft mask's placeholder
				clips.push(clip);
				box = meet(box, clip.box);
			}
			var masked = !!(image.getMask() || image.getColorKey());
			var group = first.groupAlpha();
			var record = { z: z, box: box, quad: quad,
				line: "I " + z + " " + image.getWidth() + " " + image.getHeight() + " "
				      + ctm.map(f4).join(" ") + " " + (masked || alpha < 1 || group < 1 ? 1 : 0)
				      + " " + f4(group) + " " + box.map(f2).join(" "),
				clips: clips };
			if (masked && layered(quad)) layer(quad, box);
			var key = Math.round(quad[0][0]) + "," + Math.round(quad[0][1]);
			(keyed[key] = keyed[key] || []).push(quad);
			images.push(record);
		},
		stencil: function (image, ctm) {
			var quad = corners(ctm), box = meet(boxOf(quad), bounds);
			for (var i = 0; i < first.clips.length; i++)
				if (first.clips[i]) box = meet(box, first.clips[i].box);
			for (var j = 0; j < images.length; j++) {
				if (overlaps(images[j].box, box)) { layer(quad, box); break; }
			}
		} });
	list.run(first, Matrix.identity);
	if (first.error) throw new Error(first.error);
	for (var i = 0; i < images.length; i++) {
		var image = images[i];
		lines.push(image.line);
		for (var k = 0; k < image.clips.length; k++) {
			var clip = image.clips[k];
			if (!clip.rings.length) lines.push("C " + image.z + " " + k + " " + clip.rule + " 0");
			for (var r = 0; r < clip.rings.length; r++)
				lines.push("C " + image.z + " " + k + " " + clip.rule + " " + f4(clip.half) + " " + points(clip.rings[r]));
		}
	}
	for (var i = 0; i < layers.length; i++)
		lines.push("L " + points(layers[i][0]) + " " + layers[i][1].map(f2).join(" "));
	return lines;
}
if (locked) {
	reportLock();
} else {
	var out = new Buffer();
	for (var a = 3; a < scriptArgs.length; a++) {
		var n = parseInt(scriptArgs[a]);
		if (a > 3 && sliceTime() > SLICE_MS) { out.writeLine("Y " + n + " slice"); break; }
		if (a > 3 && held > HELD_MAX) {     // before the page's try, never in it
			held = 0; seen = {};
			try {
				doc = null; if (typeof gc == "function") gc();
				doc = Document.openDocument(REOPEN);
				if (doc.needsPassword() && !doc.authenticatePassword(pw))
					throw new Error("password refused");
				if (TRACE) print("REOPEN " + n);
			} catch (e) { out.writeLine("Y " + n + " reopen " + String(e).split("\n")[0]); break; }
		}
		var lines = null;
		try {
			lines = scanPage(n);
			for (var i = 0; i < lines.length; i++) out.writeLine(lines[i]);
		} catch (e) {
			out.writeLine("E " + n + " " + (crowded ? "crowded" : String(e).split("\n")[0]));
		}
		crowded = false;
		lines = null; if (typeof gc == "function") gc();
	}
	out.writeLine("D");
	out.save(folder + "/@JOB_RECORD@");
}
""".replace("@JOB_RECORD@", pictures.JOB_RECORD)

# Copy > Image's paint (design v4 4.4, as v3 3.2, minus MRC; v4.1 2.3): one
# picture of one page, its own pixels as the page shows them -- not a render
# of the page there, so text in front of it is not in it (10.11, his
# decision of 2026-11-10).
#
# One run of the display list (no annotations, as the scan's), counting z
# with the scan's own device (_PICTURE_DEVICE_JS, V10), records the target's
# clip stack as it stands at its fillImage: each clip as it came, and each
# soft mask still open as its definition (V12) -- the calls between its
# beginMask and endMask -- in the stack's place the scan's placeholder keeps
# for it (V5). The page is not painted. The image z must be at depth 0 and
# have the record's size and matrix; anything else is REFUSED (B1, V10).
#
# Then the paint, once, into a DrawDevice of its own: the clips and the
# masks re-issued, the image with alpha x group alpha (V2), the clips popped.
# The grid is T, the image's own pixels: upright as it is placed for an
# upright or a quarter-turned placement (the orientation shown), as stored
# for any other angle (C10). The paint's device carries no matrix: every
# call's matrix is composed here with M = invert(m) . T, and the image's is
# T itself. A DrawDevice carrying M resamples the image (measured: off by 1
# on 5,435 values at 30 degrees; row 7.1). Only the box of the clip region
# within the grid is allocated. Outputs (QN, his form of 2026-11-07: "PNG first + bitmap on
# white"), in the job's folder:
#   * image.png -- the paint with its alpha, top-down, for every picture;
#   * image.pam -- that same paint laid onto white, bottom-up, RGB, for
#     CF_DIB (V11): the bitmap is the PNG on white, never a second paint.
# Where the box would hold more than MAX_PIXELS the grid is scaled so that
# it does not (the 40 Mpx bound, on what is allocated), and the run says
# the box it painted: SIZE w h, and FROM w h -- the box unscaled -- when
# scaled.
#
# scriptArgs: the PDF, its password, the folder, the page (1-based), z, the
# record's w h and a b c d e f, then MAX_PIXELS.
_COPY_JS = _OPEN_JS + _PICTURE_DEVICE_JS + r"""
var folder = scriptArgs[2], pageNo = parseInt(scriptArgs[3]);
var want = parseInt(scriptArgs[4]);
var recW = parseInt(scriptArgs[5]), recH = parseInt(scriptArgs[6]), recM = [];
for (var i = 0; i < 6; i++) recM.push(parseFloat(scriptArgs[7 + i]));
var MAX_PIXELS = parseFloat(scriptArgs[13]);
// Where each call carries its matrix, and a rectangle in page space.
var AT = { fillPath: 2, strokePath: 2, fillShade: 1, fillImage: 1,
	fillImageMask: 1, fillText: 1, strokeText: 2, ignoreText: 1,
	clipPath: 2, clipStrokePath: 2, clipText: 1, clipStrokeText: 2,
	clipImageMask: 1 };
var RECT = { beginMask: 0, beginGroup: 0 };
var OPS = ["fillPath", "strokePath", "fillShade", "fillImage", "fillImageMask",
	"fillText", "strokeText", "ignoreText", "clipPath", "clipStrokePath",
	"clipText", "clipStrokeText", "clipImageMask", "popClip", "beginMask",
	"endMask", "beginGroup", "endGroup"];
function rectOf(r, M) {
	var q = [tr(M, r[0], r[1]), tr(M, r[2], r[1]), tr(M, r[2], r[3]), tr(M, r[0], r[3])];
	return boxOf(q);
}
// A call re-issued onto `dd`, its page-space matrix and rectangle moved by M.
function issue(dd, call, M) {
	var name = call[0], args = call[1].slice();
	if (AT[name] !== undefined) args[AT[name]] = Matrix.concat(args[AT[name]], M);
	if (RECT[name] !== undefined) args[RECT[name]] = rectOf(args[RECT[name]], M);
	// An /S /Alpha soft mask comes with no colour space and no backdrop:
	// MuPDF's own device takes none, the binding wants both (review 8's
	// F1). An alpha mask reads no colour, so any grey will do.
	if (name == "beginMask" && !args[2]) { args[2] = ColorSpace.DeviceGray; args[3] = [0]; }
	dd[name].apply(dd, args);
}
function target() {
	var page = doc.loadPage(pageNo - 1);
	var list = page.toDisplayList(false);
	var found = null;
	var dev = pictureDevice({ clips: true, image: function (z, image, ctm, alpha) {
		if (z != want || found) return false;
		found = { image: image, ctm: ctm, depth: dev.depth, stack: dev.calls.slice(),
		          alpha: alpha * dev.groupAlpha(), clips: dev.clips.slice() };
		return false;
	} });
	// A soft mask's definition: every call between the outermost beginMask
	// and its endMask, kept as dev.mask for the device's stack to hold.
	var own = {};
	OPS.forEach(function (name) { own[name] = dev[name]; });
	OPS.forEach(function (name) {
		dev[name] = function () {
			var call = [name, Array.prototype.slice.call(arguments)], depth = dev.depth;
			if (name == "beginMask" && depth == 0) dev.mask = { begin: call, calls: [] };
			else if (depth > 0 && !(name == "endMask" && depth == 1)) dev.mask.calls.push(call);
			if (own[name]) return own[name].apply(null, arguments);
		};
	});
	list.run(dev, Matrix.identity);
	if (dev.error) throw new Error(dev.error);
	return found;
}
function close(a, b) { return Math.abs(a - b) <= 0.001 * Math.max(1, Math.abs(a)); }
function grid(m, w, h) {
	// T: the image's unit square onto its w x h grid, rows bottom-up.
	var a = m[0], b = m[1], c = m[2], d = m[3], tiny = 1e-6 * Math.max(Math.abs(a) + Math.abs(b), Math.abs(c) + Math.abs(d));
	if (Math.abs(b) <= tiny && Math.abs(c) <= tiny)
		return { W: w, H: h, T: [a > 0 ? w : -w, 0, 0, d > 0 ? -h : h, a > 0 ? 0 : w, d > 0 ? h : 0] };
	if (Math.abs(a) <= tiny && Math.abs(d) <= tiny)
		return { W: h, H: w, T: [0, b > 0 ? -w : w, c > 0 ? h : -h, 0, c > 0 ? 0 : h, b > 0 ? w : 0] };
	return { W: w, H: h, T: [w, 0, 0, -h, 0, h] };
}
function paint(found, T, M, box) {
	var pix = new Pixmap(ColorSpace.DeviceRGB, box, true);
	pix.clear();
	var dd = new DrawDevice(Matrix.identity, pix);
	for (var i = 0; i < found.stack.length; i++) {
		var entry = found.stack[i];
		if (entry[0] == "mask") {
			issue(dd, entry[1].begin, M);
			for (var j = 0; j < entry[1].calls.length; j++) issue(dd, entry[1].calls[j], M);
			dd.endMask();
		} else issue(dd, entry, M);
	}
	dd.fillImage(found.image, T, found.alpha);
	for (var i = 0; i < found.stack.length; i++) dd.popClip();
	dd.close();
	return pix;
}
// The bitmap: the paint itself, laid onto white with its rows turned over
// -- never a second paint, so CF_DIB is the PNG on white exactly (review
// 8's F2).
function onWhite(pix, box) {
	var white = new Pixmap(ColorSpace.DeviceRGB, box, false);
	white.clear(255);
	var dd = new DrawDevice(Matrix.identity, white);
	var w = box[2] - box[0], h = box[3] - box[1];
	dd.fillImage(new Image(pix), [w, 0, 0, -h, box[0], box[3]], 1);
	dd.close();
	return white;
}
// The grid of a w x h paint, its matrix, and the clip region's box within
// it, bottom-up (top-down for the PNG: F below), cut to whole pixels.
function placed(found, w, h) {
	var g = grid(found.ctm, w, h), M = Matrix.concat(Matrix.invert(found.ctm), g.T);
	var box = [0, 0, g.W, g.H];
	for (var i = 0; i < found.clips.length; i++)
		if (found.clips[i]) box = meet(box, rectOf(found.clips[i].box, M));
	return { g: g, M: M, box: [Math.floor(box[0]), Math.floor(box[1]),
	                           Math.ceil(box[2]), Math.ceil(box[3])] };
}
if (locked) {
	reportLock();
} else {
	var found = target();
	var refused = null;
	if (!found) refused = "no image " + want;
	else if (found.depth > 0) refused = "image " + want + " is a mask's own";
	else if (found.image.getWidth() != recW || found.image.getHeight() != recH)
		refused = "image " + want + " is " + found.image.getWidth() + " x " + found.image.getHeight();
	else for (var i = 0; i < 6; i++) if (!close(found.ctm[i], recM[i])) refused = "image " + want + " moved";
	if (refused) {
		print("REFUSED " + refused);
	} else {
		// The bound is the box's, what is allocated, and so is "from": a
		// clip that cuts the picture down is never scaled for the rest of
		// it, and the line never mixes a cut size with a whole one (review
		// 8's F3).
		var at = placed(found, recW, recH), fromW = 0, fromH = 0;
		var area = (at.box[2] - at.box[0]) * (at.box[3] - at.box[1]);
		if (area > MAX_PIXELS) {
			fromW = at.box[2] - at.box[0]; fromH = at.box[3] - at.box[1];
			var s = Math.sqrt(MAX_PIXELS / area);
			do {
				at = placed(found, Math.max(1, Math.floor(recW * s)),
				            Math.max(1, Math.floor(recH * s)));
				s *= 0.995;
			} while ((at.box[2] - at.box[0]) * (at.box[3] - at.box[1]) > MAX_PIXELS);
		}
		var g = at.g, M = at.M, box = at.box;
		if (box[2] <= box[0] || box[3] <= box[1]) {
			print("REFUSED image " + want + " is clipped away");
		} else {
			var F = [1, 0, 0, -1, 0, g.H];
			var down = [box[0], g.H - box[3], box[2], g.H - box[1]];
			var pix = paint(found, Matrix.concat(g.T, F), Matrix.concat(M, F), down);
			pix.saveAsPNG(folder + "/@PNG@");
			onWhite(pix, box).saveAsPAM(folder + "/@PAM@");
			print("SIZE " + (box[2] - box[0]) + " " + (box[3] - box[1]));
			if (fromW) print("FROM " + fromW + " " + fromH);
		}
	}
}
""".replace("@PNG@", COPY_PNG).replace("@PAM@", COPY_PAM)

_OUTLINE_JS = _FORWARD_TIME_JS + _OPEN_JS + _OUTLINE_WALK_JS + r"""
if (locked) {
	reportLock();
} else {
	walkOutline(doc, 0);
}
"""


# What printing bakes into its COPY of the document, in place and
# incrementally, so that `mutool draw` draws the page as Acrobat prints it:
# draw and pdftoppm follow the SCREEN's annotation and layer rules (measured,
# docs/PLAN.md). The copy keeps its encryption: an incremental save appends.
# A copy mutool had to repair is written whole to scriptArgs[2] instead,
# when the caller names one (_SAVE_COPY_JS; C-L8).
#
#   - An annotation (a widget too) without the Print flag (bit 4) gets
#     Hidden (bit 2); NoView (bit 32) is cleared, so NoView+Print prints.
#   - Each layer named by a /Print auto-state (/OCProperties /D /AS) takes
#     its /Usage /Print /PrintState into /D's ON or OFF, and into its own
#     /Usage /View /ViewState, which MuPDF also reads when drawing.
#   - /OCProperties /D /AS goes. No annotation's /AS is touched.
#
# The same run says whether the document allows printing at all, before it
# changes anything: "PRINT 1" or "PRINT 0". Then "BAKED <annots> <layers>".
_PRINT_RULES_JS = _OPEN_JS + _SAVE_COPY_JS + r"""
function bake() {
	var PRINT = 4, HIDDEN = 2, NOVIEW = 32, n = doc.countPages();
	var changed = 0, ocgs = 0, touched = false;
	for (var i = 0; i < n; i++) {
		var annots = doc.findPage(i).get("Annots");
		if (!annots || !annots.isArray()) continue;
		for (var k = 0; k < annots.length; k++) {
			var a = annots.get(k);
			if (!a || !a.isDictionary()) continue;
			var f = a.get("F");
			f = (f && f.isNumber()) ? f.valueOf() : 0;
			var g = f;
			if (!(g & PRINT)) g |= HIDDEN;
			g &= ~NOVIEW;
			if (g !== f) { a.put("F", g); changed++; }
		}
	}
	var root = doc.getTrailer().get("Root");
	var ocp = root ? root.get("OCProperties") : null;
	var d = (ocp && ocp.isDictionary()) ? ocp.get("D") : null;
	var all = (ocp && ocp.isDictionary()) ? ocp.get("OCGs") : null;
	var as = (d && d.isDictionary()) ? d.get("AS") : null;
	if (all && all.isArray() && as && as.isArray()) {
		var key = function (o) { return o.isIndirect() ? o.asIndirect() : -1; };
		var state = {};
		var base = d.get("BaseState");
		var on0 = !(base && base.isName() && base.asName() === "OFF");
		for (var j = 0; j < all.length; j++) state[key(all.get(j))] = on0;
		["ON", "OFF"].forEach(function (nm) {
			var arr = d.get(nm);
			if (arr && arr.isArray())
				for (var j = 0; j < arr.length; j++)
					state[key(arr.get(j))] = nm === "ON";
		});
		for (var j = 0; j < as.length; j++) {
			var e = as.get(j);
			var ev = (e && e.isDictionary()) ? e.get("Event") : null;
			if (!(ev && ev.isName() && ev.asName() === "Print")) continue;
			var list = e.get("OCGs");
			if (!list || !list.isArray()) continue;
			for (var m = 0; m < list.length; m++) {
				var ocg = list.get(m);
				var u = (ocg && ocg.isDictionary()) ? ocg.get("Usage") : null;
				var p = (u && u.isDictionary()) ? u.get("Print") : null;
				var ps = (p && p.isDictionary()) ? p.get("PrintState") : null;
				if (!(ps && ps.isName())) continue;
				state[key(ocg)] = ps.asName() === "ON";
				ocgs++;
				var v = u.get("View");
				if (!v || !v.isDictionary()) {
					v = doc.newDictionary();
					u.put("View", v);
				}
				v.put("ViewState", doc.newName(ps.asName()));
			}
		}
		var ON = doc.newArray(), OFF = doc.newArray();
		for (var j = 0; j < all.length; j++)
			(state[key(all.get(j))] ? ON : OFF).push(all.get(j));
		d.put("ON", ON);
		d.put("OFF", OFF);
		d.put("BaseState", doc.newName("ON"));
		d.delete("AS");
		touched = true;
	}
	if (changed || touched)
		saveCopy(scriptArgs.length > 2 ? scriptArgs[2] : "");
	print("BAKED " + changed + " " + ocgs);
}
if (locked) {
	reportLock();
} else if (!doc.hasPermission("print")) {
	print("PRINT 0");
} else {
	print("PRINT 1");
	bake();
}
"""

# A print chunk's second step: each page-NNNN.pnm `mutool draw` wrote, as
# page-NNNN.part, a JPEG. No document: scriptArgs = pnm-dir out-dir quality
# page... -- the two differ when the PNMs are on WSL's side (print_scratch).
# One line per page: "J <n>" written, "E <n> <what was thrown>" not.
_TO_JPEG_JS = r"""
var src = scriptArgs[0], dst = scriptArgs[1], q = +scriptArgs[2];
for (var i = 3; i < scriptArgs.length; i++) {
	var n = scriptArgs[i], name = "/page-" + ("000" + n).slice(-Math.max(4, n.length));
	try {
		var pix = new Image(src + name + ".pnm").toPixmap();
		pix.saveAsJPEG(dst + name + ".part", q);
		pix = null;
		gc();
		print("J " + n);
	} catch (e) {
		print("E " + n + " " + e);
	}
}
"""


def _script_lines(out):
    """A script's output, line by line: split on "\n" alone, one trailing
    "\r" stripped (design 14.23.17.18 M12). Never str.splitlines(): MuJS's
    JSON.stringify leaves U+2028, U+2029 and U+0085 unescaped, and
    splitlines() broke a line at each -- a note "first line<U+2028>second
    line" read as '"first line', and master's delete matched nothing (K1,
    MEASURED: a shipped bug). JSON escapes every other control character,
    so "\n" is the one line break left in the output."""
    return [line[:-1] if line.endswith("\r") else line
            for line in (out or "").split("\n")]


# How the outline walk ended (_OUTLINE_WALK_JS): finished, cut by its
# budget, or a caught throw -- or never began, the geometry run already
# past WALK_SKIP_S.
_OUTLINE_MARKERS = ("OUTLINE-END", "OUTLINE-CUT", "OUTLINE-FAILED",
                    "OUTLINE-SKIPPED")


def _outline_marker(line):
    """The walk's ending, if `line` is one: its first word, so "OUTLINE-
    FAILED cycle" is a FAILED too."""
    word = line.split(" ", 1)[0]
    return word if word in _OUTLINE_MARKERS else None


class OutlineGaps(collections.namedtuple(
        "OutlineGaps", "cut_from holes why prefix_items printed index "
        "hole_ends spans span_ends")):
    """Where an outline's entries cannot name the section (outlines of
    damaged PDFs, B-2), and how to read the rest:

      * cut_from -- the walk broke off: from this 1-based page on nothing
        is known (None: it ended clean);
      * holes -- (from, to) page ranges, `to` exclusive or None for the
        end: an entry there did not resolve, so its start is unknown;
      * why -- None, "breaks" (a cut) or "loops" (a cycle), for the
        panel's sentence;
      * prefix_items -- some O line preceded the cut;
      * printed -- the walk printed any O line at all ("this PDF has no
        outline" only when it did not);
      * index -- (page, ykey, position, best) over the entries the bar
        may name, sorted by (page, ykey), stably: ykey the entry's y, 0.0
        without one (it sits at its page's top); best the running maximum
        of position over the same page's entries so far, so the last slot
        at or above a point names the OUTLINE-last entry of that page there
        (precise jumps, design rev 2.1 §4.2, A1: two columns);
      * hole_ends -- per hole, the ykey on page `to` of the kept entry that
        closes it (None for an open end): a hole holds up to that POINT, so
        a reading line on the closing page above the closing entry stays
        withheld (§4.3);
      * spans, span_ends -- the nameless spans of entries to a page object
        outside the page tree (outline-foreign rev 3.1, rule 3b): (from,
        to) pages and the end's ykey, as holes; the bar names nothing in
        one, a page title only the headings that start on its page.

    Compared by value, so an unchanged read installs nothing new."""


OutlineGaps.__new__.__defaults__ = ((), (), ())


def entry_ykey(entry):
    """An outline entry's y on its page for ordering: its spot's y, 0.0
    without one (Fit, a null top, an older mutool: it sits at the page's
    top, §4.1)."""
    spot = entry[3] if len(entry) > 3 else None
    y = spot[1] if spot else None
    return 0.0 if y is None else float(y)


def outline_index(entries, skip=()):
    """The derived index (OutlineGaps.index) of each entry not in `skip`."""
    slots = sorted(((entry[2], entry_ykey(entry), at)
                    for at, entry in enumerate(entries) if at not in skip),
                   key=lambda slot: (slot[0], slot[1]))
    index, page, best = [], None, -1
    for slot_page, ykey, at in slots:
        if slot_page != page:
            page, best = slot_page, -1
        best = max(best, at)
        index.append((slot_page, ykey, at, best))
    return tuple(index)


def clean_gaps(entries):
    """The gaps of an outline read clean (no cut, no hole): a stand-in's
    plain list, or a backend that has no walk of its own."""
    return OutlineGaps(None, (), None, False, bool(entries),
                       outline_index(entries), ())


# No outline read yet, or none at all: nothing printed, nothing to index.
NO_GAPS = clean_gaps([])

_INF = float("inf")


def _inside(ranges, ends, page, y):
    """Is the 1-based point (page, y) inside one of `ranges` ((from, to)
    pages, `to` None for the end) ending at its `ends` ykey on page `to`?"""
    for at, (start, end) in enumerate(ranges):
        if page < start:
            continue
        if end is None:
            return True
        end_y = ends[at] if at < len(ends) and ends[at] is not None else -_INF
        if (page, y) < (end, end_y):
            return True
    return False


def gapped(gaps, page, y):
    """Does the cut or a hole withhold the 1-based point (page, y)? The
    titles' first test (§5.2: they ask with y = -inf, which makes a hole's
    closing page count as touched)."""
    if gaps.cut_from is not None and page >= gaps.cut_from:
        return True
    return _inside(gaps.holes, gaps.hole_ends, page, y)


def in_span(gaps, page, y):
    """Is the 1-based point (page, y) in a foreign entry's nameless span
    (outline-foreign rule 3b)?"""
    return _inside(gaps.spans, gaps.span_ends, page, y)


def withheld(gaps, page, y):
    """Does the cut, a hole or a nameless span withhold the 1-based point
    (page, y)? The bar's test (§4.3). The page titles ask gapped() first
    and in_span() only for their fallback (page_title_heading)."""
    return gapped(gaps, page, y) or in_span(gaps, page, y)


def section_index(gaps, page, y=_INF, first=False):
    """The position of the entry naming the 1-based point (page, y), or None
    (design rev 2.1 §4.2): withheld by the cut, a hole or a nameless span
    (outline-foreign), none; else the
    last index slot at or above the point -- its `best`, the outline-last
    entry of that slot's page at or above the point. A bisect: the status
    line asks eight times a second. y = inf: the page as a whole (today's
    page-level answer). `first`: a point above every entry ON THE FIRST
    ENTRY'S OWN PAGE names that first entry; on a page before it, nothing --
    the bar's rule at a document's top, as master names it there (his F2
    answer 2026-12-09, "Show the first section (Recommended)", to an
    option that said "as today")."""
    if withheld(gaps, page, y):
        return None
    lo = bisect.bisect_right(gaps.index, (page, y, _INF))
    if lo:
        return gaps.index[lo - 1][3]
    if first and gaps.index and page == gaps.index[0][0]:
        return gaps.index[0][2]
    return None


def section_of(entries, gaps, page, y=_INF):
    """The entry naming the 1-based point (page, y), or None; a position
    past `entries` (a reader that paired entries and gaps of two reads)
    names nothing."""
    at = section_index(gaps, page, y)
    return entries[at] if at is not None and at < len(entries) else None


def page_title_heading(entries, gaps, page):
    """(entry, count) for the 1-based page's title (design rev 2.1 §5, his
    "The first highest ranking one", with "plus your additional count"):
    the cut or a hole touching the page -- (None, 0); headings starting on
    it -- the one with the smallest (depth, outline position) and the number
    of the others; none starting -- the section continuing from before, 0.
    No y is read: titles depend on (depth, title, page) and the page-level
    gaps only. A page in a nameless span (outline-foreign rule 3b) names
    the headings that start on it; with none, its number alone, never the
    section continuing."""
    if gapped(gaps, page, -_INF):
        return None, 0
    index = gaps.index
    lo = bisect.bisect_left(index, (page,))
    hi = bisect.bisect_left(index, (page + 1,))
    starting = [slot[2] for slot in index[lo:hi] if slot[2] < len(entries)]
    if starting:
        head = min(starting, key=lambda at: (entries[at][0], at))
        return entries[head], len(starting) - 1
    if in_span(gaps, page, -_INF):
        return None, 0
    return (entries[index[lo - 1][3]] if lo and index[lo - 1][3] < len(entries)
            else None), 0


def _spot_field(value):
    """One O/K number field: a finite float, or None for "-" and anything
    else (Python's float() takes "nan" and "inf")."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _spot(y_field, x_field):
    """(x, y) with None parts, or None when neither is known."""
    y, x = _spot_field(y_field), _spot_field(x_field)
    return None if y is None and x is None else (x, y)


def _read_outline(lines):
    """(entries, gaps) from the walk's lines, or None when the walk gave no
    outcome (cut by its budget, skipped, failed): the one reader, for
    geometry_outline() and outline() alike (outlines of damaged PDFs, B-2).

    The line: `O <depth> <page> <k><t> <y> <x> <title>` (precise jumps):
    y and x where the destination names them, "-" otherwise. An entry is
    (depth, title, page, spot), spot (x, y) or None.

    The rule: withhold the section where the walk shows the outline is
    damaged; show the file's resolved destinations everywhere else. In
    outline order:
      1. a cut -- the LAST O line is the marker a lost object leaves (n-,
         page -1): nothing is known from the last kept entry's page on (in
         OUTLINE order, never the largest page), or from page 1;
      2. a title-less item that is not last: kept with title "" when it
         has a page, else a hole (4);
      3. an x item (GoToR, Launch, a URI) is skipped whatever its page: it
         names no page of this document;
     3b. an f item -- a destination on a page object outside the page tree
         (outline-foreign; named or explicit): no entry, and a nameless span
         (his D3, "Name nothing there"). Its outline neighbours are the kept
         entries before and after it (outline order, any depth), L and U.
         In page order (L at or before U) the span runs from the top of the
         page after L's page up to U's point: the foreign entry's first page
         is not in the document, so if it sat between L and U in page order
         nothing on L's page or before is its section. An outline out of
         page order can break that assumption and leave a false name
         (X-OF-ORDER, declared). Out of page order (L after U) it starts after the nearest
         earlier kept entry at or before U (page 1's top if none) and ends
         at L's point. No U: to the end; no L: from page 1. One span per
         distinct (from, to, end); f items between the same two kept
         entries share it;
      4. a hole -- page -1, kind i or n: its start is unknown somewhere
         between the kept entries before and after it, [min, max) of
         their pages (to the end with none after); it holds on the closing
         page up to the closing entry's point (hole_ends);
      5. a page-1 hole -- an entry resolved to page 1 after a kept entry on
         a later page (a page-1 bookmark placed late, or a foreign page
         object the walk's raw check could not read: an unpaired item):
         kept, so the panel lists it, but out of the index, with a hole as
         in 4;
      6. a cycle: nothing known, why "loops".
    Entries stay in outline order; the index reads them by (page, y)."""
    rows, end = [], None
    for line in lines:
        marker = _outline_marker(line)
        if marker is not None:
            end = line
            continue
        if not line.startswith("O "):
            continue
        f = line.split(" ", 6)
        if len(f) < 6 or len(f[3]) != 2:
            continue
        try:
            depth, page = int(f[1]), int(f[2])
        except ValueError:
            continue
        rows.append((depth, page, f[3], f[6] if len(f) > 6 else "",
                     _spot(f[4], f[5])))
    if end == "OUTLINE-FAILED cycle":
        return [], OutlineGaps(1, (), "loops", bool(rows), bool(rows), (), ())
    if end != "OUTLINE-END":
        return None
    cut = bool(rows) and rows[-1][1] < 0 and rows[-1][2] == "n-"
    walked = rows[:-1] if cut else rows
    entries, holes, ends, pending, page1 = [], [], [], [], set()
    last = None                 # the last kept entry's (page, ykey)
    # Rule 3b: `foreign`, an f item waits for its after-neighbour; `below`,
    # the kept points so far that no later kept point is at or before, in
    # outline order and so ascending: below[-1] is L, and the nearest
    # earlier kept point at or before U is a bisect.
    spans, foreign, below = [], False, []

    def span(first, end, end_y):
        if (end is None or first <= end) and (first, end, end_y) not in spans:
            spans.append((first, end, end_y))

    for depth, page, kind, title, spot in walked:
        if kind[0] == "x":
            continue
        if kind[0] == "f":
            foreign = True
            continue
        if page < 0:
            pending.append(last if last is not None else (1, 0.0))
            continue
        page += 1
        entry = (depth, "" if kind[1] == "-" else title.strip(), page, spot)
        point = (page, entry_ykey(entry))
        if page == 1 and last is not None and last[0] > 1:
            pending.append(last)
            page1.add(len(entries))
        else:
            for start in pending:
                low, high = min(start, point), max(start, point)
                holes.append((low[0], high[0]))
                ends.append(high[1])
            pending = []
            if foreign:
                if not below or below[-1] <= point:
                    start, end = (below[-1] if below else None), point
                else:
                    at = bisect.bisect_right(below, point)
                    start, end = (below[at - 1] if at else None), below[-1]
                span(start[0] + 1 if start is not None else 1, end[0], end[1])
                foreign = False
            while below and below[-1] >= point:
                below.pop()
            below.append(point)
            last = point
        entries.append(entry)
    for start in pending:
        holes.append((start[0], None))
        ends.append(None)
    if foreign:
        span(last[0] + 1 if last is not None else 1, None, None)
    return entries, OutlineGaps(
        (last[0] if last is not None else 1) if cut else None, tuple(holes),
        "breaks" if cut else None, bool(walked), bool(rows),
        outline_index(entries, page1), tuple(ends),
        tuple((first, end) for first, end, _y in spans),
        tuple(end_y for _f, _e, end_y in spans))


# A save's report, as the runner's grace reads it (R2-1 R-C): SAVING and
# SAVED as whole lines of stdout so far, a "\r" before the "\n" allowed (a
# native mutool.exe writes text mode). Nothing before SAVING carries text of
# his: SIZE, then op lines of numbers.
_SAVING_RE = re.compile(rb"(?:^|\n)SAVING\r?\n")
_SAVED_RE = re.compile(rb"(?:^|\n)SAVED\r?\n")


def _appending(out):
    """Is a save's append under way, by its stdout so far: SAVING came,
    SAVED not yet?"""
    return bool(_SAVING_RE.search(out)) and not _SAVED_RE.search(out)


def _cut_short(rc, err):
    """Did a flush's run end before its script did -- its timeout's kill,
    or a crash (mutool 1.23.10 died of SIGSEGV in the walk after many long
    notes on one page while the walk left its Page unheld -- measured
    2026-11-19, held since 2026-11-25 -- and any other crash)? Its stdout
    then ends where the last 4,096-byte block did (R2-1 R-B)."""
    return timed_out(err) or (rc is not None and rc != 0)


def _report_lines(out, cut):
    """A flush's report, line by line (_script_lines). A run cut short
    (`cut`, R2-1 R-B) loses its last line, the text after the final "\n":
    the cut may fall anywhere in it (attack 2: a cut N line still had its
    13 fields)."""
    lines = _script_lines(out)
    if cut:
        del lines[-1:]
    return lines


def _not_whole(lines, pages_of):
    """R-B: the objects of `pages_of` (object -> the pages its record is
    on) whose record a cut walk did not deliver whole. Each page's records
    come together, then its WALKED line, so an object's entry on a page
    came whole when the page's WALKED came, or when any line of another
    entry or page follows it; else it was cut, or never reached."""
    events = []
    for line in lines:
        fields = line.split("\t", 13)
        try:
            if fields[0] == "WALKED" and len(fields) == 2:
                events.append((int(fields[1]),))
            elif fields[0] == "N" and len(fields) == 14:
                events.append((int(fields[1]), int(fields[2]),
                               int(fields[3])))
        except ValueError:
            continue
    walked = {event[0] for event in events if len(event) == 1}
    last = events[-1][:2] if events and len(events[-1]) == 3 else None
    entry = {}
    for event in events:
        if len(event) == 3:
            entry.setdefault((event[0], event[2]), event[:2])
    cut = set()
    for obj, pages in pages_of.items():
        for page in pages:
            if page in walked:
                continue
            key = entry.get((page, obj))
            if key is None or key == last:
                cut.add(obj)
                break
    return cut


class LoadProgress:
    """The geometry read's count, from its output as it comes (the loading
    line, his decision 2026-11-19): `PAGES n` first, then one `P <page> ...`
    line per page in page order. Called with each new piece of stdout;
    `post(done, total)` is called when the count changed, at most every
    `every` seconds -- the next piece after that posts, no timer; the
    landing needs no last post.

    The count is the page number of the last COMPLETE P line: never a cut
    one (its tail is kept for the next piece), never before PAGES, never
    backwards (max), never above the total (min)."""

    EVERY = 0.25

    def __init__(self, post, every=None, clock=time.monotonic):
        self.post = post
        self.every = self.EVERY if every is None else every
        self.clock = clock
        self.tail = b""
        self.total = None
        self.done = 0
        self.posted = None
        self.at = None

    def feed(self, data):
        """Read one more piece: (done, total), or None before PAGES."""
        lines = (self.tail + data).split(b"\n")
        self.tail = lines.pop()
        for line in lines:
            fields = line.split(None, 2)
            try:
                if fields[:1] == [b"PAGES"]:
                    self.total = int(fields[1])
                elif fields[:1] == [b"P"] and self.total is not None:
                    self.done = max(self.done,
                                    min(int(fields[1]), self.total))
            except (IndexError, ValueError):
                continue
        if self.total is None:
            return None
        return self.done, self.total

    def __call__(self, data):
        got = self.feed(data)
        if got is None or got[0] == self.posted:
            return
        now = self.clock()
        if self.at is not None and now - self.at < self.every:
            return
        self.posted, self.at = got[0], now
        self.post(*got)


def _parse_marks(lines):
    """PageAnnotations from readMark's "N" lines (printMark), in order:
    one per entry of a page's getAnnotations(), its rects gathered from
    its lines. One object in two entries of one page is one mark: the
    first is kept (M8). A direct dictionary (obj 0) is never deduplicated
    -- each is its own record, shown and never changed (M2, check-2 F6)."""
    found = {}
    order = []
    seen = set()
    for line in lines:
        if not line.startswith("N\t"):
            continue
        fields = line.split("\t", 14)
        if len(fields) < 15:
            continue
        try:
            page = int(fields[1])
            index = int(fields[2])
            obj = int(fields[3])
            rect = tuple(float(v) for v in fields[4:8])
            place = tuple(float(v) for v in fields[13].split(","))
        except ValueError:
            continue
        if len(place) != 4:
            continue
        key = (page, index)
        if key not in found:
            if obj > 0 and (page, obj) in seen:
                found[key] = None           # another entry of one mark
                continue
            seen.add((page, obj))
            colour = None
            if fields[9]:
                try:
                    parts = tuple(float(v) for v in fields[9].split(","))
                    colour = parts if len(parts) == 3 else None
                except ValueError:
                    colour = None
            try:
                author = json.loads(fields[10])
            except ValueError:
                author = fields[10]
            if not isinstance(author, str):
                author = ""
            # An annotation with no date reads back at the epoch, so
            # anything before 1990 means "the file does not say" rather
            # than "written in 1970". Measured against mutool 1.23.10: the
            # fixture with no /M came back 1969-12-31T23:59:59Z.
            stamp = fields[11].strip()
            when = stamp if stamp and stamp >= "1990" else ""
            try:
                # JSON on the wire, so a note keeps its line breaks.
                contents = json.loads(fields[14])
            except ValueError:
                contents = fields[14]
            if not isinstance(contents, str):
                contents = str(contents)
            # \r\n and a bare \r both mean a line break in a PDF string;
            # the rest of this package only knows \n (savenet.note_text).
            contents = savenet.note_text(contents)
            # The rects arrive in the order mupdf reports the quads, which
            # is reading order within the annotation. `record` is the
            # fields as readMark printed them, which a script validates.
            try:
                locks = int(fields[12]) & LOCKS
            except ValueError:
                locks = 0
            found[key] = PageAnnotation(
                page, fields[8], [], contents, colour, author, when, obj,
                (fields[9], author, stamp), locks=locks, place=[])
            order.append(key)
        if found[key] is not None:
            found[key].rects.append(rect)
            found[key].place.append(place)
    return [found[key] for key in order]


class Checked:
    """What an annotations read's CHECK said (_ANNOTS_JS; the better undo
    5.1): `u` {object: verdict}, `ucap` {object: capture} (a digest
    record's), `s` {object: "same" | "differs <keys>" | "gone" | "digest"},
    `scap` {object: (capture, text)}, `replies` [(reply, parent, "mark" |
    "hidden")], `complete` whether its CHECKED line came."""

    def __init__(self):
        self.u = {}
        self.ucap = {}
        self.s = {}
        self.scap = {}
        self.replies = []
        self.complete = False


def _checked(lines):
    done = Checked()
    for line in lines:
        fields = line.split("\t")
        try:
            if fields[0] == "U":
                done.u[int(fields[1])] = fields[3]
            elif fields[0] == "UCAP":
                done.ucap[int(fields[1])] = json.loads(fields[2])
            elif fields[0] == "S":
                done.s[int(fields[1])] = fields[2]
            elif fields[0] == "SCAP":
                done.scap[int(fields[1])] = (json.loads(fields[2]),
                                             json.loads(fields[3]))
            elif fields[0] == "R":
                done.replies.append((int(fields[1]), int(fields[2]),
                                     fields[3]))
            elif fields[0] == "CHECKED":
                done.complete = True
        except (IndexError, ValueError):
            continue
    return done


class Flushed:
    """What one run of _FLUSH_JS did: `removed` {removal's index: entries
    deleted}, `changed` {edit's index}, `added` {addition's index: its
    object number}, `orphans` [(op, index, why)] -- "gone" (no entry of
    its number on its page), "another" (its number names another record
    now), "edited" (not its base), "hidden" (its flags hide it now),
    "undrawn" (its flags clear, it paints nothing in a layered document),
    "locked" (a lock in the file refuses the op), or "page" for an
    addition whose page the file no longer has -- and
    `records`, every entry of each object it edited or added, read afresh
    from the saved file (M4)."""

    def __init__(self, records=()):
        self.removed = {}
        self.changed = set()
        self.added = {}
        self.orphans = []
        self.records = list(records)
        # W1's copy-in failed (exit 71), and the save was written in place
        # instead, slowly (W-5): the caller's status line says so once.
        self.in_place_fallback = False
        # The copy's result is at this path, not the copy's own: the print's
        # copy or a Save As copy written whole because mutool would not add
        # to it (apply_annotations' `full`; C-L8, repaired-saveas WS-1), or
        # a Save As copy read back from WSL's scratch (WS-4); None when the
        # save appended to the copy, as every other save does. `whole`: it
        # was written whole (FULL). The Save As's own (Viewer.write_copy):
        # `slow`, written whole across WSL's file share (F10); `other_tool`,
        # by a mutool that is not the tab's (R-SAVEAS-SWITCH); `later`,
        # the byte copy has objects after its first %%EOF (WS-8).
        self.saved_to = None
        self.whole = False
        self.slow = False
        self.other_tool = False
        self.later = False
        # The better undo (design rev 4, 3.3-3.7): {(op, index): (capture,
        # text)} taken before a write (PRIOR); {removal's index: its UNLINK
        # RECORD's parts}; the relinks, their text halves and the restores
        # written; {object: (generation, capture, text)} read after the
        # save (SNAP); the orphans' differing keys {(op, index): keys}; the
        # Popups a relink left out {relink's index: number}; and the
        # script's /Annots passes.
        self.prior = {}
        self.unlinked = {}
        self.relinked = set()
        self.relink_text = set()
        self.restored = set()
        self.snaps = {}
        self.snapped = False
        self.orphan_keys = {}
        self.orphan_caps = {}
        self.popups = {}
        self.passes = 0


# W1 (step 14; design 14.23.14.1): the 50 MB flush of a /mnt/<letter> PDF
# in wsl mode, run on a WSL-local copy and appended to the file on the
# Windows side. The script, as W1-H3 measured it (w1h3/w1.sh), with the
# spec in the flush script's own source (33623fd) where W1-H3's read it
# from a file: $1 the flush script, $2 the file's tool path, $3 L (from
# fstat of the held handle), $4 the password, $5 the mutool command. One
# frame ends every path: `PDFPANE-W1 <rc> <len out> <len tail> <sha tail>
# <size> <mtime> <h0>`, then mutool's whole output, then the tail only for
# rc 0. h0 is the copy-in's sha256 (`cat | tee | sha256sum`), "-" before
# it: Windows hashes the first L bytes through the held handle and appends
# only over that head (step 14b, R3-3). Exits: 71 the copy-in failed (no room, a short copy, a read error),
# 73 mutool did not save (SAVED is a precondition), 74 not an append.
# mutool's report is kept in memory (`out`), never in a file of WSL's temp
# folder (X-W1-TMPFULL): mutool 1.23.10 exits 0 when its stdout write fails,
# and with that folder full and freed again within one save glibc dropped
# the failed block and wrote the later ones -- a report with a gap, which
# nothing could tell from a whole one (MEASURED 2026-11-28, real tmpfs). A
# pipe meets no ENOSPC. `echo .` keeps the newlines $(...) would strip, and
# the length is counted in bytes (wc -c), never ${#out}, which counts
# characters in a multibyte locale.
W1_COPY_FAILED, W1_NOT_SAVED, W1_NOT_APPENDED = 71, 73, 74
_W1_SH = r"""js=$1 pdf=$2 L=$3 pw=$4 mutool=$5
frame() {
	rc=$1 o=0 t=0
	th=$(printf '' | sha256sum)
	if [ -n "$out" ]; then o=$(printf '%s' "$out" | wc -c); o=$((o)); fi
	if [ "$rc" = 0 ]; then
		t=$((n - L))
		th=$(tail -c +$((L + 1)) -- "$f" | sha256sum)
	fi
	hh=${h0%% *}
	printf 'PDFPANE-W1 %s %s %s %s %s %s
' "$rc" "$o" "$t" "${th%% *}" "${st:-- -}" "${hh:--}"
	if [ "$o" != 0 ]; then printf '%s' "$out"; fi
	if [ "$rc" = 0 ]; then tail -c +$((L + 1)) -- "$f"; fi
	exit "$rc"
}
f= h0= out= nl='
'
trap '[ -n "$f" ] && rm -f -- "$f" "$f.bad"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 141' PIPE
f=$(mktemp "${TMPDIR:-/tmp}/pdfpane-w1.XXXXXX") || frame 71
st=$(stat -c '%s %.9Y' -- "$pdf")
h0=$({ cat -- "$pdf" || : > "$f.bad"; } | { tee -- "$f" || : > "$f.bad"; } | sha256sum)
n=$(stat -c %s -- "$f")
if [ -e "$f.bad" ] || [ "$n" != "$L" ]; then frame 71; fi
out=$("$mutool" run "$js" "$f" "$pw"; r=$?; echo .; exit "$r") || {
	out=${out%.}; frame 73; }
out=${out%.}
case "$nl$out" in *"${nl}SAVED$nl"*) ;; *) frame 73 ;; esac
n=$(stat -c %s -- "$f")
[ "$n" -ge "$L" ] || frame 74
h1=$(head -c "$L" -- "$f" | sha256sum)
[ "$h1" = "$h0" ] || frame 74
frame 0
"""
_W1_HEAD = b"PDFPANE-W1 "


def w1_trigger(mode, pdf):
    """Does W1 take this file (W-6): wsl mode, a drive-letter Windows path
    (no UNC: no \\wsl$, no \\wsl.localhost, no share), and a tool path
    under /mnt/<letter>/, a drvfs mount -- where P13 measured the slowness.
    A PDF on the distro's own disk is fast in place already; every other
    file keeps today's in-place write."""
    if mode != "wsl" or not pdf:
        return False
    plain = _strip_long_prefix(pdf)
    if not _DRIVE_RE.match(plain):
        return False
    try:
        return bool(_MNT_RE.match(win_to_wsl(plain)))
    except RendererError:
        return False


# The read size of the head's hash through the held handle (step 14b).
W1_HASH_CHUNK = 1 << 20


def _held_head_sha(held, length):
    """The sha256 of the first `length` bytes of the held file, read
    through its handle in W1_HASH_CHUNK reads -- never by path: the bytes
    the append goes after, as Windows sees them under the hold (step 14b,
    R3-3). MEASURED on the rig from the plugin host (R3-3-time): 0.12 s at
    50 MB quiet, up to 0.23 s loaded; 0.5-0.95 s at 200 MB. A file that
    ends early raises."""
    digest = hashlib.sha256()
    held.seek(0)
    left = length
    while left:
        chunk = held.read(min(W1_HASH_CHUNK, left))
        if not chunk:
            raise OSError("the held file ended %d bytes short of its %d"
                          % (left, length))
        digest.update(chunk)
        left -= len(chunk)
    return digest.hexdigest()


def _w1_frame(blob):
    """W1's message: (rc, out bytes, tail bytes, sha, size, mtime_ns, h0),
    or None when it is not one whole frame -- a signal ended the script, or
    bytes went missing (W-8). size and mtime_ns are None before the stat (a
    failed mktemp), h0 before the copy-in."""
    if not blob.startswith(_W1_HEAD):
        return None
    end = blob.find(b"\n")
    if end < 0:
        return None
    fields = blob[len(_W1_HEAD):end].decode("ascii", "replace").split(" ")
    if len(fields) != 7:
        return None
    try:
        rc, olen, tlen = int(fields[0]), int(fields[1]), int(fields[2])
        size = None if fields[4] == "-" else int(fields[4])
        if fields[5] == "-":
            mtime = None
        else:
            # The sign is the whole value's: -1.5 s is -1,500,000,000 ns
            # (a file dated before 1970; review round 3, R3-5).
            text = fields[5]
            negative = text.startswith("-")
            sec, _dot, frac = text.lstrip("-").partition(".")
            mtime = int(sec) * 10 ** 9 + int((frac + "0" * 9)[:9])
            if negative:
                mtime = -mtime
    except ValueError:
        return None
    body = blob[end + 1:]
    if len(body) != olen + tlen:
        return None
    head = None if fields[6] == "-" else fields[6]
    return rc, body[:olen], body[olen:], fields[3], size, mtime, head


class MuPdfBackend(Backend):

    name = "mupdf"
    # The tool a document's path is translated for (Backend.path).
    doc_tool = "mutool"
    # The exit status of a page mutool refuses on purpose ("error: too many
    # separations" and the like): its line explains it, so failure_reason
    # adds no "(exit 1)" through wsl.exe.
    refusal_statuses = (1,)
    supports_outline = True
    supports_invert = True
    supports_links = True
    supports_annotations = True
    supports_stext = True
    supports_tint = True
    supports_pictures = True
    speed_factor = 1.0
    print_ext = "jpg"
    print_threshold = 30

    def usable(self):
        """Reject a mutool built without JavaScript.

        Geometry here is entirely JS -- getBounds() is the only way to get the
        box mutool will actually render, resolving boxes inherited from
        /Pages. A --disable-js build passes the version probe, wins detection,
        then fails every document with "unknown command: run", which surfaces
        to the user as a damaged PDF while Poppler is never tried even when it
        is installed.
        """
        rc, out, err = self._run_js('print("ok")\n', None, timeout=20)
        if rc == 0 and "ok" in out:
            return True
        # A check that timed out or could not start (rc -1) says nothing
        # about the mutool: the tool map's verdict "failed", not
        # "unusable" (R-VERDICT).
        self.js_ran = rc != -1
        said = (err or out or "").strip().splitlines()[:1]
        if self.mode != "wsl" and is_windows_status(rc):
            # A native check that ended with a Windows status (F6): the
            # status first, as failure_reason puts a death first. Through
            # wsl.exe a status is wsl.exe's own (X-WSL-STATUS).
            said.insert(0, status_ending(rc))
        # "failed", not "has no JavaScript": a `run` that timed out or could
        # not start fails it too (F12, Re-check R7). Kept for discovery's
        # trouble entry (detect_backend).
        self.unusable_line = ("PdfPane: ignoring a mutool that %s: %s"
                              % (JS_CHECK, REASON_SEP.join(said)
                                 if said else "no output"))
        print(self.unusable_line)
        return False

    def _run_js(self, script, pdf, args=(), timeout=120, password=None,
                runner=None, until_eof=False, grace=None, progress=None):
        """`mutool run <script> [pdf] [password] [args...]`.

        The script is written out rather than read from the package because
        the package may be installed zipped as a .sublime-package, where there
        is no real file for mutool to open. It goes in scratch_folder(),
        whose sweep takes it should this process end before the `finally`.

        The password always occupies scriptArgs[1] when there is a document
        at all -- see _OPEN_JS -- so that a script's own arguments keep fixed
        indices whether or not the document is encrypted.

        `runner` is a print job's KillableRunner, which runs it on a Popen
        the job can kill; without one it is run(), and `until_eof` and
        `grace` are run()'s: the in-place save's (apply_annotations). A
        runner's run is never one: it writes the print job's copy.
        """
        fd, js_path = _in_scratch(lambda folder: tempfile.mkstemp(
            suffix=".js", prefix=SCRIPT_PREFIX, dir=folder))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(script)
            argv = ["run", self.path(js_path)]
            if pdf is not None:
                argv.append(self.path(pdf))
                argv.append(password or "")
            argv += [str(a) for a in args]
            if runner is not None:
                rc, out, err = runner.run(self.argv("mutool", *argv),
                                          timeout=timeout)
                return rc, _decode(out), err
            # `progress` only when given: every other run calls run() as
            # it always did.
            extra = {"progress": progress} if progress is not None else {}
            return run(self.argv("mutool", *argv), timeout=timeout,
                       until_eof=until_eof, grace=grace, **extra)
        finally:
            try:
                os.unlink(js_path)
            except OSError:
                pass

    def _raise_for_lock(self, out, pdf, password):
        """The JS scripts report a locked document on stdout, not stderr."""
        name = os.path.basename(pdf)
        if out.startswith("BADPASSWORD") or "\nBADPASSWORD" in out:
            raise WrongPassword("the password for %s is not correct" % name)
        if out.startswith("PASSWORD") or "\nPASSWORD" in out:
            raise PasswordRequired("%s is encrypted and needs a password"
                                   % name)

    def geometry(self, pdf, password=None, progress=None):
        """The pages' boxes. `progress(bytes)` reads the script's output as
        it comes (a LoadProgress: the loading line's count)."""
        return self.geometry_outline(pdf, password, progress, walk=False)[0]

    def geometry_outline(self, pdf, password=None, progress=None, walk=True):
        """(boxes, entries | None): the pages' boxes and, from the same run,
        the outline as outline() reads it (the section drop, Part 1 P1-1:
        the open and the reload land with their outline). On MuPdfBackend
        only -- the viewer asks the backend's class for it, so Poppler and
        every stand-in keep calling geometry().

        Entries only when the walk said OUTLINE-END; after OUTLINE-FAILED,
        OUTLINE-CUT, OUTLINE-SKIPPED (the run past WALK_SKIP_S before the
        walk) or no marker they are None and the worker reads the outline
        as before. The walk never fails or taints the geometry:

          * rc != 0, or no outline marker at all (a crash in the walk: a
            pipe's block-buffered stdout loses its tail, R2-1 R-B), or a
            repair line on stderr with no REPAIRED line: geometry() alone,
            again, and its verdict -- exactly today's;
          * a timeout: no re-run -- the walk's budget bounds it, so the
            timeout is the geometry's own, and it fails as before;
          * a repair line with REPAIRED 0: the walk repaired lazily after
            the pages were read clean, and the verdict ignores it."""
        rc, out, err = self._run_js(_GEOMETRY_JS, pdf, password=password,
                                    progress=progress,
                                    args=("1",) if walk else ())
        if not walk or timed_out(err):
            return self._geometry_verdict(pdf, password, rc, out, err), None
        self._raise_for_tool(err, out, pdf, password)
        lines = _script_lines(out)
        ends = [line for line in lines if _outline_marker(line)]
        repaired = [line for line in lines if line.startswith("REPAIRED ")]
        if rc != 0 or not ends or (_REPAIR_RE.search(err) and not repaired):
            return self.geometry_outline(pdf, password, progress, walk=False)
        try:
            boxes = self._geometry_verdict(
                pdf, password, rc, out, err,
                walk_repaired=repaired[-1:] == ["REPAIRED 0"])
        except DamagedDocument as e:
            # The walk's outline travels on a damaged verdict, so a
            # recoverable landing needs no second read of it (C-L23).
            e.outline = _read_outline(lines)
            raise
        return boxes, _read_outline(lines)

    def _raise_for_tool(self, err, out, pdf, password):
        """A password the tool asked for, on stderr or as the script's own
        lock line: raised before anything reads the output."""
        _raise_for_stderr(err, os.path.basename(pdf), password)
        self._raise_for_lock(out, pdf, password)

    def _geometry_verdict(self, pdf, password, rc, out, err,
                          walk_repaired=False):
        """The geometry run's one verdict (Part 1, A6): the boxes, or the
        DamagedDocument / password error it amounts to. `walk_repaired`: a
        repair line on stderr came from the outline walk (REPAIRED 0), not
        from reading the pages, so it is no evidence about them."""
        self._raise_for_tool(err, out, pdf, password)
        if rc != 0 and not out:
            raise DamagedDocument(err.strip() or "mutool run failed on %s"
                                  % os.path.basename(pdf))

        count = None
        boxes = []
        seen = []
        for line in _script_lines(out):
            if line.startswith("PAGES "):
                count = int(line.split()[1])
            elif line.startswith("P "):
                f = line.split()
                seen.append(int(f[1]))
                n = [float(x) for x in f[2:15]]
                # n[12] is /Rotate. The probe has always printed it; until
                # M4 nothing read it, because the bounds it also prints are
                # already rotated. SyncTeX is the one thing that is not, so
                # it is normalised to what mutool did with it.
                #
                # clip_crop=False for the other half of the same agreement:
                # mutool rasterises the CropBox whole, so the offsets have to
                # be measured from the same rectangle. See _page_box.
                rot = normalise_rotate(n[12] if len(n) > 12 else 0, snap=True)
                box = _page_box(n[4:8], n[8:12], bounds=n[0:4], rot=rot,
                                clip_crop=False)
                # The page's transform, when the line carries it (R-RECT).
                ctm = [float(x) for x in f[15:21]]
                box.ctm = tuple(ctm) if len(ctm) == 6 else None
                boxes.append(box)

        name = os.path.basename(pdf)
        if not boxes or count is None:
            raise DamagedDocument("no pages found in %s" % name)
        if seen != list(range(1, count + 1)):
            raise DamagedDocument(
                "%s reports %d pages but only %d parsed" % (name, count, len(boxes)),
                boxes=boxes)

        if _REPAIR_RE.search(err) and not walk_repaired:
            # A reading mutool had to repair is never healthy (EOF 1.4).
            # Its geometry can match the healthy file's -- a stale startxref
            # offset alone makes mutool repair slides.pdf, inherited-box.pdf
            # and outline.pdf into byte-identical boxes -- but the repair is
            # not "over nothing": mutool then refuses every incremental save
            # onto the file ("Can't do incremental writes on a repaired
            # file"), so a mark made here could never be written in place.
            # The line says what was observed, and the tab opens when the
            # page tree agrees with itself; when it does not, that is what
            # stops the open, and the line names it.
            agree = self._pages_agree(pdf, count, password)
            line = repaired_line(pdf)
            if not agree:
                line += (" -- the pages mutool found do not match its page "
                         "count")
            raise DamagedDocument(line, boxes=boxes, recoverable=agree,
                                  repaired=True)
        # Not repaired, but cut short or with bytes after its end: mutool
        # read it through a startxref within its last 1 KB (a cut early in
        # an append reads the previous revision). The two causes cannot be
        # told apart, so the line names both. None (unreadable now) is no
        # verdict: the boxes stand (C-L24).
        if ends_with_eof(pdf) is False:
            raise DamagedDocument(
                "%s does not end with %%%%EOF: it may be cut short or have "
                "bytes after its end" % name, boxes=boxes, recoverable=True,
                no_eof=True)
        return boxes

    def _pages_agree(self, pdf, count, password=None):
        """Second opinion, only ever asked for on a file mutool repaired.

        `mutool pages` emits <page pagenum="0"> when the page tree is
        rubbish, which is the one damage signal the JS probe cannot see.
        Skipping this on healthy documents keeps the common path to one
        subprocess.
        """
        argv = ["pages"]
        if password:
            argv += ["-p", password]
        rc, out, err = run(self.argv("mutool", *(argv + [self.path(pdf)])))
        nums = [int(m) for m in re.findall(r'<page\s+pagenum="(\d+)"', out)]
        if not nums or 0 in nums:
            return False
        return nums == list(range(1, count + 1))

    def _draw_argv(self, pdf, spec, width, invert, password, max_pixels,
                   size=None):
        if size is not None:
            # Exactly w x h (077 rows): -f scales the two independently, so
            # the PNG is the box's device px (measured exact on 1.23.10 and
            # 1.28.5). The bound is raster_dims', from the page box.
            argv = self.argv("mutool", "draw", "-o", "-", "-F", "png",
                             "-w", int(size[0]), "-h", int(size[1]), "-f")
            if invert:
                argv.append("-I")
            if password:
                argv += ["-p", password]
            return argv + [self.path(pdf), spec]
        argv = self.argv("mutool", "draw", "-o", "-", "-F", "png",
                         "-w", int(width))
        if max_pixels:
            # -w and -h together, without -f, is a fit-within box: it bounds
            # the pixel count without anyone here knowing the page size, and
            # leaves every page that already fits alone.
            argv += ["-h", str(raster_height_cap(width, max_pixels))]
        if invert:
            argv.append("-I")               # exact per-channel inversion
        if password:
            argv += ["-p", password]
        argv += [self.path(pdf), spec]
        return argv

    def render(self, pdf, pages, width, invert=False, page_count=None,
               password=None, max_pixels=MAX_RASTER_PIXELS, dims=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        if dims:
            # One call per size: -h and -f hold for every page of a call.
            found = Rendered()
            for size, group in dims_groups(wanted, dims):
                got = self._render_sized(pdf, group, width, invert, password,
                                         max_pixels, size)
                found.update(got)
                found.reasons.update(getattr(got, "reasons", {}))
            return found
        return self._render_sized(pdf, wanted, width, invert, password,
                                  max_pixels, None)

    def _render_sized(self, pdf, wanted, width, invert, password, max_pixels,
                      size):
        rc, out, err = run_bytes(self._draw_argv(
            pdf, page_spec(wanted), width, invert, password, max_pixels,
            size))
        _raise_for_stderr(err, os.path.basename(pdf), password)
        pngs = split_pngs(out)
        if len(pngs) == len(wanted):
            return dict(zip(wanted, pngs))
        # A page that fails mid-batch aborts the rest, so the PNGs no longer
        # line up with the request and guessing would put the wrong image on
        # the wrong page. Fall back to one call per page and keep what works
        # -- unless the batch ran out of clock, in which case one call per
        # page runs out of clock N more times and renders nothing but a dead
        # tab. Measured: a batch of six cost seven timeouts, thirteen minutes
        # of the only render thread, with blank pages throughout.
        if timed_out(err):
            raise RendererError(err)
        return self._render_singly(pdf, wanted, width, invert, password,
                                   max_pixels, size)

    def _render_singly(self, pdf, pages, width, invert, password, max_pixels,
                       size=None):
        found = Rendered()
        for n in pages:
            rc, out, err = run_bytes(self._draw_argv(
                pdf, str(n), width, invert, password, max_pixels, size))
            pngs = split_pngs(out)
            if len(pngs) == 1:
                found[n] = pngs[0]
            else:
                # The one place the tool's reason exists: keep it, so the
                # console can say why rather than only that.
                reason = failure_reason(rc, err, self.mode == "wsl",
                                        self.refusal_statuses)
                if reason:
                    found.reasons[n] = reason
        return found

    def render_tinted(self, pdf, pages, width, ink, paper, page_count=None,
                      password=None, max_pixels=MAX_RASTER_PIXELS,
                      readable=False, dims=None):
        """Pages remapped onto two colours. See _TINT_JS. A page with `dims`
        goes as "n:w:h" and is drawn at exactly w x h (077 rows).

        This is the one call in the file that cannot use stdout: the JS
        binding's Buffer can only save() to a path, and saveAsPNG unlinks its
        target first, so /dev/stdout is refused. The folder is created per
        call inside scratch_folder() and removed in the finally, which keeps
        the stale-output hazard that shaped the rest of this module
        contained to one place -- names are ours, and nothing outlives the
        call; a process that ends inside it leaves the folder to the sweep.
        """
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        outdir = _in_scratch(lambda folder: tempfile.mkdtemp(
            prefix=TINT_PREFIX, dir=folder))
        try:
            args = [int(width), self.path(outdir), int(ink), int(paper),
                    int(max_pixels),
                    1 if light_paper(_rgb(paper), _rgb(ink)) else 0,
                    READABLE if readable else SCHEME, BETTER]
            dims = dims or {}
            args += ["%d:%d:%d" % ((n,) + tuple(dims[n])) if n in dims
                     else str(n) for n in wanted]
            rc, out, err = self._run_js(_TINT_JS, pdf, args, password=password)
            _raise_for_stderr(err, os.path.basename(pdf), password)
            self._raise_for_lock(out, pdf, password)
            found = Rendered()
            for n in wanted:
                path = os.path.join(outdir, "p%d.png" % n)
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    continue            # the page failed; the caller marks it
                if data.startswith(_PNG_SIG):
                    found[n] = data
            # Why the others did not come: the script's own "E <page>" line,
            # else how the run ended (run_ending) -- never a line of stderr,
            # which may be about another page, and nothing at all after a
            # clean exit. A timeout loses the E lines already printed, since
            # run_bytes keeps no stdout from a run it had to kill, so every
            # page of that run reads as the timeout.
            said = _script_errors(out)
            for n in wanted:
                if n in found:
                    continue
                reason = said.get(n) or run_ending(rc, err,
                                                   self.mode == "wsl")
                if reason:
                    found.reasons[n] = reason
            return found
        finally:
            _rmtree(outdir)

    def text(self, pdf, pages, page_count=None, password=None):
        """Plain text per page. A page mutool stops at comes back as "",
        and the pages after it come back as they would have -- see
        _resume_short."""
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}

        def fetch(todo):
            rc, out, err = run(self.argv("mutool", *(
                ["draw", "-o", "-", "-F", "txt"] +
                (["-p", password] if password else []) +
                [self.path(pdf), page_spec(todo)])))
            _raise_for_stderr(err, os.path.basename(pdf), password)
            return out, err

        parts, unreadable = _resume_short(
            wanted, fetch, lambda out: out.count("\f"),
            lambda: self.geometry(pdf, password=password))
        found = {}
        for i, (numbers, out) in enumerate(parts):
            chunks = _split_text_pages(out, len(numbers))
            if i and chunks:
                # One call leaves every page after its first starting with
                # the newline that followed the previous form feed; a
                # resumed call starts fresh. Put it back, so a page reads
                # the same whether or not a bad page came before it.
                chunks[0] = "\n" + chunks[0]
            found.update(zip(numbers, chunks))
        for page in unreadable:
            found[page] = ""
        return found

    #: stext takes a KillableRunner (the count's reads, which any other
    #: text job kills: count/design.md).
    stext_killable = True

    def stext(self, pdf, pages, form="json", page_count=None, password=None,
              runner=None):
        """Structured text for `pages`, raw. See pdftext for the parsers.

        `form` is "json" for the cheap line-level index (~1.5 KB/page, no
        page size) or "xml" for a quad per character plus the page box
        (~7.5 KB/page). One call for a whole range: a subprocess per page is
        ~130 ms of spawn, which is two minutes for a 1000-page document.

        A page mutool stops at comes back as an empty page marked
        `unreadable`, in its own slot, and the batch resumes after it -- see
        _resume_short. The ordinary case, where nothing stops, is returned
        exactly as mutool wrote it.
        """
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return ""
        fmt = "stext.json" if form == "json" else "stext"

        def fetch(todo):
            argv = self.argv("mutool", *(
                ["draw", "-o", "-", "-F", fmt] +
                (["-p", password] if password else []) +
                [self.path(pdf), page_spec(todo)]))
            if runner is None:
                rc, out, err = run(argv)
            else:
                # PrintCancelled on a kill: the caller's cancel, not the
                # page's failure.
                rc, out, err = runner.run(argv)
                out = _decode(out)
            _raise_for_stderr(err, os.path.basename(pdf), password)
            return out, err

        count = (_json_page_count if form == "json"
                 else lambda out: len(_XML_PAGE.findall(
                     pdftext.without_names(out))))
        parts, unreadable = _resume_short(
            wanted, fetch, count,
            lambda: self.geometry(pdf, password=password))
        if len(parts) == 1 and not unreadable:
            return parts[0][1]
        return (_join_json if form == "json" else _join_xml)(parts,
                                                             unreadable)

    def pictures(self, pdf, pages, page_count=None, password=None,
                 runner=None, timeout=120):
        """One job of the picture scan (design v4.1 2.1, 8, 10.1; see
        _PICTURES_JS): {page: pictures.Scanned or pictures.Failed} for every
        page the job answered -- all of them when it ran to its end, the
        pages before its yield when it yielded (its slice ran out, a reopen
        failed) -- or pictures.Stopped, how it stopped, when it left no
        answer.

        The job's folder is its own, made in scratch_folder() and removed
        after it, as render_tinted's is: a record of an earlier job can
        never answer for this one (W5); one that cannot be made is the
        machine's stop (10.2). `runner` is the caller's KillableRunner,
        whose cancel is a stop of its own. A locked document raises, as
        every call does.
        """
        # In the job's own order, not clamp_pages' sorted one: a rest job
        # asks the pages on screen first, so its first slice holds them.
        wanted = [page for page in dict.fromkeys(pages) if page >= 1 and (
            page_count is None or page <= page_count)]
        if not wanted:
            return {}
        try:
            folder = _in_scratch(lambda parent: tempfile.mkdtemp(
                prefix=SCAN_PREFIX, dir=parent))
        except OSError as e:
            return pictures.Stopped(pictures.Stopped.LAUNCH,
                                    "%s: %s" % (type(e).__name__, e))
        try:
            try:
                rc, out, err = self._run_js(
                    _PICTURES_JS, pdf, [self.path(folder)] + wanted,
                    timeout=timeout, password=password, runner=runner)
            except PrintCancelled:
                return pictures.Stopped(pictures.Stopped.CANCEL,
                                        "the scan was cancelled")
            except PrintFailed as e:    # the runner could not start it
                return pictures.Stopped(pictures.Stopped.LAUNCH, e.detail)
            except OSError as e:        # nor write its script
                return pictures.Stopped(pictures.Stopped.LAUNCH,
                                        "%s: %s" % (type(e).__name__, e))
            _raise_for_stderr(err, os.path.basename(pdf), password)
            self._raise_for_lock(out, pdf, password)
            states = pictures.read_job(folder, wanted)
        finally:
            _rmtree(folder)
        if states is not None:
            return dict(zip(wanted, states))
        return pictures.Stopped(_stop_kind(rc, err),
                                run_ending(rc, err, self.mode == "wsl")
                                or "mutool stopped with no answer")

    def copy_picture(self, pdf, page, placement, password=None, runner=None,
                     timeout=120, max_pixels=MAX_RASTER_PIXELS):
        """Copy > Image's paint of one picture (design v4 4.4, S7; see
        _COPY_JS): `placement` is the scan's record of it on `page`
        (1-based), whose z, size and matrix the run must find again. A
        CopiedPicture -- the PNG and the PAM in a copy folder of their own
        in scratch_folder() (10.15's copy-XXXXXXXX), which its release()
        removes -- or PictureChanged when the record no longer holds.
        `runner` is the copy job's KillableRunner, whose cancel raises
        PrintCancelled. A locked document raises, as every call does; any
        other failure is a RendererError, and leaves no folder."""
        folder = _in_scratch(lambda parent: tempfile.mkdtemp(
            prefix=COPY_PREFIX, dir=parent))
        try:
            w, h = placement.size
            rc, out, err = self._run_js(
                _COPY_JS, pdf, [self.path(folder), page, placement.z, w, h]
                + ["%r" % v for v in placement.matrix] + [int(max_pixels)],
                timeout=timeout, password=password, runner=runner)
            _raise_for_stderr(err, os.path.basename(pdf), password)
            self._raise_for_lock(out, pdf, password)
            said = dict(line.split(" ", 1) for line in _script_lines(out)
                        if " " in line)
            if "REFUSED" in said:
                raise PictureChanged(said["REFUSED"])
            png = os.path.join(folder, COPY_PNG)
            pam = os.path.join(folder, COPY_PAM)
            if "SIZE" not in said or not (os.path.isfile(png)
                                          and os.path.isfile(pam)):
                raise RendererError(
                    failure_reason(rc, err, self.mode == "wsl")
                    or "mutool painted no picture")
            size = tuple(int(v) for v in said["SIZE"].split())
            scaled = (tuple(int(v) for v in said["FROM"].split())
                      if "FROM" in said else None)
            return CopiedPicture(folder, png, pam, size, scaled)
        except BaseException:
            _rmtree(folder)
            raise

    def outline(self, pdf, password=None):
        """(entries, gaps) as _read_outline reads the walk, or None when it
        gave no outcome (a throw: "failed")."""
        rc, out, err = self._run_js(_OUTLINE_JS, pdf, password=password)
        self._raise_for_tool(err, out, pdf, password)
        return _read_outline(_script_lines(out))

    def links(self, pdf, password=None):
        """The file's link rectangles, every page's. A run that timed out
        or exited non-zero raises, as annotations() does: its stdout is cut
        (whole 4,096-byte blocks only, or the pages before a throw or a
        crash), and read as the whole answer it gave the tab the links of
        the pages before the cut only, as complete (triage 018 (c))."""
        rc, out, err = self._run_js(_LINKS_JS, pdf, password=password)
        name = os.path.basename(pdf)
        _raise_for_stderr(err, name, password)
        self._raise_for_lock(out, pdf, password)
        if timed_out(err) or rc != 0:
            raise RendererError("%s: %s" % (name, failure_reason(
                rc, err, self.mode == "wsl")))
        links = []
        for line in _script_lines(out):
            if not line.startswith("K\t"):
                continue
            fields = line.split("\t", 9)
            if len(fields) < 10:
                continue
            try:
                page = int(fields[1])
                box = tuple(float(v) for v in fields[2:6])
                internal = fields[6] != "x"
                target = int(fields[6]) if internal else -1
            except ValueError:
                continue
            uri = fields[9]
            # The target: the page, -1 for an internal destination that does
            # not resolve (a dangling \ref, a page past the end, a page
            # object outside the page tree), "x" for a URI that is not a
            # place in this document (_DEST_JS's isInternal: the one rule).
            links.append(PageLink(page, box,
                                  target if target >= 0 else None, uri,
                                  _spot(fields[7], fields[8])
                                  if target >= 0 else None, internal))
        return links

    # W1's hold (savenet.hold_for_append): injectable, so the rule runs
    # headless, with a fake share-mode hold.
    hold_for_append = staticmethod(savenet.hold_for_append)

    def w1_applies(self, pdf):
        """Does W1 write `pdf` (w1_trigger)?"""
        return w1_trigger(self.mode, pdf)

    def apply_annotations(self, pdf, removals=(), edits=(), additions=(),
                          password=None, author="", claim=False, runner=None,
                          w1=True, expect=None, read_pages=None, full=None,
                          restores=(), relinks=(), timeout=None):
        """Change the annotations of `pdf`, in place, in ONE mutool run
        with one incremental save (_FLUSH_JS): `removals` (annotation,
        base) pairs, `edits` (annotation, new text, base) triples, then
        `additions`. Returns a Flushed.

        In place, and that is the point: an incremental save leaves the
        original bytes untouched at the head of the file and adds to the
        end, so the document a reader has open is still the document they
        had if anything goes wrong. Nothing here rewrites a PDF.

        A removal or an edit names an annotation as READ from the file
        (`obj`, and the `record` its read printed) and the base its op was
        made against, its contents normalised by savenet.note_text: an op
        whose mark is no longer that record, or whose contents are no
        longer its base, is orphaned by the script and changes nothing.
        `additions` are PageAnnotation objects whose rects are in the space
        the structured text uses -- the same space annotations() reads
        back, and the same one a press arrives in.

        `author` goes in as /T for an addition, and "" means the mark
        carries no author key at all -- not the word "anonymous", which
        every other reader would display as somebody's name. Its
        modification date is always written. `claim` decides what an edit
        does to the provenance: False leaves /T and /M as they were, so a
        reviewer's comment stays theirs after a typo is fixed in it; True
        makes the annotation the editor's.

        `runner` is a print job's KillableRunner, which a Cancel kills
        (W-7). A file W1 takes (w1_applies) is written on a WSL-local copy
        and the tail appended here (_apply_w1); its failed copy-in falls
        back to this in-place write (W-5). `w1` False keeps the in-place
        write: the print's chain, which never needs the tail rule (W-7).

        `expect` is the tab's claim, (mtime_ns, size): W1 compares its held
        handle's fstat with it inside the hold, before the copy-in, and
        raises ChangedOnDisk on a mismatch (the declined-reload rule,
        design 2). The in-place write's check is the caller's, just before
        this run.

        The records after the save are read on the ops' pages only, plus
        `read_pages`, {an edited object: the pages the tab's read has it
        on} (M8, K7; R2-1 R-A). The in-place run reports as it goes and
        gets FLUSH_GRACE past FLUSH_TIMEOUT while its append is under way
        (R-C); a report the timeout cut after SAVED is believed for SAVED
        and its op lines, and the records it cut are read once more, on
        their pages (R-B). With no SAVED, a timeout raises TimedOut.

        `full` is for PdfPane's own copies only: the print's chain's copy
        (C-L8) and a Save As copy (repaired-saveas WS-1). When mutool
        refuses to add to the copy because it had to repair it, the whole
        document is written to `full`, beside it (_SAVE_COPY_JS), and the
        Flushed's `saved_to` and `whole` say so. Never W1's: a run with
        `full` is always this in-place one. A save of the reader's file
        passes none, and is refused as before. `timeout` (None:
        FLUSH_TIMEOUT) is the slow whole write's, bounded by the file's
        size (savenet.slow_whole_timeout).

        The better undo (design rev 4, 3.3-3.7): a removal's or an edit's
        base may carry a SNAPSHOT -- (annot, base, snap) and (annot, text,
        base, snap) -- which the script matches by canonical equality in
        place of the record and text. `restores` are (annot, base snapshot,
        target snapshot) triples, put back key by key with no setter;
        `relinks` are (unlink record, then) pairs: the record as the script
        checks it (relink_record), `then` None, {"kind": "restore",
        "target": snapshot} or {"kind": "note", "text": ...}. Removals print
        their PRIOR capture and UNLINKED entries, every object edited,
        restored, relinked or added its SNAP after the save (the Flushed's
        `prior`, `unlinked`, `snaps`).
        """
        spec = {"remove": [], "edit": [], "add": [], "restore": [],
                "relink": []}
        for removal in removals or ():
            annot, base = removal[0], removal[1]
            snap = removal[2] if len(removal) > 2 else None
            spec["remove"].append(self._named(annot, base, snap))
        for edit in edits or ():
            annot, text, base = edit[0], edit[1], edit[2]
            snap = edit[3] if len(edit) > 3 else None
            entry = self._named(annot, base, snap)
            entry.update({"text": text or "", "author": author or "",
                          "claim": bool(claim)})
            spec["edit"].append(entry)
        for annot, base, target in restores or ():
            entry = self._named(annot, "", base)
            entry["target"] = target
            spec["restore"].append(entry)
        for record, then in relinks or ():
            if then and then.get("kind") == "note":
                then = dict(then, author=author or "", claim=bool(claim))
            spec["relink"].append({"rec": record, "then": then})
        for annot in additions or ():
            spec["add"].append({
                "page": int(annot.page),
                "kind": annot.kind,
                "quads": annot.kind in _MARKUP_KINDS,
                "rects": [[float(v) for v in r] for r in annot.rects],
                "place": ([[float(v) for v in r] for r in annot.place]
                          if annot.place is not None else None),
                "colour": ([float(c) for c in annot.colour]
                           if annot.colour else None),
                "contents": annot.contents or "",
                "author": author or "",
            })
        if not any(spec.values()):
            return Flushed()
        read_pages = read_pages or {}
        walk = {entry["page"] for entry in spec["add"] + spec["edit"]
                + spec["restore"]}
        walk.update(entry["rec"]["page"] for entry in spec["relink"])
        for entry in spec["edit"] + spec["restore"]:
            walk.update(read_pages.get(entry["obj"], ()))
        spec["walk"] = sorted(int(page) for page in walk)
        if full is not None:
            spec["full"] = self.path(full)
        script = _FLUSH_JS.replace("/*SPEC*/null", _spec_literal(spec), 1)
        fallback = False
        if w1 and full is None and self.w1_applies(pdf):
            done = self._apply_w1(pdf, script, password, runner, expect)
            if done is not None:
                return done
            fallback = True
        # until_eof: a writer this run started is never cut by more than
        # the kill of the process PdfPane started, and never answered while
        # it may still append (killable/design.md, rule 5). The grace: a
        # deadline that finds the append under way waits for it, bounded
        # (R2-1 R-C).
        rc, out, err = self._run_js(
            script, pdf, password=password, runner=runner, until_eof=True,
            timeout=timeout or savenet.FLUSH_TIMEOUT,
            grace=(savenet.FLUSH_GRACE, _appending))
        done = self._flushed(rc, out, err, pdf, password)
        if full is not None and "FULL" in _script_lines(out):
            done.saved_to = full
            done.whole = True
        if _cut_short(rc, err):
            self._read_cut(done, _report_lines(out, True), spec, read_pages,
                           done.saved_to or pdf, password)
        done.in_place_fallback = fallback
        return done

    def _cut_snaps_wanted(self, done, spec):
        """{number: generation} of every object a cut report wrote whose
        SNAP did not come (the better undo's R-B: they come after the
        walk)."""
        if done.snapped:
            return {}
        wanted = {}
        for index, obj in done.added.items():
            wanted[obj] = 0
        for index in done.changed:
            entry = spec["edit"][index]
            wanted[entry["obj"]] = entry.get("gen", 0)
        for index in done.restored:
            entry = spec["restore"][index]
            wanted[entry["obj"]] = entry.get("gen", 0)
        for index in done.relinked:
            ref = spec["relink"][index]["rec"]["ref"]
            wanted[ref["n"]] = ref["g"]
        return {n: g for n, g in wanted.items() if n not in done.snaps}

    def _read_cut(self, done, lines, spec, read_pages, pdf, password):
        """R-B: a report cut short after SAVED. ONE more run reads it back
        (bounded by FLUSH_GRACE, as before the better undo): every object
        it touched whose record did not come whole (_not_whole) has its
        record read on its pages, in place of what came, and every object
        it wrote whose SNAP was lost is captured. One that read cannot give
        has no record (the booking takes it into neither `made` nor
        `booked`) and no SNAP (its entry stays unconfirmed). It is written
        all the same: never sent again."""
        pages_of = {}
        for index, obj in done.added.items():
            pages_of.setdefault(obj, set()).add(spec["add"][index]["page"])
        for index in done.changed:
            entry = spec["edit"][index]
            pages_of.setdefault(entry["obj"], set()).update(
                [entry["page"]] + list(read_pages.get(entry["obj"], ())))
        cut = _not_whole(lines, pages_of)
        snaps = self._cut_snaps_wanted(done, spec)
        if not cut and not snaps:
            return
        pages = sorted(set().union(*(pages_of[obj] for obj in cut))) \
            if cut else []
        records = self._records_on(pdf, sorted(cut), pages, password,
                                   snaps=snaps, into=done.snaps)
        if records is None:
            if cut:
                done.unread = set(cut)
                print("PdfPane: the save of %s was cut short after it wrote, "
                      "and %d mark(s) it wrote could not be read back; the "
                      "tab reads them with the file"
                      % (os.path.basename(pdf), len(cut)))
            records = []
        if cut:
            done.records = ([r for r in done.records if r.obj not in cut]
                            + [r for r in records if r.obj in cut])

    def _records_on(self, pdf, objs, pages, password, snaps=None,
                    into=None):
        """The records of `objs` on `pages`, read from the file (R-B), or
        None when the read did not finish every page: bounded by
        FLUSH_GRACE, for it runs inside the save. `snaps` ({number:
        generation}): captured in the same run, each SNAP put `into` the
        dict given (number -> (generation, capture, text))."""
        args = (",".join(str(p) for p in pages),
                ",".join(str(o) for o in objs))
        if snaps:
            args += (json.dumps(snaps),)
        rc, out, err = self._run_js(
            _RECORDS_JS, pdf, args=args, password=password,
            timeout=savenet.FLUSH_GRACE)
        lines = _script_lines(out)
        walked = {line[len("WALKED\t"):] for line in lines
                  if line.startswith("WALKED\t")}
        if rc != 0 or not {str(p) for p in pages} <= walked:
            return None
        if snaps and into is not None and "SNAPPED" in lines:
            for line in lines:
                fields = line.split("\t")
                if fields[0] == "SNAP" and len(fields) == 5:
                    try:
                        into[int(fields[1])] = (
                            int(fields[2]), json.loads(fields[3]),
                            json.loads(fields[4]))
                    except ValueError:
                        continue
        return _parse_marks(lines)

    def _flushed(self, rc, out, err, pdf, password):
        """_FLUSH_JS's output read: a lock raises, no SAVED raises, and the
        rest is the Flushed it reports."""
        _raise_for_stderr(err, os.path.basename(pdf), password)
        self._raise_for_lock(out, pdf, password)
        lines = _report_lines(out, _cut_short(rc, err))
        if "SAVED" not in lines:
            # A write that says nothing wrote nothing, and the caller has to
            # know that: the alternative is a tab that clears its own
            # pending marks and a file that never received them. Every op
            # line that did arrive is ignored (attack 3: a kill before SAVED
            # delivered 263 of 500 ADDED lines, the last one cut). A
            # timeout is TimedOut: flush_pending judges what it left.
            message = ("mutool did not report saving the annotations (rc=%s) "
                       "%s" % (rc, (err or out or "").strip()[:200]))
            if timed_out(err):
                raise TimedOut(message)
            if "WHOLE" in lines and _NO_ROOM_RE.search(err or ""):
                # The append was refused and the whole write to `full` ran
                # out of room (WS-9): only `full`, PdfPane's own file, was
                # being written. Before the refusal's test: the refusal is
                # caught inside the script, so its words are not on stderr,
                # but a planted or another tool's text could be.
                raise NoRoomTemp(
                    "no room for the whole write of a copy of %s (%s) -- "
                    "nothing was written" % (os.path.basename(pdf),
                                             (err or "").strip()[:200]))
            if _REPAIRED_SAVE_RE.search(err or "") \
                    or _REPAIRED_SAVE_RE.search(out or ""):
                # mutool refused: the file is one it had to repair (EOF
                # 3.1). Read on the raw output -- `message` is cut.
                raise _repaired_file(pdf)
            gone = self._gone_in_wsl(err)
            if gone is not None:
                raise gone
            raise RendererError(message)
        done = Flushed(records=_parse_marks(lines))
        for line in lines:
            fields = line.split("\t")
            try:
                if fields[0] == "REMOVED":
                    done.removed[int(fields[1])] = int(fields[2])
                elif fields[0] == "CHANGED":
                    done.changed.add(int(fields[1]))
                elif fields[0] == "ADDED":
                    done.added[int(fields[1])] = int(fields[2])
                elif fields[0] == "ORPHAN":
                    done.orphans.append((fields[1], int(fields[2]),
                                         fields[3]))
                    if len(fields) > 4:
                        done.orphan_keys[(fields[1], int(fields[2]))] = [
                            k for k in fields[4].split(",") if k]
                elif fields[0] == "PRIOR":
                    done.prior[(fields[1], int(fields[2]))] = (
                        json.loads(fields[3]), json.loads(fields[4]))
                elif fields[0] == "UNLINKED":
                    done.unlinked[int(fields[1])] = {
                        "page": int(fields[2]),
                        "pref": {"n": int(fields[3]), "g": int(fields[4])},
                        "gen": int(fields[5]),
                        "entries": [[int(v) for v in e.split(":")]
                                    for e in fields[6].split(",") if e],
                        "others": [int(v) for v in fields[7].split(",")
                                   if v]}
                elif fields[0] == "RELINKED":
                    done.relinked.add(int(fields[1]))
                elif fields[0] == "RELINKTEXT":
                    done.relink_text.add(int(fields[1]))
                elif fields[0] == "RESTORED":
                    done.restored.add(int(fields[1]))
                elif fields[0] == "SNAP":
                    done.snaps[int(fields[1])] = (
                        int(fields[2]), json.loads(fields[3]),
                        json.loads(fields[4]))
                elif fields[0] == "SNAPPED":
                    done.snapped = True
                elif fields[0] == "OCAP":
                    done.orphan_caps[(fields[1], int(fields[2]))] = \
                        json.loads(fields[3])
                elif fields[0] == "POPUP":
                    done.popups[int(fields[1])] = int(fields[2])
                elif fields[0] == "PASSES":
                    done.passes = int(fields[1])
            except (IndexError, ValueError):
                continue
        return done

    def _run_w1(self, script, pdf, length, password, runner):
        """W1's script, one file in scratch_folder(), run as `wsl.exe -e sh
        <file> <args>` (i11): through the caller's runner when it gives one,
        else run_bytes, under FLUSH_TIMEOUT. (rc, stdout bytes, err)."""
        made = []
        try:
            for text, suffix in ((script, ".js"), (_W1_SH, ".sh")):
                fd, path = _in_scratch(lambda folder: tempfile.mkstemp(
                    suffix=suffix, prefix=SCRIPT_PREFIX, dir=folder))
                made.append(path)
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            argv = self._wsl_prefix() + [
                "sh", self.path(made[1]), self.path(made[0]), self.path(pdf),
                str(length), password or "",
                self.tools["mutool"].argv[-1]]
            if runner is not None:
                return runner.run(argv, timeout=savenet.FLUSH_TIMEOUT)
            return run_bytes(argv, timeout=savenet.FLUSH_TIMEOUT)
        finally:
            for path in made:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def _apply_w1(self, pdf, script, password, runner, expect=None):
        """One W1 write (design 14.23.14.1's steps): a Flushed when its tail
        is appended, None when its copy-in failed (exit 71: the caller
        falls back to the in-place write), else it raises with nothing
        written.

        1. The file is held deny-write (savenet.hold_for_append; a failure
           raises, and the refusal finds the file "held"), and fstat of
           that handle gives its identity and L, before the copy-in.
        2. The script copies it inside WSL, runs the flush on the copy and
           checks the result is an append; its frame carries mutool's
           whole output on every exit, and the tail only on 0.
        3. Every check before any byte is written: the frame whole,
           mutool's output parsed (BADPASSWORD raises WrongPassword, as
           today), and for 0 the tail's length and sha, the script's size
           and mtime against the handle's, the handle's identity again,
           and -- what decides -- the first L bytes hashed through the
           held handle against the copy-in's h0 (step 14b).
        4. seek(L), write, fsync on the held handle; an exception after the
           write began truncates that handle back to L -- never the path.
        5. Nothing raises after the fsync: the close is swallowed.

        The report is whole whenever the frame is: the script keeps it in
        memory, so a full WSL temp folder can cost the save (NoRoom), never
        lines of the report (X-W1-TMPFULL)."""
        held = self.hold_for_append(pdf)
        released = False
        try:
            st = os.fstat(held.fileno())
            ident, length = savenet.identity(st), st.st_size
            if expect is not None and (st.st_mtime_ns, st.st_size) != \
                    tuple(expect):
                raise ChangedOnDisk(
                    "%s changed on disk since this tab read it -- nothing "
                    "written" % os.path.basename(pdf))
            rc, blob, err = self._run_w1(script, pdf, length, password,
                                         runner)
            frame = _w1_frame(blob or b"")
            name = os.path.basename(pdf)
            if frame is None:
                if timed_out(err):
                    # Nothing written by construction: only Python appends
                    # the tail, after the checks (R2-1 R-E).
                    raise TimedOut(_timeout_said(savenet.FLUSH_TIMEOUT,
                                                 ["mutool"]),
                                   nothing_written=True)
                raise RendererError(
                    "the save's working copy did not report back whole "
                    "(rc=%s) %s" % (rc, (err or "").strip()[:200]))
            code, out, tail, sha, size, mtime, head = frame
            if code == W1_COPY_FAILED:
                print("PdfPane: WSL's working copy of %s failed (exit 71): %s"
                      % (name, err.strip()[:400] or "it said nothing"))
                # The in-place write needs the hold gone: one that would not
                # close may still deny it, so then the save is refused (R3-5).
                released = True
                try:
                    held.close()
                except Exception as e:
                    raise RendererError(
                        "could not release %s's hold after WSL's copy failed "
                        "(%s) -- not saved in place" % (name, e))
                return None
            text = _decode(out)
            _raise_for_stderr(err, name, password)
            self._raise_for_lock(text, pdf, password)
            if code == W1_NOT_SAVED and (
                    _REPAIRED_SAVE_RE.search(err or "")
                    or _REPAIRED_SAVE_RE.search(text or "")):
                # W1's working copy is a byte copy: mutool refuses it as it
                # refuses the file in place (EOF 3.1).
                raise _repaired_file(pdf)
            if code == W1_NOT_SAVED and _NO_ROOM_RE.search(err or ""):
                raise NoRoom(
                    "WSL's temp folder had no room for the save on the "
                    "working copy of %s (%s) -- nothing written"
                    % (name, err.strip()[:200]))
            gone = self._gone_in_wsl(err, sh=True) \
                if code == W1_NOT_SAVED else None
            if gone is not None:
                raise gone
            if code == W1_NOT_SAVED:
                raise RendererError(
                    "mutool did not save the annotations on the working "
                    "copy of %s %s" % (name, (err or text).strip()[:200]))
            if code == W1_NOT_APPENDED:
                raise RendererError(
                    "mutool's save of %s was not an append -- nothing "
                    "written" % name)
            if code != 0:
                raise RendererError("the save's working copy of %s failed "
                                    "(rc=%s)" % (name, code))
            if (hashlib.sha256(tail).hexdigest() != sha or size != length
                    or mtime != st.st_mtime_ns):
                raise RendererError(
                    "the tail for %s did not arrive whole, or the file "
                    "changed under the copy -- nothing written" % name)
            now = os.fstat(held.fileno())
            if savenet.identity(now) != ident or now.st_size != length:
                raise RendererError("%s changed under its hold -- nothing "
                                    "written" % name)
            # What decides (step 14b, R3-3): the first L bytes, read through
            # the held handle, are the bytes WSL's copy-in read. Size and
            # mtime above are the cheap first gate; a stale read through
            # the mount could pass them with another head.
            if head is None or _held_head_sha(held, length) != head:
                raise RendererError(
                    "WSL's working copy of %s was not the file's own bytes "
                    "-- nothing written" % name)
            done = self._flushed(0, text, err, pdf, password)
            began = False
            try:
                held.seek(length)
                began = True
                view = memoryview(tail)
                while view:
                    # A write that took nothing would loop for ever on the
                    # UI thread (R3-5): it raises, and the cut-back runs.
                    took = held.write(view)
                    if not took:
                        raise OSError("the append to %s wrote nothing" % name)
                    view = view[took:]
                held.flush()
                os.fsync(held.fileno())
            except BaseException:
                if began:
                    try:
                        held.truncate(length)
                    except Exception as e:
                        print("PdfPane: could not cut %s back to its %d "
                              "bytes (%s)" % (name, length, e))
                    else:
                        try:
                            held.flush()
                            os.fsync(held.fileno())
                        except Exception as e:
                            print("PdfPane: %s is cut back to its %d bytes, "
                                  "but that could not be made durable (%s)"
                                  % (name, length, e))
                raise
            return done
        finally:
            # After a durable append nothing raises: the close and the
            # release are said, never raised (step 5).
            if not released:
                try:
                    held.close()
                except Exception as e:
                    print("PdfPane: could not release %s's hold (%s)"
                          % (os.path.basename(pdf), e))

    @staticmethod
    def _named(annot, base, snap=None):
        """A removal's or an edit's name for its mark in the script: its
        object on its page, the record it must still be, and its base --
        a SNAPSHOT where PdfPane has one (`snap`, matched by its capture),
        else the text."""
        colour, author, when = annot.record or ("", "", "")
        return {"page": int(annot.page), "obj": int(annot.obj or 0),
                "snap": snap,
                "gen": int((snap or {}).get("mark", {}).get("ref", {})
                           .get("g", 0)),
                "record": {"kind": annot.kind,
                           "rects": [[float(v) for v in r]
                                     for r in annot.rects],
                           "place": ([[float(v) for v in r]
                                      for r in annot.place]
                                     if annot.place is not None else None),
                           "colour": colour, "author": author,
                           "when": when},
                "base": savenet.note_text(base)}

    def write_annotations(self, pdf, annots, password=None, author=""):
        """Append annotations to `pdf`, in place (apply_annotations).
        Returns how many."""
        if not annots:
            return 0
        done = self.apply_annotations(pdf, additions=[
            a for a in annots if a.rects], password=password, author=author)
        return len(done.added)

    def delete_annotations(self, pdf, annots, password=None):
        """Remove annotations read from `pdf`, in place, each by its object
        number (apply_annotations). Returns how many went.

        The count is the answer, not a promise: a caller that asked for
        three and is told two has to decide what that means. It usually
        means the file moved on."""
        if not annots:
            return 0
        done = self.apply_annotations(
            pdf, removals=[(a, a.contents) for a in annots],
            password=password)
        return len(done.removed)

    def update_annotations(self, pdf, changes, password=None,
                           author="", claim=False):
        """Set the text of annotations read from `pdf` (apply_annotations).
        `changes` are (PageAnnotation, new_text) pairs, the annotation as
        it was READ. Returns how many.

        An edit rather than a removal and an addition, because those two
        would give the annotation a new identity and drop whatever else it
        carries: its author, its creation date, the appearance mupdf built
        for it. Also an append, like everything else here."""
        changes = list(changes or ())
        if not changes:
            return 0
        done = self.apply_annotations(
            pdf, edits=[(a, text, a.contents) for a, text in changes],
            password=password, author=author, claim=claim)
        return len(done.changed)

    def annotations(self, pdf, password=None, check=None):
        """The file's annotations, every page's. A run that timed out or
        exited non-zero raises: its stdout is cut (whole 4,096-byte blocks
        only, or the pages before a throw), and read as the whole answer it
        hid the tab's pending ops on the marks it lost under a false "do
        not fit" (class-1 triage (B)).

        With `check` (the better undo, design rev 4 5.1: {"u": [unlink
        records], "s": [{"n", "g", "snap" | "digest"}]}) what the file says
        of each comes too: (marks, Checked)."""
        script = _ANNOTS_JS
        if check is not None:
            script = _ANNOTS_JS.replace("/*CHECK*/null",
                                        _spec_literal(check), 1)
        rc, out, err = self._run_js(script, pdf, password=password)
        name = os.path.basename(pdf)
        _raise_for_stderr(err, name, password)
        self._raise_for_lock(out, pdf, password)
        if timed_out(err) or rc != 0:
            raise RendererError("%s: %s" % (name, failure_reason(
                rc, err, self.mode == "wsl")))
        lines = _script_lines(out)
        if check is not None:
            return _parse_marks(lines), _checked(lines)
        return _parse_marks(lines)


    # -- printing ----------------------------------------------------------

    def can_print(self):
        return True

    # Through wsl.exe the job folder is the Windows temp folder, and every
    # byte mutool writes there crosses 9p: a 4-page chunk's 104 MB of PNM
    # took 11.3-12.5 s that way against 1.29-1.40 s in WSL's own /tmp
    # (measured on his machine, the dev rig's J7, 2026-10-16). So the PNMs
    # go to a folder of the job's own under /tmp on WSL's side -- named as
    # the job folder is, made by the job and removed by it; the JPEGs the
    # browser loads stay in the job folder.

    def _gone_in_wsl(self, err, sh=False):
        """ToolGone when a write's stderr says the tab's mutool is not
        there, else None. A native one: the launch's FileNotFoundError, as
        run_bytes words it (R-TOOLGONE: a save whose launch fails with kind
        `file` is cause "tool gone", never "other" -- the exe went between
        the pre's stat and the run). A WSL one (the review's F-A2: removed,
        or the default distribution switched to one without it): in place,
        `wsl.exe -e mutool` itself: WSL's execvpe line, which
        wsl_exec_failure reads as ("file", ...). Through W1 (`sh`), the
        script's shell: "<script>: <n>: mutool: not found" (dash, MEASURED)
        or bash's "line <n>: ...: command not found" / "No such file or
        directory"."""
        tool = self.tools["mutool"]
        if self.mode != "wsl":
            if (err or "").startswith("FileNotFoundError"):
                return ToolGone("%s did not start (%s) -- nothing written"
                                % (tool.argv[0], err.strip()[:200]), tool)
            return None
        said = wsl_exec_failure(err or "")
        if said is not None and said[0] == "file" \
                and "No such file" in said[1]:
            line = said[1]
        elif sh and re.search(
                r": (?:line )?\d+: %s: (?:not found|command not found|No "
                r"such file or directory)\s*$" % re.escape(tool.argv[-1]),
                err or "", re.M):
            line = "not found"
        else:
            return None
        return ToolGone("%s is not there in WSL (%s) -- nothing written"
                        % (tool.argv[-1], line), tool)

    def _wsl_prefix(self):
        """`wsl.exe -e` as mutool's own argv has it: the same distro."""
        return list(self.tools["mutool"].argv[:-1])

    def print_scratch(self, runner, name, timeout=30):
        if self.mode != "wsl":
            return None
        tool_path = "/tmp/" + name
        rc, out, _err = runner.run(self._wsl_prefix() + [
            # No quotes in the script: it crosses a Windows command line.
            # $1 is /tmp/pdfpane-print-..., with nothing to quote.
            "sh", "-c", "mkdir -m 700 -- $1 && echo $WSL_DISTRO_NAME && "
            "df -Pk -- $1", "sh", tool_path], timeout=timeout)
        if rc != 0:
            return None                 # no /tmp to be had: the job folder
        lines = _decode(out).splitlines()
        distro = lines[0].strip() if lines else ""
        free = _df_free(lines[-1] if len(lines) > 1 else "")
        if sys.platform != "win32":
            host = tool_path            # a WSL-mode backend off Windows:
        elif distro:                    # the tool's /tmp is ours (probes)
            host = wsl_to_win(tool_path, distro)
        else:
            # A folder nothing here could ever clear: take it away again.
            runner.run(self._wsl_prefix() + ["rmdir", "--", tool_path],
                       timeout=timeout)
            return None
        return (tool_path, host, free)

    def print_copy(self, runner, source, scratch, timeout=120):
        # `cp` inside WSL, through the job's runner (a Cancel kills it):
        # the chain -- the marks' write, the print rules, the drawing --
        # then runs on WSL's side at local speed (s2: prepare_print's save
        # 96.43 s on /mnt/c, 0.28 s WSL-local, at 50 MB). Never copied
        # back: what the browser loads is the drawing's JPEGs.
        if scratch is None or self.mode != "wsl":
            return None
        tool = scratch[0] + "/" + os.path.basename(source)
        rc, _out, err = runner.run(self._wsl_prefix() + [
            "cp", "--", self.path(source), tool], timeout=timeout)
        if rc != 0:
            print("PdfPane: could not copy %s to WSL's side for the print "
                  "(%s) -- printing from the job folder"
                  % (os.path.basename(source), (err or "").strip()[:200]))
            # Its partial copy would hold the room the pages need (R3-6).
            runner.run(self._wsl_prefix() + ["rm", "-f", "--", tool],
                       timeout=30)
            return None
        if sys.platform != "win32":
            return tool                 # off Windows the tool's /tmp is ours
        # Ours, in the distribution print_scratch's echo named: the chain
        # hands the tool `tool` with no document check (F15 rig F1).
        return ScratchCopy(scratch[1].rstrip("\\/") + "\\"
                           + os.path.basename(source), tool)

    def saveas_scratch(self, source, timeout=120):
        # WS-4 step 1, one wsl.exe call: the sweep of this route's folders
        # older than SAVEAS_SWEEP_MIN (every step of a live Save As has a
        # bounded timeout, so none is that old), the folder made 700, and
        # the byte copy copied in by `cp` inside WSL. No quotes in the
        # script: it crosses a Windows command line. $1 is the folder, $2
        # the byte copy's WSL path -- with spaces in it (his user folder's
        # name has one). No field splitting from the first word on (IFS
        # empty): a /tmp entry named "pdfpane-saveas-x *" stays ONE word in
        # the sweep -- split, its "*" globbed in the sh's working directory
        # (wsl.exe's, the plugin host's) and rm -rf took that folder's old
        # directories (the review's R1). No globbing after the sweep's own
        # (set -f), so $1 and $2 expand as one word each. A failed cp takes
        # the folder with it.
        if self.mode != "wsl":
            return Backend.saveas_scratch(self, source, timeout)
        folder = "/tmp/" + SAVEAS_SCRATCH_PREFIX + os.urandom(6).hex()
        script = ("IFS=; "
                  "for d in /tmp/%s*; do find $d -maxdepth 0 -type d "
                  "-mmin +%d -exec rm -rf -- {} + 2>/dev/null; done; "
                  "set -f; "
                  "mkdir -m 700 -- $1 || exit 3; "
                  "cp -- $2 $1/%s || { rm -rf -- $1; exit 4; }; "
                  "echo $WSL_DISTRO_NAME"
                  % (SAVEAS_SCRATCH_PREFIX, SAVEAS_SWEEP_MIN,
                     SAVEAS_SCRATCH_COPY))
        rc, out, err = run_bytes(self._wsl_prefix() + [
            "sh", "-c", script, "sh", folder, self.path(source)],
            timeout=timeout)
        said = (err or "").strip()[:200]
        if rc != 0:
            if rc not in (3, 4):
                # Timed out, or wsl.exe failed: whatever was made goes.
                self.saveas_clear(folder, timeout=30)
            raise ScratchUnavailable(
                "WSL's temp folder could not take the copy (%s)"
                % (said or "rc=%s" % rc))
        lines = _decode(out).splitlines()
        distro = lines[-1].strip() if lines else ""
        tool = folder + "/" + SAVEAS_SCRATCH_COPY
        if sys.platform != "win32":
            return ScratchCopy(tool, tool)  # off Windows /tmp is ours
        if not distro:
            self.saveas_clear(folder, timeout=30)
            raise ScratchUnavailable("WSL did not name its distribution")
        return ScratchCopy(wsl_to_win(tool, distro), tool)

    def saveas_digest(self, path, timeout=120):
        # WS-4 step 3, one wsl.exe call: the result's size and sha256, read
        # inside WSL, for the host's read-back to match (F4).
        rc, out, err = run_bytes(self._wsl_prefix() + [
            "sh", "-c", "stat -c %s -- $1 && sha256sum -- $1", "sh",
            self.path(path)], timeout=timeout)
        words = _decode(out).split()
        try:
            if rc != 0:
                raise ValueError(rc)
            return int(words[0]), words[1].lower()
        except (IndexError, ValueError):
            raise RendererError(
                "could not read the size and hash of the copy in WSL's temp "
                "folder (%s)" % ((err or "").strip()[:200] or "rc=%s" % rc))

    def saveas_clear(self, copy, timeout=30):
        """WS-4 step 5: the scratch of `copy` (a ScratchCopy, or the folder
        itself) removed -- its two files by name, then the folder, which
        rmdir leaves when anything else is in it. True when it went."""
        tool = getattr(copy, "tool_path", copy)
        folder = tool if posixpath.basename(tool).startswith(
            SAVEAS_SCRATCH_PREFIX) else posixpath.dirname(tool)
        rc, _out, err = run_bytes(self._wsl_prefix() + [
            "sh", "-c", "rm -f -- $1/%s $1/%s; rmdir -- $1"
            % (SAVEAS_SCRATCH_COPY, SAVEAS_SCRATCH_WHOLE), "sh", folder],
            timeout=timeout)
        if rc != 0:
            print("PdfPane: could not remove the Save As's folder %s in WSL "
                  "(%s)" % (folder, (err or "").strip()[:200] or "rc=%s" % rc))
        return rc == 0

    def scratch_free(self, runner, scratch, timeout=30):
        if scratch is None:
            return None
        rc, out, _err = runner.run(self._wsl_prefix() + [
            "df", "-Pk", "--", scratch[0]], timeout=timeout)
        lines = _decode(out).splitlines()
        return _df_free(lines[-1]) if rc == 0 and lines else None

    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        """Bake the print rules into `pdf`, a COPY, in place. Returns its
        path, or None when the document does not allow printing (it is then
        left as it was). With `full`, a copy mutool will not add to, as it
        had to repair it, is written whole to `full` instead, and `full` is
        returned (_SAVE_COPY_JS; C-L8)."""
        rc, out, err = self._run_js(_PRINT_RULES_JS, pdf,
                                    args=(self.path(full),) if full else (),
                                    password=password, timeout=timeout,
                                    runner=runner)
        _raise_for_stderr(err, os.path.basename(pdf), password)
        self._raise_for_lock(out, pdf, password)
        if _write_error(err):
            raise PrintFailed(PRINT_WRITE,
                              failure_reason(rc, err, self.mode == "wsl"))
        if re.search(r"^PRINT 0$", out, re.M):
            return None
        if not (re.search(r"^PRINT 1$", out, re.M)
                and re.search(r"^BAKED ", out, re.M)):
            raise RendererError(
                failure_reason(rc, err, self.mode == "wsl",
                               self.refusal_statuses)
                or "the print rules could not be applied")
        return full if full and re.search(r"^FULL$", out, re.M) else pdf

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        """Draw `pages` of `pdf` into `out_dir` as page-NNNN.jpg.

        Two steps, as measured fastest: `mutool draw -l 1.5 -c rgb` to one
        PNM per page (thinner lines drawn 1.5 px wide, so every hairline
        prints; without -c rgb the PNM is grey), then one `mutool run` that
        writes each as a JPEG, through .part, renamed once its end marker is
        there. A batch that aborts on a page is retried page by page.

        Returns {page: reason} for the pages the tool would not draw. A
        write failure, or a JPEG that comes back cut short, raises
        PrintFailed: that is the disk, and every page after it would meet
        it too. With `scratch` (print_scratch) the PNMs are written and read
        on WSL's side, and only the JPEGs reach `out_dir`.
        """
        wsl = self.mode == "wsl"

        # Where the PNMs go: the job folder, or the job's own folder on
        # WSL's side (print_scratch), named for the tool and for us.
        if scratch is not None:
            pnm_tool, pnm_host = scratch[0], scratch[1]
        else:
            pnm_tool, pnm_host = self.path(out_dir), out_dir

        def pnm(n):
            return os.path.join(pnm_host, "page-%04d.pnm" % n)

        def draw(spec):
            argv = self.argv("mutool", "draw", "-q", "-l", "1.5", "-c", "rgb",
                             "-r", dpi_arg(dpi))
            if password:
                argv += ["-p", password]
            argv += ["-o", pnm_tool + "/page-%04d.pnm", self.path(pdf), spec]
            return _print_run(runner, argv, timeout, wsl)

        reasons = {}
        try:
            rc, err = draw(page_spec(pages))
            if timed_out(err):
                # Page by page would time out once per page.
                return dict((n, run_ending(rc, err, wsl)) for n in pages)
            reasons = _redraw_missing(
                pages, lambda n: _pnm_complete(pnm(n)),
                lambda n: _unlink(pnm(n)), lambda n: draw(str(n)), wsl,
                self.refusal_statuses, "mutool drew nothing")
            drawn = [n for n in pages if n not in reasons]
            if not drawn:
                return reasons
            rc, out, err = self._run_js(
                _TO_JPEG_JS, None, args=[pnm_tool, self.path(out_dir),
                                         PRINT_JPEG_QUALITY] + drawn,
                timeout=timeout, runner=runner)
            if _write_error(err):
                raise PrintFailed(PRINT_WRITE, failure_reason(rc, err, wsl))
            for n, why in _script_errors(out).items():
                if _write_error(why):
                    raise PrintFailed(PRINT_WRITE, "page %d: %s" % (n, why))
                if n in drawn:
                    reasons[n] = why
            for n in drawn:
                if n in reasons:
                    continue
                part = os.path.join(out_dir, "page-%04d.part" % n)
                if not jpeg_complete(part):
                    raise PrintFailed(
                        PRINT_CUT, "page %d came back cut short -- is the "
                        "disk full?" % n)
                os.replace(part, os.path.join(out_dir, "page-%04d.jpg" % n))
            return reasons
        finally:
            for n in pages:
                _unlink(pnm(n))
                if n in reasons:
                    _unlink(os.path.join(out_dir, "page-%04d.part" % n))


class CopiedPicture:
    """What copy_picture painted (design v4 4.4): `png`, the picture with its
    alpha, top-down; `pam`, painted onto white, bottom-up, for CF_DIB --
    both in `folder`, a copy folder of their own -- `size`, the grid it
    painted, (w, h), as the run said it; `scaled`, the picture's own size
    when the 40 Mpx bound scaled it down, else None. release() removes the
    folder once the clipboard has them."""

    __slots__ = ("folder", "png", "pam", "size", "scaled")

    def __init__(self, folder, png, pam, size, scaled=None):
        self.folder, self.png, self.pam = folder, png, pam
        self.size, self.scaled = size, scaled

    def release(self):
        _rmtree(self.folder)

    def __repr__(self):
        return "CopiedPicture(%d x %d%s)" % (self.size + (
            ", from %d x %d" % self.scaled if self.scaled else "",))


class PopplerBackend(Backend):

    name = "poppler"
    doc_tool = "pdftoppm"
    # pdftoppm(1), EXIT CODES: 1 opening the PDF, 2 opening an output file,
    # 3 PDF permissions, 99 any other error -- every one the tool's own
    # verdict, explained by its line (see MuPdfBackend.refusal_statuses).
    refusal_statuses = (1, 2, 3, 99)
    # poppler-utils ships no outline dumper, so the sidebar is MuPDF-only
    # and the viewer must ask rather than assume.
    supports_outline = False
    supports_invert = False
    speed_factor = 5.4
    print_ext = "png"
    print_threshold = 15

    def __init__(self, tools):
        Backend.__init__(self, tools)
        # h/w per page, per document, so render() can apply the pixel bound.
        # It needs the aspect because pdftoppm has no fit-within flag pair
        # (see bounded_width) and mutool's -h trick is not available here.
        # geometry() computes it anyway and the viewer always calls geometry()
        # before rendering, so the real flow pays nothing; the fallback probe
        # is one pdfinfo, measured at 11 ms against the 2507 ms a 21-page
        # batch costs on this backend. Keyed by size and mtime because the
        # document this package exists for is one that gets rewritten.
        self._aspects = {}

    def _pw(self, password):
        """The password flags for one password, whichever kind it is.

        Poppler keeps the user and the owner password apart where mutool does
        not: measured on an aes-128 fixture, `pdfinfo -upw owner` is refused
        and `-opw owner` works, while mutool's single -p takes either.
        Passing the one password we have as both flags accepts either kind
        and was measured not to break the other -- `-upw secret -opw secret`
        and `-upw owner -opw owner` both open the fixture.
        """
        return ["-upw", password, "-opw", password] if password else []

    def _aspect_key(self, pdf):
        try:
            st = os.stat(pdf)
        except OSError:
            return None
        return (os.path.abspath(pdf), st.st_size, st.st_mtime)

    def _remember_aspects(self, key, boxes):
        if key is None:
            return
        if len(self._aspects) >= 8:         # more tabs than anyone renders at
            self._aspects.clear()           # once; a plain flush is enough
        self._aspects[key] = dict(
            (i + 1, (b.h_pt / b.w_pt) if b.w_pt > 0 else 0.0)
            for i, b in enumerate(boxes))

    def _aspects_for(self, pdf, password=None):
        key = self._aspect_key(pdf)
        if key is None:
            return {}
        if key not in self._aspects:
            try:
                self.geometry(pdf, password)        # fills the cache itself
            except PasswordRequired:
                # Not cached: the render is about to raise this too, and the
                # answer changes the moment the viewer has the password.
                return {}
            except DamagedDocument as e:
                self._remember_aspects(key, e.boxes or [])
            except RendererError:
                self._remember_aspects(key, [])
        return self._aspects.get(key, {})

    def _by_width(self, pdf, wanted, width, max_pixels, password):
        """[(width, pages)] -- the width the bound allows each page.

        Almost always one group at the requested width: the bound binds only
        on a page whose aspect exceeds max_pixels / width^2, which at the
        default 4000 px width cap means taller than 2.5:1. Grouping rather
        than shrinking the whole batch keeps one tall page from blurring the
        ordinary pages beside it.
        """
        width = int(width)
        if not max_pixels:
            return [(width, wanted)]
        aspects = self._aspects_for(pdf, password)
        groups = {}
        for n in wanted:
            a = aspects.get(n) or 0.0
            w = bounded_width(width, 1.0, a, max_pixels) if a > 0 else width
            groups.setdefault(w, []).append(n)
        return sorted(groups.items(), reverse=True)

    def geometry(self, pdf, password=None, progress=None):
        # `progress` is accepted and never called: pdfinfo prints its boxes
        # only at its end, so there is nothing to count while it runs.
        rc, out, err = run(self.argv("pdfinfo", *(
            ["-box", "-f", 1, "-l", 1000000] + self._pw(password) +
            [self.path(pdf)])))
        name = os.path.basename(pdf)
        _raise_for_stderr(err, name, password)
        if rc != 0 or _POPPLER_BROKEN_RE.search(err):
            raise DamagedDocument(err.strip().splitlines()[0] if err.strip()
                                  else "pdfinfo failed on %s" % name)

        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        count = int(m.group(1)) if m else 0

        sizes, rots, media, crop = {}, {}, {}, {}
        for line in out.splitlines():
            m = re.match(r"^Page\s+(\d+)\s+size:\s+([\d.]+)\s+x\s+([\d.]+)", line)
            if m:
                sizes[int(m.group(1))] = (float(m.group(2)), float(m.group(3)))
                continue
            m = re.match(r"^Page\s+(\d+)\s+rot:\s+(-?\d+)", line)
            if m:
                # snap=False: poppler renders a /Rotate that is not a
                # multiple of 90 upright. Measured, /Rotate 45 on a 612x792
                # page came back 300x389 from pdftoppm -- the unrotated
                # aspect -- while mutool gave 300x232.
                rots[int(m.group(1))] = normalise_rotate(int(m.group(2)),
                                                         snap=False)
                continue
            m = re.match(r"^Page\s+(\d+)\s+(MediaBox|CropBox):\s+"
                         r"(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", line)
            if m:
                box = tuple(float(m.group(i)) for i in (3, 4, 5, 6))
                (media if m.group(2) == "MediaBox" else crop)[int(m.group(1))] = box

        if not count or sorted(sizes) != list(range(1, count + 1)):
            raise DamagedDocument(
                "%s reports %d pages but %d parsed" % (name, count, len(sizes)))

        boxes = []
        for n in range(1, count + 1):
            mb = media.get(n)
            cb = crop.get(n) or mb
            rot = rots.get(n, 0)
            if mb and cb:
                # Prefer the box lines over the size line: the latter is
                # rounded to whole points, and a 595.28 pt A4 page reported
                # as 595 drifts visibly once a few hundred page offsets have
                # accumulated.
                box = _page_box(mb, cb, rot=rot)
            else:
                w, h = sizes[n]
                box = PageBox(w, h, rot=rot)
            if rot in (90, 270):
                box.w_pt, box.h_pt = box.h_pt, box.w_pt
            boxes.append(box)
        self._remember_aspects(self._aspect_key(pdf), boxes)
        return boxes

    # -cropbox so both backends rasterise the same box; -scale-to-y -1 to keep
    # the aspect ratio; -scale-dimension-before-rotation because without it a
    # /Rotate 90 page asked for 800 px wide comes back 1036x800 instead of
    # 800x619 (measured on page 112 of the 338-page fixture).
    _DRAW_FLAGS = ["-png", "-cropbox", "-scale-dimension-before-rotation",
                   "-scale-to-y", "-1"]

    def _draw_argv(self, pdf, first, last, width, password, height=None):
        flags = self._DRAW_FLAGS
        if height is not None:
            # Exactly width x height (077 rows): both given, pdftoppm scales
            # each axis to its own (measured exact, /Rotate 90 and 270 too:
            # with -scale-dimension-before-rotation they are the OUTPUT's).
            flags = [f for f in flags if f not in ("-scale-to-y", "-1")] + [
                "-scale-to-y", str(int(height))]
        return (self.argv("pdftoppm") + flags + self._pw(password) +
                ["-scale-to-x", str(int(width)), "-f", str(first),
                 "-l", str(last), self.path(pdf)])

    def render(self, pdf, pages, width, invert=False, page_count=None,
               password=None, max_pixels=MAX_RASTER_PIXELS, dims=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        if invert:
            raise RendererError("poppler cannot invert; use the MuPDF backend")
        found = Rendered()
        if dims:
            # The sized pages by size (raster_dims bounded them); the rest
            # as before 077.
            groups, rest = [], []
            for size, group in dims_groups(wanted, dims):
                if size is None:
                    rest = group
                else:
                    groups.append((size, group))
            for (w, h), group in groups:
                self._render_runs(found, pdf, group, w, password, h)
            wanted = rest
        for w, group in self._by_width(pdf, wanted, width, max_pixels,
                                       password) if wanted else ():
            self._render_runs(found, pdf, group, w, password, None)
        return found

    def _render_runs(self, found, pdf, group, w, password, height):
        """Each contiguous run of `group` at width `w` (and `height`, when
        sized) into `found`."""
        for a, b in contiguous_runs(group):
            rc, out, err = run_bytes(self._draw_argv(pdf, a, b, w,
                                                     password, height))
            _raise_for_stderr(err, os.path.basename(pdf), password)
            pngs = split_pngs(out)
            run_pages = list(range(a, b + 1))
            if len(pngs) == len(run_pages):
                found.update(zip(run_pages, pngs))
            elif timed_out(err):
                raise RendererError(err)    # see MuPdfBackend.render
            else:
                singly = self._render_singly(pdf, run_pages, w, password,
                                             height)
                found.update(singly)
                found.reasons.update(singly.reasons)

    def _render_singly(self, pdf, pages, width, password, height=None):
        found = Rendered()
        for n in pages:
            rc, out, err = run_bytes(self._draw_argv(pdf, n, n, width,
                                                     password, height))
            pngs = split_pngs(out)
            if len(pngs) == 1:
                found[n] = pngs[0]
            else:
                reason = failure_reason(            # see MuPdfBackend's
                    rc, err, self.mode == "wsl", self.refusal_statuses)
                if reason:
                    found.reasons[n] = reason
        return found

    def text(self, pdf, pages, page_count=None, password=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        found = {}
        for a, b in contiguous_runs(wanted):
            rc, out, err = run(self.argv("pdftotext", *(
                ["-f", a, "-l", b] + self._pw(password) +
                [self.path(pdf), "-"])))
            _raise_for_stderr(err, os.path.basename(pdf), password)
            run_pages = list(range(a, b + 1))
            found.update(zip(run_pages, _split_text_pages(out, len(run_pages))))
        return found


    # -- printing ----------------------------------------------------------

    def can_print(self):
        """Printing needs pdftocairo, which viewing never does: it is
        what applies the print rules here (see print_chunk)."""
        return "pdftocairo" in self.tools

    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        """`pdf` when the document allows printing (pdfinfo says), else
        None. Nothing to bake, so nothing is written and `full` is never
        used: pdftocairo applies the print rules chunk by chunk."""
        rc, out, err = runner.run(self.argv("pdfinfo", *(
            self._pw(password) + [self.path(pdf)])), timeout=timeout)
        out = _decode(out)
        _raise_for_stderr(err, os.path.basename(pdf), password)
        if rc != 0:
            raise RendererError(
                failure_reason(rc, err, self.mode == "wsl",
                               self.refusal_statuses)
                or "pdfinfo failed on the copy")
        if re.search(r"^Encrypted:.*\bprint:no\b", out, re.M):
            return None
        return pdf

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        """Draw `pages` -- ONE run of consecutive pages -- as page-NNNN.png.

        `pdftocairo -pdf -origpagesizes` first, which applies the print
        rules (annotation flags; link borders 210+210 px to 0, measured),
        into chunk-k.pdf, decrypted, deleted as soon as it is drawn. Then
        `pdftoppm -png -cropbox` on that. It names its output by the
        CHUNK's page number, so output i is document page a + i - 1. PNG,
        because `pdftoppm -jpeg` is 4:2:0 and smears coloured text.

        Returns {page: reason}, and raises PrintFailed, as MuPDF's does.
        """
        wsl = self.mode == "wsl"
        first, last = pages[0], pages[-1]
        if pages != list(range(first, last + 1)):
            raise ValueError("a Poppler print chunk is one run of pages: %r"
                             % (pages,))
        chunk = os.path.join(out_dir, "chunk-%d.pdf" % key)
        stem = os.path.join(out_dir, "chunk-%d" % key)
        name = re.compile(r"^chunk-%d-(\d+)\.png$" % key)

        def call(argv):
            return _print_run(runner, argv, timeout, wsl)

        def outputs():
            found = {}
            for entry in os.listdir(out_dir):
                m = name.match(entry)
                if m:
                    found[first + int(m.group(1)) - 1] = os.path.join(
                        out_dir, entry)
            return found

        reasons = {}
        try:
            rc, err = call(self.argv("pdftocairo", *(
                ["-pdf", "-origpagesizes"] + self._pw(password) +
                ["-f", first, "-l", last, self.path(pdf),
                 self.path(chunk)])))
            if rc != 0 or not os.path.isfile(chunk):
                why = (failure_reason(rc, err, wsl, self.refusal_statuses)
                       or "pdftocairo wrote nothing")
                return dict((n, why) for n in pages)
            rc, err = call(self.argv("pdftoppm", "-png", "-cropbox", "-r",
                                     dpi_arg(dpi), self.path(chunk),
                                     self.path(stem)))
            if timed_out(err):
                return dict((n, run_ending(rc, err, wsl)) for n in pages)

            def complete(n):
                path = outputs().get(n)
                return path is not None and png_complete(path)

            def discard(n):
                path = outputs().get(n)
                if path is not None:
                    _unlink(path)

            def draw_one(n):
                i = n - first + 1
                return call(self.argv("pdftoppm", "-png", "-cropbox", "-r",
                                      dpi_arg(dpi), "-f", i, "-l", i,
                                      self.path(chunk), self.path(stem)))

            reasons = _redraw_missing(pages, complete, discard, draw_one, wsl,
                                      self.refusal_statuses,
                                      "pdftoppm drew nothing")
            made = outputs()
            _unlink(chunk)
            for n in pages:
                if n in reasons:
                    continue
                part = os.path.join(out_dir, "page-%04d.part" % n)
                os.replace(made[n], part)
                if not png_complete(part):
                    raise PrintFailed(
                        PRINT_CUT, "page %d came back cut short -- is the "
                        "disk full?" % n)
                os.replace(part, os.path.join(out_dir, "page-%04d.png" % n))
            return reasons
        finally:
            # The decrypted chunk goes at once, whatever happened.
            _unlink(chunk)
            try:
                for path in outputs().values():
                    _unlink(path)
            except OSError:
                pass


# --------------------------------------------------------------- detection

_MUPDF_TOOLS = ["mutool"]
_POPPLER_TOOLS = ["pdftoppm", "pdfinfo", "pdftotext"]
# Found as the Poppler tools are, but NOT among them: _gather gives up on
# a backend when any listed tool is missing, and viewing never needs this.
# Only printing does (PopplerBackend.can_print).
_POPPLER_PRINT_TOOLS = ["pdftocairo"]

#: The no-renderer text of a lookup with no verdicts (detect_backend
#: alone): his "Generic + README" -- no install command in any text.
GENERIC_INSTALL = ("PdfPane needs mutool or Poppler: install mutool (see "
                   "PdfPane's README), then restart Sublime.")
#: How a declined PDF comes back once a tool is there (xplat-fix part 1
#: §E): said only where there is a declined PDF -- report_no_backend's
#: console with a path, and the no-renderer panel's first row.
REOPEN_DECLINED = "Then open the PDF with PdfPane: Open PDF."


def tool_trouble(entries):
    """The short form of discovery's trouble entries (R3-2), for a bar, a
    panel row, a verdict or a clause: each entry's phrase once, in order,
    joined by "; "; '' when none has one. The kinds: "unusable" (a mutool
    that failed its JavaScript check); a set path's "refused", "failed",
    "unstartable", "broken" and "wsl_said"; a search's (no setting)
    "failed" -- a WSL search that did not answer -- "own_failed", this
    system's own search that did not answer ("the Windows mutool did not
    answer", xplat-fix part 2), "unstartable", this system's own search
    whose first permanent failure was a launch error (D0: "mutool could
    not be started", the same writer as the verdict's short form), and
    "broken", one whose tool started and could not work ("mutool could not
    be used"). A `wsl_said` or `file` search has none: the install help
    after it is true (decision 1)."""
    phrases = []
    for name, setting, _written, _line, kind in entries:
        if kind == "unusable":
            phrase = "%s %s" % (setting or name, JS_CHECK)
        elif setting is None and kind == "unstartable":
            phrase = unstartable_short(native_place(), name)
        elif setting is None and kind == "broken":
            phrase = NOT_USED_SHORT % _tool_of(native_place(), name)
        elif setting is None and kind == "own_failed":
            phrase = DID_NOT_ANSWER % _tool_of(native_place(), name)
        elif setting is None:
            phrase = DID_NOT_ANSWER % name if kind == "failed" else None
        elif kind in ("refused", "broken"):
            phrase = DOES_NOT_WORK % setting
        elif kind == "failed":
            phrase = DID_NOT_ANSWER % setting
        elif kind == "unstartable":
            phrase = NOT_STARTED_SHORT % setting
        elif kind == "wsl_said":
            phrase = WSL_NOT_ASKED % setting
        else:
            phrase = None
        if phrase and phrase not in phrases:
            phrases.append(phrase)
    return "; ".join(phrases)


def trouble_lines(entries):
    """The entries' own lines, as the console printed them, without the
    leading "PdfPane: ", one per line (R3-2)."""
    return "\n".join(_without_prefix(entry[ENTRY_LINE]) for entry in entries)


def _without_prefix(line):
    return _strip_prefix(line, "PdfPane: ")


def look_again_said(entries):
    """Does LOOK_AGAIN go with these entries (R3-2)? Only when one names a
    setting or a probe that a new look can change: never for WSL's own
    diagnostic or a file WSL could not run alone."""
    return any(entry[ENTRY_KIND] in ("refused", "failed", "own_failed",
                                     "unstartable", "broken", "unusable")
               for entry in entries)


def _search_entry(name, reasons, distro=None, native=False):
    """The trouble entry of a search (no override) that found nothing, from
    its probes' reasons (R3-1), or None: entry_kind's, as a search's.
    Through wsl.exe "failed" when a probe failed (a launch error too, it
    is wsl.exe's own). This system's own search (`native`; xplat-fix part
    2, F.3 item 6): "own_failed" when a probe did not answer -- its line
    today's, byte for byte -- else by the first permanent failure,
    "unstartable" for a launch error (D0: a file there that could not be
    started; a restart cannot help), "broken" for a tool that started and
    could not work (a kill, exit 126/127 off Windows, a Windows exit
    status). "wsl_said" when WSL
    could not be asked, "file" when WSL ran and the file is not there.
    `distro`: the WSL distribution whose PATH was searched (R-CAND)."""
    otherwise = "file" if any(reason_kind(r) == "file" for r in reasons) \
        else None
    kind = entry_kind(reasons, otherwise, native=native, search=True)
    if kind is None:
        return None
    if kind in ("unstartable", "broken"):
        first = next(r for r in reasons if is_failure(r) and _permanent(r))
        line = "PdfPane: could not %s %s (%s)." % (
            "start" if kind == "unstartable" else "use",
            _cannot_start(native_place(), name), _permanent_words(first))
    elif kind in ("failed", "own_failed"):
        said = []
        for reason in reasons:
            if not is_failure(reason):
                continue
            after = getattr(reason, "after", None)
            text = STOPPED_AFTER % after if after is not None else str(reason)
            if text not in said:
                said.append(text)
        line = ("PdfPane: %s when PdfPane looked for it (%s); it may be "
                "installed." % (DID_NOT_ANSWER % name, "; ".join(said)))
    else:
        # "No mutool on PATH answered": true whether none is there or one
        # ran and did not answer as the tool (review F3) -- on win32, where
        # these come from, the native search is the bare name on PATH.
        if kind == "wsl_said":
            said = next(r for r in reasons if reason_kind(r) == "wsl_said")
            why = "%s: %s" % (WSL_NOT_ASKED % "it", wsl_text(said))
        else:
            why = next(r for r in reasons if reason_kind(r) == "file")
        line = "PdfPane: no %s on %sPATH answered, and %s." % (
            name, "%s's " % distro if distro else "", why)
    return (name, None, None, str(line), kind)


def _gather(names, overrides, trouble=None, distro=None, report=None,
            missing=None):
    """Find every tool in `names` on one side (find_tool's `distro`), or
    None if any is missing. With `trouble`, a list, the first tool not
    found appends its entry: an override's own (_override_tool), or a
    search's (_search_entry) -- only for a tool with no override (F13).
    With `report`, a list, every probe's reasons (find_tool's). With
    `missing`, a list, the first tool not found appends (name, its own
    reasons): what its verdict is decided over and named by (D0.2), so a
    found tool's earlier failed candidate never decides it."""
    found = {}
    for name in names:
        override = (overrides or {}).get(name)
        reasons = []
        spec = find_tool(name, override_path=override, report=reasons,
                         trouble=trouble, distro=distro)
        if report is not None:
            report.extend(reasons)
        if spec is None:
            if missing is not None:
                missing.append((name, reasons))
            if trouble is not None and not override:
                entry = _search_entry(name, reasons, distro,
                                      native=distro is None)
                if entry is not None:
                    trouble.append(entry)
            return None
        found[name] = spec
    # A backend that is half native and half WSL would translate paths for
    # one tool and not the other; refuse rather than debug that later.
    if len(set(s.mode for s in found.values())) != 1:
        return None
    return found


def _add_optional(backend, names, overrides, distro=None):
    """Add the optional tools that are there, on the backend's own side."""
    for name in names:
        # Quiet: an optional tool missing beside pdftoppm_path is said by
        # printing when it is used, as a missing native one always was.
        spec = find_tool(name, override_path=(overrides or {}).get(name),
                         quiet=True, distro=distro)
        if spec is not None and spec.mode == backend.mode:
            backend.tools[name] = spec


# ------------------------------------------------- the tool map's resolution
#
# Design rev 10.1 (and the revs it keeps): each PDF's tools are its
# location's (R-LOC: WSL distribution X for \\wsl.localhost\X\..., else
# this system's own side). One lookup resolves a location: its own side
# first (R-CAND), then -- on Windows only -- the other side (R-CROSS, one
# hop): for X's PDFs the native candidates, for Windows PDFs WSL's default
# distribution D's own side; in R-AUTO's order (own mutool, the other
# side's mutool, own Poppler, the other side's Poppler). Each place's
# answer is a verdict (R-VERDICT). Off Windows there is no other side,
# and this is detect_backend as it always was.

#: R-VERDICT's verdicts, as a place's lookup gives them. UNSTARTABLE
#: (xplat-fix part 1, D0; part 2, F.2): a native search whose missing
#: tool's failures are all permanent -- stage "start", a file the spawn
#: reaches that could not be started (EACCES, ENOEXEC, "Access is
#: denied", and FileNotFoundError when the walk or a candidate folder's
#: isfile sees the file: a missing #! interpreter or ELF loader); or
#: stage "run", a tool that started and could not work (a kill, exit
#: 126/127 off Windows, a Windows exit status -- an NTSTATUS error,
#: F.10 -- a version printed and then a kill or a status). Not FAILED: a
#: restart cannot help, so no "ask again"; its words are the launch text
#: ("could not start") or the run's ("could not use"). FAILED: a place
#: that could not be asked -- at the native place a probe that did not
#: answer or a JavaScript check that did not complete, its words naming
#: the tool; at a WSL place "<place> could not be asked: <words>".
FOUND, ABSENT, UNAVAILABLE, ENTRY_WRONG, UNUSABLE, FAILED, NOT_LOOKED, \
    UNSTARTABLE = (
        "found", "absent", "WSL unavailable", "entry wrong", "unusable",
        "failed", "not looked", "unstartable")
#: The place name of Windows' own side, and of the default distribution
#: before it has named itself.
WINDOWS, DEFAULT_DISTRO = "Windows", "WSL's default distribution"


def native_place():
    """This system's own side as a text names it: "Windows", "macOS",
    "Linux". Read at call time. Texts compare a place with this, never with
    WINDOWS: a WSL distribution may be called "Linux"."""
    if sys.platform == "win32":
        return WINDOWS
    return "macOS" if sys.platform == "darwin" else "Linux"


def _backends(preference):
    """R-AUTO's backends for `preference`, in order: (kind, tools, class)."""
    both = [("mupdf", _MUPDF_TOOLS, MuPdfBackend),
            ("poppler", _POPPLER_TOOLS, PopplerBackend)]
    return {"mupdf": both[:1], "poppler": both[1:]}.get(preference, both)


def _entry_verdict(entry, reasons, own_wsl):
    """The verdict of a set path not used, from its trouble entry's kind
    and its probe's reasons (R-VERDICT): refused, unstartable or broken
    (it started and could not work; xplat-fix part 2) -- the entry is
    wrong; failed -- failed; WSL's own words: at a WSL place's own
    step always failed (every wsl.exe diagnostic there is, W6), else the
    entry is wrong when WSL says the distribution the value names is not
    there (cand F5), and failed for any other diagnostic."""
    kind = entry[ENTRY_KIND]
    if kind in ("refused", "unstartable", "broken"):
        return ENTRY_WRONG
    if kind == "wsl_said" and not own_wsl:
        said = [r for r in reasons if reason_kind(r) == "wsl_said"]
        if said and "WSL_E_DISTRO_NOT_FOUND" in (
                getattr(said[0], "detail", "") or str(said[0])):
            return ENTRY_WRONG
    return FAILED


def _attempt(cls, names, overrides, trouble, distro=None):
    """One backend's lookup on one side (find_tool's `distro`): (backend
    or None, verdict, words, about, value, stage) -- `about` the setting a
    wrong or failed entry is (its label), or the path of a searched tool
    that failed its JavaScript check, or -- for a search -- the missing
    tool when it is not `names[0]` (a Poppler sibling), else '' (R-TEXT
    words them); `value` the entry's value as written, or that path, or an
    UNSTARTABLE search's key words (the launch text, or "ended by SIGKILL
    before it answered"), else '' (the note keys a verdict by them, never
    by its words); `stage` the native failure's stage the texts pick by
    ("start", "run", "js"), else '' (xplat-fix part 2, F.3 item 8). Its
    trouble entries go to `trouble`, as detect_backend's always did.

    The native place's verdict (`distro` None, no set entry; F.2) is
    decided over the missing tool's own reasons: FAILED when one is
    retryable (a timeout), its words _failure_words'; UNSTARTABLE when
    every one is permanent (_permanent), its words the first's; FAILED
    with reason_words for any other failure (a native wsl_said); else
    ABSENT. A WSL place's is decided as it always was."""
    report, entries, missing = [], [], []
    tools = _gather(names, overrides, entries, distro, report, missing)
    trouble.extend(entries)
    if tools:
        backend = cls(tools)
        if backend.usable():
            if cls is PopplerBackend:
                _add_optional(backend, _POPPLER_PRINT_TOOLS, overrides,
                              distro)
            return backend, FOUND, "", "", "", ""
        override = (overrides or {}).get(names[0])
        label = setting_label(override, names[0]) if override else None
        written = str(getattr(override, "written", override)) \
            if override else None
        line = str(getattr(backend, "unusable_line", ""))
        trouble.append((names[0], label, written, line, "unusable"))
        if not getattr(backend, "js_ran", True):
            if distro is None and not override:
                # The native search's check that did not complete (W-8):
                # its detail, the tool named by the text (_tool_of), never
                # a path.
                return None, FAILED, _js_detail(line), "", "", "js"
            return None, FAILED, _without_prefix(line), label or "", \
                written or "", ""
        if override:
            return None, ENTRY_WRONG, _without_prefix(line), label, \
                written, ""
        path = _tool_path(tools[names[0]])
        return None, UNUSABLE, _without_prefix(line), path, path, ""
    own_wsl = distro is not None
    for entry in entries:
        if entry[ENTRY_SETTING] is not None:
            return None, _entry_verdict(entry, report, own_wsl), \
                _without_prefix(entry[ENTRY_LINE]), entry[ENTRY_SETTING], \
                str(entry[ENTRY_WRITTEN] or ""), ""
    tool, own = missing[0] if missing else (names[0], [])
    about = tool if tool != names[0] else ""
    if distro is None:
        failures = [r for r in own if is_failure(r)]
        retry = next((r for r in failures if reason_kind(r) == "failed"
                      and not _permanent(r)), None)
        if retry is not None:
            # `about` names a Poppler sibling that did not answer, as an
            # absent one's does (X-POPPLER-NAME): the short form's tool.
            return None, FAILED, _failure_words(retry, tool), about, "", \
                getattr(retry, "stage", None) or ""
        if failures and all(_permanent(r) for r in failures):
            # D0.2 and F.2: every failure of the missing tool's own is
            # permanent -- a file there that could not start, or a tool
            # that started and could not work. A restart cannot help.
            first = failures[0]
            return None, UNSTARTABLE, _permanent_words(first), about, \
                _key_words(first), getattr(first, "stage", None) or "start"
        if failures:
            # Neither (a native wsl_said, W-11): as it always was.
            return None, FAILED, reason_words(failures[0]), "", "", ""
        # X-POPPLER-NAME: an absent Poppler sibling is named by itself.
        return None, ABSENT, "", about, "", ""
    failures = [r for r in report if is_failure(r)]
    if failures:
        # The words are the first failure a restart can help with: a
        # launch error beside a timeout says the timeout (attack-d0 8).
        first = next((r for r in failures if not getattr(r, "launch", None)),
                     failures[0])
        return None, FAILED, reason_words(first), "", "", ""
    # X-POPPLER-NAME: an absent Poppler sibling is named by itself.
    return None, ABSENT, "", about, "", ""


def _js_detail(line):
    """A failed JavaScript check's own words, from its line ("PdfPane:
    ignoring a mutool that failed its JavaScript check: <detail>"), as
    UNUSABLE's phrase splits them."""
    words = _without_prefix(line)
    return words.split(": ", 1)[-1] if ": " in words else words


def reason_words(reason):
    """A failed probe's reason as R-TEXT's "could not be asked: <words>"
    says it -- a WSL place's, and the native place's for a failure that is
    neither retryable nor permanent (W-11): PdfPane's own timeout as
    STOPPED_AFTER, WSL's diagnostic in WSL's words, else the reason."""
    if getattr(reason, "after", None) is not None:
        return STOPPED_AFTER % reason.after
    if reason_kind(reason) == "wsl_said":
        return wsl_text(reason)
    return str(reason)


def _failure_words(reason, tool):
    """A retryable failure's words at the native place only (xplat-fix
    part 2, F.3 item 10): a tool timeout as STOPPED_OF, naming the tool
    (_tool_of: "the Windows mutool"); anything else reason_words'. WSL
    places never call it."""
    if getattr(reason, "after", None) is not None:
        return STOPPED_OF % (_tool_of(native_place(), tool), reason.after)
    return reason_words(reason)


def _tool_path(spec):
    """The path a found tool runs, when its argv names one (a WSL argv's
    last element, a native absolute path), else '' (a bare name)."""
    path = str((getattr(spec, "argv", None) or [""])[-1])
    absolute = path.startswith(("/", "\\")) or (
        len(path) > 2 and path[1] == ":")
    return path if absolute else ""


def _probe_at(name, argv, report):
    """A tool found by the cross step's `command -v` (no setting): its
    `-v` probe at `argv`, a ToolSpec or None."""
    version = _version_of(name, argv, report=report)
    return ToolSpec(name, argv, "wsl", version) if version else None


def _from_default_distro(cls, names, plan, trouble, memo):
    """The cross step of a Windows PDF (R-CROSS): D's own-side candidates
    -- its `wsl_*_paths` entry when that is a WSL path, else what its PATH
    has -- WSL-shaped results only (C3), with `-d D`. (backend or None,
    verdict, words, about, value, stage, place: _attempt's six, with D's
    name or DEFAULT_DISTRO last). `memo` keeps D's name for the
    resolution."""
    name = names[0]
    report = []
    distro, path = default_distro_tool(name, report)
    if not distro:
        if not report:
            return None, ABSENT, "", "", "", "", DEFAULT_DISTRO  # no WSL
        reason = report[0]
        verdict = UNAVAILABLE if wsl_unavailable(reason) else FAILED
        words = reason_words(reason)
        # Master's search lines, true here as there: no mutool on the
        # PATH Sublime started with, and WSL could not be asked.
        entry = _search_entry(name, [reason])
        if entry is not None:
            trouble.append(entry)
        return None, verdict, words, "", "", "", DEFAULT_DISTRO
    memo["distro"] = distro
    entry_key, value = _map_entry(plan.get("maps"), name, distro)
    if value and not is_wsl_override(value):
        # D's pin of a Windows tool for D's own PDFs: not this Windows PDF's
        # cross candidate, never run as -d D -e C:\... (C3); D's PATH is
        # (the coordinator's call, round 2 of the build).
        value = ""
    if value:
        overrides = {name: ToolPath(value, "wsl_%s_paths" % name,
                                    entry=entry_key)}
        if cls is PopplerBackend:
            for sibling, at in sibling_paths(value, names[1:]).items():
                overrides[sibling] = ToolPath(
                    at, "wsl_%s_paths" % name, value, entry=entry_key)
        return _attempt(cls, names, overrides, trouble, distro) + (distro,)
    if not path:
        trouble.append(_search_entry(name, [Reason(
            "%s, %s, has none on its PATH" % (DEFAULT_DISTRO, distro),
            kind="file")]))
        return None, ABSENT, "", "", "", "", distro
    report = []
    tools = {}
    folder = posixpath.dirname(path)
    for each in names:
        at = path if each == name else posixpath.join(folder, each)
        spec = _probe_at(each, wsl_argv(distro, at), report)
        if spec is None:
            failures = [r for r in report if is_failure(r)]
            if failures:
                return None, FAILED, reason_words(failures[0]), "", "", \
                    "", distro
            # X-POPPLER-NAME: the missing sibling named, as _attempt's.
            return None, ABSENT, "", each if each != name else "", "", \
                "", distro
        tools[each] = spec
    backend = cls(tools)
    if not backend.usable():
        line = str(getattr(backend, "unusable_line", ""))
        trouble.append((name, None, None, line, "unusable"))
        return None, UNUSABLE if getattr(backend, "js_ran", True) \
            else FAILED, _without_prefix(line), path, path, "", distro
    if cls is PopplerBackend:
        for each in _POPPLER_PRINT_TOOLS:
            spec = _probe_at(each, wsl_argv(distro, posixpath.join(
                folder, each)), None)
            if spec is not None:
                backend.tools[each] = spec
    return backend, FOUND, "", "", "", "", distro


def _map_entry(maps, name, distro):
    """(the key as written, the value) of `distro`'s entry for `name` in
    the plan's maps -- {casefold: (key, {name: value})} -- or (None, '')."""
    key, values = (maps or {}).get(distro.casefold(), (None, {}))
    return key, (values or {}).get(name) or ""


class Resolution:
    """One location's answer (R-LOOK's publish): `backend` or `error`, the
    trouble entries, R-VERDICT's list of (place, kind, verdict, words),
    `share` -- on Windows, the answer for a PDF on a network share, which
    WSL cannot reach (R-CROSS, RL4), as (backend, error), or None when it
    is the same -- and `distro`, the default distribution the cross step
    named (None when it named none: the location's key reads that one's
    entries, R-LOOK)."""

    def __init__(self, backend, error, trouble, verdicts, share=None,
                 distro=None):
        self.backend = backend
        self.error = error
        self.trouble = trouble
        self.verdicts = verdicts
        self.share = share
        self.distro = distro


# ------------------------------------------- the tool map's texts (R-TEXT)
#
# Design rev 10.1, build-order step 5: the texts of rev 8 §4 with rev 9's
# remedies, built by R-TEXT (rev 7, with rev 8's one phrase per verdict):
# every box, bar and console line names only the places looked in, each
# with its verdict, and each verdict's remedy names an act that works.
# On every OS for box b and b' and the no-renderer text (xplat-fix part 1,
# V5 and V6: this system's place is native_place(), its search
# native_absent's); a1, a2 and the cross step's places are WSL's, Windows
# only.

#: What a Poppler tab cannot do, in the order a reader would miss it (the
#: Viewer's bar and console say it; box b lists it, DRY).
POPPLER_LOST = ("searching", "links", "annotations", "the outline",
                "the scheme, readable and invert appearances", "SyncTeX")
#: The palette command the texts name, as the design words it. It arrives
#: in the build order's step 6.
CHOOSE_TOOLS = "PdfPane: Choose the tools…"
#: Where every install remedy points (his "Generic + README").
SEE_README = "see PdfPane's README"
#: The boxes' kinds (R-AUTO): the Windows mutool for a PDF inside WSL (a1),
#: WSL's mutool for a PDF on Windows (a2), Poppler with every mutool lookup
#: definite (b), Poppler because a place could not be asked (b').
A1, A2, B, B_FAILED = "a1", "a2", "b", "b′"
#: A network share's cross verdict: WSL cannot reach the file (R-CROSS RL4).
WSL_CANNOT_REACH = "WSL cannot reach a PDF on a network share"

# The figures, each from its measurement (T42'), as the boxes say them:
#   a1 saves, the Windows mutool on a PDF inside WSL, ctrl+s to "wrote",
#     rig 4215, f1ea7cc (perf results.md P6): verify (70 pages) 0.18-0.19 s,
#     pgfmanual (1,321 pages, 9.7 MB) 2.34-2.39 s, pad50 (50 MB)
#     5.42-5.45 s, big20k (20,000 pages) 9.6-9.9 s. "Sublime waits": the
#     save runs inside on_pre_save (P6: the hold is the whole save;
#     save-async is not on master);
#   a1 and a2 reading carry no figure: the cost grows with the page count
#     and drifts (perf5 findings.md, 2026-12-08, PdfPane's own backend
#     calls, the editor route: a 70-page PDF's new page 145 ms with a1,
#     faster than its own side's 220 ms, and 243 ms with a2, slower than
#     its own side's 115 ms (wsl.exe's start, not the bridge); a 1,321-
#     page one's first view 2.1-2.5 s against 1.3-1.5 s; a 20,000-page
#     one's first view 11.9 s (a1) and 15.5 s (a2), each new page and
#     word copy 5.7-7.6 s; a1's new page 4.14 s on 2026-12-03, 5.9 s on
#     2026-12-08). A search waits for the lazy index chunk by chunk
#     (pdftext.advance answers PENDING until an indexed hit lies ahead):
#     the nearest hit ~12-15 s, a far one minutes, a "no match" or Find
#     All's count the whole index, ~31-38 min (INFERRED from the per-call
#     figures). PLAN.md "The cross-side reading cost" keeps the figures;
#   a2 saves, WSL's mutool on a Windows PDF (W1, the copy in and back),
#     ctrl+s to "wrote", rig 4215, 71d631e, idle (load 0.04-0.23), n=3
#     (the triage of 2026-12-08, OPEN-W1T): pad50 1.07-1.10 s, pad200
#     3.88-4.03 s. The 2026-10-20 figures (perf plan.md P6: 1.98-2.08 s,
#     7.02-7.38 s) were taken on a loaded machine (load 18-19). They carry
#     their date in the text, and no row pins them as current.
#: Box a1's middle paragraph.
A1_COST = (
    "Small PDFs save as fast with it (0.2 s for a 70-page PDF). Large ones "
    "save slower, because their saves cross the WSL bridge and Sublime waits "
    "for them: 2.3 s for a 1,300-page, 10 MB PDF, 5.4 s for a 50 MB one, "
    "10 s for a 20,000-page one. Reading is about as fast for short PDFs, "
    "but slows as the page count grows: very long ones (many thousands of "
    "pages) wait several seconds for each new page and word copy, longer "
    "for the first page, and a search can take many minutes while PdfPane "
    "reads the whole PDF's text.")
#: W1's save figures, dated (OPEN-W1T).
A2_W1_SAVES = ("about 1 s for a 50 MB PDF and 4 s for 200 MB (measured "
               "2026-12-08)")
#: Box a2's middle paragraph.
A2_COST = (
    "Each save copies the PDF into WSL and back, and Sublime waits for it: "
    "%s. Short PDFs read quickly, but reading slows as the page count "
    "grows: very long ones (many thousands of pages) wait several seconds "
    "for each new page and word copy, longer for the first page, and a "
    "search can take many minutes while PdfPane reads the whole PDF's "
    "text." % A2_W1_SAVES)
#: Box b's middle paragraph: POPPLER_LOST itself, and the marks.
B_COST = ("Without mutool PdfPane cannot do %s, and cannot make or save "
          "marks." % ", ".join(POPPLER_LOST))
#: The palette sentence of a box whose remedies do not name it already.
CHOOSE_ANOTHER = "To choose another mutool: %s." % CHOOSE_TOOLS
CHOOSE_UNFOUND = "To choose a mutool PdfPane did not find: %s." % CHOOSE_TOOLS
#: (c)'s advice under "backend": "poppler", which uses no mutool.
POPPLER_REMEDY = ('Install Poppler (%s), then restart Sublime; or set '
                  '"backend" to "auto".' % SEE_README)
#: b's and the failed verdict's remedy (his Q1, rev 9: no live re-look).
ASK_AGAIN = "Restart Sublime to ask again."


def _verdict(entry):
    """A verdict as seven fields (place, name, verdict, words, about,
    value, stage -- xplat-fix part 2, F.3 item 8: the native failure's
    stage, "start", "run" or "js", else ''); an older carry's four to six
    are padded."""
    entry = tuple(entry)
    return entry + ("",) * (7 - len(entry))


def _place_name(place, home):
    """A place as a text names it: Windows; the location's own
    distribution by its name; the cross step's default distribution D by
    its name, with what it is."""
    if place in (WINDOWS, DEFAULT_DISTRO) or place == home:
        return place
    return "%s (%s)" % (place, DEFAULT_DISTRO)


def _tool_of(place, name):
    """A place's tool as a text names it: "the Windows mutool" on Windows,
    "mutool" for this system's own elsewhere (viewer's tool_label), "the
    mutool of WSL's default distribution", "Debian's mutool" -- never
    "Windows's". The native place is native_place(), never WINDOWS: a WSL
    distribution may be called "Linux"."""
    if place == native_place():
        return "the Windows %s" % name if sys.platform == "win32" else name
    if place == DEFAULT_DISTRO:
        return "the %s of %s" % (name, DEFAULT_DISTRO)
    return "%s's %s" % (place, name)


def _cannot_start(place, tool):
    """The tool an UNSTARTABLE verdict or entry names (D0.3): "mutool",
    "the Windows mutool", "pdfinfo" -- the one writer of the phrase, its
    short form and its remedy."""
    return _tool_of(place, tool)


def unstartable_short(place, tool, stage="start"):
    """UNSTARTABLE's short form, the verdict's and the search entry's alike
    (verdict_short, tool_trouble): "mutool could not be started"; for a
    tool that started and could not work (stage "run"; xplat-fix part 2)
    "mutool could not be used"."""
    return (NOT_USED_SHORT if stage == "run" else NOT_STARTED_SHORT) \
        % _cannot_start(place, tool)


def _permanent_phrase(place, tool, stage, words):
    """A permanent failure's one phrase (xplat-fix part 2, F.4): "PdfPane
    could not start mutool (<launch>)" for stage "start" (part 1's), and
    "PdfPane could not use mutool (it ended by SIGKILL before it
    answered)" for stage "run" -- the tool did start."""
    return "PdfPane could not %s %s (%s)" % (
        "use" if stage == "run" else "start", _cannot_start(place, tool),
        words)


def permanent_phrase(reason, name):
    """A native probe's permanent failure `reason` of the tool `name`, as
    its phrase says it (Status's synctex line, Find All's pause: L.5's
    tool rows)."""
    return _permanent_phrase(native_place(), name,
                             getattr(reason, "stage", None),
                             _permanent_words(reason))


def _stopped_of(words):
    """Are FAILED's words the native place's own timeout (STOPPED_OF,
    _failure_words)? They are then the whole phrase."""
    return words.startswith(STOPPED_OF.split("%s")[0])


def verdict_phrase(entry, home):
    """R-TEXT's one phrase for a place's verdict (rev 8 T5), or None: a
    found tool, or a place not there to ask (no wsl.exe at all), says
    nothing. `home`: the location's own place (WINDOWS, or X's name). A
    WSL place's failure is "<place> could not be asked: <words>"; the
    native place's names the tool (xplat-fix part 2, F.4)."""
    place, name, verdict, words, about, _value, stage = _verdict(entry)
    if verdict == ABSENT:
        # The tool missing: a Poppler sibling by its own name (`about`,
        # X-POPPLER-NAME), or merged names ("mutool or pdftoppm").
        tool = about or name
        if place == native_place():
            return native_absent(tool)
        if place == DEFAULT_DISTRO:
            return None
        if place == home:
            return "no %s on %s's PATH (as `wsl -e` sees it)" % (tool, place)
        return ("no %s on the PATH of %s, %s (as `wsl -e` sees it)"
                % (tool, place, DEFAULT_DISTRO))
    if verdict == UNAVAILABLE:
        return "WSL could not run it: %s" % words
    if verdict == ENTRY_WRONG:
        # The entry's own line, its setting and value and why, without the
        # remedy (the remedy is the verdict's, below).
        return _line_phrase(words)
    if verdict == UNUSABLE:
        detail = words.split(": ", 1)[-1] if ": " in words else words
        return "%s has a %s%s that %s: %s" % (
            _place_name(place, home), name, " (%s)" % about if about else "",
            JS_CHECK, detail)
    if verdict == FAILED:
        if place == native_place():
            # The native place names the tool, not the place (xplat-fix
            # part 2, F.4): its timeout's words are the phrase (a Poppler
            # sibling's `about` named in them), its JavaScript check's are
            # its detail.
            if stage == "js":
                return ("PdfPane's JavaScript check of %s failed to complete "
                        "(%s)" % (_tool_of(place, name), words))
            if _stopped_of(words):
                return words
        if about:
            # A set entry that did not answer: its own line, which names
            # it and says why (as an entry wrong's).
            return _line_phrase(words)
        return "%s could not be asked: %s" % (_place_name(place, home),
                                              words)
    if verdict == UNSTARTABLE:
        return _permanent_phrase(place, about or name, stage, words)
    if verdict == NOT_LOOKED and words:
        return words
    return None


def _line_phrase(line):
    """An entry's line as a phrase: its first sentence, its remedy cut."""
    line = _without_prefix(line)
    cut = line.find(". Fix or clear")
    if cut >= 0:
        line = line[:cut]
    return line[:-1] if line.endswith(".") else line


def verdict_short(entry, home):
    """The bar's short form of a verdict (R-BOX's per-tab line), or
    None."""
    place, name, verdict, words, about, _value, stage = _verdict(entry)
    if verdict == ABSENT:
        tool = about or name            # X-POPPLER-NAME
        if place == native_place():
            # The bar is short: off Windows the folders are the box's.
            return native_absent(tool) if sys.platform == "win32" \
                else "no %s found" % tool
        return None if place == DEFAULT_DISTRO else \
            "no %s in %s" % (tool, place)
    if verdict == UNAVAILABLE:
        return "WSL could not run it"
    if verdict == ENTRY_WRONG:
        return DOES_NOT_WORK % (about or _place_name(place, home))
    if verdict == UNUSABLE:
        return "%s %s" % (_tool_of(place, name), JS_CHECK)
    if verdict == FAILED:
        if place == native_place() and (stage == "js"
                                        or _stopped_of(words)):
            return DID_NOT_ANSWER % _tool_of(place, about or name)
        return "%s could not be asked" % (about or _place_name(place, home))
    if verdict == UNSTARTABLE:
        return unstartable_short(place, about or name, stage)
    if verdict == NOT_LOOKED and words:
        return words
    return None


def verdict_remedy(entry, home):
    """Rev 9's remedy for a mutool verdict (by verdict, never by place
    alone, T2), or None."""
    place, name, verdict, _words, about, _value, stage = _verdict(entry)
    tool = "mutool" if name == "mutool" else name
    if verdict == ABSENT:
        if name != "mutool" or place == DEFAULT_DISTRO:
            return None
        if place == native_place():
            return ("Install mutool%s (%s), then restart Sublime."
                    % (" for Windows" if sys.platform == "win32" else "",
                       SEE_README))
        return ("Install mutool inside %s (%s), then restart Sublime."
                % (place, SEE_README))
    if verdict == UNAVAILABLE:
        return None if name != "mutool" else (
            "Install mutool for Windows (%s), then restart Sublime."
            % SEE_README)
    if verdict == ENTRY_WRONG:
        if name != "mutool":
            # The palette chooses mutool only (his "Leave it out").
            return "Fix or clear %s." % (about or "that setting")
        return "Fix or clear %s (%s)." % (about or "that setting",
                                          CHOOSE_TOOLS)
    if verdict == UNUSABLE:
        if name != "mutool":
            return "Replace %s." % (about or _tool_of(place, tool))
        return "Replace %s, or choose another %s (%s)." % (
            about or _tool_of(place, tool), tool,
            CHOOSE_TOOLS)
    if verdict == FAILED:
        return ASK_AGAIN
    if verdict == UNSTARTABLE:
        # The tool named, never "it"; no "for now", no ASK_AGAIN: a restart
        # cannot help until what keeps it from starting -- or, for one that
        # started, from working (xplat-fix part 2) -- is fixed (D0.3).
        return "Fix what keeps %s from %s, then restart Sublime." % (
            _cannot_start(place, about or name),
            "working" if stage == "run" else "starting")
    return None


def _remedies(verdicts, home, choose=True):
    """Every verdict's remedy, once each, in order (xplat-fix part 2, F.2):
    box b's and b′'s, and the no-renderer text's. UNAVAILABLE's "Install
    mutool for Windows" is dropped when the native place's mutool verdict
    says a mutool is there (FAILED, UNSTARTABLE, UNUSABLE); with ABSENT or
    ENTRY_WRONG it is kept. With `choose`, CHOOSE_UNFOUND comes last
    unless a remedy names the palette already."""
    verdicts = [_verdict(entry) for entry in verdicts]
    there = any(entry[0] == native_place() and entry[1] == "mutool"
                and entry[2] in (FAILED, UNSTARTABLE, UNUSABLE)
                for entry in verdicts)
    remedies = _unique(verdict_remedy(entry, home) for entry in verdicts
                       if not (there and entry[2] == UNAVAILABLE))
    if choose and not any(CHOOSE_TOOLS in remedy for remedy in remedies):
        remedies.append(CHOOSE_UNFOUND)
    return remedies


def _sentence(phrases):
    """Phrases as one sentence's body, its first "no" capitalised (a
    setting's name never is)."""
    text = "; ".join(phrases)
    return "N" + text[1:] if text.startswith("no ") else text


def _unique(items):
    out = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def share_verdicts(verdicts):
    """A network share's verdicts (R-CROSS RL4): the default
    distribution's are not looked at -- WSL cannot reach the file."""
    out, said = [], False
    for entry in map(_verdict, verdicts):
        if entry[0] != WINDOWS:
            if said:
                continue
            entry = (entry[0], entry[1], NOT_LOOKED, WSL_CANNOT_REACH, "")
            said = True
        out.append(entry)
    return out


class ToolNotice:
    """What a tab opened through R-AUTO's cross or Poppler rows says
    (R-BOX): its `kind` (A1, A2, B, B_FAILED), the box's text and the bar's
    line for a PDF, `noted` -- False when its verdict list holds a failed
    place (b', or a2 after a Windows mutool that did not answer): a box
    shown once per session, never noted; one that could not be started or
    used (UNSTARTABLE, D0; a kill, exit 126/127 or a Windows exit status,
    xplat-fix part 2) is noted, its key words in the key (the launch text,
    "ended by SIGKILL before it answered", "ended with status 0xC0000135,
    a missing DLL, before it answered") -- and `key`, what the note keys
    it by (R-BOX's F6, SA6-6): the location, the kind, the tool's path,
    its version for a1 and a2, and every mutool verdict by its entry
    (about, value), never its words."""

    def __init__(self, kind, home, backend, verdicts):
        self.kind = kind
        self.home = home
        self.verdicts = [entry for entry in verdicts if entry[1] == "mutool"]
        self.noted = not any(entry[2] == FAILED for entry in self.verdicts)
        #: The tool the box is about: the mutool, or Poppler's pdftoppm.
        self.tool = backend.tools.get("mutool" if kind in (A1, A2)
                                      else "pdftoppm")
        self.version = (str(getattr(self.tool, "version", "") or "").split()
                        or [""])[-1]
        self.distro = getattr(self.tool, "distro", None)
        #: Its executable as the note keys it (the viewer resolves it).
        self.tool_path = ""

    @property
    def key(self):
        """The note's key: its version slot holds the tool's version only
        for a1 and a2, whose text names it; for b and b' it is '' -- his
        "once per (location, tool) ever", and Poppler's version is named in
        no text (an upgrade in place is the same Poppler)."""
        version = str(getattr(self.tool, "version", "") or "") \
            if self.kind in (A1, A2) else ""
        return [self.home.casefold(), self.kind, self.tool_path,
                version] + [[entry[0], entry[2], entry[4], entry[5]]
                            for entry in self.verdicts]

    def _own(self):
        return next((entry for entry in self.verdicts
                     if entry[0] == self.home), None)

    def _lead(self):
        """The first sentence's cause, and what opened it."""
        phrase = verdict_phrase(self._own(), self.home) or ""
        if phrase.startswith("no "):
            return "PdfPane found " + phrase, "it"
        return phrase, "PdfPane"

    def box(self, pdf):
        """The box's text for the PDF named `pdf` (rev 8 §4 with rev 9's
        remedies)."""
        if self.kind in (A1, A2):
            lead, who = self._lead()
            remedy = verdict_remedy(self._own(), self.home) or ""
            if self.kind == A1:
                first = ("%s is inside WSL's %s. %s, so %s opened the PDF "
                         "with the Windows mutool (%s)." % (
                             pdf, self.home, lead, who, self.version))
                cost = A1_COST
            else:
                first = ("%s is on Windows. %s, so %s opened the PDF with "
                         "%s's mutool (%s), %s." % (
                             pdf, lead, who, self.distro, self.version,
                             DEFAULT_DISTRO))
                cost = A2_COST
            last = " ".join(_unique([remedy, "" if CHOOSE_TOOLS in remedy
                                     else CHOOSE_ANOTHER]))
            return "%s\n\n%s\n\n%s" % (first, cost, last)
        phrases = _unique(verdict_phrase(entry, self.home)
                          for entry in self.verdicts)
        remedies = _remedies(self.verdicts, self.home)
        if self.kind == B_FAILED:
            # Every verdict's remedy (F.2); the palette's sentence, when
            # one is needed, its own paragraph as it always was.
            last = ""
            if remedies and remedies[-1] == CHOOSE_UNFOUND:
                remedies, last = remedies[:-1], "\n\n" + CHOOSE_UNFOUND
            return ("%s opened view only, with Poppler, for now. %s. %s%s"
                    % (pdf, _sentence(phrases), " ".join(remedies), last))
        return "%s opened view only, with Poppler. %s.\n\n%s\n\n%s" % (
            pdf, _sentence(phrases), B_COST, " ".join(remedies))

    def bar(self, pdf):
        """The tab's bar line between boxes (R-BOX F8: per tab, never about
        "Debian's PDFs"), the state when it opened."""
        shorts = _unique(verdict_short(entry, self.home)
                         for entry in self.verdicts)
        if self.kind in (A1, A2):
            tool = "Windows mutool" if self.kind == A1 \
                else "%s's mutool" % self.distro
            own = verdict_short(self._own(), self.home)
            return "%s: %s (%s)" % (pdf, tool, "; ".join(_unique(
                [own, "slower saves of large PDFs"])))
        view_only = VIEW_ONLY % "Poppler"
        if self.kind == B_FAILED:
            return "%s: %s for now -- %s -- restart Sublime to ask again" % (
                pdf, view_only, "; ".join(shorts))
        return "%s: %s -- %s" % (pdf, view_only, "; ".join(shorts))


def tool_notice(home, backend, verdicts):
    """The ToolNotice of a tab opened with `backend` by the location whose
    own place is `home` (native_place(), or X's name) and whose lookup
    gave `verdicts`, or None: a tool of the location's own side; the other
    side's mutool off Windows (a1 and a2 are WSL's: there is none); a
    "poppler" backend setting (no mutool was looked for, so no box); and a
    tab whose tool the verdicts do not describe (it opened under another
    answer). Box b and b' show on every OS (xplat-fix part 1, V5)."""
    if backend is None or not home:
        return None
    verdicts = [_verdict(entry) for entry in verdicts or ()]
    mutool = [entry for entry in verdicts if entry[1] == "mutool"]
    if not mutool:
        return None
    own = next((entry for entry in mutool if entry[0] == home), None)
    name = getattr(backend, "name", "")
    mode = getattr(backend, "mode", None)
    if name == "mupdf":
        if sys.platform != "win32":
            return None
        if own is None or own[2] == FOUND:
            return None
        if home == native_place() and mode == "wsl":
            kind = A2
        elif home != native_place() and mode == "native":
            kind = A1
        else:
            return None
    elif name == "poppler":
        if any(entry[2] == FOUND for entry in mutool):
            return None
        kind = B_FAILED if any(entry[2] == FAILED for entry in mutool) \
            else B
    else:
        return None
    return ToolNotice(kind, home, backend, verdicts)


def _merged_absent(verdicts):
    """The verdicts with each place's absent ones said as one (xplat-fix
    part 1 §E): at the position of that place's first absent verdict, its
    tools in lookup order joined by " or " ("mutool or pdftoppm"); every
    other verdict keeps its own place."""
    out, at = [], {}
    for entry in verdicts:
        if entry[2] != ABSENT:
            out.append(entry)
            continue
        tool = entry[4] or entry[1]
        if entry[0] in at:
            index, tools = at[entry[0]]
            if tool not in tools:
                tools.append(tool)
            continue
        at[entry[0]] = (len(out), [tool])
        out.append(entry)
    for place, (index, tools) in at.items():
        first = out[index]
        out[index] = (place, " or ".join(tools), ABSENT, "", "", first[5])
    return out


def no_renderer_parts(preference, verdicts, home):
    """(c)'s two parts, on every OS (R-TEXT; xplat-fix part 1 §E): the
    sentence -- the verdict list, each place's absent tools said once
    (_merged_absent) -- and the remedies, computed on the unmerged list:
    each verdict's, and the palette command -- every tool looked for,
    mutool and Poppler, with Poppler's own entries' remedies (an absent
    Poppler has none: mutool is the advice). Under "backend": "poppler" no
    mutool is used, so the advice is Poppler's, or the setting (the
    review's F1). The console, Status and the no-renderer panel say it."""
    verdicts = [_verdict(entry) for entry in verdicts]
    phrases = _unique(verdict_phrase(entry, home)
                      for entry in _merged_absent(verdicts))
    remedies = _remedies(verdicts, home, choose=preference != "poppler")
    if preference == "poppler":
        remedies.append(POPPLER_REMEDY)
    return ("%s." % (_sentence(phrases) or "PdfPane found no PDF tool"),
            " ".join(remedies))


def no_renderer_help(preference, verdicts, home):
    """(c)'s console text (no_renderer_parts): the sentence, then the
    remedies on the next line."""
    return "%s\n%s" % no_renderer_parts(preference, verdicts, home)


def _no_backend_text(preference, trouble, distro=None, share=False,
                     verdicts=None):
    """A lookup's error text, (c)'s console text. With the lookup's
    `verdicts` (resolve's), on every OS, R-TEXT's: the requested
    preference, then the verdict list -- `distro`'s place or this system's
    (native_place), a network share's with WSL not looked at -- and each
    verdict's remedy (no_renderer_help); the trouble's lines are the same
    verdicts said once more, so they are not repeated. With none
    (detect_backend alone): the trouble's lines, the requested preference,
    then GENERIC_INSTALL (his "Generic + README")."""
    if verdicts:
        home = distro or native_place()
        if share:
            verdicts = share_verdicts(verdicts)
        help_text = no_renderer_help(preference, verdicts, home)
        if preference != "auto":
            help_text = '"backend" is "%s", so PdfPane looked for %s only.' \
                "\n%s" % (preference, "mutool" if preference == "mupdf"
                          else "Poppler", help_text)
        return help_text
    help_text = GENERIC_INSTALL
    if preference != "auto":
        # Not "is not installed" when an entry says why it was not used:
        # mutool may well be installed (R3-9 row 4).
        requested = "The %s backend was requested" % preference
        if any(kind != "file" and (kind != "wsl_said" or setting)
               for _n, setting, _w, _l, kind in trouble or ()):
            requested += ' ("backend": "%s").' % preference
        else:
            requested += " but is not installed."
        help_text = "%s\n\n%s" % (requested, help_text)
    if trouble:
        help_text = "%s\n\n%s" % (trouble_lines(trouble), help_text)
    return help_text


def resolve_synctex(plan, find=None):
    """A location's synctex lookup (the tool map, H4: synctex follows the
    same rule), on a worker: (spec or None, report, trouble, the default
    distribution the cross step named or None). `plan`: "distro" (None for
    this system's side), "own" its set path or None, and on Windows "cross"
    -- for X, synctex_path when it is a Windows path -- or "maps" -- for
    this system's side, every wsl_synctex_paths entry, read for D once D
    has named itself. Own side first (R-CAND), then the other (R-CROSS,
    silently, as master's drive-PDF fallback to WSL always was; with `-d`):
    a failure in X stops it (A4), one on Windows does not (rev 7). `find`
    stands in for find_tool (the viewer's seam)."""
    find = find or find_tool
    distro = plan.get("distro")
    report, trouble = [], []
    spec = find("synctex", plan.get("own") or None, report=report,
                trouble=trouble, distro=distro)
    if spec is not None or sys.platform != "win32":
        return spec, report, trouble, None
    if distro is not None:
        if any(is_failure(reason) for reason in report):
            return None, report, trouble, None
        spec = find("synctex", plan.get("cross") or None, report=report,
                    trouble=trouble)
        return spec, report, trouble, None
    asked = []
    named, path = default_distro_tool("synctex", asked)
    if not named:
        # WSL's definite "none here" is no failure (R-VERDICT): absent.
        report.extend(reason for reason in asked
                      if not wsl_unavailable(reason))
        return None, report, trouble, None
    entry_key, value = _map_entry(plan.get("maps"), "synctex", named)
    if value and not is_wsl_override(value):
        value = ""          # D's pin for its own PDFs: its PATH here (C3)
    if value:
        spec = find("synctex", ToolPath(
            value, "wsl_synctex_paths", entry=entry_key), report=report,
            trouble=trouble, distro=named)
        return spec, report, trouble, named
    if not path:
        return None, report, trouble, named
    return _probe_at("synctex", wsl_argv(named, path), report), report, \
        trouble, named


def resolve(plan):
    """One location's lookup (the tool map), on a worker: a Resolution.

    `plan`, read on the UI thread when its key was taken (the settings are
    never read here, F14): "preference"; "distro", None for this system's
    side or WSL's X (as its PDF's path spells it); "own", its entries
    ({name: ToolPath}, siblings included); "cross", for X the Windows
    `*_path` entries that are Windows paths (its native candidates); and
    "maps", for this system's side on Windows, every `wsl_*_paths` map
    ({casefold: (key, {name: value})}), read for D once D has named
    itself.

    R-AUTO: for each backend of the preference, the own side, then the
    other one. A `failed` distribution stops everything, for the other
    side cannot read X's files while X fails (R-CAND's C3; A4, W6); this
    system's own side goes on as it always did, to Poppler and on Windows
    to the cross step (rev 7). A failed or unavailable cross step goes on
    to Poppler (his Q1). Off Windows there is no other side."""
    preference = plan.get("preference", "auto")
    distro = plan.get("distro")
    windows = sys.platform == "win32"
    trouble, verdicts, memo = [], [], {}
    own_place = distro or native_place()
    own_failed = cross_failed = False
    chosen = share = None
    from_cross = False
    for _kind, names, cls in _backends(preference):
        if not own_failed:
            backend, verdict, words, about, value, stage = _attempt(
                cls, names, plan.get("own"), trouble, distro)
            verdicts.append((own_place, names[0], verdict, words, about,
                             value, stage))
            if backend is not None:
                if from_cross:
                    share = backend         # the first own one after D's
                else:
                    chosen = backend
                break
            if verdict == FAILED and distro is not None:
                # A failing distribution stops its own lookups and every
                # other (R-CAND's C3; A4, W6: kept with its words). This
                # system's own side goes on as detect_backend always did:
                # a native mutool that timed out leaves Poppler to try,
                # and on Windows the cross step (rev 7).
                own_failed = True
                break
        if not windows or cross_failed or from_cross:
            continue
        if distro is not None:
            backend, verdict, words, about, value, stage = _attempt(
                cls, names, plan.get("cross"), trouble)
            place = WINDOWS
        else:
            backend, verdict, words, about, value, stage, place = \
                _from_default_distro(cls, names, plan, trouble, memo)
        verdicts.append((place, names[0], verdict, words, about, value,
                         stage))
        if verdict == FAILED:
            cross_failed = True
        if backend is not None:
            chosen = backend
            if distro is not None:
                break
            # A Windows PDF on a network share is not WSL's to reach
            # (R-CROSS, RL4): its answer is the first own one after this.
            from_cross = True
    error = None
    if chosen is None:
        error = _no_backend_text(preference, trouble, distro,
                                 verdicts=verdicts)
    if from_cross:
        share = (share, None if share is not None else _no_backend_text(
            preference, trouble, distro, share=True, verdicts=verdicts))
    return Resolution(chosen, error, trouble, verdicts, share,
                      memo.get("distro"))


def backend_to_plain(backend):
    """A discovered Backend as plain data, for the next generation of this
    module (SUB+ C-3'): its kind and its tools."""
    kind = "poppler" if isinstance(backend, PopplerBackend) else "mupdf"
    return {"kind": kind,
            "tools": {name: [list(t.argv), t.mode, t.version,
                             getattr(t, "setting", None)]
                      for name, t in backend.tools.items()}}


def backend_from_plain(plain):
    """The Backend backend_to_plain describes, of this module's classes.
    No discovery and no usable() run: it was found usable."""
    cls = {"mupdf": MuPdfBackend, "poppler": PopplerBackend}[plain["kind"]]
    # An older generation's carry has no setting (three fields).
    tools = {name: ToolSpec(name, list(fields[0]), fields[1], fields[2],
                            setting=(fields[3] if len(fields) > 3 else None))
             for name, fields in plain["tools"].items()}
    return cls(tools)


def detect_backend(preference="auto", overrides=None, trouble=None):
    """Return a ready Backend for this system's own side, or raise
    RendererError with install advice -- resolve's own step alone, as it
    always was (on Windows the cross step is resolve's).

    `preference` is 'auto' | 'mupdf' | 'poppler'. Discovery costs several
    subprocesses, so callers should run this off the UI thread once at
    plugin_loaded() and cache the result.

    `trouble`, a list: what kept a tool from being used, as plain entries
    (name, setting, written, line, kind) -- an override not used, a search
    that failed or that WSL answered, a mutool that failed its JavaScript
    check ("unusable") -- whether a backend is found or not; the error's
    text starts with their lines (R3-1, R3-6). The result is the same with
    or without it.
    """
    entries = []
    for _kind, names, cls in _backends(preference):
        backend = _attempt(cls, names, overrides, entries)[0]
        if backend is not None:
            if trouble is not None:
                trouble.extend(entries)
            return backend
    if trouble is not None:
        trouble.extend(entries)
    raise RendererError(_no_backend_text(preference, entries))
