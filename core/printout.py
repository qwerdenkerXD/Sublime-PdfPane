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
import os
import re
import stat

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
# The print chain's copy written whole, beside it, when mutool will not add
# to the copy because it had to repair it (renderer._SAVE_COPY_JS; C-L8).
REWRITTEN = "rewritten.pdf"

# Every name a job can leave behind. The sweep unlinks these and nothing
# else; a folder that holds anything more stays.
_OURS = re.compile(r"^(?:print\.html|state\.js|state\.tmp|source\.pdf|"
                   r"rewritten\.pdf|"
                   r"pdfpane-print\.json|pdfpane-print\.lock|"
                   r"page-\d{4,}\.(?:jpg|png|part|pnm)|"
                   r"chunk-\d+\.pdf|chunk-\d+-\d+\.png)$")

# A job's own record, in its marker: when it was made (a nanosecond stamp,
# which orders jobs -- never a file's mtime), whether it finished, and the
# WSL-side folder its intermediates went to, if any.
MARKER_LIMIT = 4096

# Bytes per pixel on disk, for the estimate the range prompt shows and the
# free space a job asks for: a MuPDF page is a JPEG at q95, a Poppler page
# a PNG. Measured at 300 dpi (2026-10-16): JPEG 0.017 B/px on verify.pdf,
# 0.081 on the 338-page fixture (219 MB; its worst page 0.18), 0.07-0.13 on
# slides, a scan and a photograph; PNG 0.007-0.046. So a typical document,
# not the worst page: a page of text takes less, a photograph more.
BYTES_PER_PIXEL = {"jpg": 0.1, "png": 0.05}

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

RANGE_HINT = "PdfPane: pages look like 3, 5-7 or all, from 1 to %d"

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

    `pixels` is the pages' raster sizes summed; see BYTES_PER_PIXEL for
    what a pixel costs, measured.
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


def marker_text(created, state="running", scratch=None, instance=None):
    """What the marker says: a job's own record (see MARKER_LIMIT), with
    the Sublime instance that made it (instance_lock)."""
    record = {"pdfpane": "print", "created": created, "state": state}
    if scratch:
        record["scratch"] = scratch
    if instance:
        record["instance"] = instance
    return json.dumps(record)


# ------------------------------------------------- whose folder it is
#
# Two Sublimes can share one temp folder (his main one and the dev rig's
# portable one do), and a sweep must never take a print another one is
# running or may still be showing. So ownership is by construction, with
# OS locks the OS lets go of when a process dies, crashed or not:
#
#   - each Sublime instance (plugin host process) holds the lock on its own
#     instance lock file in the temp folder for as long as it lives, and
#     every job's marker names that instance;
#   - each job holds the lock on its own folder's lock file for as long as
#     it runs, and lets go before it cleans up after itself.
#
# A sweep takes only its own instance's finished folders (by the
# keep-the-most-recent rule) and every folder of a DEAD instance -- one
# whose lock it can take -- and never a folder whose job lock is held.

JOB_LOCK = "pdfpane-print.lock"
INSTANCE_PREFIX = "pdfpane-instance-"
_INSTANCE_LOCK = re.compile(r"^pdfpane-instance-([0-9a-f]{16})\.lock$")

# False keeps one most recent finished print for ALL instances together
# rather than one each: the one line "overall" would change.
PER_INSTANCE = True


def new_instance_id():
    return os.urandom(8).hex()


def instance_lock_path(folder, instance):
    return os.path.join(folder, "%s%s.lock" % (INSTANCE_PREFIX, instance))


def hold_lock(path, create=True, nt=None):
    """Take the OS lock on `path` without waiting; returns the open file,
    which holds it until closed (or the process dies). OSError when another
    holder has it -- another process, or this one through another open --
    and FileNotFoundError when there is no such file and not `create`.

    fcntl.flock on Linux and macOS, msvcrt.locking on its first byte on
    Windows (`nt` overrides which, for the tests)."""
    f = open(path, "a+b" if create else "r+b")
    try:
        if os.name == "nt" if nt is None else nt:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        f.close()
        raise
    return f


def hold_instance(folder, nt=None):
    """(id, open file) for this Sublime instance: a new id whose lock file
    in `folder` it holds. The file is checked to be the one at its path
    once locked -- a sweep may have just removed a dead one's of that name,
    which a random id makes all but impossible -- and taken anew if not."""
    for _attempt in range(5):
        instance = new_instance_id()
        path = instance_lock_path(folder, instance)
        try:
            f = hold_lock(path, nt=nt)
        except OSError:
            continue
        if _is_at(path, f):
            return instance, f
        f.close()
    raise OSError("no instance lock could be taken in %s" % folder)


def _is_at(path, held):
    """Is the file at `path` the one the open file `held` is?"""
    try:
        here, mine = os.stat(path), os.fstat(held.fileno())
    except (OSError, ValueError):
        return False
    return (here.st_dev, here.st_ino) == (mine.st_dev, mine.st_ino)


def let_go_own_lock(held, nt=None):
    """The holder's let-go of its own lock (`held`, open and locked by
    hold_lock): the lock goes, and the file with it. True if the file went.

    On POSIX the holder unlinks the file while it still holds it, then
    closes it. It never lets go first and takes the lock again, as
    remove_dead_lock would: a fork in flight in any thread of this process
    (a tool being started) holds a copy of `held` until its child execs,
    and a flock belongs to what the copies share -- so that second take is
    refused and the file stays (boot_probe rm-print-disable's flake, traced
    2026-12-13; renderer._drop_scratch's lock, 2026-11-23). A prober that
    opened the path just before the unlink has the unlinked file: held
    while we hold it, free after -- a dead one's, which it is -- and its
    own unlink then finds nothing. Only the file at the path that is
    still `held`'s is unlinked; anything else there is judged as a dead
    one's, as before.

    Windows deletes no file that is open, and no child inherits our
    handles: there the lock is let go first and the file removed as a dead
    one's, as before. `nt` overrides the platform, for the tests."""
    path = held.name
    windows = os.name == "nt" if nt is None else nt
    try:
        if not windows and _is_at(path, held):
            os.unlink(path)
            return True
    except OSError:
        pass
    finally:
        held.close()
    return remove_dead_lock(path, nt=nt)


def remove_dead_lock(path, nt=None):
    """Unlink a lock file nobody holds. Taken first, so a holder that comes
    meanwhile keeps it: on POSIX it is unlinked while held; on Windows it
    is let go first, and the unlink then fails if anyone has it open."""
    try:
        f = hold_lock(path, create=False, nt=nt)
    except OSError:
        return False
    windows = os.name == "nt" if nt is None else nt
    try:
        if not windows:
            os.unlink(path)
    except OSError:
        return False
    finally:
        f.close()
    if windows:
        try:
            os.unlink(path)
        except OSError:
            return False
    return True


def lock_held(path):
    """Does a live process hold the lock on `path`? No file: nobody does."""
    try:
        f = hold_lock(path, create=False)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    f.close()
    return False


def read_marker(job):
    """The record in `job`'s marker, or None when there is no marker.

    A marker that is not a regular file is no marker. One that cannot be
    read or parsed is still ours (the folder was ours when it was written)
    and reads as an unfinished job made at the epoch.
    """
    path = os.path.join(job, MARKER)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
    except OSError:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            record = json.loads(f.read(MARKER_LIMIT))
        if not isinstance(record, dict):
            raise ValueError("not a record")
    except (OSError, ValueError):
        record = {}
    try:
        record["created"] = int(record.get("created", 0))
    except (TypeError, ValueError):
        record["created"] = 0
    return record


def sweep_choice(name, st, record, running):
    """May the sweep take this entry of the temp folder?

    Only when all of these hold: a real directory (real_dir), named like
    ours, holding our marker (`record` is what it says, None without one),
    and not the job that is running now (`running` is its folder's name).
    Which finished job is kept is sweep_folder's to say.
    """
    return (name.startswith(JOB_PREFIX) and name != running
            and real_dir(st) and record is not None)


def unlink_ours(folder, entries, keep=()):
    """Unlink `entries` of `folder` that are ours and not in `keep`, the
    marker last and only when everything before it went. True when nothing
    failed; a failure keeps the marker, so the folder stays ours."""
    stuck = False
    for entry in sorted(entries, key=lambda e: e == MARKER):
        if entry in keep or not is_ours(entry):
            continue
        if entry == MARKER and stuck:
            break
        try:
            os.unlink(os.path.join(folder, entry))
        except OSError:
            stuck = True
    return not stuck


# The page PNMs, and the print chain's own copy of the document (W-7),
# written whole there too when it had to be (REWRITTEN).
_SCRATCH_ENTRY = re.compile(r"^(page-\d{4,}\.pnm|source\.pdf|"
                            r"rewritten\.pdf)$")


def clear_scratch(path, job_name):
    """Remove a job's WSL-side folder (renderer.print_scratch), as the job
    folder is: only when it is the folder the job's name says -- tmp's
    child, named like the job -- a real directory, holding nothing but our
    page PNMs. True when it is gone or was never there."""
    if not path:
        return True
    tail = path.replace("\\", "/").rstrip("/")
    parent, base = tail.rsplit("/", 1) if "/" in tail else ("", tail)
    if base != job_name or parent.rsplit("/", 1)[-1] != "tmp":
        return False
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not real_dir(st):
        return False
    try:
        entries = os.listdir(path)
    except OSError:
        return False
    ok = True
    for entry in entries:
        inside = os.path.join(path, entry)
        try:
            regular = stat.S_ISREG(os.lstat(inside).st_mode)
        except OSError:
            regular = False
        if not (regular and _SCRATCH_ENTRY.match(entry)):
            ok = False                  # not ours: the folder stays
            continue
        try:
            os.unlink(inside)
        except OSError:
            ok = False
    if not ok:
        return False
    try:
        os.rmdir(path)
    except OSError:
        return False
    return True


def sweep_folder(folder, running=None, keep_latest=True, instance=None):
    """Delete the finished job folders in `folder` that are this one's to
    delete -- see "whose folder it is" above.

    Never a running job's: `running`, or any folder whose job lock is held.
    Never a folder of another LIVE Sublime instance, finished or not.
    `instance`'s own folders: with `keep_latest`, the most recent DONE one
    -- by the stamp in its own marker, never a file's mtime -- stays, so a
    print whose dialog may still be open keeps its pages; every other one
    goes, a cancelled, failed or crashed one included. A DEAD instance's
    folders all go, and its lock file with them.

    Lists `folder` once, without recursion. Inside a chosen folder it
    removes the job's WSL-side folder first (clear_scratch), then unlinks
    only our names, never following a link, the marker last and only once
    everything else went -- so a folder interrupted half way, or holding a
    file that will not go, is still recognisably ours for the next sweep --
    and then removes the folder. A folder holding anything foreign keeps
    all of it, and says so once. Returns the console lines; never raises.
    """
    lines = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return lines
    chosen = []
    for name in names:
        if not name.startswith(JOB_PREFIX):
            continue
        job = os.path.join(folder, name)
        try:
            st = os.lstat(job)
        except OSError:
            continue
        record = read_marker(job) if real_dir(st) else None
        if not sweep_choice(name, st, record, running):
            continue
        if lock_held(os.path.join(job, JOB_LOCK)):
            continue                    # running, in this instance or one
        owner = record.get("instance")  # that has not said so yet
        # An instance owning no lock (a load, before any print) has no
        # folders of its own; a marker naming none is a dead one's.
        mine = (instance is not None and owner == instance) or not PER_INSTANCE
        if not mine and _instance_alive(folder, owner):
            continue                    # another live Sublime's
        chosen.append((name, job, record, mine))
    if keep_latest:
        done = [c for c in chosen if c[3] and c[2].get("state") == "done"]
        if done:
            latest = max(done, key=lambda c: (c[2]["created"], c[0]))
            chosen = [c for c in chosen if c is not latest]
    for name, job, record, _mine in chosen:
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
        scratch = record.get("scratch")
        if not clear_scratch(scratch, name):
            lines.append("PdfPane: left %s in place for now -- its folder "
                         "%s could not be removed" % (job, scratch))
            continue
        if unlink_ours(job, inside):
            try:
                os.rmdir(job)
            except OSError:
                pass
    # A dead instance's lock file goes too. A folder of it still standing
    # reads as a dead instance's all the same: no lock file, no holder.
    for name in names:
        m = _INSTANCE_LOCK.match(name)
        if not m or m.group(1) == instance:
            continue
        path = os.path.join(folder, name)
        try:
            if stat.S_ISREG(os.lstat(path).st_mode):
                remove_dead_lock(path)
        except OSError:
            pass
    return lines


def _instance_alive(folder, owner):
    """Is the Sublime instance `owner` still running? A marker that names
    none, or not in our form, is a dead one's: nobody can hold its lock."""
    if not owner or not re.match(r"^[0-9a-f]{16}$", str(owner)):
        return False
    return lock_held(instance_lock_path(folder, owner))
