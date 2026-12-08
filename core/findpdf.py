"""Finding the PDF of a .tex that the explicit rules do not name (design
findpdf rev 3.1, ~/.claude-scratch/pdfpane/findpdf/design.md).

An `\\include`d chapter has no `% !TEX root`, no `pdf_pane_pdf` and no PDF
of its own name beside it: today its forward search says "no PDF found".
This module is the part that looks:

  * rule W, where builds are looked for: the .tex's folder and up to three
    parents (stopping at a project top, a root or a home), their output
    folders, under `% !TEX root` the root's folders, and every open PdfPane
    tab -- never in another location (another share, the other side);
  * rules L and O (synctex.input_lists, synctex.main_path): which builds
    list this very file, and which were built from a main file that is gone;
  * rule P (decide): the order -- the explicit tiers, the remembered pick,
    the sibling, the one build that lists it (D-USE), a main file's own PDF,
    and otherwise the list (CHOOSE) or "not built yet";
  * rule V and rule S: the pick remembered in PdfPane's cache
    (`pdf-choices.json`), and when it is asked again;
  * rule F: the look runs on a worker, one per .tex at a time; a press is
    answered by the first look that finishes after it, waits at most 5 s
    off the UI thread, and says what it waits for.

The UI thread never lists a folder or reads a sidecar here: an opening of
the .tex's menu applies rule P to what the last look found (memory) and
makes only the stats design section 8 names.
"""
import os
import re
import threading
import time
import traceback

from . import host as sublime
from . import renderer as R
from . import savenet
from . import synctex
from . import viewer as V

#: The output folders rule W lists one level deep, casefolded (3.1.2).
OUTPUT_FOLDERS = ("build", "out", "output", "_build", ".build", "pdf",
                  "dist")
#: How many folders the walk lists: the .tex's own and three parents.
WALK_MAX = 4
#: What makes a folder a project top (3.1.1).
TOP_MARKS = (".git", ".hg", ".svn")
#: An activation starts a look at most this often per .tex (s).
ACTIVATION_THROTTLE = 2.0
#: How long a press waits for its look (ms; his "since it is not a
#: freeze", relayed).
WAIT_MS = 5000
#: The .tex's status key while a press waits (F2). Not `pdfpane_find`, the
#: name the design gives it: that is viewer.FIND_STATUS_KEY, the PDF's find
#: line, whose one owner test_wiring pins (TestTheFindLineHasOneOwner).
STATUS_KEY = "pdfpane_findpdf"
#: The store (rule S).
CHOICES_FILE = "pdf-choices.json"
CHOICES_MAX = 250
#: The token `named` holds when the caption was "Show this line in a
#: PDF…" (F5).
CHOOSE_TOKEN = "CHOOSE"

# Rule P's answers (Resolution.kind).
TARGET, CHOOSE, NOT_BUILT, E1_MISSING, E2_ROOT = (
    "target", "choose", "not built", "e1 missing", "e2 root")

#: The caption of the row that opens the list.
A_PDF = "a PDF" + synctex.ELLIPSIS

_lock = threading.RLock()


def _leaf(path):
    return re.split(r"[\\/]", (path or "").rstrip("\\/"))[-1]


# ----------------------------------------------------------- the location

def place(path):
    """A path's location (3.1.5): its R-LOC side and its network share. Two
    paths in different locations: the look never stats across."""
    return R.location(path)[0], R.share_root(path)


def same_place(path, tex):
    return place(path) == place(tex)


# ------------------------------------------------------- rule S: the store

#: The records in touch order (oldest first), as last read or written;
#: `stamp` the file's (mtime_ns, size) then; `touched` the keys used since
#: the last batch write.
_CHOICES = {"records": [], "stamp": None, "loaded": False,
            "touched": set()}


def _store_stamp():
    try:
        st = os.stat(V._cache_file(CHOICES_FILE))
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _valid_records(loaded):
    out, seen = [], set()
    for entry in loaded if isinstance(loaded, list) else ():
        if not isinstance(entry, dict):
            continue
        tex, pdf = entry.get("tex"), entry.get("pdf")
        if not isinstance(tex, str) or not isinstance(pdf, str) \
                or tex in seen:
            continue
        seen.add(tex)
        out.append({"tex": tex, "pdf": pdf,
                    "listed": bool(entry.get("listed")),
                    "main": bool(entry.get("main"))})
    return out[-CHOICES_MAX:]


def load_choices(force=False):
    """Re-read the store into memory when its stamp moved (a worker's;
    rule S). A damaged file reads as empty, with _cache_load's line."""
    stamp = _store_stamp()
    with _lock:
        if not force and _CHOICES["loaded"] and stamp == _CHOICES["stamp"]:
            return
    records = _valid_records(V._cache_load(CHOICES_FILE))
    with _lock:
        _CHOICES["records"], _CHOICES["stamp"] = records, stamp
        _CHOICES["loaded"] = True


def record_of(key):
    """The record kept for the respelled .tex `key`, from memory, or None."""
    with _lock:
        for entry in _CHOICES["records"]:
            if entry["tex"] == key:
                return dict(entry)
    return None


def _write(change):
    """Every write of the store (rule S): re-read the file, apply only
    `change` (records -> records), write it whole, and refresh memory from
    what was written. A failed write says one console line and memory
    keeps the change."""
    records = _valid_records(V._cache_load(CHOICES_FILE))
    records = change(records)[-CHOICES_MAX:]
    try:
        V._cache_write(CHOICES_FILE, records, unique=True)
    except OSError as e:
        print("PdfPane: could not save the PDF chosen for a .tex (%s)" % e)
        with _lock:
            _CHOICES["records"] = change(list(_CHOICES["records"])) \
                [-CHOICES_MAX:]
            _CHOICES["loaded"] = True
        return False
    with _lock:
        _CHOICES["records"], _CHOICES["stamp"] = records, _store_stamp()
        _CHOICES["loaded"] = True
    return True


def remember(key, pdf, listed, main):
    """A pick, stored (6.1): the record replaces the .tex's old one and is
    the newest."""
    entry = {"tex": key, "pdf": pdf, "listed": bool(listed),
             "main": bool(main)}

    def change(records):
        return [r for r in records if r["tex"] != key] + [entry]
    return _write(change)


def forget(key):
    """Forget the .tex's record (the palette's Forget)."""
    def change(records):
        return [r for r in records if r["tex"] != key]
    return _write(change)


def touch(key):
    """A record used: moved to the newest at the next batch write
    (save_touches, with save_places)."""
    with _lock:
        _CHOICES["touched"].add(key)


def save_touches():
    """The batch write of the touches (with viewer.save_places): only the
    touched keys still on disk move, nothing else changes (check class 3
    #1)."""
    with _lock:
        touched = set(_CHOICES["touched"])
        _CHOICES["touched"].clear()
    if not touched:
        return

    def change(records):
        kept = [r for r in records if r["tex"] not in touched]
        moved = [r for r in records if r["tex"] in touched]
        return kept + moved
    _write(change)


# ------------------------------------------------------------- the facts

class TexFacts:
    """What the UI thread reads of a .tex for rule P and the look: its
    name, the respelled `key`, its head, the explicit tier, the window's
    folders and the open PDFs. Captured once per opening, press or
    activation; the look reads nothing of Sublime's."""

    __slots__ = ("tex", "key", "head", "e1", "e1_value", "e1_source",
                 "project_file",
                 "root", "root_raw", "out_dir", "is_main", "folders",
                 "open_pdfs", "window", "e1_anchor")

    def __repr__(self):
        return "TexFacts(%r, e1=%r, root=%r, out=%r)" % (
            self.tex, self.e1, self.root, self.out_dir)


def head_of(view):
    """The buffer's first 4 KB (the magic comments, a `\\documentclass`)."""
    return view.substr(sublime.Region(0, min(view.size(), synctex.MAIN_HEAD)))


def anchor_of(view, value):
    """Where a relative `pdf_pane_pdf` is taken from (5.2): the project
    file's folder when `value` is the project's own setting and the project
    has a file; else None (the .tex's folder, as before)."""
    window = view.window()
    if window is None or not value:
        return None
    try:
        data = window.project_data() or {}
        project = window.project_file_name()
    except Exception:
        return None
    settings = data.get("settings") if isinstance(data, dict) else None
    if not project or not isinstance(settings, dict) \
            or settings.get("pdf_pane_pdf") != value:
        return None
    return os.path.dirname(project)


def capture(view, pdf=None, anchor=None):
    """The TexFacts of `view` (the UI thread). `pdf`: the command's
    argument, which outranks pdf_pane_pdf; `anchor`: anchor_of's answer
    for the view's pdf_pane_pdf (the caller's, 5.2: every caller passes
    it)."""
    facts = TexFacts()
    tex = view.file_name()
    facts.tex = tex
    facts.key = respelled(tex)
    facts.head = head_of(view)
    facts.window = view.window()
    value = pdf or view.settings().get("pdf_pane_pdf")
    facts.e1_value = value or None
    facts.e1, facts.e1_source, facts.project_file = None, None, None
    facts.e1_anchor = None
    if value:
        facts.e1_source = "argument" if pdf else "setting"
        if not pdf and anchor:
            facts.e1_source = "project"
            facts.e1_anchor = anchor
            try:
                facts.project_file = facts.window.project_file_name()
            except Exception:
                facts.project_file = None
        facts.e1 = synctex.pdf_candidates(tex, override=value,
                                          anchor=facts.e1_anchor)[0]
    root, out_dir = synctex.resolve_magic(tex, facts.head)
    facts.root, facts.out_dir = root, out_dir
    facts.root_raw = synctex.magic_comments(facts.head).get("root")
    facts.is_main = synctex.is_main_file(facts.head)
    try:
        facts.folders = list(facts.window.folders()) \
            if facts.window is not None else []
    except Exception:
        facts.folders = []
    facts.open_pdfs = open_pdfs()
    return facts


def open_pdfs():
    """The PDFs open in PdfPane tabs in every window: the Viewer registry,
    in memory, no IPC (3.1.4)."""
    out = []
    for viewer in list(V.VIEWERS.values()):
        path = getattr(viewer, "path", None)
        if path and path not in out:
            out.append(path)
    return out


def respelled(path, pathmod=None):
    """`path` absolute and respelled: the store's key, the look's .tex.
    `pathmod`: os.path (looked up at the call), or ntpath / posixpath
    where a probe asks for the other system's rules."""
    if not path:
        return path
    pathmod = pathmod or os.path
    return synctex.respell(pathmod.normpath(pathmod.abspath(path)))


# --------------------------------------------------------- rule W: the walk

def _home_spellings():
    homes = set()
    for home in (os.path.expanduser("~"), os.environ.get("USERPROFILE")):
        if home:
            homes.add(savenet.fold_case(respelled(home)))
    return homes


_HOME_PATTERNS = (
    re.compile(r"^/home/[^/]+/?$"), re.compile(r"^/Users/[^/]+/?$"),
    re.compile(r"^/root/?$"),
    re.compile(r"^\\\\wsl\.localhost\\[^\\]+\\home\\[^\\]+\\?$", re.I),
    re.compile(r"^\\\\wsl\.localhost\\[^\\]+\\root\\?$", re.I))


def is_home(folder, homes=None):
    """A home (3.1.1): expanduser("~"), %USERPROFILE%, a WSL home or
    /root, /home/<u>, /Users/<u>, /root."""
    folder = synctex.respell(folder)
    if any(p.match(folder) for p in _HOME_PATTERNS):
        return True
    return savenet.fold_case(folder.rstrip("\\/")) in {
        h.rstrip("\\/") for h in (homes if homes is not None
                                 else _home_spellings())}


def is_root(folder, pathmod=os.path):
    """A drive, `\\\\server\\share`, `\\\\wsl.localhost\\<D>`, or `/`."""
    return pathmod.dirname(folder) == folder or \
        pathmod.dirname(folder.rstrip("\\/")) == folder.rstrip("\\/") or \
        bool(re.match(r"^\\\\wsl\.localhost\\[^\\]+\\?$",
                      synctex.respell(folder), re.I))


class Build:
    """One PDF the look found: `sidecar` its newest SyncTeX file (None: no
    data); `verdict` rule L's (LISTS, UNKNOWN, NOT_LISTED; None with no
    data); `main` and `main_state` rule O's; `tab` it is open in a tab;
    `distance` how far from the .tex's folder (the walk's index, an output
    folder half a step further, a tab last); `foreign` its data names a
    file in another encoding."""

    __slots__ = ("pdf", "sidecar", "verdict", "main", "main_state", "tab",
                 "distance", "foreign")

    def __init__(self, pdf, distance, tab=False):
        self.pdf, self.distance, self.tab = pdf, distance, tab
        self.sidecar = self.verdict = self.main = None
        self.main_state = synctex.UNKNOWN
        self.foreign = False

    @property
    def lists(self):
        return self.verdict == synctex.LISTS

    @property
    def unknown(self):
        return self.sidecar is not None and \
            self.verdict == synctex.UNKNOWN

    @property
    def orphan(self):
        return self.lists and self.main_state == synctex.GONE

    def __repr__(self):
        return "Build(%r, %r, main=%r, tab=%r)" % (
            self.pdf, self.verdict, self.main_state, self.tab)


class RecordCheck:
    """Rule V on a record, as the look found it: `valid`, the `reason` it
    is not, its PDF's `main` (for the opening's one stat, F6)."""

    __slots__ = ("pdf", "valid", "reason", "main")

    def __init__(self, pdf, valid=True, reason=None, main=None):
        self.pdf, self.valid, self.reason, self.main = pdf, valid, reason, \
            main


class Look:
    """One look's findings for one .tex (4.5)."""

    def __init__(self, facts, seq, full=True):
        self.facts, self.seq, self.full = facts, seq, full
        self.key = facts.key
        self.builds = []            # every PDF found, deduped
        self.own_pdfs = []          # own-name PDFs (step 6)
        self.root_pdfs = []         # root-name PDFs (E2(b)2)
        self.record = None          # the record as the store had it
        self.record_check = None
        self.stopped = None         # why it stopped early, or None
        self.step = "starting"
        self.done = threading.Event()
        self.finished_at = None

    def listing(self):
        return [b for b in self.builds if b.lists]

    def __repr__(self):
        return "Look(%r, seq=%d, builds=%r)" % (self.key, self.seq,
                                               self.builds)


def _list(folder, look, scandir=None):
    """{name: is_dir} of one folder's entries, or None (one scandir).
    `scandir` None: os.scandir, looked up at the call, so an instrument
    that patches it sees every listing (F-6)."""
    scandir = scandir or os.scandir
    look.step = "listing %s" % folder
    try:
        with scandir(folder) as entries:
            out = {}
            for entry in entries:
                try:
                    out[entry.name] = entry.is_dir()
                except OSError:
                    out[entry.name] = False
            return out
    except (OSError, ValueError):
        return None


def _is_top(folder, names, tops):
    if any(mark in names for mark in TOP_MARKS):
        return True
    for top in tops:
        try:
            if savenet.names_the_pdf(folder, top) in ("exact", "same file"):
                return True
        except Exception:
            continue
    return False


def walk(facts, look, scandir=None, pathmod=os.path, homes=None):
    """Rule W's folders (3.1.1-3): [(folder, {name: is_dir}, distance)],
    each listed once, the walk never recursive."""
    tex = facts.tex
    tops = [synctex.respell(f) for f in facts.folders or ()]
    homes = _home_spellings() if homes is None else homes
    listed, seen = [], set()

    def take(folder, distance, outputs):
        key = savenet.fold_case(synctex.respell(folder))
        if key in seen:
            return None
        seen.add(key)
        names = _list(folder, look, scandir)
        if names is None:
            return None
        listed.append((folder, names, distance))
        if outputs:
            for name, is_dir in sorted(names.items()):
                if is_dir and name.casefold() in OUTPUT_FOLDERS:
                    sub = pathmod.join(folder, name)
                    if savenet.fold_case(synctex.respell(sub)) in seen:
                        continue
                    seen.add(savenet.fold_case(synctex.respell(sub)))
                    inner = _list(sub, look, scandir)
                    if inner is not None:
                        listed.append((sub, inner, distance + 0.5))
        return names

    folder = pathmod.dirname(pathmod.abspath(tex))
    for depth in range(WALK_MAX):
        home = is_home(folder, homes)
        root = is_root(folder, pathmod)
        names = take(folder, depth, not home and not root)
        if names is not None and _is_top(folder, names, tops):
            break
        if home or root:
            break
        parent = pathmod.dirname(folder)
        if parent == folder:
            break
        folder = parent
    if facts.root:
        # 3.1.3 (A10b): under `% !TEX root`, the root's own folder and its
        # output folders, where the walk has not listed them.
        root_folder = pathmod.dirname(facts.root)
        if same_place(root_folder, tex):
            take(root_folder, WALK_MAX, not is_home(root_folder, homes)
                 and not is_root(root_folder, pathmod))
    return listed


def _found_pdfs(listed, pathmod):
    """[(pdf, distance, has_sidecar_names)] from the listings."""
    out = []
    for folder, names, distance in listed:
        for name in sorted(names):
            if names[name] or not name.lower().endswith(".pdf"):
                continue
            base = name[:-4]
            out.append((pathmod.join(folder, name), distance,
                        (base + ".synctex.gz") in names
                        or (base + ".synctex") in names))
    return out


def _dedupe_into(builds, pdf):
    """Is `pdf` one of `builds` already (names_the_pdf on respelled paths:
    "exact" or "same file")?"""
    mine = synctex.respell(pdf)
    for build in builds:
        try:
            if savenet.names_the_pdf(mine, synctex.respell(build.pdf)) in (
                    "exact", "same file"):
                return True
        except Exception:
            continue
    return False


def _judge(build, look, key):
    """Rules L and O on one build (the verdicts cached per sidecar
    version: synctex.sidecar_inputs)."""
    if build.sidecar is None:
        return
    look.step = "reading %s's SyncTeX data" % _leaf(build.pdf)
    inputs = synctex.sidecar_inputs(build.sidecar)
    if inputs is None:
        build.verdict = synctex.UNKNOWN
        return
    build.foreign = inputs.foreign
    build.verdict = synctex.input_lists(inputs, key, build.sidecar)
    if build.verdict == synctex.LISTS:
        build.main = synctex.main_path(inputs, build.sidecar)
        look.step = "checking %s" % (build.main or build.pdf)
        build.main_state = synctex.main_state(build.main)


def check_record(record, key, look=None):
    """Rule V (6.1) on `record`: V1 its PDF proven gone; V2 it listed the
    .tex at the pick and the newest read version does not; V3 its main was
    present at the pick and rule O proves it gone. Unreachable is unknown,
    and the record is used."""
    pdf = record["pdf"]
    name = synctex.menu_name(pdf, key) if key else pdf
    if look is not None:
        look.step = "checking %s" % pdf
    if not same_place(pdf, key or pdf):
        return RecordCheck(pdf)
    # V1 needs rule O's proof: FileNotFoundError and its folder lists.
    state = synctex.main_state(pdf)
    if state == synctex.GONE:
        return RecordCheck(pdf, False, "%s is gone" % name)
    if state != synctex.PRESENT:
        return RecordCheck(pdf)
    sidecar = synctex.newest_sidecar(pdf)
    if sidecar is None:
        return RecordCheck(pdf)
    if look is not None:
        look.step = "reading %s's SyncTeX data" % _leaf(pdf)
    inputs = synctex.sidecar_inputs(sidecar)
    if inputs is None:
        return RecordCheck(pdf)
    if record.get("listed") and synctex.input_lists(
            inputs, key, sidecar) == synctex.NOT_LISTED:
        return RecordCheck(pdf, False, "%s no longer lists %s"
                           % (name, _leaf(key)))
    main = synctex.main_path(inputs, sidecar)
    if record.get("main") and synctex.main_state(main) == synctex.GONE:
        return RecordCheck(pdf, False, "%s was built from %s, which is gone"
                           % (name, _leaf(main)), main)
    return RecordCheck(pdf, True, None, main)


def _explicit_found(facts):
    """The look's early stop (4.5): E1, or E2 with an existing candidate,
    decides without it."""
    if facts.e1:
        return "pdf_pane_pdf"
    if facts.root or facts.out_dir:
        for candidate in synctex.pdf_candidates(facts.tex, facts.root,
                                                facts.out_dir):
            if not same_place(candidate, facts.tex):
                return "another location"
            if os.path.isfile(candidate):
                return "a %!TEX candidate"
    return None


def run_look(facts, seq=0, full=True, look=None, scandir=None,
             pathmod=os.path):
    """One look (a worker's): rule W, rules L and O, the record's rule V.
    With `full` False it stops where rule P needs nothing of it: an
    explicit tier, or no record and an existing sibling (one stat)."""
    look = look or Look(facts, seq, full)
    try:
        load_choices()
        look.record = record_of(facts.key)
        if not full:
            stopped = _explicit_found(facts)
            if stopped is None and look.record is None:
                look.step = "checking %s" % _sibling(facts.tex)
                if os.path.isfile(_sibling(facts.tex)):
                    stopped = "the sibling"
            if stopped is not None:
                look.stopped = stopped
                return look
        key = facts.key
        listed = walk(facts, look, scandir, pathmod)
        builds = []
        for pdf, distance, has_names in _found_pdfs(listed, pathmod):
            if _dedupe_into(builds, pdf):
                continue
            build = Build(pdf, distance)
            if has_names:
                build.sidecar = synctex.newest_sidecar(pdf)
            builds.append(build)
        for pdf in facts.open_pdfs or ():
            if not same_place(pdf, facts.tex) or _dedupe_into(builds, pdf):
                continue
            build = Build(pdf, 99, tab=True)
            look.step = "checking %s" % pdf
            build.sidecar = synctex.newest_sidecar(pdf)
            builds.append(build)
        tabs = [synctex.respell(p) for p in facts.open_pdfs or ()]
        for build in builds:
            if not build.tab and any(
                    savenet.names_the_pdf(synctex.respell(build.pdf), t)
                    in ("exact", "same file") for t in tabs
                    if savenet.fold_case(_leaf(t))
                    == savenet.fold_case(_leaf(build.pdf))):
                build.tab = True
            _judge(build, look, key)
        look.builds = builds
        own = os.path.splitext(_leaf(facts.tex))[0] + ".pdf"
        # Only the .tex's own folder and its output folders (F-1): a
        # parent's main.pdf is another document's (proj/main.pdf for
        # proj/v2/main.tex), and synctex would land in it by the name.
        look.own_pdfs = [b.pdf for b in builds if b.distance < 1
                         and savenet.fold_case(_leaf(b.pdf))
                         == savenet.fold_case(own)]
        if facts.root:
            base = os.path.splitext(_leaf(facts.root))[0] + ".pdf"
            look.root_pdfs = [b.pdf for b in builds if b.distance < 99
                              and savenet.fold_case(_leaf(b.pdf))
                              == savenet.fold_case(base)]
        if look.record is not None:
            look.record_check = check_record(look.record, key, look)
        return look
    finally:
        look.finished_at = time.monotonic()
        look.step = "done"


def _sibling(tex):
    return os.path.splitext(os.path.abspath(tex))[0] + ".pdf"


# ------------------------------------------------------------ rule P

class Resolution:
    """Rule P's answer (section 5): `kind` TARGET, CHOOSE, NOT_BUILT,
    E1_MISSING or E2_ROOT; `target` the PDF (TARGET), or the one the row
    names (NOT_BUILT, E1_MISSING); `tier` which rule decided ("E1", "E2a",
    "E2b", "record", "sibling", "duse", "own", or None); `reason` why the
    list opens (CHOOSE) or what a line says; `unchecked` a target in
    another location, checked at the press; `limited` the PDFs a limited
    list offers (E2(b) with several); `look` whether a press waits for the
    answering look (the tiers only a look decides); `main` the target's
    main file (the opening's one stat); `dormant` a record present and not
    used (E1, E2(a), a single E2(b) target)."""

    __slots__ = ("kind", "target", "tier", "reason", "unchecked", "limited",
                 "look", "main", "dormant", "record", "source")

    def __init__(self, kind, target=None, tier=None, reason=None,
                 unchecked=False, limited=None, look=False, main=None):
        self.kind, self.target, self.tier = kind, target, tier
        self.reason, self.unchecked = reason, unchecked
        self.limited, self.look, self.main = limited, look, main
        self.dormant = None
        self.record = None
        self.source = None

    def __repr__(self):
        return "Resolution(%s, %r, tier=%r, reason=%r)" % (
            self.kind, self.target, self.tier, self.reason)


def _stat_gone(path):
    """F6: does a stat of `path` raise FileNotFoundError (one stat)?"""
    if not path:
        return False
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    return False


def decide(facts, look=None, resolve=None):
    """Rule P (section 5) on `facts` and `look` (the last look of this .tex
    to finish, or None), making only section 8's stats. `resolve`: the
    first-existing-candidate lookup (viewer.resolve_pdf, looked up at the
    call so a probe's stand-in answers)."""
    resolve = resolve or V.resolve_pdf
    tex = facts.tex
    record = record_of(facts.key)

    def dormant(res):
        res.dormant = record
        return res

    # 1. E1: pdf_pane_pdf (project-anchored) or the command's argument.
    if facts.e1:
        x = facts.e1
        if not same_place(x, tex):
            res = Resolution(TARGET, x, "E1", unchecked=True)
        else:
            found = resolve(facts.window, tex, facts.head, facts.e1_value,
                            anchor=facts.e1_anchor)
            res = Resolution(TARGET, found, "E1") if found else \
                Resolution(E1_MISSING, x, "E1")
        res.source = facts.e1_source
        return dormant(res)
    # 2. E2: a magic comment.
    if facts.root or facts.out_dir:
        if facts.root and same_place(facts.root, tex):
            try:
                os.stat(facts.root)
            except FileNotFoundError:
                return dormant(Resolution(E2_ROOT, facts.root, "E2",
                                          reason=facts.root_raw))
            except (OSError, ValueError):
                pass
        # (a) today's candidates, the first that exists (X-TIEBREAK); one
        # in another location reached first is named, checked at the press.
        found = resolve(facts.window, tex, facts.head, None,
                        may_stat=lambda candidate: same_place(candidate, tex))
        if found:
            return dormant(Resolution(TARGET, found, "E2a"))
        far = next((c for c in synctex.pdf_candidates(
            tex, facts.root, facts.out_dir) if not same_place(c, tex)), None)
        if far is not None:
            return dormant(Resolution(TARGET, far, "E2a", unchecked=True))
        return _e2b(facts, look, record)
    # 3. No explicit tier: the record.
    sibling = resolve(facts.window, tex, facts.head, None)
    if record is not None:
        check = look.record_check if look is not None \
            and look.record_check is not None \
            and look.record_check.pdf == record["pdf"] else None
        if check is not None and not check.valid:
            res = Resolution(CHOOSE, None, "record", reason=check.reason,
                             look=True)
            res.record = record
            return res
        # A record in another location (a Browse pick): named, enabled,
        # checked at the press, never stat'ed at the opening (F-4, C17).
        res = Resolution(TARGET, record["pdf"], "record", look=True,
                         main=check.main if check is not None else None,
                         unchecked=not same_place(record["pdf"], tex))
        res.record = record
        return res
    # 4. The sibling.
    if sibling:
        return Resolution(TARGET, sibling, "sibling")
    if look is None or look.stopped:
        return Resolution(CHOOSE, None, None, look=True)
    # 5. D-USE.
    builds = look.builds
    listers = [b for b in builds if b.lists and not b.orphan]
    unknown = [b for b in builds if b.unknown]
    if len(listers) == 1 and not unknown:
        return Resolution(TARGET, listers[0].pdf, "duse", look=True,
                          main=listers[0].main)
    # 6. A main file.
    if facts.is_main:
        own = look.own_pdfs
        if len(own) == 1:
            return Resolution(TARGET, own[0], "own", look=True)
        # NOT-BUILT only when nothing is built: no own-name PDF, no build
        # that lists the file, none unknown (F-2: two -jobname builds are
        # the list, never "not built yet").
        if not own and not listers and not unknown:
            return Resolution(NOT_BUILT, _sibling(tex), "own", look=True)
        if own:
            return Resolution(CHOOSE, None, None, look=True,
                              reason="%d PDFs are named %s"
                              % (len(own), _leaf(_sibling(tex))))
    # 7. The list.
    return Resolution(CHOOSE, None, None, look=True,
                      reason=_choose_reason(facts, listers, unknown))


def _choose_reason(facts, listers, unknown):
    name = _leaf(facts.tex)
    if len(listers) > 1:
        return "%d builds list %s" % (len(listers), name)
    if unknown:
        return "%s's SyncTeX data could not be read" % _leaf(unknown[0].pdf)
    return "no build nearby lists %s" % name


def _e2b(facts, look, record):
    """E2 with no existing candidate (5.2(b)): the root's builds, then the
    root-name PDFs, then NOT-BUILT."""
    tex = facts.tex
    base_pdf = os.path.splitext(facts.root or tex)[0] + ".pdf"
    if facts.out_dir:
        base_pdf = os.path.join(facts.out_dir, _leaf(base_pdf))
    if look is None or look.stopped:
        return Resolution(CHOOSE, None, "E2b", look=True)
    root = respelled(facts.root) if facts.root else None
    builds = []
    for build in look.builds:
        if not build.lists:
            continue
        if root is None or (build.main and savenet.names_the_pdf(
                synctex.respell(build.main), root) in ("exact",
                                                       "same file")):
            builds.append(build)
    if len(builds) == 1:
        res = Resolution(TARGET, builds[0].pdf, "E2b", look=True,
                         main=builds[0].main)
        res.dormant = record
        return res
    if len(builds) > 1:
        pdfs = [b.pdf for b in builds]
        if record is not None and record["pdf"] in pdfs:
            check = look.record_check
            if check is None or check.valid:
                res = Resolution(TARGET, record["pdf"], "record", look=True,
                                 main=check.main if check else None)
                res.record = record
                return res
        res = Resolution(CHOOSE, None, "E2b", look=True, limited=pdfs,
                         reason="%d builds of %s list %s"
                         % (len(pdfs), _leaf(facts.root or tex),
                            _leaf(tex)))
        res.record = record
        return res
    pdfs = look.root_pdfs if facts.root else []
    if len(pdfs) == 1:
        res = Resolution(TARGET, pdfs[0], "E2b", look=True)
        res.dormant = record
        return res
    if len(pdfs) > 1:
        return Resolution(CHOOSE, None, "E2b", look=True, limited=pdfs,
                          reason="%d PDFs are named %s"
                          % (len(pdfs), _leaf(base_pdf)))
    res = Resolution(NOT_BUILT, base_pdf, "E2b", look=True)
    res.dormant = record
    return res


# ---------------------------------------------- the looks, one per .tex

class _TexState:
    """Per .tex: the look running, the last that finished, the press
    waiting for one, the last activation's look."""

    __slots__ = ("running", "last", "waiting", "seq", "activated",
                 "want_full", "status_view")

    def __init__(self):
        self.running = self.last = self.waiting = None
        self.seq = 0
        self.activated = None
        self.want_full = False
        self.status_view = None


_TEX = {}
#: Set at plugin_unloaded (shutdown): a look of a retired generation posts
#: nothing (FG1).
_RETIRED = [False]


def _state(key):
    with _lock:
        state = _TEX.get(key)
        if state is None:
            state = _TEX[key] = _TexState()
        return state


def last_look(key):
    with _lock:
        state = _TEX.get(key)
        return state.last if state is not None else None


def start(facts, full=False):
    """A look of `facts`'s .tex, unless one runs (single flight per .tex);
    returns the seq of the look that will answer a press made now (F1)."""
    state = _state(facts.key)
    with _lock:
        if state.running is not None:
            if full and not state.running.full:
                state.want_full = True
            return state.running.seq
        state.seq += 1
        look = Look(facts, state.seq, full)
        state.running = look
    threading.Thread(target=_work, args=(look,), daemon=True).start()
    return look.seq


def _work(look):
    try:
        run_look(look.facts, look=look)
    except Exception:
        traceback.print_exc()
    _post(lambda: _finished(look))


def _watch(event, seconds, on_timeout):
    """`on_timeout` on the UI thread if `event` is not set within `seconds`:
    a waiting worker, not a timer (his rule, TestNoNewTimers)."""
    def watch():
        if not event.wait(seconds):
            _post(on_timeout)
    threading.Thread(target=watch, daemon=True).start()


def _post(callback):
    """`callback` on the UI thread, only while this generation lives (the
    host's wrapper drops it after the stop, and so does this check: FG1)."""
    if _RETIRED[0]:
        return
    sublime.set_timeout(lambda: None if _RETIRED[0] else callback(), 0)


def _finished(look):
    state = _state(look.key)
    with _lock:
        if state.running is look:
            state.running = None
        if state.last is None or look.seq >= state.last.seq:
            state.last = look
        waiting = state.waiting
        again = state.want_full and not look.full
        if again:
            state.want_full = False
    look.done.set()
    if again:
        start(look.facts, full=True)
        return
    if waiting is not None and waiting.token <= look.seq and \
            (look.full or not waiting.full):
        with _lock:
            if state.waiting is waiting:
                state.waiting = None
        _erase(waiting.view)
        waiting.answer(look)
        return
    if waiting is None or waiting.gave_up:
        view = state.status_view
        state.status_view = None
        if view is not None:
            _erase(view)


def _erase(view):
    try:
        view.erase_status(STATUS_KEY)
    except Exception:
        pass


class Press:
    """A press waiting for its look (F1-F4): `answer(look)` on the UI
    thread, once; `view` the .tex whose status key says it waits."""

    def __init__(self, view, facts, answer, token=None, full=False,
                 what=None):
        self.view, self.facts, self.full = view, facts, full
        self._answer = answer
        self.token = token
        self.gave_up = False
        self.what = what or "the PDF of %s" % _leaf(facts.tex)
        self.done = threading.Event()

    def answer(self, look):
        self.done.set()
        if self.gave_up:
            return
        self._answer(look)


def wait(press):
    """Hold `press` until the first look of its .tex that finishes after
    it (F1): a look already running counts, else one starts. A newer press
    replaces a waiting one (F4). At most WAIT_MS, off the UI thread: then
    F3's line, and the key stays until that look ends."""
    key = press.facts.key
    state = _state(key)
    token = press.token
    if token is None:
        token = start(press.facts, full=press.full)
    elif press.full:
        start(press.facts, full=True)
    press.token = token
    with _lock:
        last = state.last
        if last is not None and last.seq >= token and state.running is None \
                and (last.full or not press.full):
            done = last
        else:
            done = None
            old = state.waiting
            state.waiting = press
            state.status_view = press.view
    if done is not None:
        press.answer(done)
        return
    if old is not None and old is not press:
        old.gave_up = True              # replaced (F4): nothing said
        old.done.set()
    try:
        press.view.set_status(STATUS_KEY, "PdfPane: looking for %s%s"
                              % (press.what, synctex.ELLIPSIS))
    except Exception:
        pass

    def give_up():
        with _lock:
            if state.waiting is not press:
                return
            state.waiting = None
            running = state.running
        press.gave_up = True
        step = running.step if running is not None else "starting"
        try:
            press.view.set_status(STATUS_KEY, "PdfPane: gave up waiting for "
                                  "%s -- still %s" % (press.what, step))
        except Exception:
            pass
    _watch(press.done, WAIT_MS / 1000.0, give_up)


def cancel(view):
    """Escape: the status key erased."""
    _erase(view)


def bounded(view, what, work, then):
    """`work()` on a worker, `then(result)` on the UI thread -- with F2/F3's
    key and bound (a pick's check, 6.1; check class 3 #8)."""
    box = {"step": "checking %s" % what, "done": False, "gave_up": False}
    finished = threading.Event()
    try:
        view.set_status(STATUS_KEY, "PdfPane: checking %s%s"
                        % (what, synctex.ELLIPSIS))
    except Exception:
        pass

    def run():
        try:
            result = work()
        except Exception:
            traceback.print_exc()
            result = None

        def back():
            box["done"] = True
            _erase(view)
            if not box["gave_up"]:
                then(result)
        finished.set()
        _post(back)

    def give_up():
        if box["done"]:
            return
        box["gave_up"] = True
        try:
            view.set_status(STATUS_KEY, "PdfPane: gave up waiting for %s "
                            "-- still %s" % (what, box["step"]))
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()
    _watch(finished, WAIT_MS / 1000.0, give_up)


# ----------------------------------------------------------- who fills it

def wanted(view):
    """A named .tex .ltx .latex .dtx view with synctex on (4.5)."""
    name = view.file_name()
    if not name or not name.lower().endswith(synctex.LATEX_EXTENSIONS):
        return False
    return bool(V.settings().get("synctex", True))


def activated(view, now=None):
    """on_activated: a look for a named LaTeX view with synctex on, at most
    once per ACTIVATION_THROTTLE per .tex (FW4)."""
    if not wanted(view):
        return
    state = _state(respelled(view.file_name()))
    now = time.monotonic() if now is None else now
    if state.activated is not None and \
            now - state.activated < ACTIVATION_THROTTLE:
        return
    state.activated = now
    start(capture(view, anchor=anchor_of(
        view, view.settings().get("pdf_pane_pdf"))))


def sweep():
    """plugin_loaded: each window's active view looked at, and the
    `pdfpane_find` keys a generation before left erased (FW5; check class
    3 #7). The store is read on a worker, so a record captions its name
    before its .tex's first look (FR2)."""
    threading.Thread(target=load_choices, daemon=True).start()
    for window in sublime.windows():
        try:
            views = window.views()
        except Exception:
            continue
        for view in views:
            try:
                if not view.settings().get("pdf_pane_path"):
                    view.erase_status(STATUS_KEY)
            except Exception:
                pass
        try:
            front = window.active_view()
            if front is not None:
                activated(front)
        except Exception:
            traceback.print_exc()


def shutdown():
    """plugin_unloaded: nothing of this generation's looks is posted."""
    _RETIRED[0] = True


V.PLACES_HOOKS.append(save_touches)
