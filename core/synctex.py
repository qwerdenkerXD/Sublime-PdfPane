"""SyncTeX: parsing its output, and the arithmetic that turns a record into a
rectangle on a rendered page (and a click back into a record).

Nothing here imports sublime and nothing here runs a subprocess, so every
number below is testable headlessly. The transform is the part that can be
plausibly wrong -- a band computed from the wrong field lands eight points
low, which on screen looks very nearly right -- so it lives here with the
fixtures behind it rather than inline in the viewer.

What was measured, on synctex 1.5 against tests/fixtures/synctex, and then
re-measured by a second pass that was told to refute the first:

  - `v - H` is the box TOP and `v` is the box BOTTOM. `y` is the BASELINE.
    Predicted band top against the first inked pixel row of a 2400px render,
    over six lines on three pages: 0.04 to 1.2 px. The same prediction from
    `y` is 28 to 41 px out -- it starts at the baseline and covers blank
    paper. This is the one number the whole feature rests on.
  - Units are PDF big points, origin at the page's TOP-LEFT, y growing
    downward. Confirmed on a second document with a different margin: a
    20 mm margin reports h = 56.692902 against 56.692913 bp.
  - Records are blind to /CropBox, /Rotate and the MediaBox origin: five
    PDFs built from one body with different page attributes returned
    byte-identical records. So the CropBox offset is not a nicety --
    on a modestly cropped A4 page, skipping it puts the band 200 px out,
    still on the page, looking merely wrong rather than obviously broken.
  - `W` is the width of the whole text block, not of the matched text: on
    every fixture record h = 70.87 and W = 453.54, the full measure. A
    (h, v-H, W, H) rectangle is therefore a full-width band, which is what
    a forward-search flash should be. `x` is a tight caret anchor, 0.0003 pt
    from the glyph it names.
  - Line numbers are 1-based in both directions, round-tripping exactly.
    `synctex help` says the opposite for `%{line}`; it is wrong for 1.5, and
    `%{line+1}` is not implemented at all.
  - `view` never reports a miss. Every line of both fixture files -- a
    comment, a blank line, a line past EOF -- returns a record with exit 0,
    snapped to the nearest thing synctex does know. So "no output" cannot be
    detected from the exit code, only from the absence of a result block.
  - synctex does no staleness check of any kind. A synctex file four years
    older than its PDF answers confidently and wrongly: the fixture's
    chapter.tex line 10 came back on page 3 instead of page 2, no warning.
    Detecting that is this module's job, not synctex's.

Coordinate spaces, because there are three of them and the difference is the
whole bug surface:

  synctex space   MediaBox-relative, top-left origin, big points, unrotated.
  crop space      the CropBox, top-left origin, points, unrotated. Reached
                  by subtracting PageBox.ox_pt/oy_pt.
  rendered space  what mutool rasterises and what stext reports, with
                  /Rotate applied. PageBox.w_pt/h_pt describe it.

Pixels are rendered space scaled by width_px / box.w_pt, and pixels map 1:1
to layout units, so a rectangle in pixels is a rectangle in the phantom.
"""

import collections
import gzip
import os
import re
import sys
import threading
import zlib

try:
    from . import savenet           # inside the package
except ImportError:
    import savenet                  # the headless suite imports us bare

# The record grammar. `view` writes 13 lines per record delimited only by the
# next Output: line -- no blank line, no separator -- and `edit` writes 6
# delimited by Input:. Everything before "SyncTeX result begin" is the banner
# that synctex prints on every invocation, including failures.
_BEGIN = "SyncTeX result begin"
_END = "SyncTeX result end"

# The one machine-readable "this .tex is not part of this document" signal.
# It goes to stdout, not stderr, and the exit code stays 0.
_NO_TAG = re.compile(r"^SyncTeX Warning: No tag for (.*)$", re.M)

# A hard error: a malformed argument, or a missing synctex file on the
# `edit` side, produces one. The exit code is 255, and stdout still carries
# the banner [measured: WSL's synctex 1.5, find-all attack v3.14]; the run
# is failed by viewer.run_synctex's rule, which tests this line first.
_ERROR = re.compile(r"^SyncTeX ERROR:.*$", re.M)


class ViewRecord:
    """One forward-search hit: where a source line was typeset.

    x/y is the query point (y is the baseline); h/v/W/H is the enclosing
    horizontal box, with v the bottom and v - H the top.
    """

    __slots__ = ("page", "x", "y", "h", "v", "W", "H")

    def __init__(self, page, x, y, h, v, W, H):
        self.page = int(page)                   # 1-based, as synctex prints
        self.x, self.y = float(x), float(y)
        self.h, self.v = float(h), float(v)
        self.W, self.H = float(W), float(H)

    def key(self):
        return (self.page, self.x, self.y, self.h, self.v, self.W, self.H)

    def __eq__(self, other):
        return isinstance(other, ViewRecord) and self.key() == other.key()

    def __repr__(self):
        return ("ViewRecord(page=%d, x=%g, y=%g, h=%g, v=%g, W=%g, H=%g)"
                % self.key())


class EditRecord:
    """One inverse-search hit: which source line produced a point."""

    __slots__ = ("path", "line", "column")

    def __init__(self, path, line, column):
        self.path = path
        self.line = int(line)                   # 1-based
        self.column = int(column)               # -1 when synctex has none

    def __eq__(self, other):
        return (isinstance(other, EditRecord) and
                (self.path, self.line, self.column) ==
                (other.path, other.line, other.column))

    def __repr__(self):
        return "EditRecord(%r, line=%d, column=%d)" % (self.path, self.line,
                                                       self.column)


def _blocks(out, first_key):
    """Split a result body into records, one dict each.

    Deliberately tolerant: a field synctex adds in a later version lands in
    the dict and is ignored, and a truncated final record is dropped by the
    caller when a required field is missing.
    """
    records = []
    current = None
    inside = False
    for line in out.splitlines():
        if line.startswith(_BEGIN):
            inside = True
            continue
        if line.startswith(_END):
            break
        if not inside:
            continue                            # the banner, or a warning
        key, sep, value = line.partition(":")
        if not sep:
            continue
        if key == first_key:
            current = {}
            records.append(current)
        if current is not None:
            current[key] = value
    return records


def parse_view(out):
    """`synctex view` stdout -> [ViewRecord], deduplicated, in order.

    A \\section query returns its record twice, byte for byte; drawing both
    would stack two bands and, worse, suggest two different targets. Genuine
    multi-record results exist too (a line broken across a page boundary
    returns two records with different v), and those are kept.
    """
    out_records = []
    seen = set()
    for fields in _blocks(out, "Output"):
        try:
            record = ViewRecord(int(fields["Page"]), fields["x"], fields["y"],
                                fields["h"], fields["v"], fields["W"],
                                fields["H"])
        except (KeyError, ValueError):
            continue
        if record.key() in seen:
            continue
        seen.add(record.key())
        out_records.append(record)
    return out_records


def parse_edit(out):
    """`synctex edit` stdout -> [EditRecord]. At most two in practice."""
    records = []
    for fields in _blocks(out, "Input"):
        try:
            records.append(EditRecord(fields["Input"].strip(),
                                      int(fields["Line"]),
                                      int(fields.get("Column", -1))))
        except (KeyError, ValueError):
            continue
    return records


def no_tag(out):
    """The .tex synctex was asked about is not part of this document."""
    m = _NO_TAG.search(out)
    return m.group(1).strip() if m else None


def error_line(err):
    """The first `SyncTeX ERROR:` line of stderr, or None.

    stderr is empty on every successful and every warning-level outcome, and
    carries 2.6 KB of usage dump on the two fatal ones, so only the first
    line is worth showing.
    """
    m = _ERROR.search(err or "")
    return m.group(0).strip() if m else None


# ------------------------------------------------------------- the geometry

def _rotate(x, y, rot, crop_w, crop_h):
    """A point in crop space -> rendered space, top-left origin both sides.

    Only /Rotate 90 was measured (against a rotated render of a cropped page,
    to 4e-5 pt); 180 and 270 follow from the same construction and are not
    covered by a fixture. 0 is the case every pdfTeX document takes.
    """
    rot = rot % 360
    if rot == 90:
        return crop_h - y, x
    if rot == 180:
        return crop_w - x, crop_h - y
    if rot == 270:
        return y, crop_w - x
    return x, y


def _unrotate(x, y, rot, crop_w, crop_h):
    """Rendered space -> crop space. The inverse of _rotate()."""
    rot = rot % 360
    if rot == 90:
        return y, crop_h - x
    if rot == 180:
        return crop_w - x, crop_h - y
    if rot == 270:
        return crop_w - y, x
    return x, y


def _crop_size(box):
    """(width, height) of the CropBox, before /Rotate.

    PageBox.w_pt/h_pt are the rendered box, i.e. already rotated, so at 90
    and 270 they are the crop box's dimensions swapped.
    """
    if box.rot % 180 == 90:
        return box.h_pt, box.w_pt
    return box.w_pt, box.h_pt


def to_rendered(box, x_pt, y_pt):
    """A point in synctex space -> rendered space, in points."""
    crop_w, crop_h = _crop_size(box)
    return _rotate(x_pt - box.ox_pt, y_pt - box.oy_pt, box.rot, crop_w, crop_h)


def to_synctex(box, x_pt, y_pt):
    """A point in rendered space -> synctex space, in points.

    This is the direction inverse search needs: PdfPane knows where a line of
    text is because mutool's structured text told it, and that lives in
    rendered space.
    """
    crop_w, crop_h = _crop_size(box)
    x, y = _unrotate(x_pt, y_pt, box.rot, crop_w, crop_h)
    return x + box.ox_pt, y + box.oy_pt


def record_box(record, box):
    """A view record -> (x0, y0, x1, y1) in rendered points, or None.

    The rectangle is the enclosing horizontal box: full text width, one line
    tall, because that is what `W` describes -- measured, every record of the
    fixture carries the same h and W, the whole measure. A tight box round
    the matched words is not available from synctex and would have to come
    from PdfPane's own text model.

    Degenerate rectangles are rejected rather than clamped: clamp_bands would
    quietly turn a nonsense rect into a thin band at the page edge, which
    looks like a feature.
    """
    if box.w_pt <= 0:
        return None
    x0, y0 = to_rendered(box, record.h, record.v - record.H)
    x1, y1 = to_rendered(box, record.h + record.W, record.v)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def record_rect(record, box, width_px, y_ratio=1.0):
    """A view record -> (x, y, w, h) in image pixels, or None if degenerate.

    Pixels are rendered points scaled by width_px / box.w_pt across, and by
    that times `y_ratio` down (the page's Layout.y_ratio: 077 rows), and
    pixels map 1:1 to layout units, so this is directly a band.
    """
    rect = record_box(record, box)
    if rect is None or width_px <= 0:
        return None
    scale = float(width_px) / box.w_pt
    down = scale * y_ratio
    x0, y0, x1, y1 = rect
    return x0 * scale, y0 * down, (x1 - x0) * scale, (y1 - y0) * down


def probe_point(box, x0, y0, x1, y1):
    """Where to ask `synctex edit` about a text box, in synctex space.

    The MIDPOINT of the box, both axes, and that is a measured requirement
    rather than an aesthetic one: probing at the box origin resolved 6 of 9
    fixture rows to the right source line and 2 of them to the wrong FILE,
    because the left edge sits in the margin where the enclosing box belongs
    to a different \\input. The midpoint was 9 of 9.
    """
    return to_synctex(box, (float(x0) + float(x1)) / 2.0,
                      (float(y0) + float(y1)) / 2.0)


def probe_point_at(box, rect, x, y):
    """Where to ask `synctex edit` about a POINT the reader pressed.

    probe_point takes the middle of a box because a target *was* a
    rectangle: which pixel of it had been pressed was unknowable, so the
    safest point in it was the only choice. A press reports itself now, and
    x is the axis where that buys something -- it says which of a row's
    words was meant, and a merged row is a whole line of text wide.

    Two rules, both out of the measurement that put probe_point at the
    middle in the first place. The LEFT EDGE resolved 2 of 9 fixture rows to
    the wrong \\input, because the margin there belongs to an enclosing box,
    so the point is kept off both edges. And y is the row's middle
    regardless of where in the line the press landed: a press's y within one
    line of text distinguishes nothing, while the middle is the value that
    was 9 of 9.
    """
    x0, y0, x1, y1 = (float(v) for v in rect)
    # Never past the middle, so a hairline span cannot invert the clamp.
    inset = min(1.0, (x1 - x0) / 4.0)
    x = min(max(float(x), x0 + inset), x1 - inset)
    return to_synctex(box, x, (y0 + y1) / 2.0)


# ------------------------------------------------- finding the synctex data

def sidecars(pdf_path):
    """Existing `<base>.synctex.gz` / `<base>.synctex` beside a PDF.

    Both forms work, with no flag and no warning -- synctex sniffs the file
    -- so looking only for the compressed one would report "no synctex data"
    to anyone whose build leaves it uncompressed.
    """
    base = os.path.splitext(pdf_path)[0]
    return [p for p in (base + ".synctex.gz", base + ".synctex")
            if os.path.isfile(p)]


def newest_sidecar(pdf_path):
    """The sidecar synctex itself would pick: the most recent one."""
    found = sidecars(pdf_path)
    if not found:
        return None
    return max(found, key=lambda p: _mtime(p))


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


# ---------------------------------- is the SyncTeX data this PDF's? (rule R)
#
# Rule R, his since 2026-11-30: content can prove that the SyncTeX data is
# another build's; time can only suggest it. synctex itself compares nothing
# (the module's head), and three rounds of ordering timestamps -- the PDF's
# against the sidecar's, then against the .dvi's -- each produced a lying
# line: a WSL clock steps back by up to 3.1 s, a DVI route converts for
# seconds AFTER its sidecar is written (15.7 s measured on a fresh build), and
# a copy keeps or drops a stamp at will. So the files' CONTENTS decide, in
# this order (verdict()):
#
#   1. Pages. The sidecar's last sheet is not the PDF's page count: it is
#      another build's, sure. Equal on every fresh build of every route
#      measured, empty and \includepdf pages included.
#   2. Writer. A sidecar written for a .dvi or .xdv (its `Output:` line)
#      beside a PDF whose second line is pdfTeX's or LuaTeX's mark: sure. A
#      converter never writes those marks; the PDF's engine wrote it itself.
#   3. Receipt (Output:pdf). TeX's log beside the sidecar says "Output
#      written on <job>.pdf (N pages, B bytes)." The PDF's first B bytes end
#      exactly in "%%EOF\n", as TeX ends them: the pair is that run's,
#      fresh, and no clock is read (an incremental save after them, ours or
#      another program's, is allowed).
#      They do not: a hedge, because a post-processor or a full save also
#      rewrites the bytes. The premise (a run without -synctex=1 deletes the
#      old sidecar) was measured on TeX Live 2023 only.
#   4. Age, only with no receipt. A sidecar older than the build by more
#      than AGE_HEDGE: a hedge with its age, never a sure line.
#   5. Otherwise nothing is said.
#
# A failed or partial read is never a verdict: it falls to the next arm, or
# says nothing. Every read is a worker's, cached per file version; no tool
# runs. The PDF's head mark and the receipt are read at the build's claim
# and kept with it (viewer.Viewer._build_facts), so PdfPane's own saves
# change nothing.

#: How much older than the build a sidecar may be before the age hedge
#: (rule 4), by its `Output:` kind. TeX writes its own PDF within
#: milliseconds of the sidecar, so 5 s is room for the WSL clock's steps
#: (3.1 s the largest seen). A DVI route's converter writes the PDF after
#: the sidecar, by the conversion's length: the largest fresh gap any round
#: measured was 15.7 s, so a minute (his yes, 2026-11-30).
AGE_HEDGE = {"pdf": 5.0, "dvi": 60.0, "xdv": 60.0}

# The PDF's second line, which no /Producer setting changes: pdfTeX's
# "%PTEX" and LuaTeX's "%LUATEXPDF", each byte + 0x80 (measured on TeX Live
# 2023; dvipdfmx, xdvipdfmx and Ghostscript write marks of their own).
_MARKS = ((b"%\xd0\xd4\xc5\xd8", "pdfTeX"),
          (b"%\xcc\xd5\xc1\xd4\xc5\xd8\xd0\xc4\xc6", "LuaTeX"))
_HEAD = 64

# The receipt, from a WHOLE line only: TeX wraps its log at 79 columns, so
# a long -output-directory path splits the line, and then there is no
# receipt rather than half of one. xelatex writes no byte count, and a DVI
# route's line names the .dvi: neither is a receipt for the PDF.
_RECEIPT = re.compile(rb"^Output written on (.+) \((\d+) pages?, (\d+) "
                      rb"bytes\)\.\r?$", re.M)
_LOG_TAIL = 16384
_OUTPUT = re.compile(rb"^Output:([A-Za-z]+)\r?$", re.M)
_CHUNK = 1 << 20
MATCH, MISMATCH = "match", "mismatch"
# How pdfTeX and LuaTeX end the PDF they write (TeX Live 2023, measured).
_EOF = b"%%EOF\n"
#: The receipt's hedge, and the weakest true thing any stale verdict says.
MAY_NOT_BELONG = "SyncTeX data may not belong to this PDF"

# The forms of a verdict's line (stale_words): a search's note, Find All's
# header, the SyncTeX check's line.
NOTE, LIST, STATUS = "note", "list", "status"

# Per path, the facts of its last version read: (stamp, (facts, inputs)),
# an LRU of _CACHE_MAX versions (the look's verdict cache is this one: one
# entry per sidecar version serves rule R and the look, design findpdf rev
# 3.1, 3.2).
_facts = collections.OrderedDict()
_receipts = collections.OrderedDict()
_CACHE_MAX = 64
# Single flight per version: the reads in progress, path -> (stamp, Event).
# A second asker of the same version waits for the first's read instead of
# inflating the file again (the look and a forward search's rule R at once).
_flights = {}
_facts_lock = threading.Lock()
#: How long a second asker waits for the read in flight (s). A sidecar's
#: inflate is 19-77 ms (measured, ext4); past this the asker reads itself.
FLIGHT_WAIT = 30.0


def _stamp(path):
    try:
        st = os.stat(path)
    except (OSError, ValueError, TypeError):
        return None
    return st.st_mtime_ns, st.st_size


def _keep(cache, path, stamp, value):
    """`value` for `path`'s version `stamp`, the newest of an LRU of
    _CACHE_MAX."""
    cache.pop(path, None)
    cache[path] = (stamp, value)
    while len(cache) > _CACHE_MAX:
        cache.popitem(last=False)


def _held(cache, path, stamp):
    """The cached value of `path`'s version `stamp` (and it the newest
    used), or None."""
    held = cache.get(path)
    if held is None or held[0] != stamp:
        return None
    try:
        cache.move_to_end(path)
    except KeyError:
        pass
    return held[1]


def sidecar_facts(sidecar):
    """(kind, sheets, mtime_ns) of a sidecar, or None: its `Output:` kind
    ("pdf", "dvi", "xdv"), its last sheet, and the stamp's mtime. One
    streamed inflate per version (mtime_ns, size), on a worker: 19 ms at
    241 pages, 77 ms at 961 (measured, ext4). Anything that cannot be read
    whole -- no file, a truncated gzip, no kind, no sheet, a file that moved
    during the read -- is None: nothing is said from it."""
    found = _version(sidecar)
    return found[0] if found is not None else None


def sidecar_inputs(sidecar):
    """The sidecar's Inputs (an Inputs), from the same one pass as
    sidecar_facts -- one inflate per version serves rule R and the look
    (design findpdf rev 3.1, 3.2) -- or None where that pass gives None."""
    found = _version(sidecar)
    return found[1] if found is not None else None


def _version(sidecar):
    """(facts, inputs) of the sidecar's current version, read once per
    version (single flight), or None."""
    stamp = _stamp(sidecar)
    if stamp is None:
        return None
    with _facts_lock:
        held = _held(_facts, sidecar, stamp)
        if held is not None:
            return held
        flight = _flights.get(sidecar)
        if flight is not None and flight[0] == stamp:
            done, mine = flight[1], False
        else:
            done, mine = threading.Event(), True
            _flights[sidecar] = (stamp, done)
    if not mine:
        done.wait(FLIGHT_WAIT)
        with _facts_lock:
            held = _held(_facts, sidecar, stamp)
        if held is not None or done.is_set():
            return held
        # The reader in flight is stuck past the wait: read here too.
    try:
        found = _read_facts(sidecar)
        if found is None or _stamp(sidecar) != stamp:
            return None
        kind, sheets = found[0], found[1]
        inputs = found[2] if len(found) > 2 else None
        value = ((kind, sheets, stamp[0]), inputs)
        with _facts_lock:
            _keep(_facts, sidecar, stamp, value)
        return value
    finally:
        with _facts_lock:
            if _flights.get(sidecar, (None, None))[1] is done:
                del _flights[sidecar]
        done.set()


#: An `Input:<tag>:<name>` line, split at its first two colons.
_INPUT = re.compile(rb"^Input:(\d+):(.*?)\r?$", re.M)
#: The names the look keeps per version (design findpdf rev 3.1, 4.2).
LATEX_EXTENSIONS = (".tex", ".ltx", ".latex", ".dtx")
#: TeX's working folder in a name it was given relatively: `<cwd>/./<rel>`.
_DOT = re.compile(r"[\\/]\.[\\/]")


class Inputs:
    """What a sidecar's `Input:` lines say, for rules L and O (design
    findpdf rev 3.1, 4.1): `names`, the (tag, name) of every Input with a
    LaTeX extension, in Input order; `main`, `Input:1`'s name (the main
    .tex); `cwd`, the prefix before `/./` of the first Input that has one
    (TeX's working folder), or None; `foreign`, a name not in UTF-8 was
    skipped (D-F8)."""

    __slots__ = ("names", "main", "cwd", "foreign")

    def __init__(self, names=(), main=None, cwd=None, foreign=False):
        self.names = tuple(names)
        self.main, self.cwd, self.foreign = main, cwd, foreign

    def __repr__(self):
        return "Inputs(%r, main=%r, cwd=%r, foreign=%r)" % (
            self.names, self.main, self.cwd, self.foreign)


class _InputScan:
    """Collects Inputs from whole lines, chunk by chunk."""

    def __init__(self):
        self.names, self.main, self.cwd = [], None, None
        self.foreign, self.seen = False, set()

    def feed(self, body):
        if b"Input:" not in body:
            return
        for tag, raw in _INPUT.findall(body):
            try:
                name = raw.decode("utf-8")
            except UnicodeDecodeError:
                self.foreign = True
                continue
            tag = int(tag)
            if tag == 1 and self.main is None:
                self.main = name
            if self.cwd is None:
                dot = _DOT.search(name)
                if dot is not None:
                    self.cwd = name[:dot.start()]
            if name.lower().endswith(LATEX_EXTENSIONS) \
                    and (tag, name) not in self.seen:
                self.seen.add((tag, name))
                self.names.append((tag, name))

    def inputs(self):
        return Inputs(self.names, self.main, self.cwd, self.foreign)


def _read_facts(sidecar):
    """(kind, sheets, inputs) by one pass, or None. Whole lines only: the
    bytes after a chunk's last newline wait for the next chunk. The Inputs
    come from the same pass (an `\\include`d file's line comes mid-file,
    so the whole sidecar is streamed anyway)."""
    kind, sheets, carry, content = None, None, b"", False
    scan = _InputScan()
    opener = gzip.open if sidecar.lower().endswith(".gz") else open
    try:
        with opener(sidecar, "rb") as f:
            while True:
                chunk = f.read(_CHUNK)
                if not chunk:
                    break
                buf = carry + chunk
                cut = buf.rfind(b"\n")
                if cut < 0:
                    carry = buf
                    continue
                body, carry = buf[:cut + 1], buf[cut + 1:]
                if kind is None and not content:
                    found = _OUTPUT.search(body)
                    if found:
                        kind = found.group(1).decode("ascii").lower()
                    content = b"Content:" in body
                scan.feed(body)
                last = _last_sheet(body)
                if last is not None:
                    sheets = last
    except (OSError, EOFError, zlib.error, ValueError):
        return None
    if carry:
        scan.feed(carry + b"\n")
    last = _last_sheet(carry + b"\n") if carry else None
    if last is not None:
        sheets = last
    if kind is None or sheets is None:
        return None
    return kind, sheets, scan.inputs()


def _last_sheet(body):
    """The number of the last `{N` line in whole lines `body`, or None."""
    end = len(body)
    while True:
        at = body.rfind(b"\n{", 0, end)
        start = at + 1 if at >= 0 else (0 if body[:1] == b"{" else -1)
        if start < 0:
            return None
        stop = body.find(b"\n", start)
        digits = body[start + 1:stop].rstrip(b"\r")
        if digits.isdigit():
            return int(digits)
        if at < 0:
            return None
        end = at


def head_mark(pdf_path):
    """"pdfTeX" or "LuaTeX" when the PDF's second line is that engine's
    mark, else None (another writer, or a failed read). 64 bytes."""
    try:
        with open(pdf_path, "rb") as f:
            head = f.read(_HEAD)
    except (OSError, ValueError, TypeError):
        return None
    lines = head.splitlines()
    if len(lines) < 2:
        return None
    for mark, name in _MARKS:
        if lines[1].startswith(mark):
            return name
    return None


def log_receipt(pdf_path):
    """B, when TeX's log beside the PDF (`<base>.log`, the job's) says
    "Output written on <this PDF's name> (N pages, B bytes)." on a whole
    line of its last 16 KB; else None. Cached per log version."""
    log = os.path.splitext(pdf_path)[0] + ".log"
    stamp = _stamp(log)
    if stamp is None:
        return None
    held = _receipts.get(log)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(log, "rb") as f:
            f.seek(max(0, stamp[1] - _LOG_TAIL))
            tail = f.read(_LOG_TAIL)
    except (OSError, ValueError):
        return None
    if _stamp(log) != stamp:
        return None
    found = _RECEIPT.findall(tail)
    nbytes = None
    if found:
        name, _pages, written = found[-1]
        name = name.strip(b'"').decode("utf-8", "replace")
        if os.path.normcase(_base_name(name)) == \
                os.path.normcase(os.path.basename(pdf_path)):
            nbytes = int(written)
    _keep(_receipts, log, stamp, nbytes)
    return nbytes


def _base_name(name):
    """The last part of a name TeX wrote, with either slash."""
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def receipt_holds(pdf_path, nbytes, size):
    """Do the first `nbytes` bytes of the PDF (`size` bytes long) end
    exactly as pdfTeX and LuaTeX end a PDF, in b"%%EOF\n" (measured on
    every fixture build; a copy one byte longer, whose byte B is the final
    newline, is not that PDF). None when the read fails. A PDF shorter
    than TeX wrote is not that PDF. The caller holds the claim
    (build_facts)."""
    if size < nbytes:
        return False
    try:
        with open(pdf_path, "rb") as f:
            f.seek(max(0, nbytes - len(_EOF)))
            tail = f.read(min(len(_EOF), nbytes))
    except (OSError, ValueError):
        return None
    return tail == _EOF


def build_facts(pdf_path, claim):
    """(mark, receipt) of the PDF as it is at `claim`: head_mark's answer,
    and MATCH, MISMATCH or None (no receipt, or no read). None while the
    file on disk is not `claim` -- the next build's, or moving."""
    if claim is None or _stamp(pdf_path) != tuple(claim):
        return None
    mark = head_mark(pdf_path)
    nbytes = log_receipt(pdf_path)
    holds = None if nbytes is None \
        else receipt_holds(pdf_path, nbytes, claim[1])
    if _stamp(pdf_path) != tuple(claim):
        return None
    return mark, (None if holds is None else MATCH if holds else MISMATCH)


def verdict(sidecar, pages, built_ns, mark=None, receipt=None):
    """Rule R's verdict on `sidecar` for the PDF on screen: `pages` its page
    count (None: unknown, the pages arm skipped), `built_ns` its build's
    mtime_ns (viewer.build_time's answer: PdfPane's own saves never move
    it), `mark` and `receipt` build_facts' answer for it.

    (stale, said, sure): `said` the line's sentence when stale -- one
    sentence per arm, worded by stale_words -- else why nothing is said,
    for the SyncTeX check. `sure`: content proved it (pages, writer);
    False for every hedge and for fresh; None when the sidecar could not
    be read, so nothing was judged."""
    facts = sidecar_facts(sidecar) if sidecar else None
    if facts is None:
        return False, "the SyncTeX data could not be read whole", None
    kind, sheets, mtime_ns = facts
    if pages and sheets != pages:
        return (True, "SyncTeX data is from another build: %s, this PDF "
                "has %d" % (_pages(sheets), pages), True)
    if kind in ("dvi", "xdv") and mark in ("pdfTeX", "LuaTeX"):
        return (True, "SyncTeX data was made for a DVI build; %s wrote "
                "this PDF" % mark, True)
    if kind == "pdf" and receipt == MATCH:
        return False, "TeX's log says it wrote this PDF", False
    if kind == "pdf" and receipt == MISMATCH:
        return True, MAY_NOT_BELONG, False
    limit = AGE_HEDGE.get(kind)
    if limit is not None and built_ns is not None:
        behind = (int(built_ns) - mtime_ns) / 1e9
        if behind > limit:
            return (True, "SyncTeX data may be from an earlier build: %s "
                    "older than the PDF" % _age(behind), False)
    return False, "nothing shows it is another build's", False


def stale_words(form, stale, said, sure=False):
    """A verdict's words in `form`, the one place every line takes them:
    NOTE, a search's "  (...)" ("" when not stale); LIST, Find All's
    header note; STATUS, the SyncTeX check's line, fresh included. No line
    says "rebuild it": the pages line also shows, truly, while a DVI route
    converts (his wording, 2026-11-30)."""
    if form == STATUS:
        return ("STALE: " if stale and sure else "MAYBE STALE: " if stale
                else "not judged: " if sure is None else "fresh: ") + said
    if not stale:
        return ""
    if form == LIST:
        return "  (%s -- links may be off)" % said
    return "  (%s)" % said


def _pages(n):
    return "%d page%s" % (n, "" if n == 1 else "s")


def _age(seconds):
    """A rough age, for the hedge that a sidecar may be an earlier build's."""
    seconds = max(0.0, float(seconds))
    for size, unit in ((86400.0, "day"), (3600.0, "hour"), (60.0, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return "%d %s%s" % (n, unit, "" if n == 1 else "s")
    return "%d seconds" % int(seconds)


# --------------------------------------------------------- the magic comment

# `% !TEX root = ../main.tex`, in all the spellings the convention allows.
# No package installed here parses these -- LaTeXTools is not present on this
# machine and the built-in LaTeX package has no such code -- so this is
# PdfPane's own dialect, kept deliberately close to the TeXShop original
# rather than claimed to match anyone else's.
_MAGIC = re.compile(r"^\s*%\s*!\s*T[eE]X\s+(root|output_directory)\s*="
                    r"\s*(.+?)\s*$", re.I)

# TeXShop reads the first line only, TeXworks the first few. Twenty is
# generous enough for a file that starts with a licence header and cheap
# enough that it never justifies reading a whole document.
MAGIC_LINES = 20


def magic_comments(text):
    """{'root': ..., 'output_directory': ...} from the head of a .tex."""
    found = {}
    for line in text.splitlines()[:MAGIC_LINES]:
        m = _MAGIC.match(line)
        if m:
            found.setdefault(m.group(1).lower(), m.group(2))
    return found


def resolve_magic(tex_path, text):
    """(root_tex, output_dir) as absolute paths, from a .tex's magic comments.

    Both are relative to the file that declares them, which is the rule every
    editor implements and the only one that makes a shared preamble portable.
    """
    directory = os.path.dirname(os.path.abspath(tex_path))
    found = magic_comments(text)
    root = found.get("root")
    if root:
        root = os.path.normpath(os.path.join(directory, root))
        if not os.path.splitext(root)[1]:
            root += ".tex"
    out = found.get("output_directory")
    if out:
        out = os.path.normpath(os.path.join(directory, out))
    return root, out


def pdf_candidates(tex_path, root=None, output_dir=None, override=None,
                   anchor=None):
    """PDFs that could belong to a .tex, best first, without touching disk.

    Order matters and is the plan's: an explicit setting, then the root
    document's output directory, then the root's own directory, then the
    file's own. Sibling-basename-only is what the prototype did, and it is
    wrong for every multi-file project and every -outdir build.

    `anchor`: the folder a relative `override` is taken from -- the
    project file's, when the value is a .sublime-project's own (design
    findpdf rev 3.1, 5.2, his decision); None takes the .tex's, as before.
    Every caller passes it (resolve_pdf, the .tex's menu row, the forward
    search command, SyncTeX status).
    """
    names = []
    if override:
        # Relative to the anchor: the project file's folder for a
        # .sublime-project's value, so its "build/main.pdf" names one file
        # from every chapter; else the .tex's, the way %!TEX root is.
        # Never the plugin host's working directory, which finds nothing.
        if not os.path.isabs(override):
            override = os.path.join(
                anchor or os.path.dirname(os.path.abspath(tex_path)),
                override)
        names.append(override)
    main = os.path.abspath(root or tex_path)
    base = os.path.splitext(os.path.basename(main))[0] + ".pdf"
    if output_dir:
        names.append(os.path.join(output_dir, base))
    names.append(os.path.join(os.path.dirname(main), base))
    if root:
        own = os.path.splitext(os.path.abspath(tex_path))[0] + ".pdf"
        names.append(own)
    seen, out = set(), []
    for name in names:
        name = os.path.normpath(name)
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


#: The longest PDF name the .tex's menu row shows ("Show this line in
#: <name>", design openinpdf rev 3, section 3): past it the middle folders
#: give way to an ellipsis, never the leaf.
MENU_NAME_MAX = 60

#: How far up a name relative to the .tex's folder may climb before the row
#: shows the absolute path instead: `../../main.pdf` is still read at a
#: glance, a third `../` is a count, not a name.
MENU_NAME_CLIMB = 2

#: The one character the cap puts in place of the folders it drops; it
#: renders in a menu row on 4215 and 4213 (rig J-I).
ELLIPSIS = u"…"


def menu_name(pdf, tex, pathmod=os.path):
    """How the .tex's menu row names `pdf`, the PDF its click will use.

    The path relative to `tex`'s folder, written with "/" (as a LaTeX
    writer spells `build/main.pdf` and `% !TEX root = ../main.tex`), when
    one exists and climbs at most MENU_NAME_CLIMB folders; else the
    absolute path -- never a bare leaf (attack M1: two PDFs of one name in
    two places would read the same). Another drive, another share, `\\\\wsl$`
    against `\\\\wsl.localhost` and another distribution have no relative
    path (relpath raises), so they are absolute. Capped at MENU_NAME_MAX:
    the drive or `\\\\server\\share` (or the root), the ellipsis, the leaf's
    folder and the leaf; the leaf is never cut (M11). `pathmod`: os.path,
    or ntpath / posixpath where a probe asks for the other system's rules.
    Pure: it touches no file."""
    try:
        relative = pathmod.relpath(pdf, pathmod.dirname(tex))
    except ValueError:
        relative = None
    if relative is not None:
        parts = relative.split(pathmod.sep)
        climbs = 0
        while climbs < len(parts) and parts[climbs] == pathmod.pardir:
            climbs += 1
        if climbs <= MENU_NAME_CLIMB and climbs < len(parts):
            return _capped("/".join(parts), "", "/")
    absolute = pathmod.normpath(pdf)
    drive, rest = pathmod.splitdrive(absolute)
    head = drive + pathmod.sep if drive else (
        pathmod.sep if rest.startswith(pathmod.sep) else "")
    return _capped(absolute, head, pathmod.sep)


def _capped(name, head, sep):
    """`name` within MENU_NAME_MAX: `head`, the ellipsis, the leaf's folder
    and the leaf; `head`, the ellipsis and the leaf where even that is too
    long; the leaf whole whatever its length."""
    if len(name) <= MENU_NAME_MAX:
        return name
    parts = [p for p in name[len(head):].split(sep) if p]
    leaf = parts[-1] if parts else name
    folder = parts[-2] if len(parts) > 1 else ""
    if folder:
        shorter = head + ELLIPSIS + sep + folder + sep + leaf
        if len(shorter) <= MENU_NAME_MAX:
            return shorter
    return head + ELLIPSIS + sep + leaf


def input_path(record_path, pdf_path):
    """A usable path for an `Input:` field, or None.

    The field is the path recorded at BUILD time, complete with the `/./`
    segment synctex leaves in it, and it points wherever the document was
    compiled -- which need not be where it is being read. Two cases, and
    they pull in opposite directions:

      - A project that exists twice on the machine (a second checkout, a
        backup, a synced folder) has BOTH paths present, and the recorded
        one belongs to the other copy. Clicking a line then opens a file the
        reader is not looking at, at the right line, with nothing to say so;
        edits go to the wrong tree and never appear in the PDF.
      - A project whose sources sit beside the PDF but in another directory
        (`chapters/one.tex`, `build/main.pdf`) has no sibling at all, and the
        recorded path is the only answer.

    So the document being read wins when both exist, and the recorded path
    is used when it is inside the PDF's own tree or when nothing else is.
    """
    if not record_path:
        return None
    candidate = os.path.normpath(record_path)
    pdf_dir = os.path.dirname(os.path.abspath(pdf_path))
    if os.path.isfile(candidate) and _within(candidate, pdf_dir):
        return candidate
    sibling = os.path.join(pdf_dir, os.path.basename(candidate))
    if os.path.isfile(sibling):
        return sibling
    if os.path.isfile(candidate):
        return candidate
    return None


def _within(path, directory):
    """Is `path` inside `directory`? Case-folded, because Windows is."""
    path = os.path.normcase(os.path.abspath(path))
    directory = os.path.normcase(os.path.abspath(directory))
    return path == directory or path.startswith(directory + os.sep)


def view_argument(line, column, tex_path):
    r"""The `-i` argument: exactly three colon-separated fields.

    The documented fourth field, a page hint, is not implemented in 1.5 --
    passing it makes synctex read `<hint>:<file>` as the filename and answer
    "No tag for" every time, silently. Lines are 1-based here and in
    Sublime's ENCODED_POSITION, but 0-based in view.rowcol(), which is where
    the conversion belongs, not here.

    **The path is passed through untouched, and that is load-bearing.** By
    the time it arrives it may already have been translated for the other
    side of a WSL boundary -- `/mnt/c/Users/...` -- and on Windows
    `os.path` is `ntpath`, whose normpath turns that into
    `\mnt\c\Users\...`. synctex then answers "No tag for" for a file it
    knows perfectly well, with exit 0, and a forward search does nothing
    with no error anywhere. Normalise the host path before translating it;
    never after.
    """
    return "%d:%d:%s" % (max(1, int(line)), max(0, int(column)), tex_path)


def edit_argument(page, x_pt, y_pt, pdf_path):
    """The `-o` argument for inverse search: page:x:y:pdf, one argv element.

    synctex splits it on colons, so a colon in the directory name would
    break it. That is a real path on Windows (`C:\\...`) and unreachable
    through WSL, where the same file is `/mnt/c/...`; the caller passes
    whichever side its synctex runs on.
    """
    return "%d:%.6f:%.6f:%s" % (max(1, int(page)), float(x_pt), float(y_pt),
                                pdf_path)


# ------------------------------------- which build lists a .tex (findpdf)
#
# Design findpdf rev 3.1 (~/.claude-scratch/pdfpane/findpdf/design.md),
# sections 2 and 4: a build lists a .tex only when one of its Inputs names
# that very file -- exact identity, never a name alone (his "simplify",
# 2026-12-08). Every path that enters a comparison is respelled first, so
# `\\wsl$` and `\\wsl.localhost` never read as two files.

_WSL_PREFIX = re.compile(r"^[\\/]{2}(?:wsl\$|wsl\.localhost)[\\/]([^\\/]+)",
                         re.I)
_DRIVE = re.compile(r"^([A-Za-z]):(?=[\\/]|$)")
_MNT = re.compile(r"^/mnt/([A-Za-z])(?:/(.*))?$", re.S)
_ON_WINDOWS = sys.platform == "win32"

LISTS, UNKNOWN, NOT_LISTED = "lists", "unknown", "not"
PRESENT, GONE = "present", "gone"


def respell(path):
    r"""`path` as every comparison takes it (design findpdf rev 3.1, 2):
    `\\?\` dropped, `\\wsl$\` written `\\wsl.localhost\` with the
    distribution's name casefolded (WSL ignores its case), the drive letter
    uppercased. Pure: string work only, on every platform."""
    if not path:
        return path
    if path[:8].upper() == "\\\\?\\UNC\\":
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    unc = _WSL_PREFIX.match(path)
    if unc is not None:
        return "\\\\wsl.localhost\\" + unc.group(1).casefold() + \
            path[unc.end():]
    drive = _DRIVE.match(path)
    if drive is not None:
        return drive.group(1).upper() + path[1:]
    return path


def _raw_absolute(name):
    """Is an Input name absolute as written: `/…`, `X:/…`, `\\…`?"""
    return name.startswith(("/", "\\")) or bool(_DRIVE.match(name))


def input_host_path(name, sidecar, windows=None):
    r"""An Input's name on this host by from_tool's native R-MAP rules
    (design findpdf rev 3.1, 4.2 step 2), or None (unmapped: skipped). On
    Windows `/mnt/<l>/…` is `<L>:\…`; any other `/…` in a sidecar inside
    WSL's <D> is `\\wsl.localhost\<D>\…`; `X:/…` stays. Off Windows an
    absolute `/…` stays. A relative name is None: abspath would take it
    from the plugin host's own folder (check class 3 #3). Pure."""
    if not name:
        return None
    windows = _ON_WINDOWS if windows is None else windows
    if not windows:
        return name if name.startswith("/") else None
    mnt = _MNT.match(name)
    if mnt is not None:
        return "%s:\\%s" % (mnt.group(1).upper(),
                            (mnt.group(2) or "").replace("/", "\\"))
    if _DRIVE.match(name):
        return name
    if name.startswith("/"):
        unc = _WSL_PREFIX.match(respell(sidecar or ""))
        if unc is None:
            return None
        return "\\\\wsl.localhost\\%s%s" % (unc.group(1),
                                            name.replace("/", "\\"))
    return None


def host_normal(path, pathmod=os.path):
    """A mapped path respelled, `./` and `//` dropped and `..` resolved
    lexically (the host path module's normpath; D-F9)."""
    path = pathmod.normpath(respell(path))
    if path.startswith("//") and not path.startswith("///") \
            and pathmod.sep == "/":
        path = path[1:]             # POSIX keeps a leading '//'
    return path


def _names(a, b, pathmod):
    """names_the_pdf on two respelled paths, under `pathmod`."""
    return savenet.names_the_pdf(a, b, path=pathmod)


def input_names(name, tex, sidecar, pathmod=os.path, windows=None,
                names=None):
    """Rule L for one Input (design findpdf rev 3.1, 4.2): LISTS when its
    name, mapped and normalised, is the respelled .tex `tex` by
    names_the_pdf ("exact" or "same file"); UNKNOWN when names_the_pdf
    answers "folded" (a listing failed); NOT_LISTED otherwise, a relative or
    unmapped name included."""
    if not _raw_absolute(name):
        return NOT_LISTED
    mapped = input_host_path(name, sidecar, windows)
    if mapped is None:
        return NOT_LISTED
    answer = (names or (lambda a, b: _names(a, b, pathmod)))(
        host_normal(mapped, pathmod), tex)
    if answer in ("exact", "same file"):
        return LISTS
    return UNKNOWN if answer == "folded" else NOT_LISTED


def input_lists(inputs, tex, sidecar, pathmod=os.path, windows=None,
                names=None):
    """Rule L for a build: LISTS when one of its Inputs names the
    respelled .tex `tex`; else UNKNOWN when one could not be decided; else
    NOT_LISTED. `inputs` None (the sidecar unread) is UNKNOWN."""
    if inputs is None:
        return UNKNOWN
    tex = host_normal(tex, pathmod)
    verdict = NOT_LISTED
    for _tag, name in inputs.names:
        said = input_names(name, tex, sidecar, pathmod, windows, names)
        if said == LISTS:
            return LISTS
        if said == UNKNOWN:
            verdict = UNKNOWN
    return verdict


def main_path(inputs, sidecar, pathmod=os.path, windows=None):
    """Rule O's main file (design findpdf rev 3.1, 4.3): `Input:1`, mapped
    and normalised when absolute; a relative one joined to TeX's working
    folder, the mapped prefix before `/./` of the first Input that has one.
    None (unknown): no Input:1, a relative one with no such Input, or a
    name that does not map."""
    if inputs is None or not inputs.main:
        return None
    main = inputs.main
    if _raw_absolute(main):
        mapped = input_host_path(main, sidecar, windows)
        return host_normal(mapped, pathmod) if mapped is not None else None
    if inputs.cwd is None:
        return None
    folder = input_host_path(inputs.cwd, sidecar, windows)
    if folder is None:
        return None
    return host_normal(pathmod.join(folder, main), pathmod)


def main_state(main, stat=None, scandir=None, pathmod=os.path):
    """Rule O's judgement of a main file (4.3 step 3): PRESENT when its
    stat succeeds; GONE only with proof -- the stat raises
    FileNotFoundError AND its own folder lists; UNKNOWN otherwise (None,
    offline, WSL down, a folder that moved away)."""
    if not main:
        return UNKNOWN
    stat, scandir = stat or os.stat, scandir or os.scandir
    try:
        stat(main)
        return PRESENT
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return UNKNOWN
    try:
        with scandir(pathmod.dirname(main)):
            pass
    except (OSError, ValueError):
        return UNKNOWN
    return GONE


def _light(path):
    r"""A mapped path with only `./` and `//` dropped: no `..` resolution,
    no case fold (4.4 step 1)."""
    lead = ""
    if path.startswith(("\\\\", "//")):
        lead, path = path[:2], path[2:]
    path = re.sub(r"(?:(?<=[\\/])|^)\.(?:[\\/]|$)", "", path)
    return lead + re.sub(r"([\\/])[\\/]+", r"\1", path)


def _fold_root(path):
    r"""The drive letter and a WSL distribution's name case folded, the
    rest as it is (4.4 step 1's comparison)."""
    path = respell(path)
    unc = _WSL_PREFIX.match(path)
    if unc is not None:
        return path[:unc.end()].casefold() + path[unc.end():]
    return path


def jump_spelling(inputs, tex, tool_tex, sidecar, pathmod=os.path,
                  windows=None, names=None):
    """The `-i` path of a forward search (design findpdf rev 3.1, 4.4):
    `tool_tex` (today's argument, to_tool's) when an Input, mapped with
    only `./` and `//` dropped, already equals the respelled .tex -- synctex
    answers it, and its own choice among duplicate Inputs is kept (C1-3
    T2); else the LITERAL name of the first Input, in Input order, that
    rule L matches -- a `\\input{../…}` file and a case alias then land;
    else `tool_tex`. `tex` is the host path."""
    if inputs is None:
        return tool_tex
    plain = _fold_root(tex)
    for _tag, name in inputs.names:
        mapped = input_host_path(name, sidecar, windows) \
            if _raw_absolute(name) else None
        if mapped is not None and _fold_root(_light(mapped)) == plain:
            return tool_tex
    exact = host_normal(tex, pathmod)
    for _tag, name in inputs.names:
        if input_names(name, exact, sidecar, pathmod, windows,
                       names) == LISTS:
            return name
    return tool_tex


#: A main file's head (design findpdf rev 3.1, 2): `\documentclass` at a
#: line's start in the first 4 KB, comment lines skipped.
MAIN_HEAD = 4096


def is_main_file(head):
    r"""Does a .tex's head (its first 4 KB) make it a main file: a line
    that starts, after blanks, with `\documentclass`? A comment line
    (`%` first) never does (D-F12: one past 4 KB is not seen)."""
    for line in (head or "")[:MAIN_HEAD].splitlines():
        line = line.lstrip()
        if line.startswith("%"):
            continue
        if line.startswith("\\documentclass"):
            return True
    return False
