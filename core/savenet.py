"""The save net's rules that need no editor: who a file is, why it cannot be
written, how a refused save is made to fail, and what the status line says.

The record is `docs/PLAN.md`, "The save net, stage 1" and its 2026-10-24
entry (v3.14); the design is the save net's design.md, section 14.23. What
this module holds:

  * **identity** -- a PDF renamed under its open tab is followed only when
    the file at the new name IS the document: the same device, inode, size
    and mtime. Where the filesystem reports no inode (st_ino 0), size and
    mtime are all there is. A different file at the new name, however alike,
    has its own inode, so it is never taken for the document.
    **identity_text** and **identity_of_text** keep it as a view setting,
    as strings, every digit of a 128-bit inode included.
  * **own saves** -- the record of PdfPane's own saves (find-all 0.7):
    one per document, by the file's identity after our save, holding the
    build's time; **own_save_record**, **own_save_records** (a tolerant
    read), **own_save_upsert** (one per document, the bound) and
    **own_save_build** (the record a file now matches), compared through
    **same_file_masked** (same_file, st_dev masked to its low 32 bits on
    Windows, as identity_answer does).
  * **only_page_lines** -- a Save As's outcome, read from its target: does
    it hold nothing but what Sublime's write of the page lines could have
    put there (design 14.23.17.18 C), with **page_line_bounds**; and
    **same_bytes**, whether a copy that raised still landed (C4).
  * **note_text** -- a note's text as compared, every break a "\\n" (M5),
    and **NEAR_PT**, the one tolerance two read-backs of a mark's rects
    are the same mark within (M3); **FLUSH_TIMEOUT** and **FLUSH_GRACE**,
    a save run's bounds (R2-1).
  * **identity_answer** and **same_identity** -- whether two spellings are
    one file, by the volume and the file id: "same", "different" or
    "unknown". (C)'s C-2 asks it once at a Save As's post, for the lines
    only; it refuses nothing (D-12's refusal is gone).
  * **names_the_pdf** -- whether the file name a tab reports is the
    document's: the exact string, else a fold gate the same on every OS,
    then the filesystem asked by exact names (design 14.23.17.18 D), the
    gate being **fold_case**.
  * **why_unwritable** -- the cause of a write that failed, asked of the
    file without writing anything: missing first (a deleted file is not
    "read-only"), then the permission bit, then an open for update, whose
    Windows error tells another program holding the file (32, 33) from a
    refused access (5).
  * **hold_for_append** -- W1's deny-write hold, the file object its
    append is made through (step 14).
  * **hold**, **holds** and **release** -- a save PdfPane refuses fails at
    the PDF itself, as a read-only text file's does (v3.14, IX): PdfPane
    holds the file against writes for the save's length, and checks the
    hold before it relies on it. Windows only (share modes); `_winapi` is
    imported inside the three and injectable, so the rules run headless.
  * **refusal_path** -- where a refused save goes when the PDF cannot be
    held (it is missing, the hold cannot be taken or does not check, not
    Windows): a file under a folder that cannot exist, under the package's
    own path, which is a zip once installed and a folder two levels short
    unpacked. Both were measured to refuse the write and create nothing.
    Never the document's own folder.
  * **write_cap** -- the most a write of the buffer's text can be
    (page_line_bounds' cap). The rescue belt and its rule (untouched) are
    gone ((C), C-8): the pre checks its retargets instead.
  * **is_pdf_file** -- whether a path is a PDF's, by its extension or a
    header in its first PDF_HEAD bytes (**has_pdf_header**): the save net's
    last route to a buffer of page lines named after a PDF (15g, I1).
  * **status_line** -- the one line a refusal, a failed write or a save
    that could not try the marks leaves on the tab, with the noun and the
    verb agreeing with the count. A cause is said as the last save attempt
    found it, and its remedy goes through PdfPane: Reload while the tab has
    no loaded Viewer to write with.

No `sublime` import: tests/test_savenet.py runs every rule here headless.
"""

import hashlib
import os
import re

try:
    from . import declined          # inside the package
except ImportError:
    import declined                 # the headless suite imports us bare


# How far into a file its PDF header is looked for: mutool opens a PDF
# with a byte order mark, blanks, a PJL header or other junk before it
# (the attack on 15g, F2, measured), and the header's 1024-byte allowance
# is the PDF specification's own.
PDF_HEAD = 1024


def has_pdf_header(head):
    """Do these first bytes of a file hold a PDF header: "%PDF" anywhere in
    the first PDF_HEAD of them, in either case. Sublime's write of the page
    lines never does."""
    return b"%pdf" in bytes(head[:PDF_HEAD]).lower()


def is_pdf_file(path):
    """Is `path` a PDF's: its name ends ".pdf", in any case, or the file
    there holds a PDF header (has_pdf_header). A missing file with a PDF's
    name is one -- a deleted PDF is never taken for a file a save may make
    -- and so is a PDF with no header that mutool still opens, by its
    name. I1's third route and its fail-closed rule (design 14.23.17.19 I;
    the attack's F2, F3); False for no path."""
    if not path:
        return False
    if path.casefold().endswith(".pdf"):
        return True
    try:
        with open(path, "rb") as fh:
            return has_pdf_header(fh.read(PDF_HEAD))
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


def identity_text(ident):
    """An identity() as a view setting keeps it: its four numbers as
    decimal strings. Sublime's settings are JSON, whose numbers may be
    doubles: an st_mtime_ns (about 1.8e18) is beyond 2**53, and an st_ino
    on ReFS or a Dev Drive has up to 128 bits (review F8)."""
    return [str(int(n)) for n in ident]


def identity_of_text(value):
    """identity_text's value read back, or None for anything else -- a
    tab of an older build kept ints, which read back as themselves."""
    try:
        ident = tuple(int(n) for n in value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: an Infinity in a hand-edited or corrupt record
        # (review 7, F-A).
        return None
    return ident if len(ident) == 4 else None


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


#: Windows' volume serial, which CPython gives in two encodings (F3): the
#: low 32 bits are the serial in both (identity_answer's mask).
DEV_MASK = 0xFFFFFFFF


def same_file_masked(recorded, st, windows=os.name == "nt"):
    """same_file, with st_dev masked to its low 32 bits on Windows (find-all
    C61): a record written under one of CPython's encodings of the volume
    serial matches a stat taken under the other. Elsewhere same_file."""
    if recorded is None:
        return False
    now = identity(st)
    if windows:
        recorded = (recorded[0] & DEV_MASK,) + tuple(recorded[1:])
        now = (now[0] & DEV_MASK,) + now[1:]
    if recorded[1] and now[1]:
        return tuple(recorded) == tuple(now)
    return tuple(recorded[2:]) == tuple(now[2:])


def own_save_record(path, st, built_ns):
    """One own-saves record (find-all 0.7): the document's absolute path,
    its identity after our save, and the build's time -- numbers as decimal
    strings, as identity_text keeps them."""
    return {"after": identity_text(identity(st)),
            "built": str(int(built_ns)), "path": path}


def own_save_records(loaded):
    """own-saves.json's records as loaded, every one that is not a record
    dropped: a corrupt or foreign file is an empty list. Whatever a value
    holds -- an Infinity or a NaN (json reads them as floats), a number of
    5,000 digits -- the record is dropped, never raised on (review 7, F-A:
    a raise here failed every PDF's open)."""
    if not isinstance(loaded, list):
        return []
    out = []
    for record in loaded:
        try:
            if identity_of_text(record["after"]) is not None \
                    and isinstance(record["path"], str) \
                    and isinstance(record["built"], str):
                int(record["built"])
                out.append(record)
        except Exception:
            continue
    return out


def _same_document(a, b, windows):
    """Are two records one document: the same path, or the same file by a
    non-zero (masked) st_dev and a non-zero st_ino (find-all C63)."""
    if a["path"] == b["path"]:
        return True
    ia, ib = identity_of_text(a["after"]), identity_of_text(b["after"])
    if ia is None or ib is None:
        return False
    mask = DEV_MASK if windows else -1
    devs, inos = (ia[0] & mask, ib[0] & mask), (ia[1], ib[1])
    return all(devs) and all(inos) and devs[0] == devs[1] \
        and inos[0] == inos[1]


def own_save_upsert(records, record, bound, windows=os.name == "nt"):
    """`records` with `record` the newest, every older record of the same
    document gone (find-all OS-1: the bound counts documents), and the
    oldest saves out past `bound`."""
    kept = [old for old in records
            if not _same_document(old, record, windows)]
    kept.append(record)
    return kept[-bound:] if bound > 0 else []


def own_save_build(records, st, windows=os.name == "nt"):
    """The build's time (ns) of the newest record the file `st` describes
    now matches -- the identity after one of our own saves -- or None."""
    for record in reversed(records):
        if same_file_masked(identity_of_text(record["after"]), st, windows):
            return int(record["built"])
    return None


# How near two read-backs of one mark's rects must be, on every side, to be
# the same mark (strictly less than this): the one tolerance of the
# package, in Python and in the scripts' JS, which gets it from here when
# they are built (design 14.23.17.18 M3).
NEAR_PT = 0.5

# How long a save's mutool run may take (s), in place and through W1
# alike, and how much longer an in-place run whose append is under way
# (SAVING without SAVED) gets past it (R2-1 R-C, R-E): about 4-5 x the
# longest save phase measured where a save finishes (5.4-7.0 s on 20,000
# pages over 9p). Read at each run, so a row can lower them; the "timed
# out" line names FLUSH_TIMEOUT.
FLUSH_TIMEOUT = 120
FLUSH_GRACE = 30

# The slow whole write (repaired-saveas WS-4, his "Do the slow write"): a
# WSL mutool writing a Save As copy whole across 9p, where WSL's temp
# folder is unavailable, measured 2.95 s at 20 MiB and 40.5 s at 200 MiB
# (~0.2 s per MiB). Its run gets FLUSH_TIMEOUT plus this per MiB of the
# copy -- 2.5 x the measured rate -- so a healthy run never times out at
# any size (the coordinator's call, 2026-12-08: L2's "Save As writes it
# into a new file" stays true).
SLOW_WHOLE_S_PER_MIB = 0.5


def slow_whole_timeout(size):
    """The slow whole write's timeout (s) for a copy of `size` bytes."""
    return FLUSH_TIMEOUT + SLOW_WHOLE_S_PER_MIB * size / float(1 << 20)


# WS-8 (Q1, his "warn"): an object header at a line start, and the end
# marker; the scan's read size.
_LATER_OBJ_RE = re.compile(rb"(?:^|[\r\n])\s*\d+\s+\d+\s+obj\b")
_EOF_MARK_RE = re.compile(rb"%%EOF")
LATER_SCAN_CHUNK = 1 << 20


def later_objects(path, chunk=None):
    """WS-8: does an object header (`N G obj` at a line start) follow the
    first revision's %%EOF in the file at `path` -- the second %%EOF when
    /Linearized is in the first 1 KB, past the first-page trailer? What a
    repair can miss is in such a later update. Read in `chunk` pieces, so
    a marker or a header split across two reads is still found; a file
    with no %%EOF at all is False. Asked of the Save As's BYTE COPY only,
    never of his file, and only after a whole write. OSError when it
    cannot be read."""
    chunk = chunk or LATER_SCAN_CHUNK
    with open(path, "rb") as f:
        skip = 1 if b"/Linearized" in f.read(1024) else 0
        f.seek(0)
        tail, seen, found = b"", 0, False
        while True:
            block = f.read(chunk)
            if not block:
                return False
            data = tail + block
            if not found:
                for m in _EOF_MARK_RE.finditer(data):
                    if seen == skip:
                        found = True
                        data = data[m.end():]
                        break
                    seen += 1
                if not found:
                    # Keep what a marker split at the edge needs, and no
                    # marker already counted (5 < len("%%EOF")).
                    tail = data[-4:]
                    continue
            if _LATER_OBJ_RE.search(data):
                return True
            tail = data[-64:]


def note_text(text):
    """A note's contents as compared: every line break a "\\n". One
    function for both sides of the base check (M5)."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


# What Sublime's write of PdfPane's page lines can put in a file besides
# characters of its own: whitespace, a line ending, a BOM's NULs.
PAGE_LINE_BYTES = frozenset(b"\x00\t\n\r ")


def page_line_bounds(text):
    """(cap, ink) for a Save As whose buffer was `text` at its pre (design
    14.23.17.18 C1): Sublime's write of it is at most `cap` bytes -- four
    per character, every line break a CRLF in UTF-16, one added final
    newline and a BOM -- with at most `ink` of them outside
    PAGE_LINE_BYTES -- four per character that is not whitespace, and a
    BOM's. For page lines, cleared of the find's host line at pre, `ink`
    is 4."""
    cap = write_cap(len(text))
    ink = 4 * sum(1 for c in text if c not in " \t\r\n") + 4
    return cap, ink


def write_cap(chars):
    """The most bytes Sublime's write of a buffer of `chars` characters can
    be: four per character, every line break a CRLF in UTF-16, one added
    final newline and a BOM (page_line_bounds' cap)."""
    return 8 * (chars + 1) + 4


def only_page_lines(target, text, stat=os.stat, opener=open, hexed=False):
    """Does `target` hold nothing but what Sublime's write of `text` could
    have put there (C2)? The Save As outcome: True, PdfPane's finished copy
    goes over it; False, PdfPane leaves it as it is.

    True when the target exists, is at most `cap` bytes, and has at most
    `ink` bytes outside PAGE_LINE_BYTES (page_line_bounds). Any encoding,
    line ending, trim or truncation of a write of page lines is that; a
    document is not (C3). C-5's lower bound: 0 B passes only for a tab
    loaded as Hexadecimal (`hexed`, R37) or of one page (`text` with no
    line break) -- of several pages, it is a writer's truncate (RA-5 (a)).
    Any byte at all is above it: a writer's own bytes fail `ink`, and a
    prefix of page lines is Sublime's write failing part way (F9). The read is bounded: one stat, then at most cap + 1 bytes,
    and only within cap (c6). A missing target is False; any other error of
    the stat or the read is raised: the caller's own verdict (round 3,
    landed finding 2). `stat` and `opener` are injectable."""
    cap, ink = page_line_bounds(text)
    try:
        size = stat(target).st_size
    except FileNotFoundError:
        return False
    if size > cap or (size == 0 and not hexed and "\n" in text):
        return False
    with opener(target, "rb") as fh:
        data = fh.read(cap + 1)
    if len(data) > cap:
        return False
    return sum(1 for byte in data if byte not in PAGE_LINE_BYTES) <= ink


def holds_now(path, text, copy, pre_size=None, hexed=False):
    """What the file at `path` holds now, read by that path, never guessed
    and never inferred from another file (C-6; his rule of 2026-10-31):
    "page lines" (only_page_lines, within its bound), "empty", "untouched"
    (exactly the first `pre_size` bytes of PdfPane's `copy` -- the PDF as
    it was at the pre, which the copy begins with), "part of the copy" (any
    other strict prefix of the copy: a copy-over that stopped part way --
    also past one of a multi-revision PDF's %%EOFs), "a PDF" (a %PDF head:
    a whole one, or another program's newer build), or "something else".
    OSError when it cannot be read. Asked only when a Save As failed or
    was left."""
    if only_page_lines(path, text, hexed=hexed):
        return "page lines"
    size = os.path.getsize(path)
    if size == 0:
        return "empty"
    if size < os.path.getsize(copy) or size == pre_size:
        with open(path, "rb") as held, open(copy, "rb") as ours:
            while True:
                chunk = held.read(1 << 20)
                if not chunk:
                    return ("untouched" if size == pre_size
                            else "part of the copy")
                if ours.read(len(chunk)) != chunk:
                    break
    with open(path, "rb") as held:
        head = held.read(5)
    return "a PDF" if head.startswith(b"%PDF") else "something else"


def copy_over(copy, target):
    """C-5 ((C)): a Save As's finished `copy` put over Sublime's write at
    `target` -- one byte copy through W1's open (hold_for_append: read and
    write, sharing reading only, never creating), so a target another
    program holds for writing is not opened at all, and none can write
    beside it; then the rest past the copy cut off. Any OSError -- the
    open, a read, the write, the cut -- raises, and the caller writes
    nothing more (its copy kept and named, C-4)."""
    with open(copy, "rb") as source:
        held = hold_for_append(target)
        try:
            while True:
                chunk = source.read(1 << 20)
                if not chunk:
                    break
                held.write(chunk)
            held.truncate()
        finally:
            held.close()


def same_bytes(a, b):
    """Do the files `a` and `b` hold the same bytes: the sizes, then a
    sha256 of each only when they agree. False if either cannot be read."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        digests = []
        for name in (a, b):
            sha = hashlib.sha256()
            with open(name, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    sha.update(chunk)
            digests.append(sha.digest())
        return digests[0] == digests[1]
    except OSError:
        return False


def identity_answer(a, b, stat=os.stat, windows=os.name == "nt"):
    r"""Are the existing files `a` and `b` one file, whatever their spellings
    (D-12, design 14.23.17.18 E): "same", "different", or "unknown". On
    Windows the low 32 bits of st_dev (CPython's two encodings of the
    volume serial, F3) and the FULL st_ino (the low 64 would pair ReFS's
    per-directory ids, c4); elsewhere both in full. A zero among them, or a
    stat that fails, is "unknown": R34 found st_dev 0 for every 9p file, and
    PermissionError on a \\wsl.localhost\...\mnt\c spelling. `stat` is
    injectable."""
    try:
        sa, sb = stat(a), stat(b)
    except (OSError, ValueError):
        return "unknown"
    mask = 0xFFFFFFFF if windows else -1
    devs = (sa.st_dev & mask, sb.st_dev & mask)
    inos = (sa.st_ino, sb.st_ino)
    if not all(devs) or not all(inos):
        return "unknown"
    return "same" if devs[0] == devs[1] and inos[0] == inos[1] \
        else "different"


def whole_gate(target, ours, copy, lstat=None):
    """repaired-saveas WS-2: may a Save As of `ours` to `target` write its
    copy whole -- which, over a target that is `ours` itself, would put
    mutool's repaired reading over his PDF? (allowed, why): allowed only
    where the target is proven not to be `ours`.

    * No target yet: `lstat` (os.lstat) raised FileNotFoundError. A
      dangling symlink is a target; any other stat error is "unreadable".
    * An existing target that identity_answer calls "same": "same".
    * Then its bytes, against `copy` -- the byte copy just proven to be
      `ours` (Viewer._check_claim before and after it): another size, or
      the same size with other bytes, is not `ours` (an "unknown" 9p
      target included); byte-equal is possibly `ours` under another name,
      or behind a false "different": "same bytes". A read that fails is
      "unreadable".

    `why` is None when allowed; a refusal's L4 names "same bytes" and
    "unreadable" (pdfpane._save_as_copy)."""
    try:
        (lstat or os.lstat)(target)
    except FileNotFoundError:
        return True, None
    except (OSError, ValueError):
        return False, "unreadable"
    if identity_answer(target, ours) == "same":
        return False, "same"
    try:
        if os.path.getsize(target) != os.path.getsize(copy):
            return True, None
        with open(target, "rb") as theirs, open(copy, "rb") as mine:
            while True:
                chunk = theirs.read(1 << 20)
                if chunk != mine.read(1 << 20):
                    return True, None
                if not chunk:
                    return False, "same bytes"
    except (OSError, ValueError):
        return False, "unreadable"


def same_identity(a, b, stat=os.stat, windows=os.name == "nt"):
    """identity_answer's "same" only; "unknown" reads as not the same."""
    return identity_answer(a, b, stat, windows) == "same"


def fold_case(text):
    """The fold of names_the_pdf's gate: casefold, then the dotless i and
    the long s, which casefold leaves alone. The same on every OS, and
    wider than any filesystem's fold on purpose: it only lets a pair of
    spellings be asked (round 3, N1, C-48)."""
    return text.casefold().replace("\u0131", "i").replace("\u017f", "s")


# The temp files a save makes: a diverted save's decoy, which its tab is
# named at until the save's post, and a Save As's copy.
DECOY_PREFIX = "pdfpane-save-"
COPY_PREFIX = "pdfpane-saveas-"


def names_a_decoy(name):
    """Is `name` a temp file of a save -- a decoy, pdfpane-save-*.txt, or a
    Save As copy, pdfpane-saveas-*.pdf, which no tab is named at (a belt)?
    By its leaf, case-folded, never the whole string: the temp folder is
    spelled long or 8.3, and Windows paths differ in case and separator."""
    leaf = fold_case(os.path.basename(name))
    return (leaf.startswith(DECOY_PREFIX) and leaf.endswith(".txt")) or (
        leaf.startswith(COPY_PREFIX) and leaf.endswith(".pdf"))


def names_the_refusal(name):
    """Is `name` refusal_path's, by its last two components, case-folded?"""
    folder, leaf = os.path.split(name)
    return (fold_case(leaf) == fold_case(REFUSAL_LEAF)
            and fold_case(os.path.basename(folder))
            == fold_case(REFUSAL_FOLDER))


def _components(name, path):
    """`name` (absolute) as [its drive or UNC share, each component]."""
    drive, rest = path.splitdrive(name)
    return [drive] + [part for part in rest.split(path.sep) if part]


def names_the_pdf(name, pdf, path=os.path, scandir=os.scandir,
                  lexists=os.path.lexists):
    """Does the file name `name` a tab reports name the document `pdf`?
    One of four answers (design 14.23.17.18 D, round 3):

      * "exact" -- the same absolute path, as a string;
      * "not" -- a different file, or no spelling of it at all;
      * "same file" -- another spelling of it, which the filesystem said
        is one file: both exist, and no folder where they differ lists
        both exact names;
      * "folded" -- taken for it without the filesystem having said so:
        neither spelling exists (a deleted PDF's own tab must still be
        recognised and refused "missing"), or a folder would not list.

    The callers take "same file" and "folded" as the PDF. Never
    path.normcase: posixpath's is a no-op, so on APFS, FAT or WSL's /mnt/c
    a case-only rename by Sublime turned ctrl+s into a Save As onto the PDF
    itself (N1, MEASURED on /mnt/c). The gate is fold_case, and then only
    exact names are trusted: a folder that tells case apart lists both
    spellings that exist, one that does not lists at most one of them (none
    for an 8.3 component), so no fold of Python's has to guess the
    filesystem's (N2). The drive letter and a UNC server and share differ
    only in case, which Windows never distinguishes, and are not asked.
    `path`, `scandir` and `lexists` are injectable: the suite runs ntpath
    and posixpath against model folders."""
    name, pdf = path.abspath(name), path.abspath(pdf)
    if name == pdf:
        return "exact"
    ours, theirs = _components(name, path), _components(pdf, path)
    if len(ours) != len(theirs) or any(
            fold_case(a) != fold_case(b) for a, b in zip(ours, theirs)):
        return "not"
    here, there = lexists(name), lexists(pdf)
    if not here and not there:
        return "folded"
    if here != there:
        return "not"
    try:
        for i in range(1, len(ours)):
            if ours[i] == theirs[i]:
                continue
            parent = ours[0] + path.sep + path.sep.join(ours[1:i])
            with scandir(parent) as entries:
                listed = {entry.name for entry in entries}
            if ours[i] in listed and theirs[i] in listed:
                return "not"
    except OSError:
        return "folded"         # today's fold: the safe direction (c3, C-42)
    return "same file"


def why_unwritable(path, access=os.access, opener=open, create=None,
                   close=None):
    """Why `path` cannot be written: "missing", "read-only", "held",
    "denied", or None when nothing says it cannot.

    Writes nothing: the open is for reading and writing, sharing everything,
    and is closed at once. D-1 (batch 3 (d); the rig confirmed H-d): on
    Windows it asks Windows the way `holds` does, through
    _winapi.CreateFile, whose OSError carries the real winerror -- 32 or 33
    "held", 5 "denied". The built-in open() raises an errno-based
    PermissionError there (errno 13, winerror None) for a held file and a
    read-only one alike, so it could never tell them. Elsewhere (no share
    modes) the built-in open, which says nothing of a hold. `create` and
    `close` are _winapi.CreateFile and CloseHandle (injectable)."""
    if not os.path.exists(path):
        return "missing"
    if not access(path, os.W_OK):
        return "read-only"
    if create is None and os.name == "nt":
        import _winapi
        create = _winapi.CreateFile
    if create is None:
        try:
            with opener(path, "r+b"):
                pass
        except OSError:
            pass
        return None
    try:
        handle = create(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_ALL, 0,
                        OPEN_EXISTING, 0, 0)
    except OSError as e:
        code = getattr(e, "winerror", None)
        if code in (SHARING_VIOLATION, LOCK_VIOLATION):
            return "held"
        if code == ACCESS_DENIED:
            return "denied"
        return None
    release(handle, close)
    return None


# IX's handle and its check, in Windows' own numbers: an open for reading
# that shares reading only, and an open for DELETE that shares everything.
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
DELETE = 0x00010000
FILE_SHARE_READ = 1
FILE_SHARE_ALL = 7                  # read, write and delete
OPEN_EXISTING = 3


def hold(path, create=None):
    """Hold `path` against writes, for a refused save to fail at (IX): a
    handle open for reading that shares reading only. While it is open,
    Windows refuses every open that asks to write, rename or delete the
    file, Sublime's included (it runs in another process than the plugin
    host). Returns the handle, or None when it cannot be taken -- another
    program holds the file for writing -- and everywhere but Windows, which
    alone has share modes. `create` is _winapi.CreateFile."""
    if create is None:
        if os.name != "nt":
            return None
        import _winapi
        create = _winapi.CreateFile
    try:
        return create(path, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING,
                      0, 0)
    except OSError:
        return None


def release(handle, close=None):
    """Close a hold. None is no hold. `close` is _winapi.CloseHandle."""
    if handle is None:
        return
    if close is None:
        import _winapi
        close = _winapi.CloseHandle
    try:
        close(handle)
    except OSError:
        pass


def holds(path, create=None, close=None):
    """Does the hold on `path` hold: an open of it for DELETE, sharing
    everything, fails with a sharing violation (32). That open writes and
    deletes nothing, and it asks for what an atomic_save's replace and the
    clearing of read-only by W's Overwrite would need. Not an open for
    update: on a read-only file the attribute answers that first (5),
    whatever the hold does. False where it opens -- a filesystem that does
    not enforce share modes (P16) -- and everywhere but Windows."""
    if create is None:
        if os.name != "nt":
            return False
        import _winapi
        create = _winapi.CreateFile
    try:
        handle = create(path, DELETE, FILE_SHARE_ALL, 0, OPEN_EXISTING, 0, 0)
    except OSError as e:
        return getattr(e, "winerror", None) == SHARING_VIOLATION
    release(handle, close)
    return False


def hold_for_append(path, create=None, wrap=None):
    """W1's hold (step 14, W-4; design 14.23.14.1 step 1): `path` opened
    for reading and writing, sharing reading only, as one `r+b` file object
    the append is made through. While it is open no other writer, Windows
    or WSL, can open the file for writing -- a second W1 run fails here too
    -- and readers still can, so WSL's copy-in reads it whole (R30 (a)). A
    share-mode hold, not an msvcrt byte lock, which another handle could
    write past. Raises OSError when it cannot be taken (32: another program
    holds the file for writing, the save's "held"). `create` is
    _winapi.CreateFile; `wrap` turns its handle into a file object
    (msvcrt.open_osfhandle and os.fdopen); both injectable, so the rule
    runs headless."""
    if create is None:
        if os.name != "nt":
            # No share modes off Windows: the file opened for update, which
            # never creates one (F1-iii's belt runs here too); a writer can
            # still write beside it.
            return open(path, "r+b", buffering=0)
        import _winapi
        create = _winapi.CreateFile
    if wrap is None:
        import msvcrt

        def wrap(handle):
            fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
            return os.fdopen(fd, "r+b", buffering=0)
    handle = create(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ, 0,
                    OPEN_EXISTING, 0, 0)
    try:
        return wrap(handle)
    except BaseException:
        release(handle)
        raise


def refusal_path(package_dir):
    """Where a refused save is pointed: a file under a folder that is not
    there. `package_dir` is the package root, the folder (or the zip) that
    holds boot.py and core/."""
    return os.path.join(package_dir, REFUSAL_FOLDER, REFUSAL_LEAF)


def _marks(n):
    """'1 mark' or '2 marks'."""
    return "%d mark%s" % (n, "" if n == 1 else "s")


def _are(n):
    """The verb that agrees with `n` marks."""
    return "is" if n == 1 else "are"


# What the last save attempt found it to be, for the past-tense line (v3.6,
# F6): a cause is reported as found, never as still so, because nothing
# re-checks it. "other" is a write that failed with none of the others.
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

# The same causes found at a Save As's TARGET (batch 2 1c-2): a save writes
# our PDF, never the target, so every remedy for a target is a Save As.
# "missing" of a target that existed at the pre: Save As again (where it is
# back, or elsewhere).
TARGET_REMEDIES = {
    "held": ("close it there, then Save As again",
             "close it there, then {reload} and Save As again"),
    "read-only": ("clear that, then Save As again",
                  "clear that, then {reload} and Save As again"),
    "denied": ("Save As again when it can be written",
               "{reload}, then Save As again when it can be written"),
    "missing": ("Save As again", "{reload}, then Save As again"),
}
TARGET_REMEDIES["other"] = TARGET_REMEDIES["denied"]

# A Save As's own outcomes, each said by the branch that knows it (batch 2
# item 1 and 1c-1), of the target: what PdfPane did, never what it "found".
SAVE_AS_SAID = {
    "not left": "the Save As left no file there",
    "copy failed": "PdfPane could not make its copy for the Save As (see the "
                   "console)",
    "left": "PdfPane left it as it is (see the console)",
    "unreadable": "PdfPane could not read it to check the Save As (see the "
                  "console)",
}

# A timed-out in-place save's outcomes (R2-1 R-C), each its own line, of
# our PDF only -- never kept at a Save As target, so never in a Save As
# line (last_save_as_line): "timed out" (the file as it was: nothing
# written), "cannot tell" (it changed and ends with %%EOF, or could not be
# read: PdfPane's own append whose SAVED was lost, or another writer's),
# "may be damaged" (changed, and does not end with %%EOF -- the strict
# rule, renderer.ends_with_eof: an append cut short), "gone" (the file is
# not there).
TIMED_OUT = ("cannot tell", "gone", "may be damaged", "timed out")

def copy_marks(wrote, removed, put_back=0, restored=0):
    """What a Save As's line says its copy got (" with 2 mark(s)"): ""
    for nothing, and each effect by its name, as the save's line says them
    (history.save_line; the better undo 4.6)."""
    parts = []
    if wrote:
        parts.append("%d mark(s)" % wrote)
    if removed:
        parts.append("%d removed" % removed if wrote or put_back or restored
                     else "%d mark(s) removed" % removed)
    if put_back:
        parts.append("%d put back" % put_back)
    if restored:
        parts.append("%d note(s) restored" % restored)
    return " with " + ", ".join(parts) if parts else ""


def discard_caption(n):
    """The context menu's entry that drops `n` unsaved changes
    (pdf_pane_drop_pending), as the menu shows it -- and as the "cannot
    tell" line names it, the way out when the file already has this save's
    marks: one source, so the line names what he can find."""
    return "Discard %d unsaved change%s" % (n, "" if n == 1 else "s")

# The reasons a line can be for: the two present states ("not open",
# "loading"), "noroom" (no room for the divert's file in the temp folder),
# "noroom wsl" (W1's save of its working copy found no room in WSL's temp
# folder: X-W1-TMPFULL), the causes a save attempt found, "writable now": a
# refusal that found the PDF read-only, whose cause re-read after its hold
# was released finds nothing (W's Overwrite cleared the attribute, R29;
# design 14.23.17.1), "changed": the PDF is not the file the tab read
# (the declined-reload rule, design 2), and a Save As's own two (batch 2
# item 1): "not left", a target that did not exist when the save began and
# is not there now -- nobody deleted or moved it, the Save As left none --
# and "copy failed", PdfPane's own copy in TEMP could not be made, so the
# target was never touched; and 1c-1's: "left", a target PdfPane left as it
# is (it holds something else than this tab's write, is empty, or the Save
# As was cut short with no Viewer); "unreadable", a target that could not
# be read to check; "booking", OUR PDF's line after a copy that went over
# when PdfPane's own bookkeeping raised. And EOF 3.1-3.2's, our PDF's own,
# on ctrl+s and Save As alike, none with a remedy: "repaired", mutool
# refused to add to a file it had to repair; "no eof", the file had
# changed and did not end with %%EOF; "unread", it had changed and could not
# be read (each worded as the attempt's finding). "tool" (R-POPSAVE): the
# tab is drawn by Poppler, which cannot write marks -- no save can, so the
# line names no "save again"; "tool gone" (R-TOOLSAVE (b)): the tab's own
# mutool is no longer there, found at the save's pre, nothing attempted;
# "tool reach" (the tool map's core, the review's F1): a Save As into a
# place the tab's WSL tool cannot reach (another distribution), refused at
# its pre with nothing written.
REASONS = (("not open", "loading", "password now", "not moved",
            "unrecognised", "fail closed", "unconfirmed", "noroom", "noroom wsl", "writable now",
            "changed", "booking", "copy kept", "repaired", "no eof",
            "unread", "tool", "tool gone", "tool reach")
           + tuple(sorted(SAVE_AS_SAID)) + tuple(sorted(FOUND)) + TIMED_OUT)

# "copy kept" (batch 3, F-1): what the file the copy must go over holds,
# read by its own path, in the save line that carries C-7's instruction.
KEPT_HOLDS = {
    "page lines": "holds this tab's page text",
    "part of the copy": "holds part of PdfPane's copy, not a whole PDF",
}


def last_save_as_line(target, reason, pdf):
    """Batch 3 (c), Option S: at a later save's finish that wrote the marks
    into our PDF, the carried Save As line says both facts -- the last Save
    As did not write its `target` (its save line's `reason`, kept `at` it),
    and this save wrote the marks into `pdf` -- and how to put them in the
    target. True whatever started the save: his ctrl+s, or Sublime's
    Overwrite retrying what PdfPane had put back on the PDF."""
    if reason in FOUND:
        why, remedy = FOUND[reason], TARGET_REMEDIES[reason][0]
    else:
        why = SAVE_AS_SAID.get(reason, FOUND["other"])
        remedy = "Save As again"
    # In brackets itself: no bracket inside (the console is the line's).
    why = why.replace(" (see the console)", "")
    return ("PdfPane: the last Save As did not write %s (%s) -- this save "
            "wrote your marks into %s; to put them in %s, %s"
            % (target, why, pdf, target, remedy))


def _after_timeout_line(reason, n, name, opened, reload):
    """A timed-out in-place save's line, for `n` unwritten marks (R2-1
    R-C), in the design's words. "timed out" and "cannot tell" add the
    step through Reload where no Viewer is loaded (R-E); "may be damaged"
    and "gone" say no more (beside "gone", the GONE line says the file is
    not there)."""
    marks = "your %s %s" % (_marks(n), _are(n))
    if reason == "may be damaged":
        return ("PdfPane: the save was stopped while writing %s -- it may be "
                "damaged; your marks are still unsaved" % name)
    if reason == "gone":
        return "PdfPane: %s not in %s yet -- they stay unsaved here" % (
            marks, name)
    if reason == "timed out":
        line = ("PdfPane: %s not in %s yet -- the last save attempt timed "
                "out (the save took longer than %g s); a save of this file "
                "may time out again -- your mark%s %s kept"
                % (marks, name, FLUSH_TIMEOUT, "" if n == 1 else "s",
                   _are(n)))
    else:
        line = ("PdfPane: cannot tell whether this save wrote your "
                "marks -- they stay unsaved here; Reload shows what %s "
                "holds; if %s already has this save's marks, the context "
                "menu's \"%s\" keeps the file's"
                % (name, name, discard_caption(n)))
    return line if opened else "%s; %s opens it again" % (line, reload)


def status_line(reason, n, name, here=True, opened=True, target=False,
                copy=None, holds=None):
    """The save net's line for `reason`, `n` unwritten marks and the
    document's file name.

    `here`: this view is the keyed tab itself; a clone of it reads "its
    other tab", where the marks are. `opened`: the buffer has a loaded
    Viewer, so a save can write the marks once the cause is gone; with
    none, the step goes through PdfPane: Reload. `target`: the line names a
    Save As's target, not our PDF (1c-2): its remedy is always a Save As,
    for a save writes our PDF. "copy kept" (F-1): `name` is the file the
    kept `copy` must go over, and `holds` what it holds -- the save line is
    the visible key, so it carries C-7's instruction itself; no count, no
    Reload, no Save As, which cannot bring that file back."""
    marks = "your %s %s" % (_marks(n), _are(n))
    if reason == "not open":
        if here:
            return ("%s -- %s kept in it; %s"
                    % (declined.NOT_OPEN_FACT % name, marks,
                       declined.RELOAD_TRIES))
        return ("PdfPane: %s is not open in its other tab -- %s kept there; "
                "PdfPane: Reload in that tab tries again" % (name, marks))
    if reason == "loading":
        return ("%s -- %s kept; save again in a moment"
                % (declined.LOADING_FACT % name, marks))
    # The refusals a ctrl+s can meet whose only lasting signal was
    # Sublime's box, which a quiet ctrl+s no longer shows (his decision
    # 2026-12-09): their own words, lasting. C-8: the divert did not take;
    # C-9: a name the net does not recognise (`name` that name); G4: a
    # raise in PdfPane's own work refused the save (the console has it);
    # N9: a refusal's retarget that did not take, twice.
    if reason == "not moved":
        return ("PdfPane: Sublime did not move this save to its temp file "
                "-- it was refused; save again")
    if reason == "unrecognised":
        return ("PdfPane: a save reached this tab under a name it does not "
                "recognise (%s) -- it was refused" % name)
    if reason == "fail closed":
        return "PdfPane: this save of %s was refused -- see the console" % name
    if reason == "unconfirmed":
        return ("PdfPane could not confirm where Sublime will write this "
                "save -- it may not be refused; check %s after it" % name)
    if reason == "password now":
        # Item P (unverified-design 7): the file turned into a password
        # PDF; no remedy while marks would be lost by the one route that
        # works (closing the tab).
        return ("PdfPane: %s not in %s yet -- %s"
                % (marks, name, declined.PASSWORD_NOW_FACT[len("PdfPane: "):]
                   % name))
    if reason == "copy kept":
        return ("PdfPane: %s %s -- your annotated PDF is in %s: close this "
                "tab without saving, copy that file over %s, then reopen it"
                % (name, KEPT_HOLDS.get(holds, KEPT_HOLDS["page lines"]),
                   copy, name))
    if reason == "noroom":
        return ("PdfPane: the last save attempt found no room in the temp "
                "folder -- nothing was written")
    if reason == "writable now":
        # The design's words exactly (R32 reads them), with no count.
        return ("PdfPane: %s is writable now -- save again to write your "
                "marks" % name)
    if reason == "changed":
        # The declined-reload rule's words (design 2), with no count (his
        # decision of 2026-11-08); Reload works from a clone too.
        return ("PdfPane: %s changed on disk since this tab read it -- your "
                "marks were not written; PdfPane: Reload, then save" % name)
    if reason == "repaired":
        # His F15 rule, "shorter line" (EOF 3.1, C25): the bar says mutool
        # refused, and its own sentence is on the console. And his Q2
        # (2026-12-08): the line names the remedy now proven, a Save As,
        # which writes the file whole into a new one (repaired-saveas L2).
        it = "it" if n == 1 else "them"
        return ("PdfPane: %s not in %s yet -- mutool refused to write %s; "
                "Save As writes %s into a new file" % (marks, name, it, it))
    # EOF 3.2: "unread" and "no eof" are what the save attempt found, in
    # the past tense as the other held reasons: the line is held until the
    # marks are written, and the file can change meanwhile (a build that
    # finishes ends with %%EOF; the review's F2).
    if reason == "unread":
        # The file changed and could not be read at the save: nothing is
        # claimed about its bytes, and no remedy.
        return ("PdfPane: %s not in %s yet -- at the last save attempt %s "
                "could not be read" % (marks, name, name))
    if reason == "no eof":
        # A save refused while the file did not end with %%EOF (a build
        # writing it, or one that died) names no Reload (C21).
        return ("PdfPane: %s not in %s yet -- at the last save attempt %s "
                "did not end with %%%%EOF" % (marks, name, name))
    if reason == "tool":
        # R-POPSAVE (SA6-4): the past tense of the other found causes, as
        # nothing re-checks it; Poppler is the one backend that draws only
        # (Viewer.POPPLER_LOST). What can write them -- install mutool, or
        # the setting that kept it out -- is the console's line
        # (viewer.view_only_said), which knows the tab.
        return ("PdfPane: %s not in %s yet -- the last save attempt found it "
                "drawn by poppler (view only), which cannot write "
                "annotations; your %s kept (see the console)"
                % (marks, name, "mark is" if n == 1 else "marks are"))
    if reason == "tool reach":
        # The tool, the place, and where it can write (a Save As inside its
        # own distribution or onto a drive, then a copy) are the console's
        # line: no "save again", which cannot help. At a Save As's target
        # (the one place it is said), a Save As again is what works (1c-2).
        return ("PdfPane: %s not in %s yet -- this tab's tool cannot write a "
                "file there (see the console); %s"
                % (marks, name, "Save As again" if target else "your %s kept"
                   % ("mark is" if n == 1 else "marks are")))
    if reason == "tool gone":
        # R-TOOLSAVE (b): the tool, and the act that keeps the marks (by
        # where it came from and hot_exit), are the console's line
        # (viewer.tool_gone_said); no "save again", which cannot help.
        return ("PdfPane: %s not in %s yet -- the last save attempt found the "
                "tab's mutool gone (see the console); your %s kept"
                % (marks, name, "mark is" if n == 1 else "marks are"))
    reload = "PdfPane: Reload" if here else "PdfPane: Reload in its other tab"
    if reason == "noroom wsl":
        # W1's cause, not the divert's (X-W1-TMPFULL): WSL's temp folder,
        # never Windows' -- that one had room for the divert.
        again = "save again when it has room"
        return ("PdfPane: %s not in %s yet -- the last save attempt found no "
                "room in WSL's temp folder (see the console); %s"
                % (marks, name, again if opened else "%s, then %s"
                   % (reload, again)))
    if reason in TIMED_OUT:
        return _after_timeout_line(reason, n, name, opened, reload)
    if reason in SAVE_AS_SAID or reason == "booking":
        # A Save As's own outcomes: the target is not "found" anything; and
        # "booking", of our PDF, whose save then writes the marks.
        verb = "save again" if reason == "booking" else "Save As again"
        again = verb if opened else "%s, then %s" % (reload, verb)
        said = (SAVE_AS_SAID[reason] if reason in SAVE_AS_SAID else
                "PdfPane could not finish updating the tab after the Save As "
                "(see the console)")
        return "PdfPane: %s not in %s yet -- %s; %s" % (marks, name, said,
                                                        again)
    cause = reason if reason in FOUND else "other"
    with_viewer, without = (TARGET_REMEDIES if target else REMEDIES)[cause]
    remedy = with_viewer if opened else without.format(reload=reload)
    return ("PdfPane: %s not in %s yet -- the last save attempt found it %s; "
            "%s" % (marks, name, FOUND[cause], remedy))
