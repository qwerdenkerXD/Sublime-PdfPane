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

import os
import re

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


def record_rect(record, box, width_px):
    """A view record -> (x, y, w, h) in image pixels, or None if degenerate.

    Pixels are rendered points scaled by width_px / box.w_pt, and pixels map
    1:1 to layout units, so this is directly a band.
    """
    rect = record_box(record, box)
    if rect is None or width_px <= 0:
        return None
    scale = float(width_px) / box.w_pt
    x0, y0, x1, y1 = rect
    return x0 * scale, y0 * scale, (x1 - x0) * scale, (y1 - y0) * scale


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


# A rebuild writes the PDF and the synctex file within the same second, and
# a copied tree can reorder them by a filesystem tick, so a small slack
# keeps a fresh build from being called stale. Anything older than this is a
# real rebuild that did not pass -synctex=1.
STALE_SLACK = 2.0


def staleness(pdf_path, sidecar=None, built=None):
    """(is_stale, seconds_behind) for a PDF's synctex data.

    synctex compares nothing at all: pairing a rebuilt document's PDF with
    its previous synctex file returned the wrong page for the fixture, with
    exit 0 and no warning. So this is a correctness check, not a nicety --
    but a warning rather than a refusal, because a reader whose build system
    is one step behind still wants the approximate jump.

    `built` is the time of the build the PDF comes from, mtime_ns, as
    viewer.build_time answers it -- every caller passes that answer (find-
    all 0.7, B13) -- which the sidecar is compared with when it is known:
    PdfPane's own save of the reader's marks moves the PDF's mtime and is
    no build, and against the mtime the build's own sidecar read as stale
    after every such save (find-all ID-6). None: the PDF's mtime as it is
    now.
    """
    sidecar = sidecar or newest_sidecar(pdf_path)
    if not sidecar:
        return False, 0.0
    when = built / 1e9 if built is not None else _mtime(pdf_path)
    behind = when - _mtime(sidecar)
    return behind > STALE_SLACK, behind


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


def pdf_candidates(tex_path, root=None, output_dir=None, override=None):
    """PDFs that could belong to a .tex, best first, without touching disk.

    Order matters and is the plan's: an explicit setting, then the root
    document's output directory, then the root's own directory, then the
    file's own. Sibling-basename-only is what the prototype did, and it is
    wrong for every multi-file project and every -outdir build.
    """
    names = []
    if override:
        # Relative to the .tex, the way %!TEX root is: the natural thing to
        # put in a .sublime-project is "build/main.pdf", and resolving that
        # against the plugin host's working directory finds nothing.
        if not os.path.isabs(override):
            override = os.path.join(os.path.dirname(os.path.abspath(tex_path)),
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
