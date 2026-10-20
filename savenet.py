"""The save net's rules that need no editor: who a file is, why it cannot be
written, where a refused save is pointed, and what the status line says.

The design is `docs/PLAN.md`, "The save net, stage 1". What this module
holds:

  * **identity** -- a PDF renamed under its open tab is followed only when
    the file at the new name IS the document: the same device, inode, size
    and mtime. Where the filesystem reports no inode (st_ino 0), size and
    mtime are all there is. A different file at the new name, however alike,
    has its own inode, so it is never taken for the document.
  * **why_unwritable** -- the cause of a write that failed, asked of the
    file without writing anything: missing first (a deleted file is not
    "read-only"), then the permission bit, then an open for update, whose
    Windows error tells another program holding the file (32, 33) from a
    refused access (5).
  * **refusal_path** -- a save PdfPane refuses is retargeted to a file
    under a folder that cannot exist: under the package's own path, which
    is a zip once installed and a folder two levels short unpacked. Both
    were measured to refuse the write and create nothing. Never the
    document's own folder.
  * **status_line** -- the one line a refusal, a failed write or a save
    that could not try the marks leaves on the tab, with the noun and the
    verb agreeing with the count. A cause is said as the last save attempt
    found it, and its remedy goes through PdfPane: Reload while the tab has
    no loaded Viewer to write with.

No `sublime` import: tests/test_savenet.py runs every rule here headless.
"""

import os


def is_pdf_file(path):
    """Does `path` hold a PDF: its header within the first 1024 bytes."""
    try:
        with open(path, "rb") as fh:
            return b"%PDF-" in fh.read(1024)
    except OSError:
        return False


# The leaf of the refusal path. Fixed, so nothing can ever be named after a
# document there, and a buffer left on it is recognisable.
REFUSAL_FOLDER = "pdfpane-not-saved"
REFUSAL_LEAF = "not-saved"

# Windows' own numbers for an open that another program's lock refused, and
# for an access the system refused.
SHARING_VIOLATION = 32
LOCK_VIOLATION = 33
ACCESS_DENIED = 5


def identity(st):
    """What a file is, as far as following a rename can tell: a stat's
    (st_dev, st_ino, st_size, st_mtime_ns)."""
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def same_file(recorded, st):
    """Is the file `st` describes the one `recorded` (an identity())?

    All four fields when both sides have an inode; size and mtime alone
    when either reports st_ino 0, which some filesystems do."""
    if recorded is None:
        return False
    now = identity(st)
    if recorded[1] and now[1]:
        return tuple(recorded) == now
    return tuple(recorded[2:]) == now[2:]


def why_unwritable(path, access=os.access, opener=open):
    """Why `path` cannot be written: "missing", "read-only", "held",
    "denied", or None when nothing says it cannot.

    Writes nothing: the open is for update and is closed at once."""
    if not os.path.exists(path):
        return "missing"
    if not access(path, os.W_OK):
        return "read-only"
    try:
        with opener(path, "r+b"):
            pass
    except OSError as e:
        code = getattr(e, "winerror", None)
        if code in (SHARING_VIOLATION, LOCK_VIOLATION):
            return "held"
        if code == ACCESS_DENIED:
            return "denied"
    return None


def refusal_path(package_dir):
    """Where a refused save is pointed: a file under a folder that is not
    there. `package_dir` is the folder (or the zip) holding pdfpane.py."""
    return os.path.join(package_dir, REFUSAL_FOLDER, REFUSAL_LEAF)


def _marks(n):
    """'1 mark' or '2 marks'."""
    return "%d mark%s" % (n, "" if n == 1 else "s")


def _are(n):
    """The verb that agrees with `n` marks."""
    return "is" if n == 1 else "are"


# What the last save attempt found it to be, for the past-tense line (v3.6,
# F6): a cause is reported as found, never as still so, because nothing
# re-checks it. "other" is a write that failed with none of the four.
FOUND = {
    "held": "open in another program",
    "read-only": "read-only",
    "denied": "locked by Windows (access denied)",
    "missing": "deleted or moved",
    "other": "unwritable (see the console)",
}

# What to do about each cause: the step for a buffer with a loaded Viewer,
# and the step for one with none. With none, nothing can write the marks
# until PdfPane: Reload opens the tab, so that step names Reload -- after
# the cause's own step, which it keeps (E-8). `{reload}` is "PdfPane:
# Reload", or "PdfPane: Reload in its other tab" on a clone of the kept tab.
REMEDIES = {
    "held": ("close it there, then save again",
             "close it there, then {reload} and save again"),
    "read-only": ("clear that, then save again",
                  "clear that, then {reload} and save again"),
    "denied": ("save again when it can be written",
               "{reload}, then save again when it can be written"),
    "missing": ("save again when it is back",
                "{reload} when it is back, then save again"),
}
REMEDIES["other"] = REMEDIES["denied"]

# The reasons a line can be for: the two present states ("not open",
# "loading"), "noroom", and the causes a save attempt found.
REASONS = ("not open", "loading", "noroom") + tuple(sorted(FOUND))


def status_line(reason, n, name, here=True, opened=True):
    """The save net's line for `reason`, `n` unwritten marks and the
    document's file name.

    `here`: this view is the keyed tab itself; a clone of it reads "its
    other tab", where the marks are. `opened`: the buffer has a loaded
    Viewer, so a save can write the marks once the cause is gone; with
    none, the step goes through PdfPane: Reload."""
    marks = "your %s %s" % (_marks(n), _are(n))
    if reason == "not open":
        if here:
            return ("PdfPane: %s is not open in this tab -- %s kept in it; "
                    "PdfPane: Reload tries again" % (name, marks))
        return ("PdfPane: %s is not open in its other tab -- %s kept there; "
                "PdfPane: Reload in that tab tries again" % (name, marks))
    if reason == "loading":
        return ("PdfPane: %s has not finished loading -- %s kept; save "
                "again in a moment" % (name, marks))
    if reason == "noroom":
        return ("PdfPane: the last save attempt found no room in the temp "
                "folder -- nothing was written")
    cause = reason if reason in FOUND else "other"
    with_viewer, without = REMEDIES[cause]
    reload = "PdfPane: Reload" if here else "PdfPane: Reload in its other tab"
    remedy = with_viewer if opened else without.format(reload=reload)
    return ("PdfPane: %s not in %s yet -- the last save attempt found it %s; "
            "%s" % (marks, name, FOUND[cause], remedy))
