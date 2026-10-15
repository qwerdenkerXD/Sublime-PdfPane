"""The page a print opens in the browser, and the small rules around it.

Printing works the way Sublime's own File > Print does (Default's
html_print): a page is written to a temp folder and opened in the browser,
whose print dialog does the printer, the range, the copies and the preview.
What PdfPane's page holds is the PDF's PAGES, drawn at print resolution --
one sheet per page at its own size, with no margin and no scaling.

The page opens before its images exist. `state.js` says which pages are
ready, and the page polls it by script tag (a file: page cannot fetch); an
image gets its `src` only once its page is listed done, and the dialog is
called only when every chosen page is in. A cancelled or failed job, and a
folder the sweep has cleared, show a line and never print.

Also here, because they are rules and want tests: the range the prompt
accepts, the disk estimate it shows, and which folders the sweep may delete
and what inside them. No `sublime` import (tests/run.py, PURE_MODULES).
"""

import html as _html
import json
import ntpath
import os
import posixpath
import re
import stat
import urllib.parse

# The browser tab's title, after the document's stem. The document's name
# is in no PATH anywhere (see JOB_PREFIX): only here, escaped.
TITLE_SUFFIX = " (printout)"

# What the job folder and its files are called. No document name in any of
# them: a folder in ~/Downloads or %TEMP% outlives the job, and the sweep
# tells ours from everything else by these names alone.
JOB_PREFIX = "pdfpane-print-"
MARKER = "pdfpane-print.json"
STATE = "state.js"
STATE_TMP = "state.tmp"
PAGE = "print.html"
SOURCE = "source.pdf"

# Every name a job can leave behind. The sweep unlinks these and nothing
# else; a folder that holds anything more stays.
_OURS = re.compile(r"^(?:print\.html|state\.js|state\.tmp|source\.pdf|"
                   r"pdfpane-print\.json|"
                   r"page-\d{4,}\.(?:jpg|png|part|pnm)|"
                   r"chunk-\d+\.pdf|chunk-\d+-\d+\.png)$")

# How old a job folder must be before the sweep may take it: an hour, and
# the sweep after a job is armed for a minute more than that.
SWEEP_AGE = 3600.0

# Bytes per pixel on disk, for the estimate the range prompt shows: a
# MuPDF page is a JPEG at q95, a Poppler page a PNG.
BYTES_PER_PIXEL = {"jpg": 0.5, "png": 3.0}

# What the bar over the sheets says, and what replaces the sheets when the
# job will not print. The texts are pinned by tests/test_printout.py.
CANCELLED_TEXT = "Printing was cancelled in Sublime Text."
FAILED_TEXT = "PdfPane could not prepare these pages: "
CLEARED_TEXT = "These pages were cleared. Print again from Sublime Text."
PREPARING_TEXT = "Preparing page %s of %s…"


def page_file(page, ext):
    """The file a page's image is written to: page-0007.jpg.

    By DOCUMENT page number, which is how `mutool draw -o page-%04d` names
    its output, gaps in a range included.
    """
    return "page-%04d.%s" % (page, ext)


def page_url(path, windows=None):
    """The file: URL the browser is handed for print.html.

    What Default's html_print does with pathlib's as_uri, written out so
    that both platforms' answers can be pinned on either (tests T3), and
    because PurePath.as_uri is deprecated from Python 3.14. A local drive
    is file:///C:/..., a share is file://host/share/...; every byte outside
    the unreserved set and "/" is percent-encoded in UTF-8, so a space, a
    "#", a "%" and a user folder named Jürgen all survive the trip.
    """
    if windows is None:
        windows = os.name == "nt"
    if windows:
        drive, rest = ntpath.splitdrive(path)
        rest = rest.replace("\\", "/")
        if len(drive) == 2 and drive[1] == ":":
            prefix, tail = "file:///" + drive, rest
        elif drive:
            prefix, tail = "file:", drive.replace("\\", "/") + rest
        else:
            prefix, tail = "file://", rest
    else:
        prefix, tail = "file://", posixpath.normpath(path)
    return prefix + urllib.parse.quote(tail, safe="/", encoding="utf-8",
                                       errors="surrogateescape")


def title(stem):
    return stem + TITLE_SUFFIX


def _pt(value):
    return ("%.3f" % value).rstrip("0").rstrip(".")


# The page's own script. The JS pads a page number the way "%04d" does --
# at least four digits, more when the number has them.
_SCRIPT = r"""
var sheets = {}, order = [], loaded = {}, finished = false, polls = 0;
document.querySelectorAll('.sheet').forEach(function (s) {
  var n = +s.getAttribute('data-page'); sheets[n] = s; order.push(n);
});
function pad(n) { var s = String(n); while (s.length < 4) s = '0' + s; return s; }
function say(text) { document.getElementById('note').textContent = text; }
function missing(n) { sheets[n].className = 'sheet missing'; loaded[n] = true; }
function pdfpanePrint(s) {
  if (finished) return;
  if (s.state === 'cancelled' || s.state === 'failed') {
    finished = true; document.body.className = 'over';
    say(s.state === 'cancelled' ? CANCELLED : FAILED + s.reason);
    return;
  }
  s.done.forEach(function (n) {
    var sheet = sheets[n]; if (!sheet) return;
    var img = sheet.querySelector('img');
    if (!img.getAttribute('src')) {
      img.onload = function () { loaded[n] = true; check(s); };
      img.onerror = function () { missing(n); check(s); };
      img.setAttribute('src', 'page-' + pad(n) + '.' + EXT);
    }
  });
  Object.keys(s.failed).forEach(function (n) { if (sheets[n]) missing(+n); });
  say(PREPARING.replace('%s', s.done.length + Object.keys(s.failed).length)
               .replace('%s', order.length));
  check(s);
}
function check(s) {
  if (finished || s.state !== 'done') return;
  for (var i = 0; i < order.length; i++) if (!loaded[order[i]]) return;
  finished = true; document.body.className = 'ready'; say(''); window.print();
}
function poll() {
  if (finished) return;
  var el = document.createElement('script');
  el.src = 'state.js?' + (polls++);
  el.onload = function () { el.remove(); setTimeout(poll, 300); };
  el.onerror = function () {
    el.remove(); finished = true; document.body.className = 'over';
    say(CLEARED);
  };
  document.head.appendChild(el);
}
poll();
"""

_CSS = """html, body { margin: 0; padding: 0; }
.sheet { position: relative; overflow: hidden; break-inside: avoid; background: #fff; }
.sheet + .sheet { break-before: page; }
.sheet img { display: block; width: 100%; height: 100%; }
.sheet.missing img { display: none; }
.sheet.missing::after { content: attr(data-missing); position: absolute; left: 0; right: 0; top: 45%;
  text-align: center; font: 10pt sans-serif; color: #888; }
#note { position: sticky; top: 0; z-index: 1; padding: 6px 12px; font: 13px sans-serif; color: #eee; background: #555; }
#note:empty { display: none; }
body.over .sheet { display: none; }
@media screen { body { background: #777; } .sheet { margin: 12px auto; box-shadow: 0 1px 4px #0006; } }
@media print { #note { display: none; } body { background: none; } }"""


def build(stem, sheets, ext):
    """print.html for `sheets`, [(page, w_pt, h_pt)] in the order chosen.

    One `<div class="sheet">` per page, sized in points, on a named @page of
    its own size with no margin -- Chromium then prints one sheet per page
    at that size (measured: boxes within 0.47 pt on verify.pdf), and
    `margin: 0` beats the dialog's default margin. `ext` is the image type
    the backend writes, jpg or png.
    """
    sizes = []
    for _page, w, h in sheets:
        key = (_pt(w), _pt(h))
        if key not in sizes:
            sizes.append(key)
    css = ["@page { margin: 0; }"]
    css += ["@page s%d { size: %spt %spt; margin: 0; }" % (i, w, h)
            for i, (w, h) in enumerate(sizes)]
    css.append(_CSS)
    body = ['<div id="note">%s</div>'
            % _html.escape(PREPARING_TEXT % (0, len(sheets)))]
    for page, w, h in sheets:
        k = sizes.index((_pt(w), _pt(h)))
        body.append('<div class="sheet" data-page="%d" style="page: s%d; '
                    'width: %spt; height: %spt;" data-missing="page %d could '
                    'not be drawn"><img alt=""></div>'
                    % (page, k, _pt(w), _pt(h), page))
    script = ("var EXT = %s, CANCELLED = %s, FAILED = %s, CLEARED = %s, "
              "PREPARING = %s;" % tuple(json.dumps(s) for s in (
                  ext, CANCELLED_TEXT, FAILED_TEXT, CLEARED_TEXT,
                  PREPARING_TEXT)))
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            "<title>%s</title>\n<style>\n%s\n</style></head><body>\n%s\n"
            "<script>%s\n%s</script></body></html>\n"
            % (_html.escape(title(stem)), "\n".join(css), "\n".join(body),
               script, _SCRIPT))


def state(done, failed, total, st, reason=""):
    """state.js: pdfpanePrint({...}).

    `done` is the document pages whose image is in place, `failed` maps a
    page that could not be drawn to why, `st` is running, done, cancelled
    or failed, and `reason` says why a job failed.
    """
    return "pdfpanePrint(%s);\n" % json.dumps({
        "done": list(done),
        "failed": dict((str(k), v) for k, v in failed.items()),
        "total": total, "state": st, "reason": reason})


# ------------------------------------------------------------ the range

RANGE_HINT = "PdfPane: pages look like 3, 5-7 or all"

_PART = re.compile(r"^\s*(\d*)\s*(-?)\s*(\d*)\s*$")


def parse_pages(text, count):
    """The pages a range names, ascending and each once, or None.

    `3`, `3-5`, `-5` (from the first), `7-` (to the last), `1,3,7-9` and
    `all`; an empty answer is all as well, since the prompt says Enter
    prints all. Page 0, a page past the last, a range that runs backwards
    and anything else that is not this form is None, and the prompt asks
    again -- a print of pages nobody named is worse than a second question.
    """
    text = (text or "").strip().lower()
    if text in ("", "all"):
        return list(range(1, count + 1))
    chosen = set()
    for part in text.split(","):
        m = _PART.match(part)
        if not m or not (m.group(1) or m.group(3)):
            return None
        first, dash, last = m.groups()
        if not dash:
            if not first or last:
                return None
            lo = hi = int(first)
        else:
            lo = int(first) if first else 1
            hi = int(last) if last else count
        if lo < 1 or hi > count or lo > hi:
            return None
        chosen.update(range(lo, hi + 1))
    return sorted(chosen)


def estimate_mb(pixels, ext):
    """What the chosen pages take on disk, in whole MB, rounded up.

    `pixels` is the pages' raster sizes summed; a JPEG at q95 comes to about
    half a byte a pixel, a PNG to about three.
    """
    size = pixels * BYTES_PER_PIXEL[ext]
    return int(-(-size // (1024 * 1024)))


# ------------------------------------------------------------- the sweep

def is_ours(name):
    """Is `name` a file a print job writes?"""
    return bool(_OURS.match(name))


def real_dir(st):
    """Does this lstat() result show a real directory?

    Not a symlink and not a Windows junction or other reparse point: the
    sweep deletes inside what it enters, so it must never be led out of the
    folder it lists.
    """
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return False
    return not (getattr(st, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def sweep_choice(name, st, has_marker, now, running):
    """May the sweep take this entry of the temp folder?

    Only when all of these hold: a real directory (real_dir), named like
    ours, holding our marker, untouched for an hour, and not the job that
    is running now (`running` is its folder's name, or None).
    """
    return (name.startswith(JOB_PREFIX) and name != running
            and real_dir(st) and has_marker
            and now - st.st_mtime > SWEEP_AGE)


def sweep_folder(folder, now, running=None):
    """Delete our job folders in `folder` that sweep_choice allows.

    Lists `folder` once, without recursion. Inside a chosen folder it
    unlinks only our names, never following a link, the marker last so a
    folder interrupted half way is still recognisably ours, and then
    removes the folder. A folder holding anything foreign keeps all of it,
    and says so once. Returns the console lines; never raises.
    """
    lines = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return lines
    for name in names:
        if not name.startswith(JOB_PREFIX):
            continue
        job = os.path.join(folder, name)
        try:
            st = os.lstat(job)
            if not real_dir(st):
                continue
            has_marker = stat.S_ISREG(os.lstat(os.path.join(job, MARKER))
                                      .st_mode)
        except OSError:
            continue
        if not sweep_choice(name, st, has_marker, now, running):
            continue
        try:
            inside = sorted(os.listdir(job))
        except OSError:
            continue
        foreign = []
        for entry in inside:
            try:
                regular = stat.S_ISREG(os.lstat(os.path.join(job, entry))
                                       .st_mode)
            except OSError:
                regular = False
            if not (regular and is_ours(entry)):
                foreign.append(entry)
        if foreign:
            lines.append("PdfPane: left %s in place -- it holds %s, which "
                         "printing did not write" % (job, foreign[0]))
            continue
        # The marker last: a sweep cut short leaves a folder that is still
        # recognisably ours for the next one.
        for entry in sorted(inside, key=lambda e: e == MARKER):
            try:
                os.unlink(os.path.join(job, entry))
            except OSError:
                pass
        try:
            os.rmdir(job)
        except OSError:
            pass
    return lines
